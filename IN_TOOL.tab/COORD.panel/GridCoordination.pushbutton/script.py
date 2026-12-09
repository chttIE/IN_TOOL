# -*- coding: utf-8 -*-
from __future__ import unicode_literals

__persistentengine__ = True

import json
import re
from System.Collections.Generic import List
from pyrevit import DB, UI, script
from pyrevit.coreutils import envvars
import model

try:
    string_types = (basestring,)
except NameError:
    string_types = (str,)

REGISTRY_KEY = 'IN_TOOL_GridCoordination_Window'
existing_window = envvars.get_pyrevit_env_var(REGISTRY_KEY)
if existing_window:
    existing_window.window.Activate()
    script.exit()

output = script.get_output()
uidoc = __revit__.ActiveUIDocument
doc = uidoc.Document
session_added, session_created, protected_ids, view_baselines = {}, {}, set(), {}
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


def curve_geometry(grid, transform=None):
    try:
        curve = grid.Curve
        if transform is not None:
            curve = curve.CreateTransformed(transform)
        if isinstance(curve, DB.Line):
            direction = curve.Direction
            length = (direction.X ** 2 + direction.Y ** 2) ** 0.5
            if length < 1e-12:
                return None
            point = curve.GetEndPoint(0)
            return ('line', direction.X / length, direction.Y / length, point.X, point.Y)
        if isinstance(curve, DB.Arc):
            normal = curve.Normal
            if (normal.X ** 2 + normal.Y ** 2) ** 0.5 > 0.000001:
                return None
            return ('arc', curve.Center.X, curve.Center.Y, curve.Radius)
    except Exception:
        pass
    return None


