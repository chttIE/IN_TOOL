# -*- coding: utf-8 -*-
from __future__ import unicode_literals
__persistentengine__ = True
import os
import json
import time
from pyrevit import DB, UI, HOST_APP, script
from pyrevit.coreutils import envvars
import report

REGISTRY_KEY = 'IN_TOOL_WhoDidThat_Inspector'


def id_value(element_id):
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def selection(uiapp):
    uidoc = uiapp.ActiveUIDocument
    if not uidoc:
        return None, [], (None, (), None)
    doc = uidoc.Document
    ids = list(uidoc.Selection.GetElementIds())
    try:
        view = uidoc.ActiveView
        view_key = id_value(view.Id) if view is not None else None
    except Exception:
        view_key = None
    return doc, ids, (doc, tuple(sorted(id_value(x) for x in ids)), view_key)


def selection_id(value):
    if not isinstance(value, (report.text_type, str)) or not 1 <= len(value) <= 19:
        return None
    if value[0] == '0' or any(char not in '0123456789' for char in value):
        return None
    number = int(value)
    return value if 0 < number <= 9223372036854775807 else None


def set_native_selection(uidoc, element_id):
    from System.Collections.Generic import List
    ids = List[DB.ElementId]()
    ids.Add(element_id)
    uidoc.Selection.SetElementIds(ids)


def family_parameter_keys(doc, cache):
    """The active family document can confirm local parameters by ID + definition."""
    key = 'family_manager_parameters'
    if cache is not None and key in cache:
        return cache[key]
    result = set()
    try:
        for parameter in doc.FamilyManager.GetParameters():
            try:
                pid = id_value(parameter.Id)
                if (pid > 0 and not parameter.IsShared and
                        parameter.Definition.BuiltInParameter == DB.BuiltInParameter.INVALID):
                    result.add((pid, parameter.Definition.Name))
            except Exception:
                continue
    except Exception:
        pass
    if cache is not None:
        cache[key] = result
    return result


def loaded_family_id(owner):
    try:
        if isinstance(owner, DB.FamilyInstance):
            owner = owner.Symbol
        if isinstance(owner, DB.FamilySymbol):
            value = id_value(owner.Family.Id)
            return value if value > 0 else None
    except Exception:
        pass
    return None


def definition_key(definition):
    """Internal definition identity, not a heuristic based on its name."""
    if not isinstance(definition, DB.InternalDefinition):
        return None
    pid = id_value(definition.Id)
    if pid <= 0 or definition.BuiltInParameter != DB.BuiltInParameter.INVALID:
        return None
    return (pid, definition.Name)


def project_binding_keys(bindings, cache):
    """Canonical project definition IDs; scan once per selection snapshot."""
    key = 'project_binding_keys'
    if cache is not None and key in cache:
        return cache[key]
    result = {}
    try:
        iterator = bindings.ForwardIterator()
        try:
            iterator.Reset()
            while iterator.MoveNext():
                value = definition_key(iterator.Key)
                if value is None or (value[0] in result and result[value[0]] != value):
                    raise ValueError('Unknown project parameter definition')
                result[value[0]] = value
        finally:
            iterator.Dispose()
    except Exception:
        # Fail closed without rescanning a faulty map for every parameter.
        result = None
    if cache is not None:
        cache[key] = result
    return result



