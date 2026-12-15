# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import math
from xml.sax.saxutils import escape

POWER = 'ADSK_Тепловая мощность'
NOMINAL = 'ADSK_Номинальная мощность'
NOTE = 'ADSK_Примечание'


def named(element, name):
    params = list(element.GetParameters(name)) if element else []
    if len(params) > 1:
        raise ValueError('несколько параметров «{}»'.format(name))
    return params[0] if params else None


def type_element(doc, element):
    return doc.GetElement(element.GetTypeId())


def field_parameter(element, parameter_id):
    matches = [p for p in element.Parameters if p.Id == parameter_id] if element else []
    if len(matches) > 1:
        raise ValueError('несколько параметров с одним идентификатором')
    return matches[0] if matches else None


def raw_value(parameter, db):
    if parameter is None or not parameter.HasValue:
        return None
    storage = parameter.StorageType
    if storage == db.StorageType.String:
        return parameter.AsString() or None
    if storage == db.StorageType.Integer:
        return parameter.AsInteger()
    if storage == db.StorageType.Double:
        value = parameter.AsDouble()
        if math.isnan(value) or math.isinf(value):
            raise ValueError('некорректное значение поля группировки')
        return value
    if storage == db.StorageType.ElementId:
        return parameter.AsElementId().IntegerValue
    raise ValueError('неподдерживаемый тип поля группировки')


def group_fields(definition, db):
    if definition.IncludeLinkedFiles or definition.IsKeySchedule or definition.IsMaterialTakeoff or definition.HasEmbeddedSchedule or definition.IsEmbedded:
        raise ValueError('Связанные файлы, ключевые спецификации, ведомости материалов и вложенные спецификации не поддерживаются.')
    fields = []
    for sort in definition.GetSortGroupFields():
        field = definition.GetField(sort.FieldId)
        if field.FieldType not in (db.ScheduleFieldType.Instance, db.ScheduleFieldType.ElementType) or field.IsCalculatedField or field.IsCombinedParameterField:
            raise ValueError('Поле группировки «{}» не поддерживается.'.format(field.GetName()))
        fields.append(field)
    return fields


def power_watts(element, typ, name, db):
    power = named(element, name)
    if power is None:
        power = named(typ, name)
    if power is None or not power.HasValue:
        raise ValueError('мощность не задана')
    if power.StorageType != db.StorageType.Double:
        raise ValueError('мощность имеет неверный тип')
    power_definition = power.Definition
    if hasattr(power_definition, 'GetDataType'):
        data_type = power_definition.GetDataType()
        types = db.SpecTypeId
        thermal = types.HvacPower
        electrical = getattr(types, 'ElectricalPower', None) if name == NOMINAL else None
    elif hasattr(power_definition, 'GetSpecTypeId'):
        data_type = power_definition.GetSpecTypeId()
        types = db.SpecTypeId
        thermal = types.HvacPower
        electrical = getattr(types, 'ElectricalPower', None) if name == NOMINAL else None
    else:
        data_type = power_definition.ParameterType
        types = db.ParameterType
        thermal = types.HVACPower
        electrical = getattr(types, 'ElectricalPower', None) if name == NOMINAL else None
    if data_type != thermal and (electrical is None or data_type != electrical):
        raise ValueError('параметр мощности не имеет типа «Тепловая мощность»{} (фактический тип: {})'.format(
            ' или «Электрическая мощность»' if name == NOMINAL else '', getattr(data_type, 'TypeId', data_type)))
    unit = db.UnitTypeId.Watts if hasattr(db, 'UnitTypeId') else db.DisplayUnitType.DUT_WATTS
    watts = db.UnitUtils.ConvertFromInternalUnits(power.AsDouble(), unit)
    if math.isnan(watts) or math.isinf(watts):
        raise ValueError('мощность не является конечным числом')
    return watts


