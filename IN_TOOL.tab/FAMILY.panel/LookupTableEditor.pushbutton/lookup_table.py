# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import csv
import difflib
import ntpath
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
                csv.reader(text.encode('utf-8').splitlines(True), delimiter=str(delimiter), strict=True)]
    else:
        rows = list(csv.reader(io.StringIO(text, newline=''), delimiter=delimiter, strict=True))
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


def align_rows(baseline, imported):
    sources = [None] * len(imported)
    matcher = difflib.SequenceMatcher(None, [tuple(r) for r in baseline],
                                      [tuple(r) for r in imported], autojunk=False)
    for tag, a, b, c, d in matcher.get_opcodes():
        if tag in ('equal', 'replace'):
            for offset in range(min(b - a, d - c)):
                sources[c + offset] = a + offset
    return sources


def cell_changes(baseline, rows, sources):
    return [[source is None or source < 0 or value != baseline[source][column]
             for column, value in enumerate(row)]
            for row, source in zip(rows, sources)]


def validate_import(name, headers, filename, imported_headers):
    stem, extension = ntpath.splitext(ntpath.basename(filename))
    if extension.lower() != '.csv' or stem.lower() != name.lower():
        raise ValueError('Имя CSV должно совпадать с именем таблицы')
    if list(headers) != list(imported_headers):
        raise ValueError('Заголовки CSV должны точно совпадать с таблицей')


def validate_headers(headers):
    if len(headers) < 2:
        raise ValueError('Нужны столбец описания и хотя бы один столбец данных')
    names = []
    for header in headers[1:]:
        parts = header.split('##')
        if (len(parts) != 3 or not parts[0].strip() or not parts[1].strip() or
                (parts[1].strip().upper() != 'OTHER' and not parts[2].strip())):
            raise ValueError('Заголовок должен иметь вид Имя##ТИП##ЕДИНИЦЫ: ' + header)
        if parts[1].upper() not in ('NUMBER', 'LENGTH', 'AREA', 'VOLUME', 'ANGLE', 'OTHER'):
            raise ValueError('Неизвестный тип столбца: ' + parts[1])
        if parts[0].lower() in names:
            raise ValueError('Повторяющееся имя столбца: ' + parts[0])
        names.append(parts[0].lower())


def apply_table(doc, db, name, path):
    tx = db.Transaction(doc, 'Таблица поиска: ' + name)
    started = False
    try:
        if tx.Start() != db.TransactionStatus.Started:
            raise Exception('Не удалось начать транзакцию')
        started = True
        manager = db.FamilySizeTableManager.GetFamilySizeTableManager(doc, doc.OwnerFamily.Id)
        if manager is None or not manager.HasSizeTable(name):
            raise ValueError('Таблица больше не доступна в семействе')
        if not manager.RemoveSizeTable(name):
            raise Exception('Не удалось заменить таблицу')
        info = db.FamilySizeTableErrorInfo()
        if not manager.ImportSizeTable(doc, path, info) or not manager.HasSizeTable(name):
            raise Exception('Ошибка импорта: {} (строка {}, столбец {}, заголовок {})'.format(
                info.FamilySizeTableErrorType, info.InvalidRowIndex, info.InvalidColumnIndex, info.InvalidHeaderText))
        if tx.Commit() != db.TransactionStatus.Committed:
            raise Exception('Revit не подтвердил транзакцию')
        started = False
    finally:
        if started and tx.GetStatus() == db.TransactionStatus.Started:
            tx.RollBack()
