# -*- coding: utf-8 -*-
from __future__ import unicode_literals

__persistentengine__ = True

import json
import uuid
from System.Collections.Generic import List
from pyrevit import DB, UI, script
import model

try:
    string_types = (basestring,)
except NameError:
    string_types = (str,)

new_output = script.get_output()
new_output.close_others()
output = new_output
uidoc = __revit__.ActiveUIDocument
doc = uidoc.Document
# shortcut: unseen manual off/on cannot be distinguished; use event tracking if exact period detection is needed.
try:
    owned_temporary_views
except NameError:
    owned_temporary_views = []


def ownership(view):
    return next((entry for entry in owned_temporary_views
                 if entry['doc'].IsValidObject and entry['doc'].Equals(doc) and entry['view'] == view.UniqueId), None)


def view_info(view):
    temporary = view.IsTemporaryViewPropertiesModeEnabled()
    entry = ownership(view)
    if entry and not temporary:
        owned_temporary_views.remove(entry)
        entry = None
    template = doc.GetElement(view.ViewTemplateId) if view.ViewTemplateId != DB.ElementId.InvalidElementId else None
    return {'name': view.Name, 'template': template.Name if template else None,
            'temporary': temporary, 'can_restore': bool(entry and entry['owned'] and temporary)}


def current_view_info(app):
    try:
        return view_info(active_view(app))
    except Exception:
        return None


def needs_temporary(view):
    if view.IsTemporaryViewPropertiesModeEnabled() or view.ViewTemplateId == DB.ElementId.InvalidElementId:
        return False
    template = doc.GetElement(view.ViewTemplateId)
    if DB.ElementId(DB.BuiltInParameter.VIS_GRAPHICS_FILTERS) in template.GetNonControlledTemplateParameterIds():
        return False
    return True


def restore_view(view):
    entry = ownership(view)
    if not view.IsTemporaryViewPropertiesModeEnabled():
        if entry:
            owned_temporary_views.remove(entry)
        raise ValueError('Временные свойства вида уже выключены.')
    if not entry or not entry['owned']:
        raise ValueError('Временный режим включён не этим инструментом.')
    trans = DB.Transaction(doc, 'IN_TOOL: восстановить свойства вида')
    trans.Start()
    try:
        if not view.EnableTemporaryViewPropertiesMode(DB.ElementId.InvalidElementId):
            raise ValueError('Не удалось восстановить свойства вида.')
        if trans.Commit() != DB.TransactionStatus.Committed:
            raise ValueError('Revit не подтвердил восстановление вида.')
    except Exception:
        if trans.GetStatus() == DB.TransactionStatus.Started:
            trans.RollBack()
        raise
    owned_temporary_views.remove(entry)


def id_number(value):
    try:
        return value.Value
    except AttributeError:
        return value.IntegerValue


def text_value(param):
    if param is None:
        return None
    if not param.HasValue:
        return None
    if param.StorageType == DB.StorageType.String:
        return param.AsString() or ''
    display = param.AsValueString()
    if display is not None:
        return display
    if param.StorageType == DB.StorageType.Integer:
        return str(param.AsInteger())
    if param.StorageType == DB.StorageType.Double:
        return str(param.AsDouble())
    if param.StorageType == DB.StorageType.ElementId:
        return str(id_number(param.AsElementId()))
    return None


def grid_parameter(grid, column):
    if column == 'name':
        return grid.get_Parameter(DB.BuiltInParameter.DATUM_TEXT)
    for name in model.PARAMETERS.get(column, ()):
        matches = list(grid.GetParameters(name))
        if len(matches) > 1:
            raise ValueError('Несколько параметров с именем «{}» на одной оси; устраните неоднозначность.'.format(name))
        if matches:
            return matches[0]
    return None


def collect():
    links, data = [], {}
    for link in DB.FilteredElementCollector(doc).OfClass(DB.RevitLinkInstance):
        linked = link.GetLinkDocument()
        if linked is None:
            continue
        key = str(id_number(link.Id))
        links.append({'id': key, 'name': link.Name})
        rows = []
        for grid in DB.FilteredElementCollector(linked).OfCategory(DB.BuiltInCategory.OST_Grids).WhereElementIsNotElementType():
            workset = linked.GetWorksetTable().GetWorkset(grid.WorksetId)
            row = {'workset': workset.Name if workset else None, 'name': grid.Name,
                   'id': str(id_number(grid.Id))}
            for col in model.PARAMETERS:
                row[col] = text_value(grid_parameter(grid, col))
            rows.append(row)
        data[key] = rows
    links.sort(key=lambda x: (x['name'].lower(), x['id']))
    return {'links': links, 'data': data, 'default': model.default_link(links),
            'view': current_view_info(__revit__)}