def total_lines(doc, elements, db):
    lines = []
    for name, label in ((NOMINAL, 'ΣQном'), (POWER, 'ΣQрасч')):
        total, missing, reasons = 0.0, 0, {}
        for element in elements:
            try:
                total += power_watts(element, type_element(doc, element), name, db)
            except Exception as error:
                missing += 1
                reason = '{}'.format(error) or type(error).__name__
                reasons[reason] = reasons.get(reason, 0) + 1
        value = '{} Вт'.format(round_watts(total)) if missing < len(elements) else 'нет данных'
        if missing:
            value += ' (не учтено: {}); «{}»: {}'.format(
                missing, name, '; '.join('{}: {}'.format(reason, count) for reason, count in sorted(reasons.items())))
        lines.append('{}={}'.format(label, value))
    return lines


def round_watts(total):
    return int(math.floor(total + 0.5)) if total >= 0 else int(math.ceil(total - 0.5))


def calculate(doc, view, db):
    if not isinstance(view, db.ViewSchedule) or view.IsTemplate:
        raise ValueError('Откройте спецификацию проекта.')
    definition = view.Definition
    fields = group_fields(definition, db)
    elements = list(db.FilteredElementCollector(doc, view.Id).WhereElementIsNotElementType().ToElements())
    groups = {}
    for index, element in enumerate(elements):
        typ = type_element(doc, element)
        keys = []
        for field in fields:
            parameter = field_parameter(typ, field.ParameterId) if field.FieldType == db.ScheduleFieldType.ElementType else field_parameter(element, field.ParameterId)
            if parameter is None and field.FieldType == db.ScheduleFieldType.Instance:
                parameter = field_parameter(typ, field.ParameterId)
            if parameter is None:
                raise ValueError('Не удалось прочитать поле группировки «{}» у элемента {}.'.format(field.GetName(), element.Id))
            if parameter.Definition.Name == NOTE:
                raise ValueError('ADSK_Примечание используется для группировки; запись изменила бы состав строк.')
            keys.append(raw_value(parameter, db))
        key = (index,) if definition.IsItemized else tuple(keys)
        groups.setdefault(key, []).append((element, typ))
    changes, skipped = [], []
    for members in groups.values():
        targets, total, reasons = [], 0.0, []
        for element, typ in members:
            try:
                total += power_watts(element, typ, POWER, db)
                note = named(element, NOTE)
                if note is None:
                    raise ValueError('нет параметра экземпляра «{}»'.format(NOTE))
                if note.IsReadOnly or note.StorageType != db.StorageType.String:
                    raise ValueError('примечание недоступно для записи или имеет неверный тип')
                targets.append(note)
            except Exception as error:
                reasons.append('{}: {}'.format(element.Id, error))
        if reasons:
            skipped.append((len(members), '; '.join(reasons)))
        else:
            value = 'ΣQрасч={} Вт'.format(round_watts(total))
            changes.append((targets, value))
    return elements, changes, skipped


def apply(doc, db, changes):
    if not changes:
        return 0
    transaction = db.Transaction(doc, 'Сумма тепловой мощности')
    started = False
    try:
        if transaction.Start() != db.TransactionStatus.Started:
            raise RuntimeError('Не удалось начать транзакцию')
        started = True
        count = 0
        for targets, value in changes:
            for parameter in targets:
                if not parameter.Set(value):
                    raise RuntimeError('Revit отклонил запись параметра')
                count += 1
        status = transaction.Commit()
        if status != db.TransactionStatus.Committed:
            raise RuntimeError('Транзакция не зафиксирована: {}'.format(status))
        started = False
        return count
    except Exception:
        if started and transaction.GetStatus() == db.TransactionStatus.Started:
            transaction.RollBack()
        raise


def main():
    from pyrevit import DB, forms, revit, script
    try:
        elements, changes, skipped = calculate(revit.doc, revit.doc.ActiveView, DB)
        totals = total_lines(revit.doc, elements, DB) if elements else []
        count = apply(revit.doc, DB, changes)
    except Exception as error:
        forms.alert('Расчёт не выполнен: {}'.format(error), title='Сумма мощности')
        return
    output = script.get_output()
    output.print_html('<h2>Сумма мощности</h2><p>Элементов в спецификации: {}; записано: {}; групп пропущено: {}.</p>'.format(len(elements), count, len(skipped)))
    for size, reason in skipped:
        output.print_html('<p>Пропущена группа ({} элементов): {}</p>'.format(size, escape(reason)))
    for line in totals:
        output.print_html('<p>{}</p>'.format(escape(line)))


if __name__ == '__main__':
    main()
