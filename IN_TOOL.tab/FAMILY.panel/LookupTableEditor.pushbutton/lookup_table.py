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
import unicodedata
from itertools import groupby

PY2 = sys.version_info[0] == 2
text_type = unicode if PY2 else str


def alphabet_runs(value):
    """Group contiguous letters by alphabet; preserve every original character."""
    def tagged():
        kind = None
        for char in value:
            category = unicodedata.category(char)
            if category.startswith('L'):
                name = unicodedata.name(char, '')
                kind = 'cyrillic' if 'CYRILLIC' in name else 'latin' if 'LATIN' in name else None
            elif not category.startswith('M'):
                kind = None
            # A decomposed accent belongs to its preceding letter, not a separate run.
            yield kind, char
    return [(kind, ''.join(char for _, char in group))
            for kind, group in groupby(tagged(), lambda part: part[0])]


def column_width_samples(rows, count):
    """Scan strings once; WPF only measures two likely widest values per column."""
    longest = [''] * count
    widest = [''] * count
    scores = [0] * count
    wide_chars = re.compile(r'[MW@%&ШЩЖЮФЫшщжюфы⺀-鿿가-퟿]')
    narrow_chars = re.compile(r'[ilI1|.,:; !]')
    for row in rows:
        for i, value in enumerate(row):
            size = len(value)
            if size > len(longest[i]): longest[i] = value
            if value == widest[i] or min(size,256)*17 < scores[i]: continue
            sample = value[:256]
            score = 10*len(sample) + 7*len(wide_chars.findall(sample)) - 4*len(narrow_chars.findall(sample))
            if score > scores[i]:
                scores[i] = score; widest[i] = value
    return [[value for j, value in enumerate((a,b)) if value and (j == 0 or value != a)]
            for a,b in zip(longest,widest)]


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


class ImportFormatError(ValueError):
    """Only a known encoding/separator error can justify a new transaction."""


class ImportSeparatorError(ImportFormatError):
    """Revit rejected the header separator before returning a table."""


class ImportEncodingError(ImportFormatError):
    """The native import returned recognizable UTF-8 bytes interpreted as ANSI."""


def is_utf8_mojibake(expected, actual):
    if expected == actual or all(ord(char) < 128 for char in expected): return False
    data = expected.encode('utf-8')
    for encoding in ('cp1251', 'cp1252', 'latin-1'):
        if data.decode(encoding, 'replace') == actual:
            return True
    return False


def is_numeric_header(header):
    parts = header.split('##')
    return (len(parts) == 3 and bool(parts[1].strip()) and
            bool(parts[2].strip()) and parts[1].strip().upper() != 'OTHER')


def _equal_cell(header, a, b):
    if a == b:
        return True
    if not is_numeric_header(header):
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
    expected = []
    for i in range(len(headers)):
        value = table.AsValueString(row_index, i)
        expected.append('' if value is None else text_type(value))
    memo = {}
    def partitions(col, offset):
        key = (col, offset)
        if key in memo: return memo[key]
        if col == len(headers): return [[]] if offset == len(fields) else []
        if offset >= len(fields): return []
        numeric = is_numeric_header(headers[col])
        counts = (1, 2) if numeric and separator == ',' else ((1,) if numeric else tuple(sorted(set((1, expected[col].count(separator) + 1)))))
        found = []
        for count in counts:
            if offset + count > len(fields): continue
            candidate = separator.join(fields[offset:offset + count])
            if not _equal_cell(headers[col], candidate, expected[col]): continue
            for tail in partitions(col + 1, offset + count):
                found.append([candidate] + tail)
                if len(found) == 2: break
            if len(found) == 2: break
        memo[key] = found
        return found
    matches = partitions(0, 0)
    return matches[0] if len(matches) == 1 else None