def active_view(app):
    active = app.ActiveUIDocument
    if not doc.IsValidObject or not active or not active.Document.Equals(doc):
        raise ValueError('Вернитесь в исходный документ проекта.')
    if doc.IsFamilyDocument or doc.IsReadOnly:
        raise ValueError('Требуется редактируемый документ проекта.')
    view = active.ActiveView
    if not view or view.IsTemplate or not view.AreGraphicsOverridesAllowed():
        raise ValueError('Активный вид не поддерживает фильтры видимости.')
    return view


def filter_name(view, col):
    return 'IN_TOOL GridCoordination {} {}'.format(view.UniqueId, col)


def find_owned(view, col):
    name = filter_name(view, col)
    for item in DB.FilteredElementCollector(doc).OfClass(DB.ParameterFilterElement):
        if item.Name == name:
            return item
    return None


def host_parameter(link, column):
    linked = link.GetLinkDocument()
    grids = list(DB.FilteredElementCollector(linked).OfCategory(DB.BuiltInCategory.OST_Grids).WhereElementIsNotElementType())
    if column == 'name':
        return DB.ElementId(DB.BuiltInParameter.DATUM_TEXT)
    guids = set()
    for grid in grids:
        p = grid_parameter(grid, column)
        if p is not None:
            if not p.IsShared or p.StorageType != DB.StorageType.String:
                raise ValueError('Параметр должен быть общим текстовым параметром на осях связи.')
            guids.add(str(p.GUID))
    if len(guids) != 1:
        raise ValueError('Не найден единый GUID параметра на осях связи.')
    from System import Guid
    shared = DB.SharedParameterElement.Lookup(doc, Guid(list(guids)[0]))
    if shared is None:
        raise ValueError('Общий параметр отсутствует в проекте. Добавьте его с тем же GUID и привяжите к категории «Оси».')
    iterator = doc.ParameterBindings.ForwardIterator()
    bound = False
    while iterator.MoveNext():
        if iterator.Key.Id == shared.Id:
            cats = iterator.Current.Categories
            bound = cats.Contains(doc.Settings.Categories.get_Item(DB.BuiltInCategory.OST_Grids))
            break
    if not bound:
        raise ValueError('Привяжите общий параметр к категории «Оси» в проекте.')
    return shared.Id


