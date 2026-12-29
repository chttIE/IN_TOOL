# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import csv
import difflib
from decimal import Decimal, InvalidOperation
import ntpath
import io
import os
import re
import sys

PY2 = sys.version_info[0] == 2
text_type = unicode if PY2 else str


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
    if data.startswith(b'\xff\xfe') or data.startswith(b'\xfe\xff'):
        return data.decode('utf-16'), 'utf-16'
    try:
        return data.decode('utf-8'), 'utf-8'
    except UnicodeDecodeError:
        return data.decode('cp1251'), 'cp1251'


def _csv_reader(text, delimiter):
    if PY2:
        return csv.reader(text.encode('utf-8').splitlines(True), delimiter=str(delimiter), strict=True)
    return csv.reader(io.StringIO(text, newline=''), delimiter=delimiter, strict=True)


def _decoded_row(row):
    return [cell.decode('utf-8') for cell in row] if PY2 else row


class CsvWidthError(ValueError):
    pass


def _equal_cell(header, a, b):
    if a == b:
        return True
    parts = header.split('##')
    if len(parts) != 3 or parts[1].upper() not in ('NUMBER','LENGTH','AREA','VOLUME','ANGLE'):
        return False
    try:
        # Never round numbers or turn text descriptions into numeric keys.
        first, second = Decimal(a.replace(',', '.')), Decimal(b.replace(',', '.'))
        return first.is_finite() and second.is_finite() and first == second
    except (InvalidOperation, ValueError):
        return False


def _native_row(table, row_index, headers, fields, separator):
    if table is None or table.NumberOfColumns != len(headers) or row_index >= table.NumberOfRows:
        return None
    result = []
    offset = 0
    for i, header in enumerate(headers):
        expected = table.AsValueString(row_index, i)
        expected = '' if expected is None else text_type(expected)
        if offset >= len(fields):
            return None
        # A quoted cell already occupies one CSV field; an unquoted cell may
        # occupy several. Only join if the actual Revit cell confirms its value.
        if _equal_cell(header, fields[offset], expected):
            result.append(fields[offset]); offset += 1
            continue
        count = expected.count(separator) + 1
        candidate = separator.join(fields[offset:offset+count])
        if count <= 1 or offset + count > len(fields) or candidate != expected:
            return None
        result.append(candidate); offset += count
    return result if offset == len(fields) else None


def parse_csv(data, expected_headers=None, native_table=None, repaired=None):
    text, encoding = decode_csv(data)
    # The header, not the values (which can contain decimal commas), identifies
    # the separator of a Revit lookup table.
    candidates = []
    for separator in (',', ';', '\t', '|', ':'):
        try:
            header = next((_decoded_row(row) for row in _csv_reader(text, separator) if row), [])
            if expected_headers is not None and header == list(expected_headers):
                candidates = [separator]
                break
            if len(header) > 1 and all(len(cell.split('##')) == 3 for cell in header[1:]):
                candidates.append(separator)
        except csv.Error:
            continue
    if len(candidates) == 1:
        delimiter = candidates[0]
    elif len(candidates) > 1:
        raise ValueError('Неоднозначный разделитель CSV. Проверьте заголовки.')
    else:
        try:
            delimiter = csv.Sniffer().sniff(text[:4096], delimiters=',;\t|:').delimiter
        except csv.Error:
            delimiter = ','
    reader = _csv_reader(text, delimiter)
    headers = None
    rows = []
    for raw in reader:
        if not raw:  # a physical blank line is not a row with empty fields
            continue
        row = _decoded_row(raw)
        if headers is None:
            headers = row
            if not any(headers):
                raise ValueError('CSV не содержит заголовков')
            continue
        if len(row) != len(headers):
            restored = _native_row(native_table, len(rows), headers, row, delimiter)
            if restored is None:
                raise CsvWidthError('CSV: строка {} (конец записи), ожидалось {} столбцов, найдено {}. '
                                    'Разделитель: {!r}. Проверьте кавычки, лишние разделители и пропущенные ячейки.'.format(
                                        reader.line_num, len(headers), len(row), delimiter))
            row = restored
            if repaired is not None: repaired[0] = True
        rows.append(row)
    if headers is None:
        raise ValueError('CSV не содержит заголовков')
    if native_table is not None and (len(rows) != native_table.NumberOfRows or len(headers) != native_table.NumberOfColumns):
        raise CsvWidthError('Экспорт CSV и исходная таблица Revit имеют разные размеры; восстановление отменено.')
    return headers, rows, delimiter, encoding


class _NativeCache(object):
    def __init__(self, table):
        self.table = table
        self.NumberOfColumns = table.NumberOfColumns
        self.NumberOfRows = table.NumberOfRows
        self.cells = {}

    def AsValueString(self, row, column):
        key = (row, column)
        if key not in self.cells:
            self.cells[key] = self.table.AsValueString(row, column)
        return self.cells[key]


