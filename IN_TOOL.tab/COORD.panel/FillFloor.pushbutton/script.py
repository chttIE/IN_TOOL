# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import re

FLOOR_PATTERN = re.compile(r'^\s*([+-]?\d+)[\s_]*Этаж(?=$|[\s_])', re.IGNORECASE | re.UNICODE)
PARAMETER_NAME = 'OLP_Этаж'


def floor_number(name):
    match = FLOOR_PATTERN.match(name or '')
    return int(match.group(1)) if match else None


def fill_levels(doc, db):
    updated, unchanged, skipped = [], [], []
    levels = list(db.FilteredElementCollector(doc).OfClass(db.Level).ToElements())
    transaction = db.Transaction(doc, 'Заполнить OLP_Этаж уровней')
    started = False
    try:
        if transaction.Start() != db.TransactionStatus.Started:
            raise Exception('Не удалось начать транзакцию')
        started = True
        for level in levels:
            name = level.Name
            number = floor_number(name)
            if number is None:
                skipped.append((name, 'имя не содержит номер этажа в начале'))
                continue
            try:
                parameters = list(level.GetParameters(PARAMETER_NAME))
                if len(parameters) != 1:
                    reason = 'параметр отсутствует' if not parameters else 'несколько параметров с таким именем'
                else:
                    parameter = parameters[0]
                    if parameter.IsReadOnly:
                        reason = 'параметр доступен только для чтения'
                    elif parameter.StorageType == db.StorageType.String:
                        value = str(number)
                        reason = None
                        if parameter.AsString() == value:
                            unchanged.append(name)
                            continue
                    elif parameter.StorageType == db.StorageType.Integer:
                        value = number
                        reason = None
                        if parameter.HasValue and parameter.AsInteger() == value:
                            unchanged.append(name)
                            continue
                    elif parameter.StorageType == db.StorageType.Double:
                        value = float(number)
                        reason = None
                        if parameter.HasValue and parameter.AsDouble() == value:
                            unchanged.append(name)
                            continue
                    else:
                        reason = 'неподдерживаемый тип параметра'
                if reason:
                    skipped.append((name, reason))
                elif parameter.Set(value):
                    updated.append(name)
                else:
                    skipped.append((name, 'Revit не принял значение'))
            except Exception as error:
                skipped.append((name, 'ошибка записи: {}'.format(error)))
        status = transaction.Commit()
        if status != db.TransactionStatus.Committed:
            raise Exception('Транзакция не зафиксирована: {}'.format(status))
        started = False
        return updated, unchanged, skipped
    except Exception:
        if started and transaction.GetStatus() == db.TransactionStatus.Started:
            transaction.RollBack()
        raise


def main():
    from pyrevit import DB, forms, revit, script
    output = script.get_output()
    try:
        updated, unchanged, skipped = fill_levels(revit.doc, DB)
    except Exception as error:
        forms.alert('Не удалось подтвердить завершение заполнения. Проверьте состояние документа.\n{}'.format(error),
                    title='OLP_Этаж')
        return
    output.print_md('## Заполнение OLP_Этаж')
    output.print_md('Обновлено: **{}**; без изменений: **{}**; пропущено: **{}**.'.format(
        len(updated), len(unchanged), len(skipped)))
    for title, names in [('Обновлено', updated), ('Без изменений', unchanged)]:
        if names:
            output.print_md('### ' + title)
            for name in names:
                print('- {}'.format(name))
    if skipped:
        output.print_md('### Пропущено')
        for name, reason in skipped:
            print('- {}: {}'.format(name, reason))


if __name__ == '__main__':
    main()