def make_filter(view, request):
    highlight = request.get('action') == 'highlight'
    snapshot = collect()
    link_id = request.get('link')
    rows = snapshot['data'].get(link_id)
    if rows is None:
        raise ValueError('Выберите загруженную связь.')
    if highlight:
        selected = request.get('selected')
        color = request.get('color')
        if (not isinstance(color, string_types) or len(color) != 7 or color[0] != '#' or
                any(char not in '0123456789abcdefABCDEF' for char in color[1:])):
            raise ValueError('Некорректный цвет.')
        if not isinstance(selected, dict):
            raise ValueError('Некорректный выбор значений.')
        for column, values in selected.items():
            if column not in model.COLUMNS or not isinstance(values, list):
                raise ValueError('Некорректный выбор значений.')
            if any(value not in model.choices(rows, column) for value in values):
                raise ValueError('Данные изменились. Обновите таблицу и выберите значения снова.')
        matched = model.filter_rows(rows, selected)
        if not matched:
            raise ValueError('Нет осей, соответствующих выбранным значениям.')
        chosen = set(row['name'] for row in matched)
        if any(row['name'].lower() in set(name.lower() for name in chosen) and row not in matched for row in rows):
            raise ValueError('Оси с одинаковыми именами имеют разные значения. Фильтр по снимку имён неоднозначен.')
        values, rule_column, col = list(chosen), 'name', 'highlight'
    else:
        col = request.get('column')
        if col not in model.COLUMNS:
            raise ValueError('Неизвестный столбец.')
        values = request.get('values')
        if not isinstance(values, list) or not values:
            raise ValueError('Выберите связь и хотя бы одно значение.')
        if any(v not in model.choices(rows, col) for v in values):
            raise ValueError('Данные изменились. Обновите таблицу и выберите значения снова.')
        snapshot_names = col in ('id', 'workset') or None in values
        rule_column = 'name' if snapshot_names else col
        if snapshot_names:
            chosen = set(row['name'] for row in rows if row[col] in values)
            if any(row['name'].lower() in set(name.lower() for name in chosen) and row[col] not in values for row in rows):
                raise ValueError('Оси с одинаковыми именами имеют разные значения. Фильтр по снимку имён неоднозначен.')
            values = list(chosen)
        all_values = model.choices(rows, rule_column)
        if any(other is not None and other not in values and any(other.lower() == value.lower() for value in values) for other in all_values):
            raise ValueError('Значения отличаются только регистром; фильтры Revit не различают регистр.')
    link = doc.GetElement(DB.ElementId(int(link_id)))
    if not isinstance(link, DB.RevitLinkInstance) or link.GetLinkDocument() is None:
        raise ValueError('Связь больше не загружена.')
    pid = host_parameter(link, rule_column)
    cats = List[DB.ElementId]()
    cats.Add(DB.ElementId(DB.BuiltInCategory.OST_Grids))
    if pid not in DB.ParameterFilterUtilities.GetFilterableParametersInCommon(doc, cats):
        raise ValueError('Параметр не поддерживает фильтрацию осей в текущем проекте.')
    rules = List[DB.FilterRule]()
    conditions = List[DB.ElementFilter]()
    for value in values:
        try:
            equal = DB.ParameterFilterRuleFactory.CreateEqualsRule(pid, value, True)
        except TypeError:
            equal = DB.ParameterFilterRuleFactory.CreateEqualsRule(pid, value)
        if highlight:
            conditions.Add(DB.ElementParameterFilter(equal))
        else:
            rules.Add(DB.FilterInverseRule(equal))
    if highlight:
        combined = conditions[0] if len(conditions) == 1 else DB.LogicalOrFilter(conditions)
    else:
        no_value = DB.ElementParameterFilter(DB.ParameterFilterRuleFactory.CreateHasNoValueParameterRule(pid))
        different = DB.ElementParameterFilter(rules)
        conditions.Add(no_value)
        conditions.Add(different)
        combined = different if '' in values else DB.LogicalOrFilter(conditions)
    temporary = view.IsTemporaryViewPropertiesModeEnabled()
    entry = ownership(view)
    if entry and not temporary:
        owned_temporary_views.remove(entry)
        entry = None
    will_enable = needs_temporary(view)
    period = entry
    if temporary or will_enable:
        if period is None:
            period = {'doc': doc, 'view': view.UniqueId, 'token': uuid.uuid4().hex,
                      'owned': will_enable}
        key = 'temp_{}_{}'.format(period['token'], col)
        baseline = find_owned(view, col)
    else:
        key = col
        baseline = None
    existing = find_owned(view, key)
    if existing:
        for other in DB.FilteredElementCollector(doc).OfClass(DB.View):
            if other.Id != view.Id:
                try:
                    if existing.Id in other.GetFilters():
                        raise ValueError('Фильтр используется другим видом. Удалите его с другого вида перед обновлением.')
                except ValueError:
                    raise
                except Exception:
                    pass
    trans = DB.Transaction(doc, 'IN_TOOL: координация осей')
    trans.Start()
    try:
        if will_enable:
            if not view.CanEnableTemporaryViewPropertiesMode():
                raise ValueError('Не удалось включить временные свойства вида.')
            if not view.EnableTemporaryViewPropertiesMode(view.Id):
                raise ValueError('Не удалось включить временные свойства вида.')
        if baseline and baseline.Id in view.GetFilters():
            view.RemoveFilter(baseline.Id)
        if existing:
            existing.SetElementFilter(combined)
        else:
            existing = DB.ParameterFilterElement.Create(doc, filter_name(view, key), cats, combined)
        if existing.Id not in view.GetFilters():
            view.AddFilter(existing.Id)
        view.SetIsFilterEnabled(existing.Id, True)
        view.SetFilterVisibility(existing.Id, highlight)
        if highlight:
            rgb = [int(color[index:index + 2], 16) for index in (1, 3, 5)]
            graphics = DB.OverrideGraphicSettings()
            graphics.SetProjectionLineColor(DB.Color(*rgb))
            graphics.SetCutLineColor(DB.Color(*rgb))
            view.SetFilterOverrides(existing.Id, graphics)
        if trans.Commit() != DB.TransactionStatus.Committed:
            raise ValueError('Revit не подтвердил транзакцию фильтра.')
    except Exception:
        if trans.GetStatus() == DB.TransactionStatus.Started:
            trans.RollBack()
        raise
    if period and not entry:
        owned_temporary_views.append(period)