def parse_csv(data, expected_headers=None, native_table=None, repaired=None, native_headers=None):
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
            if native_headers is not None and len(header) == len(native_headers):
                candidates.append(separator)
            elif native_headers is None and len(header) > 1 and all(len(cell.split('##')) == 3 for cell in header[1:]):
                candidates.append(separator)
        except csv.Error:
            continue
    if len(candidates) == 1:
        delimiter = candidates[0]
    elif len(candidates) > 1:
        raise ValueError('Неоднозначный разделитель CSV. Проверьте заголовки.')
    else:
        if native_headers is not None:
            raise CsvWidthError('Экспорт CSV и исходная таблица Revit имеют разные размеры; восстановление отменено.')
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
            if not any(headers) and native_headers is None:
                raise ValueError('CSV не содержит заголовков')
            continue
        if len(row) != len(headers):
            restored = _native_row(native_table, len(rows), native_headers or headers, row, delimiter)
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
        raise CsvWidthError('Разные размеры CSV и Revit: строк {} / {}, столбцов {} / {}; восстановление отменено.'.format(
            len(rows), native_table.NumberOfRows, len(headers), native_table.NumberOfColumns))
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


def _native_schema(table, db):
    result = ['']
    utils = db.UnitUtils
    for col in range(1, table.NumberOfColumns):
        header = table.GetColumnHeader(col)
        if header is None: raise ValueError('Недоступны метаданные Revit в столбце {}.'.format(col + 1))
        name, spec, unit, kind, unit_name = '', None, None, '', ''
        try:
            name = text_type(header.Name or '')
            if not name.strip(): raise ValueError('Пустое имя заголовка Revit.')
            modern = hasattr(header, 'GetSpecTypeId')
            spec = header.GetSpecTypeId() if modern else header.UnitType
            unit = header.GetUnitTypeId() if modern else header.DisplayUnitType
            if modern:
                empty_spec = not text_type(spec.TypeId)
                empty_unit = not text_type(unit.TypeId)
                number = spec == db.SpecTypeId.Number
                string_type = getattr(db.SpecTypeId, 'String', None)
                text_id = getattr(string_type, 'Text', None)
                text_spec = text_id is not None and spec == text_id
            else:
                empty_spec = spec == db.UnitType.UT_Undefined
                empty_unit = unit == db.DisplayUnitType.DUT_UNDEFINED
                number = spec == db.UnitType.UT_Number
                text_spec = False
            if (empty_spec or text_spec) and empty_unit:
                kind, unit_name = 'OTHER', ''
            elif number and empty_unit:
                kind, unit_name = 'NUMBER', 'GENERAL'
            else:
                valid = utils.IsValidUnit(spec, unit) if modern else utils.IsValidDisplayUnit(spec, unit)
                if not valid: raise ValueError('Несовместимые единицы Revit.')
                if modern:
                    kind = 'NUMBER' if number else utils.GetTypeCatalogStringForSpec(spec)
                    unit_name = utils.GetTypeCatalogStringForUnit(unit)
                else:
                    kind = 'NUMBER' if number else utils.GetTypeCatalogString(spec)
                    unit_name = utils.GetTypeCatalogString(unit)
                if not kind or not unit_name or not text_type(kind).strip() or not text_type(unit_name).strip():
                    raise ValueError('Пустой токен каталога Revit.')
                kind, unit_name = text_type(kind), text_type(unit_name)
                if kind.strip().upper() == 'OTHER':
                    raise ValueError('Недопустимый числовой токен OTHER.')
            result.append(name + '##' + kind + '##' + unit_name)
        except Exception as failure:
            raise ValueError('Метаданные Revit в столбце {} ({}): spec={!s}, unit={!s}, catalog={!r}##{!r}: {}'.format(
                col + 1, name, getattr(spec, 'TypeId', spec), getattr(unit, 'TypeId', unit), kind, unit_name, failure))
        finally:
            dispose = getattr(header, 'Dispose', None)
            if dispose: dispose()
    validate_headers(result)
    return result


