# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import re
from xml.sax.saxutils import escape

FLOOR_PATTERN = re.compile(r'^\s*([+-]?\d+)[\s_]*Этаж(?=$|[\s_])', re.IGNORECASE | re.UNICODE)
PARAMETER_NAME = 'OLP_Этаж'


def floor_number(name):
    match = FLOOR_PATTERN.match(name or '')
    return int(match.group(1)) if match else None


def parameter_value(parameter, db):
    try:
        if parameter.StorageType not in (db.StorageType.String, db.StorageType.Integer, db.StorageType.Double):
            return '—'
        if not parameter.HasValue:
            return 'не задано'
        if parameter.StorageType == db.StorageType.String:
            value = parameter.AsString()
            return '«»' if value == '' else (value if value is not None else 'не задано')
        if parameter.StorageType == db.StorageType.Integer:
            return parameter.AsInteger()
        return parameter.AsDouble()
    except Exception:
        return 'не прочитано'


def current_value(level, db):
    try:
        parameters = list(level.GetParameters(PARAMETER_NAME))
        if not parameters:
            return 'нет параметра'
        if len(parameters) != 1:
            return '—'
        return parameter_value(parameters[0], db)
    except Exception:
        return 'не прочитано'


def record(level, before, after='—', target='—', reason=''):
    return {'id': level.Id, 'name': level.Name, 'before': before,
            'after': after, 'target': target, 'reason': reason}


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
                skipped.append(record(level, current_value(level, db), reason='имя не содержит номер этажа в начале'))
                continue
            before = current_value(level, db)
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
                            unchanged.append(record(level, before, before, number))
                            continue
                    elif parameter.StorageType == db.StorageType.Integer:
                        value = number
                        reason = None
                        if parameter.HasValue and parameter.AsInteger() == value:
                            unchanged.append(record(level, before, before, number))
                            continue
                    elif parameter.StorageType == db.StorageType.Double:
                        value = float(number)
                        reason = None
                        if parameter.HasValue and parameter.AsDouble() == value:
                            unchanged.append(record(level, before, before, number))
                            continue
                    else:
                        reason = 'неподдерживаемый тип параметра'
                if reason:
                    skipped.append(record(level, before, target=number, reason=reason))
                elif parameter.Set(value):
                    updated.append(record(level, before, current_value(level, db), number))
                else:
                    skipped.append(record(level, current_value(level, db), target=number, reason='Revit не принял значение'))
            except Exception as error:
                skipped.append(record(level, current_value(level, db), target=number, reason='ошибка записи: {}'.format(error)))
        status = transaction.Commit()
        if status != db.TransactionStatus.Committed:
            raise Exception('Транзакция не зафиксирована: {}'.format(status))
        started = False
        return updated, unchanged, skipped
    except Exception:
        if started and transaction.GetStatus() == db.TransactionStatus.Started:
            transaction.RollBack()
        raise


def text_html(value):
    try:
        text_type = unicode
    except NameError:
        text_type = str
    return escape(text_type(value), {'"': '&quot;', "'": '&#39;'})


def print_report(output, doc_title, updated, unchanged, skipped):
    total = len(updated) + len(unchanged) + len(skipped)
    output.print_html('<h2>IN_TOOL / Заполнение OLP_Этаж</h2><p>Документ: {}</p>'
                      '<p>Область: все уровни. Всего: {}; обновлено: {}; без изменений: {}; пропущено: {}.</p>'.format(
                          text_html(doc_title), total, len(updated), len(unchanged), len(skipped)))
    if not total:
        output.print_html('<p>В документе нет уровней.</p>')
        return
    output.print_html('<p>Нажмите ID, чтобы выбрать уровень.</p>')
    for title, rows, columns in [
            ('Обновлено', updated, [('Уровень', 'name'), ('ID', 'id'), ('Было', 'before'), ('Стало', 'after')]),
            ('Без изменений', unchanged, [('Уровень', 'name'), ('ID', 'id'), ('Было', 'before'), ('Стало', 'after')]),
            ('Пропущено', skipped, [('Уровень', 'name'), ('ID', 'id'), ('Текущее', 'before'), ('Ожидалось', 'target'), ('Причина', 'reason')])]:
        if not rows:
            continue
        html = '<h3>{}</h3><table><thead><tr>{}</tr></thead><tbody>'.format(
            title, ''.join('<th>{}</th>'.format(text_html(label)) for label, key in columns))
        for row in rows:
            html += '<tr>' + ''.join('<td>{}</td>'.format(
                output.linkify(row[key]) if key == 'id' else text_html(row[key])) for label, key in columns) + '</tr>'
        output.print_html(html + '</tbody></table>')


def main():
    from pyrevit import DB, forms, revit, script
    output = script.get_output()
    try:
        updated, unchanged, skipped = fill_levels(revit.doc, DB)
    except Exception as error:
        forms.alert('Не удалось подтвердить завершение заполнения. Проверьте состояние документа.\n{}'.format(error),
                    title='OLP_Этаж')
        return
    print_report(output, revit.doc.Title, updated, unchanged, skipped)


if __name__ == '__main__':
    main()