def remove_filters(view):
    ids = [f.Id for f in DB.FilteredElementCollector(doc).OfClass(DB.ParameterFilterElement)
           if f.Name.startswith('IN_TOOL GridCoordination {} '.format(view.UniqueId)) and f.Id in view.GetFilters()]
    if not ids:
        return
    trans = DB.Transaction(doc, 'IN_TOOL: убрать фильтры осей')
    trans.Start()
    try:
        for element_id in ids:
            view.RemoveFilter(element_id)
        if trans.Commit() != DB.TransactionStatus.Committed:
            raise ValueError('Revit не подтвердил удаление фильтров с вида.')
    except Exception:
        if trans.GetStatus() == DB.TransactionStatus.Started:
            trans.RollBack()
        raise

class RequestHandler(UI.IExternalEventHandler):
    def __init__(self):
        self.pending = None
        self.closed = False

    def GetName(self):
        return 'IN_TOOL: координация осей'

    def Execute(self, app):
        global last_view_info
        request = self.pending
        self.pending = None
        if self.closed:
            return
        try:
            if not isinstance(request, dict):
                raise ValueError('Некорректный запрос.')
            action = request.get('action')
            if action == 'refresh':
                active_view(app)
                reply = {'data': collect(), 'message': 'Таблица обновлена.'}
            elif action == 'apply':
                make_filter(active_view(app), request)
                reply = {'message': 'Фильтр применён к активному виду. Для ID, рабочего набора и отсутствующих значений используется снимок имён осей; после изменения связи создайте фильтр заново.'}
            elif action == 'highlight':
                make_filter(active_view(app), request)
                reply = {'message': 'Цвет применён по снимку имён осей. После изменения связи создайте фильтр заново.'}
            elif action == 'restore':
                restore_view(active_view(app))
                reply = {'message': 'Временные свойства вида восстановлены.'}
            elif action == 'remove':
                remove_filters(active_view(app))
                reply = {'message': 'Фильтры инструмента убраны с активного вида.'}
            else:
                raise ValueError('Неизвестное действие.')
        except Exception as exc:
            reply = {'message': 'Ошибка: {}'.format(exc), 'error': True}
        last_view_info = current_view_info(app)
        reply['view'] = last_view_info
        try:
            output.inject_script('window.gridReply({});'.format(model.json_for_html(reply)))
        except Exception:
            pass


last_view_info = None
handler = RequestHandler()
external_event = UI.ExternalEvent.Create(handler)


def on_message(sender, args):
    try:
        request = json.loads(args.WebMessageAsJson)
        if handler.pending is not None:
            output.inject_script('window.gridReply({});'.format(model.json_for_html({'message': 'Дождитесь завершения предыдущего действия.', 'error': True, 'view': last_view_info})))
            return
        handler.pending = request
        if external_event.Raise() != UI.ExternalEventRequest.Accepted:
            handler.pending = None
            output.inject_script('window.gridReply({});'.format(model.json_for_html({'message': 'Revit занят. Повторите действие.', 'error': True, 'view': last_view_info})))
    except Exception as exc:
        output.inject_script('window.gridReply({});'.format(model.json_for_html({'message': 'Ошибка: {}'.format(exc), 'error': True, 'view': last_view_info})))


def find_webview(node):
    from System.Windows.Media import VisualTreeHelper
    if node.GetType().FullName == 'Microsoft.Web.WebView2.Wpf.WebView2':
        return node
    for index in range(VisualTreeHelper.GetChildrenCount(node)):
        found = find_webview(VisualTreeHelper.GetChild(node, index))
        if found is not None:
            return found
    return None


def closed(sender, args):
    handler.closed = True
    handler.pending = None
    try:
        browser.WebMessageReceived -= on_message
        external_event.Dispose()
    except Exception:
        pass


if doc.IsFamilyDocument:
    output.print_html('Откройте документ проекта.')
else:
    import os
    output.set_title('Координация осей')
    output.window.WaitReadyBrowser()
    # shortcut: installed runtime exposes WebView2 through its visual tree; use a public bridge when available.
    webview = find_webview(output.window.Content)
    if webview is None or webview.CoreWebView2 is None:
        output.print_html('Не найден браузер WebView2 окна вывода pyRevit. Обновите pyRevit и повторите запуск.')
    else:
        browser = webview.CoreWebView2
        browser.WebMessageReceived += on_message
        output.window.Closed += closed
        with open(os.path.join(os.path.dirname(__file__), 'table.html'), 'r') as source:
            html = source.read().decode('utf-8-sig')
        style = html.split('<style>', 1)[1].split('</style>', 1)[0]
        body = html.split('<body>', 1)[1].split('<script>', 1)[0]
        js = html.split('<script>', 1)[1].split('</script>', 1)[0]
        output.add_style(style)
        output.print_html(body)
        initial = collect()
        last_view_info = initial['view']
        output.inject_script(js.replace('__DATA__', model.json_for_html(initial)))