def read_revit_csv(data, manager, name, progress=None, db=None):
    table = manager.GetSizeTable(name)
    if table is None:
        raise ValueError('Таблица Revit недоступна.')
    try:
        native = _NativeCache(table)
        repaired = [False]
        native_headers = _native_schema(table, db) if db is not None else None
        try:
            headers, rows, delimiter, encoding = parse_csv(data, native_table=native, repaired=repaired, native_headers=native_headers)
        except CsvWidthError as failure:
            raise CsvWidthError(text_type(failure) + ' Revit API не подтвердил границы ячеек; данные не изменены.')
        for col in range(1, len(headers)):
            parts = headers[col].split('##')
            if native_headers is not None:
                native_parts = native_headers[col].split('##')
                if len(parts) < 3: parts += [''] * (3 - len(parts))
                if len(parts) != 3:
                    raise ValueError('Некорректные метаданные заголовка в столбце {}.'.format(col+1))
                for index in (1, 2):
                    token = parts[index].strip()
                    if token and token.upper() != native_parts[index].strip().upper():
                        raise ValueError('Метаданные CSV и Revit различаются: столбец {}, {}: CSV «{}», Revit «{}».'.format(
                            col+1, 'тип' if index == 1 else 'единица', token[:120], native_parts[index][:120]))
                corrected = native_parts[0] + '##' + (parts[1].strip() or native_parts[1]) + '##' + (parts[2].strip() or native_parts[2])
            else:
                if len(parts) != 3:
                    raise ValueError('Некорректные метаданные заголовка в столбце {}.'.format(col+1))
                native_header = table.GetColumnHeader(col)
                try:
                    native_name = None if native_header is None else native_header.Name
                    if native_name is None or not text_type(native_name).strip():
                        raise ValueError('Пустое имя заголовка Revit в столбце {}.'.format(col+1))
                    corrected = text_type(native_name) + '##' + parts[1] + '##' + parts[2]
                finally:
                    dispose = getattr(native_header, 'Dispose', None)
                    if dispose: dispose()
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
                    if j and is_numeric_header(headers[j]):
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


def verify_recovered_export(manager, name, path, headers, rows, db=None):
    if not manager.ExportSizeTable(name, path):
        raise ValueError('Revit не подтвердил контрольный экспорт; изменения отменены.')
    try:
        with open(path, 'rb') as stream:
            actual_headers, actual_rows, _, _, _ = read_revit_csv(stream.read(), manager, name, db=db)
    except (ValueError, csv.Error) as failure:
        raise ValueError('Контрольный экспорт Revit: {}; изменения отменены.'.format(text_type(failure)))

    def fail(reason):
        raise ValueError('После импорта изменилась структура таблицы: {}; изменения отменены.'.format(reason))

    if len(headers) != len(actual_headers):
        fail('столбцов ожидалось {}, получено {}'.format(len(headers), len(actual_headers)))
    if len(rows) != len(actual_rows):
        fail('строк ожидалось {}, получено {}'.format(len(rows), len(actual_rows)))
    # Revit skips the first, descriptive column in size_lookup. With a native schema
    # check, only the CSV label of that position is not structural; its cells still are checked.
    if db is None and headers[0] != actual_headers[0]:
        fail('изменился заголовок первого столбца описания')
    for i, (expected, actual) in enumerate(zip(headers[1:], actual_headers[1:]), 2):
        left, right = expected.split('##'), actual.split('##')
        if len(left) != 3 or len(right) != 3:
            fail('неполные метаданные столбца {}'.format(i))
        if left[0] != right[0]:
            if is_utf8_mojibake(left[0], right[0]):
                raise ImportEncodingError('Контрольный экспорт: неверная кодировка имени столбца {}; изменения отменены.'.format(i))
            fail('имя столбца {}: ожидалось «{}», получено «{}»'.format(i, left[0][:120], right[0][:120]))
        for index, field in ((1,'тип'), (2,'единица')):
            if left[index].strip().upper() != right[index].strip().upper():
                fail('{} столбца {}: ожидалось «{}», получено «{}»'.format(field, i, left[index][:120], right[index][:120]))
    for i, (expected, actual) in enumerate(zip(rows, actual_rows)):
        for j, (a, b) in enumerate(zip(expected, actual)):
            if not _equal_cell(headers[j], a, b):
                if not is_numeric_header(headers[j]) and is_utf8_mojibake(a,b):
                    raise ImportEncodingError('Контрольный экспорт: неверная кодировка значения в строке {}, столбце {}; изменения отменены.'.format(i+2,j+1))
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


