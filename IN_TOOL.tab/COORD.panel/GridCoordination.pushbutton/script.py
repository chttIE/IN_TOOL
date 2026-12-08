# -*- coding: utf-8 -*-
from __future__ import unicode_literals

__persistentengine__ = True

import json
from System.Collections.Generic import List
from pyrevit import DB, UI, script
import model

new_output = script.get_output()
new_output.close_others()
output = new_output
uidoc = __revit__.ActiveUIDocument
doc = uidoc.Document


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
    return {'links': links, 'data': data, 'default': model.default_link(links)}


def active_view(app):
    active = app.ActiveUIDocument
    if not doc.IsValidObject or not active or not active.Document.Equals(doc):
        raise ValueError('Вернитесь в исходный документ проекта.')
    if doc.IsFamilyDocument or doc.IsReadOnly:
        raise ValueError('Требуется редактируемый документ проекта.')
    view = active.ActiveView
    if not view or view.IsTemplate or not view.AreGraphicsOverridesAllowed():
        raise ValueError('Активный вид не поддерживает фильтры видимости.')
    if view.ViewTemplateId != DB.ElementId.InvalidElementId:
        template = doc.GetElement(view.ViewTemplateId)
        free = template.GetNonControlledTemplateParameterIds()
        if DB.ElementId(DB.BuiltInParameter.VIS_GRAPHICS_FILTERS) not in free:
            raise ValueError('Фильтры контролируются шаблоном вида. Измените настройки шаблона вручную.')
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
    col = request.get('column')
    if col not in model.COLUMNS:
        raise ValueError('Неизвестный столбец.')
    snapshot = collect()
    link_id = request.get('link')
    rows = snapshot['data'].get(link_id)
    values = request.get('values')
    if rows is None or not isinstance(values, list) or not values:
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
    for value in values:
        try:
            equal = DB.ParameterFilterRuleFactory.CreateEqualsRule(pid, value, True)
        except TypeError:
            equal = DB.ParameterFilterRuleFactory.CreateEqualsRule(pid, value)
        rules.Add(DB.FilterInverseRule(equal))
    # Missing values must be hidden as well as all nonselected values.
    no_value = DB.ElementParameterFilter(DB.ParameterFilterRuleFactory.CreateHasNoValueParameterRule(pid))
    different = DB.ElementParameterFilter(rules)
    conditions = List[DB.ElementFilter]()
    conditions.Add(no_value)
    conditions.Add(different)
    combined = different if '' in values else DB.LogicalOrFilter(conditions)
    existing = find_owned(view, col)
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
        if existing:
            existing.SetElementFilter(combined)
        else:
            existing = DB.ParameterFilterElement.Create(doc, filter_name(view, col), cats, combined)
        if existing.Id not in view.GetFilters():
            view.AddFilter(existing.Id)
        view.SetIsFilterEnabled(existing.Id, True)
        view.SetFilterVisibility(existing.Id, False)
        if trans.Commit() != DB.TransactionStatus.Committed:
            raise ValueError('Revit не подтвердил транзакцию фильтра.')
    except Exception:
        if trans.GetStatus() == DB.TransactionStatus.Started:
            trans.RollBack()
        raise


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
            elif action == 'remove':
                remove_filters(active_view(app))
                reply = {'message': 'Фильтры инструмента убраны с активного вида.'}
            else:
                raise ValueError('Неизвестное действие.')
        except Exception as exc:
            reply = {'message': 'Ошибка: {}'.format(exc)}
        try:
            output.inject_script('window.gridReply({});'.format(model.json_for_html(reply)))
        except Exception:
            pass


handler = RequestHandler()
external_event = UI.ExternalEvent.Create(handler)


def on_message(sender, args):
    try:
        request = json.loads(args.WebMessageAsJson)
        if handler.pending is not None:
            output.inject_script('window.gridReply({});'.format(model.json_for_html({'message': 'Дождитесь завершения предыдущего действия.'})))
            return
        handler.pending = request
        if external_event.Raise() != UI.ExternalEventRequest.Accepted:
            handler.pending = None
            output.inject_script('window.gridReply({});'.format(model.json_for_html({'message': 'Revit занят. Повторите действие.'})))
    except Exception as exc:
        output.inject_script('window.gridReply({});'.format(model.json_for_html({'message': 'Ошибка: {}'.format(exc)})))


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
        output.inject_script(js.replace('__DATA__', model.json_for_html(collect())))
