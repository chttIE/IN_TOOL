# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import csv
import io
import os
import re
import sys

PY2 = sys.version_info[0] == 2


def table_name(name):
    name = (name or '').strip()
    if (not name or name in ('.', '..') or name.endswith('.') or
            re.search(r'[\\/:*?"<>|\x00-\x1f]', name) or
            re.match(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)', name, re.I)):
        raise ValueError('Недопустимое имя таблицы')
    return name


def decode_csv(data):
    if data.startswith(b'\xef\xbb\xbf'):
        return data[3:].decode('utf-8'), 'utf-8-sig'
    try:
        return data.decode('utf-8'), 'utf-8'
    except UnicodeDecodeError:
        return data.decode('cp1251'), 'cp1251'


def parse_csv(data):
    text, encoding = decode_csv(data)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=',;\t|:')
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ','
    if PY2:
        rows = [[cell.decode('utf-8') for cell in row] for row in
                csv.reader(text.encode('utf-8').splitlines(True), delimiter=str(delimiter))]
    else:
        rows = list(csv.reader(io.StringIO(text, newline=''), delimiter=delimiter))
    if not rows or not rows[0] or not any(rows[0]):
        raise ValueError('CSV не содержит заголовков')
    width = len(rows[0])
    if any(len(row) != width for row in rows):
        raise ValueError('Число полей в строках CSV различается')
    return rows[0], rows[1:], delimiter, encoding


def encode_csv(headers, rows, delimiter=',', encoding='utf-8'):
    if not headers or any(len(row) != len(headers) for row in rows):
        raise ValueError('Некорректная таблица')
    if PY2:
        stream = io.BytesIO()
        writer = csv.writer(stream, delimiter=str(delimiter), lineterminator='\r\n')
        writer.writerows([[str(x).encode('utf-8') if not isinstance(x, unicode) else x.encode('utf-8') for x in row] for row in [headers] + rows])
        text = stream.getvalue().decode('utf-8')
    else:
        stream = io.StringIO(newline='')
        csv.writer(stream, delimiter=delimiter, lineterminator='\r\n').writerows([headers] + rows)
        text = stream.getvalue()
    return text.encode(encoding)


def paste(rows, width, row, column, text):
    if PY2:
        values = [[cell.decode('utf-8') for cell in line] for line in
                  csv.reader(text.encode('utf-8').splitlines(True), delimiter='\t')]
    else:
        values = list(csv.reader(io.StringIO(text, newline=''), delimiter='\t'))
    if values and any(len(line) != len(values[0]) for line in values):
        raise ValueError('Число ячеек в строках буфера различается')
    if any(column + len(line) > width for line in values):
        raise ValueError('Данные выходят за границы столбцов')
    result = [list(r) for r in rows]
    for offset, line in enumerate(values):
        while len(result) <= row + offset:
            result.append([''] * width)
        result[row + offset][column:column + len(line)] = line
    return result


def formula(table, result_header, default, keys, headers):
    table_name(table)
    if '"' in table or '"' in result_header or not default.strip():
        raise ValueError('Проверьте имя таблицы, столбец и значение по умолчанию')
    if result_header not in headers[1:]:
        raise ValueError('Выберите столбец результата')
    if not keys or len(keys) >= len(headers):
        raise ValueError('Укажите параметры поиска в порядке столбцов после описания')
    if any(not key.strip() for key in keys):
        raise ValueError('Имя параметра поиска не может быть пустым')
    column = result_header.split('##', 1)[0]
    return 'size_lookup("{}", "{}", {}, {})'.format(table, column, default.strip(), ', '.join(keys))


def compose_header(name, kind, units, description=False):
    name=(name or '').strip()
    if description:
        return name
    parts=[name,(kind or '').strip(),(units or '').strip()]
    if any(not p or '##' in p or '\n' in p or '\r' in p for p in parts):
        raise ValueError('Укажите имя, тип и единицы без разделителей ##.')
    header='##'.join(parts)
    validate_headers(['',header])
    return header


def parse_lookup_formula(expression):
    """Parse only direct size_lookup() formulas; keep nested default expression intact."""
    text=(expression or '').strip()
    if not text.lower().startswith('size_lookup(') or not text.endswith(')'):
        raise ValueError('Поддерживается прямая формула size_lookup(...).')
    text=text[text.index('(')+1:-1]
    parts=[];start=0;depth=0;quoted=False
    for i,c in enumerate(text):
        if c=='"':quoted=not quoted
        elif not quoted:
            if c=='(':depth+=1
            elif c==')':
                depth-=1
                if depth<0:raise ValueError('Неверные скобки в формуле.')
            elif c==',' and depth==0:
                parts.append(text[start:i].strip());start=i+1
    parts.append(text[start:].strip())
    if quoted or depth or len(parts)<4 or any(not v for v in parts):
        raise ValueError('Не удалось разобрать аргументы size_lookup.')
    if any(not x.startswith('"') or not x.endswith('"') or '"' in x[1:-1] for x in parts[:2]):
        raise ValueError('Имя таблицы и столбца должны быть строками.')
    return parts[0][1:-1],parts[1][1:-1],parts[2],parts[3:]


def validate_headers(headers):
    if len(headers) < 2:
        raise ValueError('Нужны столбец описания и хотя бы один столбец данных')
    names = []
    for header in headers[1:]:
        parts = header.split('##')
        if len(parts) != 3 or not all(part.strip() for part in parts):
            raise ValueError('Заголовок должен иметь вид Имя##ТИП##ЕДИНИЦЫ: ' + header)
        if parts[1].upper() not in ('NUMBER', 'LENGTH', 'AREA', 'VOLUME', 'ANGLE', 'OTHER'):
            raise ValueError('Неизвестный тип столбца: ' + parts[1])
        if parts[0].lower() in names:
            raise ValueError('Повторяющееся имя столбца: ' + parts[0])
        names.append(parts[0].lower())


def apply_table(doc, db, name, path, parameter=None, expression=None):
    tx = db.Transaction(doc, 'Таблица поиска: ' + name)
    started = False
    try:
        if tx.Start() != db.TransactionStatus.Started:
            raise Exception('Не удалось начать транзакцию')
        started = True
        manager = db.FamilySizeTableManager.GetFamilySizeTableManager(doc, doc.OwnerFamily.Id)
        if manager is None:
            if not db.FamilySizeTableManager.CreateFamilySizeTableManager(doc, doc.OwnerFamily.Id):
                raise Exception('Не удалось создать менеджер таблиц')
            manager = db.FamilySizeTableManager.GetFamilySizeTableManager(doc, doc.OwnerFamily.Id)
        if manager.HasSizeTable(name) and not manager.RemoveSizeTable(name):
            raise Exception('Не удалось заменить таблицу')
        info = db.FamilySizeTableErrorInfo()
        if not manager.ImportSizeTable(doc, path, info) or not manager.HasSizeTable(name):
            raise Exception('Ошибка импорта: {} (строка {}, столбец {}, заголовок {})'.format(
                info.FamilySizeTableErrorType, info.InvalidRowIndex, info.InvalidColumnIndex, info.InvalidHeaderText))
        if parameter is not None:
            doc.FamilyManager.SetFormula(parameter, expression)
        if tx.Commit() != db.TransactionStatus.Committed:
            raise Exception('Revit не подтвердил транзакцию')
        started = False
    finally:
        if started and tx.GetStatus() == db.TransactionStatus.Started:
            tx.RollBack()