REVIT_CSV_ENCODINGS = ('utf-8-sig', 'utf-16', 'cp1251')


def encode_revit_csv(headers, rows, delimiter=',', encoding='utf-8-sig', for_import=False):
    # Autodesk REVIT-153006: Unicode CSV requires a signature; native Revit 2022
    # also accepts strict ANSI CP1251. The source export's encoding is not proof
    # of what the importer will accept.
    if encoding not in REVIT_CSV_ENCODINGS:
        raise ValueError('Неподдерживаемая кодировка CSV Revit.')
    # Revit requires the header line to START with its delimiter. A retained
    # invisible U+FEFF or a label before the delimiter causes InvalidHeaderSeparator.
    # Only the descriptive header is ignored; the first column's values are intact.
    if for_import and headers:
        headers = [''] + list(headers[1:])
    data = encode_csv(headers, rows, delimiter, encoding)
    if encoding == 'cp1251':
        # Never submit a lossy ANSI candidate (including on IronPython).
        if data.decode(encoding) != encode_csv(headers, rows, delimiter, 'utf-8').decode('utf-8'):
            raise UnicodeError('Кодировка Windows-1251 не сохраняет все символы таблицы.')
    return data


def alternate_revit_separator(headers, rows, preferred):
    # One alternative only, with no possible conflict in header or cell contents.
    present = set(char for row in [headers]+rows for value in row for char in value if char in ',;:|')
    return next((s for s in (',', ';', '|', ':') if s != preferred and s not in present), None)


def revit_import_formats(headers, rows, preferred, version=None):
    # Maximum six imports: three encodings on the original delimiter and one
    # safe alternative. ANSI is considered only when it preserves every character.
    canonical_headers = [''] + list(headers[1:])
    alternate = alternate_revit_separator(canonical_headers, rows, preferred)
    # Autodesk recommends UTF-16 BOM for releases before the 2021.1 fix.
    # VersionNumber reliably identifies 2020 and earlier, but not 2021.0/1.
    version = text_type(version or '')
    legacy = bool(re.match(r'^\d{4}$', version)) and int(version) < 2021
    encodings = ['utf-16', 'cp1251', 'utf-8-sig'] if legacy else list(REVIT_CSV_ENCODINGS)
    try:
        encode_revit_csv(headers, rows, preferred, 'cp1251', for_import=True)
    except UnicodeError:
        encodings.remove('cp1251')
    return [(sep, enc) for sep in (preferred, alternate) if sep is not None for enc in encodings]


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
        if any(re.search(r'[\x00-\x1f\x7f]', part) for part in parts):
            raise ValueError('Недопустимые символы в заголовке: ' + header)
        if parts[0].lower() in names:
            raise ValueError('Повторяющееся имя столбца: ' + parts[0])
        names.append(parts[0].lower())


