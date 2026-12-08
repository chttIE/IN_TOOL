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
        return None, [], (None, ())
    doc = uidoc.Document
    ids = list(uidoc.Selection.GetElementIds())
    return doc, ids, (doc, tuple(sorted(id_value(x) for x in ids)))


def parameters(element, doc, scope):
    rows = []
    if not element:
        return rows
    for index, param in enumerate(element.Parameters):
        name = 'Параметр недоступен'
        key = scope + ':error:' + str(index)
        try:
            name = param.Definition.Name
            try:
                guid = str(param.GUID) if param.IsShared else None
            except Exception:
                guid = None
            key = scope + (':guid:' + guid if guid else ':id:' + str(id_value(param.Id)))
            storage = str(param.StorageType)
            row = {'key': key, 'name': name, 'readonly': bool(param.IsReadOnly),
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
            row = {'key': key, 'name': name, 'readonly': True, 'storage': '',
                   'state': 'error', 'token': report.text_type(exc),
                   'value': 'Ошибка: {}'.format(exc)}
        rows.append(row)
    return sorted(rows, key=lambda row: (row['name'].lower(), row['key']))


def collect(doc, ids):
    result = {'documentKey': str(id(doc)) if doc else '', 'elements': []}
    if not doc:
        result['message'] = 'Нет активного документа. Откройте документ и нажмите «Обновить».'
    elif not ids:
        result['message'] = 'Выберите элементы в модели и нажмите «Обновить».'
    for element_id in ids:
        item = {'id': str(id_value(element_id)), 'name': 'Элемент', 'category': '',
                'auth': {}, 'instance': [], 'type': []}
        try:
            element = doc.GetElement(element_id)
            if not element:
                raise ValueError('Элемент больше не доступен.')
            try:
                item['name'] = element.Name or 'Элемент'
            except Exception:
                pass
            try:
                item['category'] = element.Category.Name if element.Category else 'Без категории'
            except Exception:
                item['category'] = 'Без категории'
            try:
                item['instance'] = parameters(element, doc, 'instance')
            except Exception as exc:
                item['error'] = 'Параметры экземпляра недоступны: {}'.format(exc)
            try:
                item['type'] = parameters(doc.GetElement(element.GetTypeId()), doc, 'type')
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
        result['elements'].append(item)
    return result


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
        auto_only = c.pending_auto
        c.pending = c.pending_auto = False
        if auto_only and not c.auto_refresh:
            return
        try:
            c.update(uiapp)
        except Exception as exc:
            c.show_error('Ошибка обновления: {}'.format(exc))

    def GetName(self):
        return 'IN_TOOL Inspector refresh and cleanup'


class Controller(object):
    host_kind = 'pyrevit-output-v3'

    def __init__(self, uiapp):
        self.uiapp, self.active, self.pending = uiapp, True, False
        self.subscribed, self.failed, self.bootstrapped = False, False, False
        self.last_check, self.state = 0, report.SelectionState()
        self.config = script.get_config()
        auto_refresh = self.config.get_option('auto_refresh', True)
        self.auto_refresh = auto_refresh if type(auto_refresh) is bool else True
        self.pending_auto, self.attempted_signature = False, None
        self.force_auto = False
        self.handler = self.event = self.window = self.output = self.browser = None
        self.message_handler, self.closed_handler = self.on_message, self.closed
        self.idling_handler = self.idling
        try:
            self.handler = Handler(self)
            self.event = UI.ExternalEvent.Create(self.handler)
            self.output = script.get_output()
            self.window = self.output.window
            self.output.set_title('Кто это сделал?')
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
        if not self.active:
            return
        if self.bootstrapped:
            self.send({'data': snapshot, 'status': 'Данные обновлены · элементов: {}'.format(len(ids))})
        else:
            self.bootstrap(snapshot)
        self.state.recorded(signature)
        self.failed = False

    def request(self, auto=False):
        if not self.active:
            return
        if self.pending:
            if not auto:
                self.pending_auto = False
            return
        try:
            result = self.event.Raise()
            if str(result) in ('Accepted', 'Pending'):
                self.pending = True
                self.pending_auto = auto
                self.send({'status': 'Ожидание обновления…'})
            else:
                self.show_error('Не удалось запросить обновление: {}'.format(result))
        except Exception as exc:
            self.show_error('Не удалось запросить обновление: {}'.format(exc))

    def on_message(self, sender, args):
        if not self.active:
            return
        try:
            data = json.loads(args.TryGetWebMessageAsString())
            if isinstance(data, dict) and data == {'action': 'refresh'}:
                self.request()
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
            stale = self.state.stale(signature)
            if self.auto_refresh and (stale or self.force_auto):
                if self.force_auto or signature != self.attempted_signature:
                    self.force_auto = False
                    self.attempted_signature = signature
                    self.request(auto=True)
                return
            if self.failed:
                return
            self.send({'status': 'Выделение или документ изменились · нажмите «Обновить»' if stale else 'Данные соответствуют текущему выделению', 'stale': stale})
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
        forms.alert('Не удалось открыть инспектор. Требуются pyRevit 7 и WebView2.\n{}'.format(exc), title='Кто это сделал?')


main()