def collect():
    links, data, capabilities = [], {}, {}
    hosts = [{'name': grid.Name, 'id': str(id_number(grid.Id)), 'geometry': curve_geometry(grid)} for grid in grids(doc)]
    for link in DB.FilteredElementCollector(doc).OfClass(DB.RevitLinkInstance):
        linked = link.GetLinkDocument()
        if linked is None:
            continue
        key = str(id_number(link.Id))
        links.append({'id': key, 'name': link.Name})
        rows = []
        try:
            transform = link.GetTotalTransform()
        except Exception:
            transform = None
        for grid in DB.FilteredElementCollector(linked).OfCategory(DB.BuiltInCategory.OST_Grids).WhereElementIsNotElementType():
            workset = linked.GetWorksetTable().GetWorkset(grid.WorksetId)
            row = {'workset': workset.Name if workset else None, 'name': grid.Name,
                   'id': str(id_number(grid.Id))}
            row['comparison'], row['comparison_detail'] = model.compare_grid(
                row['name'], curve_geometry(grid, transform) if transform is not None else None, hosts)
            for col in model.PARAMETERS:
                row[col] = text_value(grid_parameter(grid, col))
            rows.append(row)
        data[key] = rows
        capabilities[key] = link_capabilities(link)
    links.sort(key=lambda x: (x['name'].lower(), x['id']))
    return {'links': links, 'data': data, 'capabilities': capabilities, 'default': model.default_link(links),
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


SCOPE_PARAMETER = 'OLP_ШифрМодели'
SCHEMA_GUID = 'b1b8c2f4-38a3-4f4a-b835-95e191d27108'


def grids(document):
    return list(DB.FilteredElementCollector(document).OfCategory(DB.BuiltInCategory.OST_Grids).WhereElementIsNotElementType())


def parameter_for_grid(grid, column):
    if column == 'scope':
        matches = list(grid.GetParameters(SCOPE_PARAMETER))
        if len(matches) != 1:
            raise ValueError('На каждой оси связи должен быть один параметр «{}».'.format(SCOPE_PARAMETER))
        return matches[0]
    return grid_parameter(grid, column)


def host_parameter(link, column):
    if column == 'comparison':
        raise ValueError('Сравнение с моделью доступно только в таблице: фильтрация вида не поддерживается.')
    if column in ('id', 'workset'):
        raise ValueError('ID и рабочий набор доступны только в таблице: фильтрация не поддерживается.')
    if column == 'name':
        return DB.ElementId(DB.BuiltInParameter.DATUM_TEXT), 'builtin:DATUM_TEXT'
    linked_grids = grids(link.GetLinkDocument())
    if not linked_grids:
        raise ValueError('В связи нет осей.')
    guids = set()
    for grid in linked_grids:
        param = parameter_for_grid(grid, column)
        if param is None or not param.IsShared or param.StorageType != DB.StorageType.String:
            raise ValueError('Параметр должен быть общим текстовым на каждой оси связи.')
        guids.add(str(param.GUID).lower())
    if len(guids) != 1:
        raise ValueError('Не найден единый GUID параметра на осях связи.')
    from System import Guid
    guid = list(guids)[0]
    shared = DB.SharedParameterElement.Lookup(doc, Guid(guid))
    if shared is None:
        raise ValueError('Общий параметр отсутствует в проекте. Добавьте его с тем же GUID и привяжите к категории «Оси».')
    source = link.GetLinkDocument()
    source_param = parameter_for_grid(linked_grids[0], column)
    name = source_param.Definition.Name
    if shared.GetDefinition().Name != name:
        raise ValueError('Параметр «{}»: имя общего параметра с тем же GUID в проекте отличается: «{}».'.format(name, shared.GetDefinition().Name))
    for other in DB.FilteredElementCollector(doc).OfClass(DB.SharedParameterElement):
        if other.GetDefinition().Name == name and str(other.GuidValue).lower() != guid:
            raise ValueError('Параметр «{}»: в проекте есть общий параметр с тем же именем и другим GUID; устраните неоднозначность.'.format(name))
    def binding(document, parameter_id):
        iterator = document.ParameterBindings.ForwardIterator()
        while iterator.MoveNext():
            if iterator.Key.Id == parameter_id:
                current = iterator.Current
                if current.Categories.Contains(document.Settings.Categories.get_Item(DB.BuiltInCategory.OST_Grids)):
                    return current
        return None
    host_binding = binding(doc, shared.Id)
    source_binding = binding(source, source_param.Id)
    if host_binding is None or source_binding is None:
        raise ValueError('Параметр «{}»: привяжите общий параметр к категории «Оси» в проекте и связи.'.format(name))
    if isinstance(host_binding, DB.InstanceBinding) != isinstance(source_binding, DB.InstanceBinding):
        raise ValueError('Параметр «{}»: тип привязки в проекте и связи различается; согласуйте привязку экземпляра или типа.'.format(name))
    cats = List[DB.ElementId]()
    cats.Add(DB.ElementId(DB.BuiltInCategory.OST_Grids))
    if shared.Id not in DB.ParameterFilterUtilities.GetFilterableParametersInCommon(doc, cats):
        raise ValueError('Параметр не поддерживает фильтрацию осей в текущем проекте.')
    return shared.Id, guid


def scope_for_link(link):
    linked = link.GetLinkDocument()
    pid, guid = host_parameter(link, 'scope')
    values = []
    for grid in grids(linked):
        value = text_value(parameter_for_grid(grid, 'scope'))
        if not value or not value.strip():
            raise ValueError('На каждой оси связи нужен непустой «{}».'.format(SCOPE_PARAMETER))
        values.append(value)
    wanted = set(model.normalized(values))
    from System import Guid
    def check_grid(grid):
        param = grid.get_Parameter(Guid(guid))
        return param is not None and (text_value(param) or '').lower() in wanted
    if any(check_grid(grid) for grid in grids(doc)):
        raise ValueError('Код связи совпадает с кодом оси основного проекта.')
    seen = []
    def visit(document):
        for other in DB.FilteredElementCollector(document).OfClass(DB.RevitLinkInstance):
            other_doc = other.GetLinkDocument()
            if other_doc is None:
                continue
            if document.Equals(doc) and other.Id == link.Id:
                continue
            if other_doc.Equals(linked):
                raise ValueError('Несколько экземпляров одной связи нельзя различить фильтром.')
            if any(check_grid(grid) for grid in grids(other_doc)):
                raise ValueError('Код выбранной связи совпадает с кодом оси другой связи.')
            if not any(other_doc.Equals(item) for item in seen):
                seen.append(other_doc)
                visit(other_doc)
    # Nested links in the selected document also participate in the view.
    seen.append(doc)
    visit(doc)
    visit(linked)
    return pid, guid, list(sorted(set(values)))


def link_capabilities(link):
    try:
        _, _, values = scope_for_link(link)
        scope = {'available': True, 'reason': '', 'parameter': SCOPE_PARAMETER, 'values': values}
    except Exception as exc:
        scope = {'available': False, 'reason': '{}'.format(exc), 'parameter': SCOPE_PARAMETER, 'values': []}
    columns = {}
    for column in model.COLUMNS:
        try:
            pid, _ = host_parameter(link, column)
            cats = List[DB.ElementId]()
            cats.Add(DB.ElementId(DB.BuiltInCategory.OST_Grids))
            if pid not in DB.ParameterFilterUtilities.GetFilterableParametersInCommon(doc, cats):
                raise ValueError('Параметр не поддерживает фильтрацию осей.')
            columns[column] = {'supported': True, 'reason': ''}
        except Exception as exc:
            columns[column] = {'supported': False, 'reason': '{}'.format(exc)}
    return {'scope': scope, 'columns': columns}


def metadata_schema(create=False):
    from System import Guid, String
    storage = DB.ExtensibleStorage
    schema = storage.Schema.Lookup(Guid(SCHEMA_GUID))
    if schema is None and create:
        builder = storage.SchemaBuilder(Guid(SCHEMA_GUID))
        builder.SetSchemaName('IN_TOOL_GridCoordination_v1')
        builder.SetReadAccessLevel(storage.AccessLevel.Public)
        builder.SetWriteAccessLevel(storage.AccessLevel.Public)
        builder.AddSimpleField('Data', String)
        schema = builder.Finish()
    return schema


def read_metadata(item):
    schema = metadata_schema()
    if schema is None:
        return None
    try:
        from System import String
        entity = item.GetEntity(schema)
        if entity.IsValid():
            value = json.loads(entity.Get[String](schema.GetField('Data')))
            if value.get('owner') == 'IN_TOOL.GridCoordination' and value.get('version') == 1:
                return value
    except Exception:
        pass
    return None


def write_metadata(item, slot, signature):
    from System import String
    schema = metadata_schema(True)
    entity = DB.ExtensibleStorage.Entity(schema)
    entity.Set[String](schema.GetField('Data'), json.dumps({'owner': 'IN_TOOL.GridCoordination', 'version': 1,
                                                             'slot': slot, 'signature': signature}))
    item.SetEntity(entity)


def unique_name(base, items):
    names = set(item.Name.lower() for item in items)
    name, number = base, 2
    while name.lower() in names:
        name = '{} ({})'.format(base, number)
        number += 1
    return name


def is_legacy(item, view):
    return bool(re.match(r'^IN_TOOL GridCoordination [0-9a-fA-F-]+ (?:temp_[0-9a-fA-F]+_)?(?:building|floor|section|name|id|workset|highlight)$', item.Name))


def equals_rule(pid, value):
    try:
        return DB.ParameterFilterRuleFactory.CreateEqualsRule(pid, value)
    except TypeError:
        return DB.ParameterFilterRuleFactory.CreateEqualsRule(pid, value, False)


def logical_or(filters):
    return filters[0] if len(filters) == 1 else DB.LogicalOrFilter(filters)


def positive(pid, values):
    filters = List[DB.ElementFilter]()
    for value in model.rule_values(values):
        filters.Add(DB.ElementParameterFilter(equals_rule(pid, value)))
    return logical_or(filters)


def negative(pid, values):
    values = model.rule_values(values)
    rules = List[DB.FilterRule]()
    for value in values:
        rules.Add(DB.FilterInverseRule(equals_rule(pid, value)))
    different = DB.ElementParameterFilter(rules)
    if '' in values:
        return different
    alternatives = List[DB.ElementFilter]()
    alternatives.Add(DB.ElementParameterFilter(equals_rule(pid, '')))
    alternatives.Add(different)
    return logical_or(alternatives)


def rule_fingerprint(rule, fold_strings=True):
    if isinstance(rule, DB.FilterInverseRule):
        return ('not', rule_fingerprint(rule.GetInnerRule(), fold_strings))
    if isinstance(rule, DB.FilterStringRule) and isinstance(rule.GetEvaluator(), DB.FilterStringEquals):
        return ('equals', id_number(rule.GetRuleParameter()), (rule.RuleString.lower() if fold_strings else rule.RuleString))
    raise ValueError('Правила сохранённого фильтра изменены; снимите его с вида и создайте новый.')


def filter_fingerprint(element_filter, fold_strings=True):
    if isinstance(element_filter, DB.ElementParameterFilter):
        if element_filter.Inverted:
            raise ValueError('Правила сохранённого фильтра изменены.')
        return ('and-rules', tuple(sorted(rule_fingerprint(rule, fold_strings) for rule in element_filter.GetRules())))
    if isinstance(element_filter, (DB.LogicalAndFilter, DB.LogicalOrFilter)):
        kind = 'and' if isinstance(element_filter, DB.LogicalAndFilter) else 'or'
        return (kind, tuple(sorted(filter_fingerprint(child, fold_strings) for child in element_filter.GetFilters())))
    raise ValueError('Правила сохранённого фильтра изменены.')


def make_filter(view, request):
    highlight = request.get('action') == 'highlight'
    snapshot = collect()
    link_id = request.get('link')
    rows = snapshot['data'].get(link_id)
    if rows is None:
        raise ValueError('Выберите загруженную связь.')
    link = doc.GetElement(DB.ElementId(int(link_id)))
    if not isinstance(link, DB.RevitLinkInstance) or link.GetLinkDocument() is None:
        raise ValueError('Связь больше не загружена.')
    scope_pid, scope_guid, scope_values = scope_for_link(link)
    if highlight:
        selected = request.get('selected')
        color = request.get('color')
        if (not isinstance(color, string_types) or len(color) != 7 or color[0] != '#' or
                any(char not in '0123456789abcdefABCDEF' for char in color[1:])):
            raise ValueError('Некорректный цвет.')
        if not isinstance(selected, dict):
            raise ValueError('Некорректный выбор значений.')
        slot = 'highlight'
    else:
        column = request.get('column')
        if column not in model.COLUMNS:
            raise ValueError('Неизвестный столбец.')
        selected = {column: request.get('values')}
        slot = 'hide:' + column
    conditions = List[DB.ElementFilter]()
    conditions.Add(positive(scope_pid, scope_values))
    linked = link.GetLinkDocument()
    linked_grids = grids(linked)
    from System import Guid
    source_filter = positive(linked_grids[0].get_Parameter(Guid(scope_guid)).Id, scope_values)
    linked_conditions = List[DB.ElementFilter]()
    linked_conditions.Add(source_filter)
    signatures, name_values = [], []
    for column, values in sorted(selected.items()):
        if column not in model.COLUMNS or not isinstance(values, list) or (not highlight and not values):
            raise ValueError('Некорректный выбор значений.')
        if any(value not in model.choices(rows, column) for value in values):
            raise ValueError('Данные изменились. Обновите таблицу и выберите значения снова.')
        if not values:
            continue
        pid, identity = host_parameter(link, column)
        cats = List[DB.ElementId]()
        cats.Add(DB.ElementId(DB.BuiltInCategory.OST_Grids))
        if pid not in DB.ParameterFilterUtilities.GetFilterableParametersInCommon(doc, cats):
            raise ValueError('Параметр не поддерживает фильтрацию осей.')
        chosen = set(model.normalized(values))
        if any((value or '').lower() in chosen and value not in values and value not in (None, '')
               for value in model.choices(rows, column)):
            raise ValueError('Значения отличаются только регистром; фильтры Revit не различают регистр.')
        conditions.Add(positive(pid, values) if highlight else negative(pid, values))
        linked_pid = (DB.ElementId(DB.BuiltInParameter.DATUM_TEXT) if column == 'name'
                      else linked_grids[0].get_Parameter(Guid(identity)).Id)
        linked_conditions.Add(positive(linked_pid, values) if highlight else negative(linked_pid, values))
        signatures.append((identity, values))
        name_values.extend(values)
    def selected_match(row):
        return all(not values or (row.get(column) or '').lower() in model.normalized(values)
                   for column, values in selected.items())
    expected = sum(1 for row in rows if selected_match(row) == highlight)
    if highlight and not expected:
        raise ValueError('Нет осей, соответствующих выбранным значениям.')
    linked_combined = linked_conditions[0] if len(linked_conditions) == 1 else DB.LogicalAndFilter(linked_conditions)
    def count_matches(element_filter):
        return (DB.FilteredElementCollector(linked).OfCategory(DB.BuiltInCategory.OST_Grids)
                .WhereElementIsNotElementType().WherePasses(element_filter).GetElementCount())
    source_count = count_matches(source_filter)
    match_count = count_matches(linked_combined)
    total = len(rows)
    if source_count != total or match_count != expected:
        raise ValueError('Проверка Revit в связи: «{}» = {}; область: {} из {}, условие: {} из {}, ожидалось {}. Фильтр не записан.'.format(
            SCOPE_PARAMETER, ', '.join(scope_values), source_count, total, match_count, total, expected))
    combined = conditions[0] if len(conditions) == 1 else DB.LogicalAndFilter(conditions)
    cats = List[DB.ElementId]()
    cats.Add(DB.ElementId(DB.BuiltInCategory.OST_Grids))
    signature = model.signature(scope_guid, scope_values, signatures, not highlight)
    items = list(DB.FilteredElementCollector(doc).OfClass(DB.ParameterFilterElement))
    existing = None
    for item in items:
        if (read_metadata(item) or {}).get('signature') != signature:
            continue
        try:
            if (set(item.GetCategories()) == set(cats) and
                    filter_fingerprint(item.GetElementFilter()) == filter_fingerprint(combined)):
                existing = item
                break
        except Exception:
            continue
    attached = set(view.GetFilters())
    numbers = set(id_number(item) for item in attached)
    if view.UniqueId not in view_baselines:
        view_baselines[view.UniqueId] = set(numbers)
        protected_ids.update(numbers)
    created = existing is None
    replacements = [item for item in items if item.Id in attached and item != existing and
                    (is_legacy(item, view) or (read_metadata(item) or {}).get('slot') in (slot, 'legacy'))]
    temporary = view.IsTemporaryViewPropertiesModeEnabled()
    entry = ownership(view)
    if entry and not temporary:
        owned_temporary_views.remove(entry)
        entry = None
    will_enable = needs_temporary(view)
    if will_enable:
        protected_ids.update(numbers)
    trans = DB.Transaction(doc, 'IN_TOOL: координация осей')
    trans.Start()
    try:
        if will_enable:
            if not view.CanEnableTemporaryViewPropertiesMode() or not view.EnableTemporaryViewPropertiesMode(view.Id):
                raise ValueError('Не удалось включить временные свойства вида.')
        for item in replacements:
            view.RemoveFilter(item.Id)
            if is_legacy(item, view):
                legacy_column = item.Name.rsplit('_', 1)[-1].rsplit(' ', 1)[-1]
                legacy_label = {'building': 'Здание', 'floor': 'Этаж', 'section': 'Секция', 'name': 'Имя', 'highlight': 'Подсветка', 'id': 'ID', 'workset': 'Рабочий набор'}.get(legacy_column, 'Оси')
                item.Name = unique_name('IN_TOOL Оси — {} — прежний фильтр'.format(legacy_label), items)
                write_metadata(item, 'legacy', '')
        if existing is None:
            existing = DB.ParameterFilterElement.Create(doc, unique_name(model.friendly_name(slot, selected if highlight else name_values), items), cats, combined)
            write_metadata(existing, slot, signature)
        elif filter_fingerprint(existing.GetElementFilter(), False) != filter_fingerprint(combined, False):
            existing.SetElementFilter(combined)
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
    if created:
        session_created[id_number(existing.Id)] = {'slot': slot, 'signature': signature}
    if existing.Id not in attached and id_number(existing.Id) not in view_baselines[view.UniqueId]:
        session_added.setdefault(view.UniqueId, set()).add(id_number(existing.Id))
    if (temporary or will_enable) and not entry:
        owned_temporary_views.append({'doc': doc, 'view': view.UniqueId, 'owned': will_enable})
    return 'Фильтр записан на вид. Условие Revit: {} из {} осей, область: {} из {}. Видимый результат связи не подтверждён.'.format(match_count, total, source_count, total)


def remove_filters(view):
    ids = [item.Id for item in DB.FilteredElementCollector(doc).OfClass(DB.ParameterFilterElement)
           if item.Id in view.GetFilters() and (is_legacy(item, view) or read_metadata(item))]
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

def cleanup_session(app):
    if not session_added and not session_created:
        return
    if not doc.IsValidObject:
        return
    active = app.ActiveUIDocument
    if not active or not active.Document.Equals(doc):
        raise ValueError('Вернитесь в исходный документ проекта, чтобы убрать фильтры.')
    trans = DB.Transaction(doc, 'IN_TOOL: убрать фильтры сеанса')
    trans.Start()
    try:
        for unique_id, ids in session_added.items():
            view = doc.GetElement(unique_id)
            if view is None:
                continue
            attached = set(id_number(item) for item in view.GetFilters())
            for number in ids:
                if number in attached:
                    view.RemoveFilter(DB.ElementId(number))
        referenced = set(protected_ids)
        try:
            for view in DB.FilteredElementCollector(doc).OfClass(DB.View):
                if not view.AreGraphicsOverridesAllowed():
                    continue
                referenced.update(id_number(item) for item in view.GetFilters())
                if not view.IsTemplate and view.IsTemporaryViewPropertiesModeEnabled():
                    entry = ownership(view)
                    if not entry or not entry['owned']:
                        referenced.update(session_created)
        except Exception:
            referenced.update(session_created)
        for number, expected in session_created.items():
            item = doc.GetElement(DB.ElementId(number))
            meta = read_metadata(item) if item else None
            if number not in referenced and meta and meta.get('slot') == expected['slot'] and meta.get('signature') == expected['signature']:
                doc.Delete(item.Id)
        if trans.Commit() != DB.TransactionStatus.Committed:
            raise ValueError('Revit не подтвердил очистку фильтров.')
    except Exception:
        if trans.GetStatus() == DB.TransactionStatus.Started:
            trans.RollBack()
        raise
    session_added.clear()
    session_created.clear()


class RequestHandler(UI.IExternalEventHandler):
    def __init__(self):
        self.pending = None
        self.closed = False
        self.closing = False
        self.settings_ready = False
        self.cleanup = True
        self.allow_close = False
        self.token = 0
        self.timer = None
        self.browser = None
        self.bridge_ready = False

    def GetName(self):
        return 'IN_TOOL: координация осей'

    def reply(self, value):
        try:
            output.inject_script('window.gridReply({});'.format(model.json_for_html(value)))
        except Exception:
            pass

    def fail_close(self, message):
        self.closing = False
        self.settings_ready = False
        if self.timer:
            self.timer.Stop()
        self.reply({'message': 'Ошибка закрытия: ' + message, 'error': True, 'unfreeze': True})

    def advance_close(self):
        if not self.closing or not self.settings_ready or self.pending is not None:
            return
        self.pending = {'action': 'close_cleanup'}
        result = external_event.Raise()
        if result not in (UI.ExternalEventRequest.Accepted, UI.ExternalEventRequest.Pending):
            self.pending = None
            self.fail_close('Revit занят. Повторите закрытие.')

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
            if action == 'close_cleanup':
                if self.cleanup:
                    cleanup_session(app)
                self.allow_close = True
                from System import Action
                output.window.Dispatcher.BeginInvoke(Action(output.window.Close))
                return
            if action == 'refresh':
                active_view(app)
                reply = {'data': collect(), 'message': 'Таблица обновлена.'}
            elif action in ('apply', 'highlight'):
                message = make_filter(active_view(app), request)
                try:
                    app.ActiveUIDocument.RefreshActiveView()
                except Exception:
                    pass
                reply = {'message': message}
            elif action == 'restore':
                restore_view(active_view(app))
                reply = {'message': 'Временные свойства вида восстановлены.'}
            elif action == 'remove':
                remove_filters(active_view(app))
                reply = {'message': 'Фильтры инструмента убраны с активного вида.'}
            else:
                raise ValueError('Неизвестное действие.')
        except Exception as exc:
            if request and request.get('action') == 'close_cleanup':
                self.fail_close(str(exc))
                return
            reply = {'message': 'Ошибка: {}'.format(exc), 'error': True}
        last_view_info = current_view_info(app)
        reply['view'] = last_view_info
        self.reply(reply)
        if self.closing:
            from System import Action
            output.window.Dispatcher.BeginInvoke(Action(self.advance_close))


last_view_info = None
handler = RequestHandler()
external_event = UI.ExternalEvent.Create(handler)


def on_message(sender, args):
    try:
        request = json.loads(args.WebMessageAsJson)
        if request.get('action') == 'close_settings':
            if handler.closing and request.get('token') == handler.token and isinstance(request.get('cleanup'), bool):
                handler.cleanup = request['cleanup']
                handler.settings_ready = True
                if handler.timer:
                    handler.timer.Stop()
                handler.advance_close()
            return
        if handler.closing:
            return
        if handler.pending is not None:
            handler.reply({'message': 'Дождитесь завершения предыдущего действия.', 'error': True, 'view': last_view_info})
            return
        handler.pending = request
        if external_event.Raise() not in (UI.ExternalEventRequest.Accepted, UI.ExternalEventRequest.Pending):
            handler.pending = None
            handler.reply({'message': 'Revit занят. Повторите действие.', 'error': True, 'view': last_view_info})
    except Exception as exc:
        handler.reply({'message': 'Ошибка: {}'.format(exc), 'error': True, 'view': last_view_info})


def find_webview(node):
    from System.Windows.Media import VisualTreeHelper
    if node.GetType().FullName == 'Microsoft.Web.WebView2.Wpf.WebView2':
        return node
    for index in range(VisualTreeHelper.GetChildrenCount(node)):
        found = find_webview(VisualTreeHelper.GetChild(node, index))
        if found is not None:
            return found
    return None


def closing(sender, args):
    if handler.allow_close:
        return
    if not handler.bridge_ready and handler.pending is None and not session_added and not session_created:
        return
    args.Cancel = True
    if handler.closing:
        return
    handler.closing = True
    handler.settings_ready = False
    handler.token += 1
    if handler.browser is None:
        handler.cleanup = True
        handler.settings_ready = True
        handler.advance_close()
        return
    from System import TimeSpan
    from System.Windows.Threading import DispatcherTimer
    timer = DispatcherTimer()
    timer.Interval = TimeSpan.FromSeconds(5)
    def timeout(sender, args):
        timer.Stop()
        handler.fail_close('Не удалось получить состояние флажка. Повторите закрытие.')
    timer.Tick += timeout
    handler.timer = timer
    timer.Start()
    try:
        output.inject_script('window.prepareClose({});'.format(handler.token))
    except Exception as exc:
        handler.fail_close(str(exc))


def closed(sender, args):
    handler.closed = True
    if handler.timer:
        handler.timer.Stop()
    if envvars.get_pyrevit_env_var(REGISTRY_KEY) is handler:
        envvars.set_pyrevit_env_var(REGISTRY_KEY, None)
    try:
        if handler.browser:
            handler.browser.WebMessageReceived -= on_message
        external_event.Dispose()
    except Exception:
        pass


if doc.IsFamilyDocument:
    output.print_html('Откройте документ проекта.')
else:
    import os
    handler.window = output.window
    envvars.set_pyrevit_env_var(REGISTRY_KEY, handler)
    output.window.Closing += closing
    output.window.Closed += closed
    output.set_title('Координация осей')
    output.window.WaitReadyBrowser()
    # shortcut: installed runtime exposes WebView2 through its visual tree; use a public bridge when available.
    webview = find_webview(output.window.Content)
    if webview is None or webview.CoreWebView2 is None:
        output.print_html('Не найден браузер WebView2 окна вывода pyRevit. Обновите pyRevit и повторите запуск.')
    else:
        handler.browser = webview.CoreWebView2
        handler.browser.WebMessageReceived += on_message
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
        handler.bridge_ready = True