def parameter_origin(param, doc, shared, cache=None, owner=None, owner_family=None, owner_checked=False):
    """Classify only origins that the API confirms, not parameter names."""
    if shared is True:
        return 'shared'
    try:
        pid = id_value(param.Id)
    except Exception:
        return 'other'
    if pid != -1 and cache is not None and pid in cache:
        return cache[pid]
    origin = 'other'
    user_defined = False
    try:
        built_in = param.Definition.BuiltInParameter
        user_defined = built_in == DB.BuiltInParameter.INVALID
        if built_in is not None and not user_defined:
            origin = 'system'
    except Exception:
        # Built-in parameter identifiers are negative; -1 is InvalidElementId.
        if pid < -1:
            origin = 'system'
    if origin == 'other' and pid > 0 and shared is False:
        try:
            if doc.IsFamilyDocument:
                if user_defined and (pid, param.Definition.Name) in family_parameter_keys(doc, cache):
                    return 'family'
            else:
                if owner is None:
                    try:
                        owner = param.Element
                    except Exception:
                        pass
                family_id = owner_family if owner_checked else loaded_family_id(owner)
                family_key = None
                if family_id is not None:
                    try:
                        family_key = ('loaded_family_parameter', family_id, pid, param.Definition.Name)
                    except Exception:
                        pass
                if family_key is not None and cache is not None and family_key in cache:
                    return cache[family_key]
                definition = doc.GetElement(param.Id)
                if isinstance(definition, DB.SharedParameterElement):
                    # Confirmed by the definition even if IsShared was inconsistent.
                    origin = 'shared'
                elif isinstance(definition, DB.GlobalParameter):
                    pass
                else:
                    parameter_def = param.Definition
                    canonical = None
                    parameter_key = definition_key(parameter_def)
                    if parameter_key is None or parameter_key[0] != pid:
                        return 'other'
                    if type(definition) is DB.ParameterElement:
                        canonical = definition.GetDefinition()
                        if id_value(definition.Id) != pid or definition_key(canonical) != parameter_key:
                            return 'other'
                    elif definition is not None:
                        return 'other'
                    bindings = doc.ParameterBindings
                    # Check both API definition wrappers. The canonical iterator also
                    # catches bindings when Contains sees a different wrapper.
                    bound = bindings.Contains(parameter_def)
                    if canonical is not None:
                        bound = bindings.Contains(canonical) or bound
                    if not bound:
                        keys = project_binding_keys(bindings, cache)
                        if keys is None:
                            return 'other'
                        bound = keys.get(pid) == parameter_key
                        if not bound and pid in keys:
                            return 'other'  # inconsistent definition identity
                    if bound:
                        origin = 'project'
                    elif family_id is not None and user_defined:
                        # Loaded family definitions can also be backed by an unbound
                        # ParameterElement. No EditFamily or model write is needed.
                        if cache is not None and family_key is not None:
                            cache[family_key] = 'family'
                        return 'family'
        except Exception:
            pass
    if pid != -1 and cache is not None and origin != 'other':
        cache[pid] = origin
    return origin


def parameters(element, doc, scope, source_cache=None):
    rows = []
    if not element:
        return rows
    owner_family = loaded_family_id(element)
    for index, param in enumerate(element.Parameters):
        name = 'Параметр недоступен'
        key = scope + ':error:' + str(index)
        readonly, shared, origin = None, None, 'other'
        try:
            readonly = bool(param.IsReadOnly)
        except Exception:
            pass
        try:
            shared = bool(param.IsShared)
        except Exception:
            pass
        origin = parameter_origin(param, doc, shared, source_cache, owner=element,
                                  owner_family=owner_family, owner_checked=True)
        try:
            name = param.Definition.Name
            try:
                guid = str(param.GUID) if origin == 'shared' else None
            except Exception:
                guid = None
            key = scope + (':guid:' + guid if guid else ':id:' + str(id_value(param.Id)))
            storage = str(param.StorageType)
            row = {'key': key, 'name': name, 'readonly': readonly, 'origin': origin,
                   'storage': storage, 'state': 'value', 'token': '', 'value': ''}
            if not param.HasValue:
                row.update(state='unset', value='Не задано')
            else:
                kind = param.StorageType
                if kind == DB.StorageType.String:
                    raw = param.AsString()
                    raw = '' if raw is None else raw
                    token = raw
                elif kind == DB.StorageType.Integer:
                    token = str(param.AsInteger())
                elif kind == DB.StorageType.Double:
                    token = format(param.AsDouble(), '.17g')
                elif kind == DB.StorageType.ElementId:
                    eid = param.AsElementId()
                    token = str(id_value(eid))
                else:
                    token = ''
                row['token'] = report.text_type(token)
                try:
                    formatted = param.AsValueString()
                except Exception:
                    formatted = None
                if formatted is None:
                    if kind == DB.StorageType.ElementId:
                        formatted = 'ID ' + token
                        try:
                            target = doc.GetElement(eid) if id_value(eid) >= 0 else None
                            if target:
                                formatted = '{} (ID {})'.format(target.Name, token)
                        except Exception:
                            pass
                    else:
                        formatted = token
                row['value'] = report.text_type(formatted)
        except Exception as exc:
            row = {'key': key, 'name': name, 'readonly': readonly, 'origin': origin, 'storage': '',
                   'state': 'error', 'token': report.text_type(exc),
                   'value': 'Ошибка: {}'.format(exc)}
        rows.append(row)
    return sorted(rows, key=lambda row: (row['name'].lower(), row['key']))