def read_revit_csv(data, manager, name, progress=None):
    table = manager.GetSizeTable(name)
    if table is None:
        raise ValueError('Таблица Revit недоступна.')
    try:
        native = _NativeCache(table)
        repaired = [False]
        try:
            headers, rows, delimiter, encoding = parse_csv(data, native_table=native, repaired=repaired)
        except CsvWidthError as failure:
            raise CsvWidthError(text_type(failure) + ' Revit API не подтвердил границы ячеек; данные не изменены.')
        for col in range(1, len(headers)):
            parts = headers[col].split('##')
            if len(parts) != 3:
                raise ValueError('Некорректные метаданные заголовка в столбце {}.'.format(col+1))
            native_header = table.GetColumnHeader(col)
            native_name = None if native_header is None else native_header.Name
            if native_name is None or not text_type(native_name).strip():
                raise ValueError('Пустое имя заголовка Revit в столбце {}.'.format(col+1))
            corrected = text_type(native_name) + '##' + parts[1] + '##' + parts[2]
            if corrected != headers[col]: repaired[0] = True
            headers[col] = corrected
        validate_headers(headers)
        total = len(rows) * len(headers)
        done = 0
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                actual = native.AsValueString(i, j)
                native.cells.pop((i, j), None)
                actual = '' if actual is None else text_type(actual)
                if not _equal_cell(headers[j], value, actual):
                    parts = headers[j].split('##')
                    if j and parts[1].upper() in ('NUMBER', 'LENGTH', 'AREA', 'VOLUME', 'ANGLE'):
                        raise ValueError('Числовое значение CSV и Revit различается: строка {}, столбец {}.'.format(i+2, j+1))
                    row[j] = actual
                    repaired[0] = True
                done += 1
                if progress and done % 512 == 0:
                    progress('Проверка данных Revit…', done, total)
        if progress: progress('Проверка данных Revit…', total, total)
        return headers, rows, delimiter, encoding, repaired[0]
    finally:
        table.Dispose()


def safe_revit_separator(headers, rows, preferred):
    # Revit itself exports some text cells without quoting; avoid a separator
    # appearing anywhere in the data when a supported alternative exists.
    present = set(char for row in [headers]+rows for value in row for char in value if char in ',;:|')
    for separator in (preferred, ',', ';', '|', ':'):
        if separator in ',;:|' and separator not in present:
            return separator
    raise ValueError('Не найден безопасный разделитель CSV для Revit. Экспортируйте Excel; семейство не изменено.')


def verify_recovered_export(manager, name, path, headers, rows):
    if not manager.ExportSizeTable(name, path):
        raise ValueError('Revit не подтвердил контрольный экспорт; изменения отменены.')
    with open(path, 'rb') as stream:
        actual_headers, actual_rows, _, _, _ = read_revit_csv(stream.read(), manager, name)
    if list(headers) != list(actual_headers) or len(rows) != len(actual_rows):
        raise ValueError('После импорта изменилась структура таблицы; изменения отменены.')
    for i, (expected, actual) in enumerate(zip(rows, actual_rows)):
        for j, (a, b) in enumerate(zip(expected, actual)):
            if not _equal_cell(headers[j], a, b):
                raise ValueError('Контрольный экспорт: изменилось значение в строке {}, столбце {}; изменения отменены.'.format(i+2,j+1))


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


def find_replace_hits(rows, query, replacement='', match_case=False, whole_cell=False, scope=None):
    """Literal search, restricted to data cells. Return row, col, new text, count."""
    if not query:
        return []
    pattern = re.escape(query)
    if whole_cell:
        pattern = r'\A' + pattern + r'\Z'
    expression = re.compile(pattern, re.UNICODE | (0 if match_case else re.IGNORECASE))
    result = []
    cells = ((r,c) for r,row in enumerate(rows) for c in range(len(row))) if scope is None else iter(sorted(scope))
    for r,c in cells:
        if not (0 <= r < len(rows) and 0 <= c < len(rows[r])):
            continue
        value = rows[r][c]
        if expression.search(value) is not None:
            changed, count = expression.subn(lambda match: replacement, value)
            result.append((r,c,changed,count))
    return result


def next_match(hits, position, include_current=False):
    if not hits:
        return None
    return next((hit for hit in hits if hit[:2] > position or (include_current and hit[:2] == position)), hits[0])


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
    if extension.lower() not in ('.csv', '.xlsx') or stem.lower() != name.lower():
        raise ValueError('Имя файла должно совпадать с именем таблицы')
    if list(headers) != list(imported_headers):
        raise ValueError('Заголовки файла должны точно совпадать с таблицей')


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


def apply_table(doc, db, name, path, verify=None):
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
        if verify is not None:
            verify(manager)
        if tx.Commit() != db.TransactionStatus.Committed:
            raise Exception('Revit не подтвердил транзакцию')
        started = False
    finally:
        if started and tx.GetStatus() == db.TransactionStatus.Started:
            tx.RollBack()