def column_type_catalog(db):
    """Use Revit's catalog tokens, not a hardcoded list of physical quantities."""
    fixed = [('Текст', 'OTHER', [('', '')]), ('Число', 'NUMBER', [('', 'GENERAL')])]
    utils = db.UnitUtils
    labels = getattr(db, 'LabelUtils', None)
    modern = hasattr(utils, 'GetAllMeasurableSpecs') and hasattr(utils, 'GetTypeCatalogStringForSpec')
    if modern:
        specs = utils.GetAllMeasurableSpecs()
        number = db.SpecTypeId.Number
        spec_token = utils.GetTypeCatalogStringForSpec
        unit_token = utils.GetTypeCatalogStringForUnit
        valid_units = utils.GetValidUnits
        is_valid = utils.IsValidUnit
        spec_label = getattr(labels, 'GetLabelForSpec', None)
        unit_label = getattr(labels, 'GetLabelForUnit', None)
    elif hasattr(utils, 'GetValidUnitTypes'):
        specs = utils.GetValidUnitTypes()
        number = db.UnitType.UT_Number
        spec_token = unit_token = utils.GetTypeCatalogString
        valid_units = utils.GetValidDisplayUnits
        is_valid = utils.IsValidDisplayUnit
        spec_label = unit_label = getattr(labels, 'GetLabelFor', None)
    else:
        return fixed

    def token(getter, identity):
        value = text_type(getter(identity) or '').strip()
        return value if value and not re.search(r'[\x00-\x1f\x7f]|##', value) else ''

    def label(getter, identity, code):
        try: return text_type(getter(identity) or code) if getter else code
        except Exception: return code

    catalog = {}; fixed_types = set(kind for _, kind, _ in fixed)
    for spec in specs:
        if spec == number: continue
        try:
            kind = token(spec_token, spec)
            if not kind or kind.upper() in fixed_types: continue
            units = {}
            for unit in valid_units(spec):
                try:
                    code = token(unit_token, unit)
                    if code and is_valid(spec, unit):
                        units[code] = label(unit_label, unit, code)
                except Exception: continue  # unsupported catalog unit
            if units:
                caption = label(spec_label, spec, kind)
                previous = catalog.get(kind)
                if previous: previous[1].update(units)
                else: catalog[kind] = (caption, units)
        except Exception: continue  # unsupported catalog spec
    result = [(caption, kind, sorted([(unit_caption, code) for code, unit_caption in units.items()], key=lambda pair: pair[0].lower()))
              for kind, (caption, units) in catalog.items()]
    return fixed + sorted(result, key=lambda group: (group[0].lower(), group[1]))


def new_column_header(name, kind, unit, catalog):
    name = name.strip()
    if not any(k == kind and any(code == unit for _, code in units) for _, k, units in catalog):
        raise ValueError('Выберите совместимые тип величины и единицу Revit.')
    header = name + '##' + kind + '##' + unit
    validate_headers(['', header])
    return header


def add_column(headers, rows, header):
    result = list(headers) + [header]
    validate_headers(result)
    return result, [list(row) + [''] for row in rows]


def remove_column(headers, rows, index):
    if not 0 < index < len(headers):
        raise ValueError('Первый столбец описания нельзя удалить.')
    result = list(headers[:index]) + list(headers[index+1:])
    validate_headers(result)
    return result, [list(row[:index]) + list(row[index+1:]) for row in rows]


def project_rows(original_headers, rows, headers):
    # Compare values by header identity, not shifted column offsets after schema editing.
    indexes = dict((header, i) for i, header in enumerate(original_headers))
    columns = [indexes.get(header) for header in headers]
    return [[row[index] if index is not None else None for index in columns] for row in rows]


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
        imported = manager.ImportSizeTable(doc, path, info)
        if not imported or not manager.HasSizeTable(name):
            error = 'Ошибка импорта: {} (строка {}, столбец {}, заголовок {})'.format(
                info.FamilySizeTableErrorType, info.InvalidRowIndex, info.InvalidColumnIndex, info.InvalidHeaderText)
            if not imported and text_type(info.FamilySizeTableErrorType) == 'InvalidHeaderSeparator':
                raise ImportSeparatorError(error)
            raise Exception(error)
        if verify is not None:
            verify(manager)
        if tx.Commit() != db.TransactionStatus.Committed:
            raise Exception('Revit не подтвердил транзакцию')
        started = False
    except ImportFormatError:
        # Only a proven rollback may permit a second, differently formatted import.
        try:
            if started and tx.GetStatus() == db.TransactionStatus.Started:
                tx.RollBack()
            if not started or tx.GetStatus() != db.TransactionStatus.RolledBack:
                raise ValueError('Revit не подтвердил откат транзакции.')
        except Exception as failure:
            raise ValueError('Повтор импорта запрещён: {}'.format(text_type(failure)))
        started = False
        raise
    finally:
        if started and tx.GetStatus() == db.TransactionStatus.Started:
            tx.RollBack()