def type_info(element, doc, cache, source_cache):
    """ElementType metadata, preview key and parameter rows are shared per snapshot."""
    type_element_id = element.GetTypeId()
    eid = id_value(type_element_id)
    if eid < 0:
        return None
    if eid in cache:
        return cache[eid]
    kind = doc.GetElement(type_element_id)
    if not kind:
        cache[eid] = None
        return None
    category = ''
    family_id = None
    family_name = ''
    try:
        category = str(id_value(element.Category.Id)) if element.Category else ''
    except Exception:
        pass
    try:
        family = kind.Family
        if family:
            family_id = str(id_value(family.Id))
            family_name = family.Name or ''
    except Exception:
        pass
    if not family_name:
        try:
            family_name = kind.FamilyName or ''
        except Exception:
            pass
    try:
        type_name = kind.Name or ''
    except Exception:
        try:
            type_name = DB.Element.Name.GetValue(kind) or ''
        except Exception:
            type_name = ''
    info = {'typeId': str(eid), 'familyName': family_name, 'typeName': type_name,
            'familyKey': 'id:' + family_id if family_id is not None else
                         ('system:' + category + ':' + family_name if family_name else 'type:' + str(eid)),
            'type': []}
    try:
        info['type'] = parameters(kind, doc, 'type', source_cache=source_cache)
    except Exception as exc:
        info['typeError'] = 'Параметры типа недоступны: {}'.format(exc)
    cache[eid] = info
    return info


def is_shared_component(element):
    """Show only positively confirmed Shared families, never ordinary nested geometry."""
    try:
        if not isinstance(element, DB.FamilyInstance):
            return False
        family = element.Symbol.Family
        flag = family.get_Parameter(DB.BuiltInParameter.FAMILY_SHARED)
        return flag is not None and flag.AsInteger() == 1
    except Exception:
        return False


def subcomponent_ids(element):
    try:
        if isinstance(element, DB.FamilyInstance):
            return list(element.GetSubComponentIds())
    except Exception:
        pass
    return []


