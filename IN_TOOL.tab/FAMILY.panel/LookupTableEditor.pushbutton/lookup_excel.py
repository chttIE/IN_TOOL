# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import io
try:
    from cStringIO import StringIO as byte_stream
except ImportError:
    byte_stream = io.BytesIO
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET

S = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
R = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
P = 'http://schemas.openxmlformats.org/package/2006/relationships'
C = 'http://schemas.openxmlformats.org/package/2006/content-types'
XML = '{http://www.w3.org/XML/1998/namespace}space'
try:
    unicode_char = unichr
except NameError:
    unicode_char = chr

ESCAPE = re.compile(r'_x([0-9A-Fa-f]{4})_')

def q(tag):
    return '{' + S + '}' + tag

def column_name(index):
    name = ''
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name

def _escape(value):
    return ESCAPE.sub(lambda m: '_x005F_' + m.group(0)[1:], value).replace('\r', '_x000D_')

def _unescape(value):
    return ESCAPE.sub(lambda m: unicode_char(int(m.group(1), 16)), value)

def _read_xml(z, path):
    if z.getinfo(path).file_size > 64 * 1024 * 1024:
        raise ValueError('Слишком большой лист Excel.')
    data = z.read(path)
    if b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
        raise ValueError('Недопустимое содержимое XML в файле Excel.')
    return ET.fromstring(data)

def encode_xlsx(headers, rows):
    if not headers or len(headers) > 16384 or len(rows) >= 1048576 or any(len(row) != len(headers) for row in rows):
        raise ValueError('Некорректный размер таблицы Excel.')
    sheet = ET.Element(q('worksheet'))
    views = ET.SubElement(sheet, q('sheetViews'))
    view = ET.SubElement(views, q('sheetView'), {'workbookViewId':'0'})
    ET.SubElement(view, q('pane'), {'ySplit':'1', 'topLeftCell':'A2', 'activePane':'bottomLeft', 'state':'frozen'})
    cols = ET.SubElement(sheet, q('cols'))
    for i, header in enumerate(headers, 1):
        ET.SubElement(cols, q('col'), {'min':str(i),'max':str(i),'width':str(min(55,max(20,len(header)+2))),'customWidth':'1','style':'1'})
    data = ET.SubElement(sheet, q('sheetData'))
    for i, values in enumerate([headers]+rows, 1):
        row = ET.SubElement(data, q('row'), {'r':str(i)})
        for j, value in enumerate(values, 1):
            if len(value) > 32767 or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', value):
                raise ValueError('Excel: недопустимое значение, строка {}, столбец {}.'.format(i,j))
            cell = ET.SubElement(row, q('c'), {'r':column_name(j)+str(i), 't':'inlineStr','s':'1'})
            ET.SubElement(ET.SubElement(cell,q('is')),q('t'),{XML:'preserve'}).text = _escape(value)
    # All cells have Excel's Text format, preventing auto-conversion of codes,
    # dates, leading zeros, decimals and strings beginning with "=".
    content = '<Types xmlns="{c}"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>'.format(c=C)
    rootrels = '<Relationships xmlns="{p}"><Relationship Id="rId1" Type="{r}/officeDocument" Target="xl/workbook.xml"/></Relationships>'.format(p=P,r=R)
    book = '<workbook xmlns="{s}" xmlns:r="{r}"><sheets><sheet name="Lookup" sheetId="1" r:id="rId1"/></sheets></workbook>'.format(s=S,r=R)
    bookrels = '<Relationships xmlns="{p}"><Relationship Id="rId1" Type="{r}/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="{r}/styles" Target="styles.xml"/></Relationships>'.format(p=P,r=R)
    styles = '<styleSheet xmlns="{s}"><fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="49" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'.format(s=S)
    stream = byte_stream()
    with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as z:
        for path, xml in [('[Content_Types].xml',content),('_rels/.rels',rootrels),('xl/workbook.xml',book),('xl/_rels/workbook.xml.rels',bookrels),('xl/styles.xml',styles)]:
            z.writestr(path, xml.encode('utf-8'))
        z.writestr('xl/worksheets/sheet1.xml', ET.tostring(sheet, encoding='utf-8'))
    return stream.getvalue()

def _string(node):
    if node is None:
        return ''
    # Only direct and rich-text runs; ignore phonetic annotations.
    parts = node.findall(q('t')) + [r.find(q('t')) for r in node.findall(q('r'))]
    return _unescape(''.join(t.text or '' for t in parts if t is not None))

def parse_xlsx(data, expected_headers):
    width = len(expected_headers)
    with zipfile.ZipFile(byte_stream(data)) as z:
        book = _read_xml(z,'xl/workbook.xml')
        sheets = book.find(q('sheets'))
        if sheets is None or len(sheets) != 1:
            raise ValueError('Ожидается один лист Excel, экспортированный из редактора.')
        rels = _read_xml(z,'xl/_rels/workbook.xml.rels')
        rid = sheets[0].get('{'+R+'}id')
        rel = next((r for r in rels if r.get('Id') == rid and r.get('Type') == R+'/worksheet'), None)
        if rel is None or rel.get('TargetMode') == 'External':
            raise ValueError('Не найден лист Excel.')
        target = rel.get('Target')
        path = target.lstrip('/') if target.startswith('/') else posixpath.normpath('xl/'+target)
        sheet = _read_xml(z,path)
        shared = []
        if 'xl/sharedStrings.xml' in z.namelist():
            shared = [_string(item) for item in _read_xml(z,'xl/sharedStrings.xml').findall(q('si'))]
        headers = None
        rows = []
        for row in sheet.find(q('sheetData')).findall(q('row')):
            n = int(row.get('r'))
            values = [''] * width
            has_cells = False
            for cell in row.findall(q('c')):
                ref = cell.get('r','')
                match = re.match(r'^([A-Z]+)([1-9][0-9]*)$',ref)
                if not match or int(match.group(2)) != n:
                    raise ValueError('Некорректный адрес ячейки: '+ref)
                index = 0
                for char in match.group(1):
                    index = index * 26 + ord(char) - 64
                if cell.find(q('f')) is not None or cell.get('t') in ('e','b','d'):
                    raise ValueError('Excel: ячейка {} содержит формулу, ошибку или неподдерживаемый тип. Вставьте значение как текст.'.format(ref))
                kind = cell.get('t','n')
                raw = cell.findtext(q('v'), '')
                if kind == 'inlineStr':
                    value = _string(cell.find(q('is')))
                elif kind == 's':
                    value = shared[int(raw)]
                elif kind in ('n','str'):
                    value = raw
                else:
                    raise ValueError('Excel: неподдерживаемый тип ячейки '+ref)
                if index > width:
                    if value:
                        raise ValueError('Excel: лишний столбец в ячейке '+ref)
                    continue
                if kind == 'inlineStr' or raw:
                    has_cells = True
                values[index-1] = value
            if n == 1:
                headers = values
            elif has_cells:
                rows.append(values)
        if headers is None or headers != list(expected_headers):
            raise ValueError('Заголовки Excel должны точно совпадать с таблицей.')
        return headers, rows