def collect(doc, ids):
    result = {'documentKey': str(id(doc)) if doc else '', 'elements': [],
              'rootIds': [], 'selectedIds': [], 'previews': {}, 'typeRows': {}}
    if not doc:
        result['message'] = 'Нет активного документа. Откройте документ и нажмите «Обновить».'
        return result
    if not ids:
        result['message'] = 'Выберите элементы в модели и нажмите «Обновить».'
        return result

    entries, type_cache, parents, source_cache = {}, {}, {}, {}
    initial, initial_seen = [], set()
    for element_id in ids:
        key = str(id_value(element_id))
        if key not in initial_seen:
            initial_seen.add(key)
            initial.append(key)
    result['selectedIds'] = initial

    def describe(element_id, element=None):
        key = str(id_value(element_id))
        if key in entries:
            return entries[key]
        item = {'id': key, 'name': 'Элемент', 'category': '',
                'familyName': '', 'familyKey': 'element:' + key, 'typeName': '',
                'typeId': '', 'nestedIds': [], 'auth': {}, 'instance': [], 'type': []}
        entries[key] = item
        result['elements'].append(item)
        try:
            if element is None:
                element = doc.GetElement(element_id)
            if not element:
                raise ValueError('Элемент больше не доступен.')
            try:
                unique_id = element.UniqueId
                item['_uniqueId'] = report.text_type(unique_id) if unique_id else ''
            except Exception:
                pass
            try:
                item['name'] = element.Name or 'Элемент'
            except Exception:
                pass
            try:
                item['category'] = element.Category.Name if element.Category else 'Без категории'
            except Exception:
                item['category'] = 'Без категории'
            try:
                item['instance'] = parameters(element, doc, 'instance', source_cache=source_cache)
            except Exception as exc:
                item['error'] = 'Параметры экземпляра недоступны: {}'.format(exc)
            try:
                info = type_info(element, doc, type_cache, source_cache)
                if info:
                    # Type rows are identical for every instance of the same type.
                    # Transfer them once across WebView instead of duplicating 75+ arrays.
                    item.update({k: v for k, v in info.items() if k != 'type'})
                    result['typeRows'][info['typeId']] = info['type']
                    if info.get('typeError'):
                        item['error'] = info['typeError']
            except Exception as exc:
                item['error'] = 'Параметры типа недоступны: {}'.format(exc)
            if doc.IsWorkshared:
                try:
                    info = DB.WorksharingUtils.GetWorksharingTooltipInfo(doc, element_id)
                    item['auth'] = {'creator': info.Creator or '', 'owner': info.Owner or '', 'last': info.LastChangedBy or ''}
                except Exception as exc:
                    item['auth_error'] = 'Авторство недоступно: {}'.format(exc)
            else:
                item['auth_error'] = 'Авторство доступно только в модели с совместной работой.'
        except Exception as exc:
            item['error'] = report.text_type(exc)
        return item

    # Iterative graph traversal: no recursion limit, duplicate rows or cyclic edges.
    todo, expanded = [], set()
    for element_id in ids:
        describe(element_id)
        todo.append(element_id)
    while todo:
        element_id = todo.pop()
        parent = str(id_value(element_id))
        if parent in expanded:
            continue
        expanded.add(parent)
        try:
            element = doc.GetElement(element_id)
        except Exception:
            continue
        for child_id in subcomponent_ids(element):
            child = str(id_value(child_id))
            if child == parent or child in parents:
                continue
            ancestor = parent
            while ancestor in parents and ancestor != child:
                ancestor = parents[ancestor]
            if ancestor == child:
                continue
            try:
                nested = doc.GetElement(child_id)
            except Exception:
                continue
            if not nested or not is_shared_component(nested):
                continue
            describe(child_id, nested)
            parents[child] = parent
            entries[parent]['nestedIds'].append(child)
            todo.append(child_id)
    result['rootIds'] = [key for key in initial if key not in parents]
    return result


def preview_png(kind):
    """Render a Revit type preview, not a document image or model mutation."""
    bitmap = stream = None
    try:
        import clr
        clr.AddReference('System.Drawing')
        from System import Convert
        from System.Drawing import Size
        from System.Drawing.Imaging import ImageFormat
        from System.IO import MemoryStream
        bitmap = kind.GetPreviewImage(Size(64, 64))
        if bitmap is None:
            return ''
        stream = MemoryStream()
        bitmap.Save(stream, ImageFormat.Png)
        if stream.Length > 65536:
            return ''
        return 'data:image/png;base64,' + report.text_type(Convert.ToBase64String(stream.ToArray()))
    except Exception:
        return ''
    finally:
        for resource in (stream, bitmap):
            if resource is not None:
                try:
                    resource.Dispose()
                except Exception:
                    pass


def find_webview(node):
    from System.Windows.Media import VisualTreeHelper
    if node is None:
        return None
    if node.GetType().FullName == 'Microsoft.Web.WebView2.Wpf.WebView2':
        return node
    for index in range(VisualTreeHelper.GetChildrenCount(node)):
        found = find_webview(VisualTreeHelper.GetChild(node, index))
        if found is not None:
            return found
    return None


class Handler(UI.IExternalEventHandler):
    def __init__(self, controller):
        self.controller = controller

    def Execute(self, uiapp):
        c = self.controller
        if c is None:
            return
        if not c.active:
            c.cleanup()
            return
        auto_only, previews_only, selected = c.pending_auto, c.pending_preview, c.pending_select
        c.pending = c.pending_auto = c.pending_preview = False
        c.pending_select = None
        if selected is not None:
            c.execute_selection(uiapp, selected)
            return
        if previews_only:
            c.load_previews(uiapp)
            return
        if auto_only and not c.auto_refresh:
            return
        try:
            c.update(uiapp)
        except Exception as exc:
            c.show_error('Ошибка обновления: {}'.format(exc))

    def GetName(self):
        return 'IN_TOOL Inspector refresh and cleanup'


class Controller(object):
    host_kind = 'pyrevit-output-v6'

    def __init__(self, uiapp):
        self.uiapp, self.active, self.pending = uiapp, True, False
        self.subscribed, self.failed, self.bootstrapped = False, False, False
        self.last_check, self.state = 0, report.SelectionState()
        self.config = script.get_config()
        auto_refresh = self.config.get_option('auto_refresh', True)
        self.auto_refresh = auto_refresh if type(auto_refresh) is bool else True
        self.pending_auto, self.attempted_signature = False, None
        self.force_auto = False
        from collections import OrderedDict
        self.preview_cache = OrderedDict()
        self.preview_doc = None
        self.preview_queue = []
        self.pending_preview = False
        self.init_selection_bridge()
        self.handler = self.event = self.window = self.output = self.browser = None
        self.message_handler, self.closed_handler = self.on_message, self.closed
        self.idling_handler = self.idling
        try:
            self.handler = Handler(self)
            self.event = UI.ExternalEvent.Create(self.handler)
            self.output = script.get_output()
            self.window = self.output.window
            self.output.set_title('Quick Properties')
            self.window.WaitReadyBrowser()
            webview = find_webview(self.window.Content)
            if webview is None or webview.CoreWebView2 is None:
                raise RuntimeError('Требуется pyRevit 7 с браузером WebView2 в окне вывода.')
            self.browser = webview.CoreWebView2
            self.browser.WebMessageReceived += self.message_handler
            self.window.Closed += self.closed_handler
            style, body, self.javascript = report.template(os.path.join(os.path.dirname(__file__), 'inspector.html'))
            self.output.add_style(style)
            self.output.print_html(body)
            self.uiapp.Idling += self.idling_handler
            self.subscribed = True
        except Exception:
            self.active = False
            window = self.window
            self.cleanup()
            try:
                if window is not None:
                    window.Close()
            except Exception:
                pass
            raise

    def init_selection_bridge(self):
        self.snapshot_serial = 0
        self.snapshot_token = ''
        self.snapshot_document_key = ''
        self.snapshot_targets = {}
        self.pending_select = None
        self.own_selection_signature = None
        self.selection_notice_until = 0

    def snapshot_current(self, signature):
        return (not self.state.stale(signature) or
                self.own_selection_signature is not None and self.own_selection_signature == signature)

    def notify_selection(self, text, error=False):
        self.selection_notice_until = time.time() + 2.5
        self.send({'status': text, 'error': error})

    def valid_selection_request(self, token, element_id):
        return (isinstance(token, (report.text_type, str)) and token == self.snapshot_token and
                bool(self.snapshot_token) and selection_id(element_id) is not None and
                element_id in self.snapshot_targets)

    def request_selection(self, token, element_id):
        # WebMessageReceived is deliberately API-free. Only authorize the last
        # emitted snapshot and queue an ExternalEvent; verify again at execution.
        if not self.active or not self.valid_selection_request(token, element_id):
            return
        if self.pending:
            if self.pending_preview or self.pending_select is not None:
                self.pending_preview = self.pending_auto = False
                self.pending_select = (token, element_id)
            else:
                self.notify_selection('Дождитесь обновления списка и повторите двойной щелчок.', True)
            return
        try:
            if str(self.event.Raise()) in ('Accepted', 'Pending'):
                self.pending = True
                self.pending_select = (token, element_id)
                self.pending_auto = self.pending_preview = False
            else:
                self.notify_selection('Не удалось запросить выделение в Revit.', True)
        except Exception:
            self.notify_selection('Не удалось запросить выделение в Revit.', True)

    def execute_selection(self, uiapp, request):
        token, key = request
        if not self.valid_selection_request(token, key):
            self.notify_selection('Список изменился. Повторите выбор после обновления.', True)
            return
        try:
            doc, _, signature = selection(uiapp)
            source = self.state.snapshot
            # View identity is part of the actual snapshot. Never select in a
            # different document/view even if its integer IDs happen to match.
            if (not doc or source is None or len(source) != 3 or len(signature) != 3 or
                    source[0] != doc or source[2] is None or source[2] != signature[2]):
                self.notify_selection('Документ или вид изменился. Обновите список.', True)
                return
            if self.auto_refresh and not self.snapshot_current(signature):
                self.notify_selection('Выделение изменилось. Дождитесь обновления списка.', True)
                return
            eid = DB.ElementId(int(key))
            element = doc.GetElement(eid)
            if (element is None or not element.IsValidObject or id_value(element.Id) != int(key) or
                    report.text_type(element.UniqueId) != self.snapshot_targets[key]):
                self.notify_selection('Элемент больше не доступен. Обновите список.', True)
                return
            uidoc = uiapp.ActiveUIDocument
            if uidoc is None or uidoc.Document != doc:
                self.notify_selection('Активный документ изменился. Обновите список.', True)
                return
            set_native_selection(uidoc, eid)
            expected = (doc, (int(key),), signature[2])
            actual = selection(uiapp)[2]
            if actual != expected:
                self.own_selection_signature = None
                self.notify_selection('Revit не подтвердил выделение элемента в текущем виде.', True)
                return
            # Keep the original inspector snapshot. Idling suppresses exactly
            # this self-generated signature, not later manual selection changes.
            self.own_selection_signature = actual
            self.force_auto = False
            self.notify_selection('Элемент выделен в Revit.')
        except Exception:
            self.notify_selection('Не удалось выделить элемент в текущем виде Revit.', True)

    def send(self, payload):
        if not self.active or not self.bootstrapped:
            return
        self.output.inject_script('window.inspectorReply({});'.format(report.json_for_html(payload)))

    def show_error(self, message):
        self.failed = True
        try:
            if not self.bootstrapped and self.active:
                self.bootstrap({'documentKey': '', 'elements': [], 'message': message})
            self.send({'status': message, 'error': True})
        except Exception:
            pass

    def bootstrap(self, snapshot):
        self.output.inject_script(self.javascript.replace('__DATA__', report.json_for_html(snapshot)))
        self.bootstrapped = True
        self.send({'auto_refresh': self.auto_refresh})

    def update(self, uiapp):
        doc, ids, signature = selection(uiapp)
        self.attempted_signature = signature
        self.force_auto = False
        snapshot = collect(doc, ids)
        # Cache belongs to one active document; no cross-document ID reuse.
        new_document = self.preview_doc != doc
        if new_document:
            self.preview_doc = doc
            self.preview_cache.clear()
        keys = []
        seen = set()
        for item in snapshot.get('elements', []):
            key = item.get('typeId')
            if key and key not in seen:
                seen.add(key)
                keys.append(key)
        snapshot['previews'] = {key: self.preview_cache[key] for key in keys if key in self.preview_cache}
        self.preview_queue = [key for key in keys if key not in self.preview_cache]
        if not self.active:
            return
        self.snapshot_serial += 1
        self.snapshot_token = str(self.snapshot_serial)
        if new_document or not self.snapshot_document_key:
            self.snapshot_document_key = 'document:' + self.snapshot_token if doc else ''
        snapshot['documentKey'] = self.snapshot_document_key
        snapshot['snapshotToken'] = self.snapshot_token
        self.snapshot_targets = {}
        for item in snapshot.get('elements', []):
            key = selection_id(item.get('id'))
            unique = item.pop('_uniqueId', '')
            ready = bool(key is not None and isinstance(unique, (report.text_type, str)) and 0 < len(unique) <= 256)
            item['selectableInRevit'] = ready
            if ready:
                self.snapshot_targets[key] = unique
        self.own_selection_signature = None
        self.selection_notice_until = 0
        self.state.recorded(signature)
        if self.bootstrapped:
            self.send({'data': snapshot, 'status': ''})
        else:
            self.bootstrap(snapshot)
        self.failed = False

    def request(self, auto=False):
        if not self.active:
            return
        if not auto:
            # Explicit refresh also refreshes thumbnails after family geometry edits.
            self.preview_cache.clear()
            self.selection_notice_until = 0
        if self.pending:
            if self.pending_preview or not auto:
                self.pending_preview = False
                self.pending_select = None
                self.pending_auto = auto
            return
        try:
            result = self.event.Raise()
            if str(result) in ('Accepted', 'Pending'):
                self.pending = True
                self.pending_auto = auto
                self.pending_preview = False
                self.pending_select = None
                self.send({'status': 'Ожидание обновления…'})
            else:
                self.show_error('Не удалось запросить обновление: {}'.format(result))
        except Exception as exc:
            self.show_error('Не удалось запросить обновление: {}'.format(exc))

    def request_previews(self):
        if not self.active or self.pending or not self.preview_queue:
            return
        try:
            if str(self.event.Raise()) in ('Accepted', 'Pending'):
                self.pending = self.pending_preview = True
                self.pending_select = None
                self.pending_auto = False
            else:
                self.preview_queue = []
        except Exception:
            # Preview failure can never block the property inspector.
            self.preview_queue = []

    def load_previews(self, uiapp):
        try:
            doc, _, signature = selection(uiapp)
            if not doc or self.preview_doc != doc or not self.snapshot_current(signature):
                self.preview_queue = []
                return
            ready, started = {}, time.time()
            # One slow GetPreviewImage cannot be interrupted, but never start a
            # long series of API calls in the same Revit event (4 or 120 ms).
            while self.preview_queue and len(ready) < 4:
                key = self.preview_queue.pop(0)
                image = ''
                try:
                    kind = doc.GetElement(DB.ElementId(int(key)))
                    if kind:
                        image = preview_png(kind)
                except Exception:
                    pass
                ready[key] = image
                self.preview_cache[key] = image
                while len(self.preview_cache) > 160:
                    self.preview_cache.popitem(last=False)
                if time.time() - started >= 0.12:
                    break
            if ready:
                self.send({'previews': ready})
        except Exception:
            self.preview_queue = []

    def on_message(self, sender, args):
        if not self.active:
            return
        try:
            raw = args.TryGetWebMessageAsString()
            if not isinstance(raw, (report.text_type, str)) or len(raw) > 1024:
                return
            data = json.loads(raw)
            if isinstance(data, dict) and data == {'action': 'refresh'}:
                self.request()
            elif (isinstance(data, dict) and set(data) == set(('action', 'snapshotToken', 'id'))
                  and data['action'] == 'select_element'):
                self.request_selection(data['snapshotToken'], data['id'])
            elif (isinstance(data, dict) and set(data) == set(('action', 'enabled'))
                  and data['action'] == 'auto_refresh' and type(data['enabled']) is bool):
                changed = self.auto_refresh != data['enabled']
                self.auto_refresh = data['enabled']
                if changed:
                    try:
                        self.config.set_option('auto_refresh', self.auto_refresh)
                        script.save_config()
                    except Exception as exc:
                        self.show_error('Не удалось сохранить автообновление: {}'.format(exc))
                self.send({'auto_refresh': self.auto_refresh})
                self.force_auto = self.auto_refresh
                if self.auto_refresh:
                    self.last_check = 0
        except Exception:
            pass

    def idling(self, sender, args):
        if not self.active:
            self.cleanup()
            return
        if (self.failed and not self.auto_refresh) or self.pending or time.time() - self.last_check < 0.4:
            return
        self.last_check = time.time()
        try:
            signature = selection(self.uiapp)[2]
            if self.own_selection_signature is not None:
                if signature == self.own_selection_signature:
                    self.force_auto = False
                else:
                    self.own_selection_signature = None
            stale = not self.snapshot_current(signature)
            if self.auto_refresh and (stale or self.force_auto):
                if self.force_auto or signature != self.attempted_signature:
                    self.force_auto = False
                    self.attempted_signature = signature
                    self.request(auto=True)
                return
            if self.failed:
                return
            if time.time() >= self.selection_notice_until:
                self.send({'status': 'Выделение, вид или документ изменились · нажмите «Обновить»' if stale else '', 'stale': stale})
            if not stale:
                self.request_previews()
        except Exception as exc:
            if not self.failed:
                self.show_error('Не удалось проверить выделение: {}'.format(exc))

    def closed(self, sender, args):
        self.close()

    def close(self):
        if not self.active:
            return
        self.active = False
        self.attempted_signature = None
        self.state.snapshot = None
        self.snapshot_targets = {}
        self.snapshot_token = ''
        self.own_selection_signature = None
        self.pending_select = None
        if envvars.get_pyrevit_env_var(REGISTRY_KEY) is self:
            envvars.set_pyrevit_env_var(REGISTRY_KEY, None)
        try:
            self.browser.WebMessageReceived -= self.message_handler
        except Exception:
            pass
        try:
            self.window.Closed -= self.closed_handler
        except Exception:
            pass
        try:
            self.event.Raise()
        except Exception:
            pass

    def cleanup(self):
        try:
            if self.browser is not None:
                self.browser.WebMessageReceived -= self.message_handler
        except Exception:
            pass
        try:
            if self.window is not None:
                self.window.Closed -= self.closed_handler
        except Exception:
            pass
        if self.subscribed:
            try:
                self.uiapp.Idling -= self.idling_handler
            except Exception:
                pass
            self.subscribed = False
        if self.handler is not None:
            self.handler.controller = None
            self.handler = None
        if self.event is not None:
            event, self.event = self.event, None
            try:
                event.Dispose()
            except Exception:
                pass
        self.window = self.browser = self.output = self.uiapp = None
        self.state.snapshot = None
        self.attempted_signature = None
        self.pending_auto = self.auto_refresh = self.force_auto = False
        self.javascript = None
        self.preview_queue = []
        self.preview_cache.clear()
        self.preview_doc = None
        self.pending_preview = False
        self.init_selection_bridge()


def main():
    existing = envvars.get_pyrevit_env_var(REGISTRY_KEY)
    if existing and getattr(existing, 'active', False):
        if getattr(existing, 'host_kind', None) == Controller.host_kind:
            existing.window.Show()
            existing.window.Activate()
            return
        try:
            existing.window.Close()
        except Exception:
            pass
        try:
            existing.close()
        except Exception:
            pass
    try:
        controller = Controller(HOST_APP.uiapp)
        envvars.set_pyrevit_env_var(REGISTRY_KEY, controller)
        controller.request()
    except Exception as exc:
        forms = __import__('pyrevit', fromlist=['forms']).forms
        forms.alert('Не удалось открыть инспектор. Требуются pyRevit 7 и WebView2.\n{}'.format(exc), title='Quick Properties')


main()
