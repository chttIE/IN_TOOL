import importlib.util
import pathlib
import unittest
import io
import zipfile

path = pathlib.Path(__file__).parents[1] / 'IN_TOOL.tab/FAMILY.panel/LookupTableEditor.pushbutton/lookup_table.py'
spec = importlib.util.spec_from_file_location('lookup_table', path)
model = importlib.util.module_from_spec(spec)
spec.loader.exec_module(model)
excel_spec = importlib.util.spec_from_file_location('lookup_excel', path.parent/'lookup_excel.py')
excel = importlib.util.module_from_spec(excel_spec)
excel_spec.loader.exec_module(excel)


class ModelTests(unittest.TestCase):
    def test_alphabet_runs_preserve_mixed_text(self):
        value = 'Рaз-12, Ёёéß ΩØ'
        self.assertEqual(model.alphabet_runs(value), [
            ('cyrillic', 'Р'), ('latin', 'a'), ('cyrillic', 'з'),
            (None, '-12, '), ('cyrillic', 'Ёё'), ('latin', 'éß'),
            (None, ' Ω'), ('latin', 'Ø'),
        ])
        self.assertEqual(model.alphabet_runs('001,5 %'), [(None, '001,5 %')])
        self.assertEqual(model.alphabet_runs(''), [])
        self.assertEqual(model.alphabet_runs('е\u0308a\u0301 ²'), [('cyrillic','е\u0308'), ('latin','a\u0301'), (None,' ²')])

    def test_revit_import_csv_always_has_unicode_signature(self):
        import codecs
        headers = ['', 'Производитель_Запорный клапан##OTHER##', 'ADSK_Наименование##OTHER##']
        rows = [['Описание', 'Текст латиница ABC', 'Клапан Ёж µ Ø é Ω']]
        # Revit 2021.1+ reads Unicode only when the file has a BOM; otherwise uses ANSI.
        previous = model.encode_csv(headers, rows, ',', 'utf-8')
        wrong = previous.decode('cp1251', errors='replace')
        self.assertIn('Рџ', wrong)
        self.assertNotEqual(wrong, previous.decode('utf-8'))
        for encoding, signature in (('utf-8-sig', codecs.BOM_UTF8), ('utf-16', codecs.BOM_UTF16_LE)):
            data = model.encode_revit_csv(headers, rows, ',', encoding)
            self.assertTrue(data.startswith(signature))
            self.assertEqual(model.parse_csv(data)[:2], (headers, rows))
        self.assertTrue(model.encode_revit_csv(headers, rows).startswith(codecs.BOM_UTF8))
        with self.assertRaises(ValueError): model.encode_revit_csv(headers, rows, ',', 'cp1251')

    def test_native_import_format_canonical_first_header_and_strict_ansi(self):
        import codecs
        headers = ['\ufeff', 'Производитель_Запорный клапан##OTHER##']
        rows = [['RLV DN14', 'Русский Ёж']]
        for original in ('\ufeff', 'Описание', ''):
            h = [original, headers[1]]
            previous = model.encode_revit_csv(h, rows)
            if original: self.assertEqual(model.parse_csv(previous)[0][0], original)
            for encoding in model.REVIT_CSV_ENCODINGS:
                data = model.encode_revit_csv(h, rows, ';', encoding, for_import=True)
                self.assertTrue(data.decode(encoding).startswith(';'))
                self.assertEqual(model.parse_csv(data)[:2], (['', h[1]], rows))
        self.assertEqual(model.revit_import_formats(headers, rows, ';'), [
            (';', 'utf-8-sig'), (';', 'utf-16'), (';', 'cp1251'),
            (',', 'utf-8-sig'), (',', 'utf-16'), (',', 'cp1251')])
        self.assertEqual(model.revit_import_formats(headers, rows, ';', '2020'), [
            (';', 'utf-16'), (';', 'cp1251'), (';', 'utf-8-sig'),
            (',', 'utf-16'), (',', 'cp1251'), (',', 'utf-8-sig')])
        self.assertEqual(model.revit_import_formats(headers, rows, ';', '2022'),
                         model.revit_import_formats(headers, rows, ';'))
        non_ansi = [['RLV DN14', 'Ω']]
        self.assertNotIn('cp1251', [enc for _,enc in model.revit_import_formats(headers, non_ansi, ',')])
        self.assertEqual(model.revit_import_formats(headers, [['RLV DN14', 'a;b:c|d']], ','), [
            (',', 'utf-8-sig'), (',', 'utf-16'), (',', 'cp1251')])
        with self.assertRaises(ValueError): model.encode_revit_csv(headers, rows, ',', 'utf-8')

    def test_encoding_mismatch_requires_exact_mojibake_evidence(self):
        original = 'Производитель_Запорный клапан'
        self.assertTrue(model.is_utf8_mojibake(original, original.encode('utf-8').decode('cp1251')))
        self.assertTrue(model.is_utf8_mojibake(original, original.encode('utf-8').decode('cp1252', errors='replace')))
        self.assertFalse(model.is_utf8_mojibake(original, original))
        self.assertFalse(model.is_utf8_mojibake(original, 'Другая строка'))
        self.assertFalse(model.is_utf8_mojibake('Рџ', 'П'))  # never reverse or guess user-provided text

    def test_column_width_samples_include_longest_and_wide_values(self):
        samples = model.column_width_samples([['iiiiiiiiiiiiii', '12'], ['WWWWWWWWW', '123456789012345'], ['abc','0']], 2)
        self.assertIn('iiiiiiiiiiiiii', samples[0])
        self.assertIn('WWWWWWWWW', samples[0])
        self.assertIn('123456789012345', samples[1])
        self.assertEqual(model.column_width_samples([], 2), [[], []])
        self.assertLessEqual(len(model.column_width_samples([['x']*2]*5000,2)[0]),2)

    def test_column_catalog_uses_revit_compatible_units_and_types(self):
        class Id:
            def __init__(self, value): self.TypeId = value
            def __eq__(self, other): return self.TypeId == other.TypeId
        number = Id('number')
        class Spec: Number = number
        class Utils:
            @staticmethod
            def GetAllMeasurableSpecs(): return [number, Id('flow'), Id('mass'), Id('unavailable')]
            @staticmethod
            def GetTypeCatalogStringForSpec(spec): return '' if spec.TypeId == 'unavailable' else spec.TypeId.upper()
            @staticmethod
            def GetValidUnits(spec): return [Id(spec.TypeId+'-unit'), Id('invalid'), Id('empty')]
            @staticmethod
            def IsValidUnit(spec, unit): return unit.TypeId != 'invalid'
            @staticmethod
            def GetTypeCatalogStringForUnit(unit): return '' if unit.TypeId == 'empty' else unit.TypeId.upper()
        class Labels:
            @staticmethod
            def GetLabelForSpec(spec): return spec.TypeId
            @staticmethod
            def GetLabelForUnit(unit): return unit.TypeId
        class DB: SpecTypeId, UnitUtils, LabelUtils = Spec, Utils, Labels
        catalog = model.column_type_catalog(DB)
        self.assertEqual([kind for _, kind, _ in catalog], ['OTHER', 'NUMBER', 'FLOW', 'MASS'])
        self.assertEqual(model.new_column_header('Расход', 'FLOW', 'FLOW-UNIT', catalog), 'Расход##FLOW##FLOW-UNIT')
        self.assertEqual(model.new_column_header('Текст', 'OTHER', '', catalog), 'Текст##OTHER##')
        with self.assertRaises(ValueError): model.new_column_header('X', 'FLOW', 'MASS-UNIT', catalog)
        with self.assertRaises(ValueError): model.new_column_header('X##Y', 'OTHER', '', catalog)

    def test_column_schema_changes_keep_source_data_and_protect_required_columns(self):
        headers = ['', 'A##OTHER##', 'B##NUMBER##GENERAL']
        rows = [['key1', 'A', '001'], ['key2', 'B', '2']]
        added, draft = model.add_column(headers, rows, 'C##OTHER##')
        self.assertEqual((added, draft), (headers + ['C##OTHER##'], [rows[0]+[''], rows[1]+['']]))
        self.assertEqual(model.project_rows(headers, rows, added), [rows[0]+[None], rows[1]+[None]])
        reduced, reduced_rows = model.remove_column(added, draft, 1)
        self.assertEqual((reduced, reduced_rows), (['', headers[2], added[3]], [['key1','001',''], ['key2','2','']]))
        self.assertEqual(model.project_rows(headers, rows, reduced), [['key1','001',None], ['key2','2',None]])
        self.assertEqual((headers, rows), (['', 'A##OTHER##', 'B##NUMBER##GENERAL'], [['key1','A','001'], ['key2','B','2']]))
        with self.assertRaises(ValueError): model.add_column(headers, rows, 'a##NUMBER##GENERAL')
        with self.assertRaises(ValueError): model.remove_column(headers, rows, 0)
        with self.assertRaises(ValueError): model.remove_column(['', 'A##OTHER##'], [['key','A']], 1)

    def test_catalog_types_and_roundtrip(self):
        class Id:
            def __init__(self, value): self.TypeId = value
        empty, number = Id(''), Id('number')
        class Spec:
            Number = number
        class Utils:
            @staticmethod
            def IsValidUnit(spec, unit): return unit.TypeId == 'unit'
            @staticmethod
            def GetTypeCatalogStringForSpec(spec): return spec.TypeId
            @staticmethod
            def GetTypeCatalogStringForUnit(unit): return 'CATALOG UNIT'
        class DB:
            SpecTypeId, UnitUtils = Spec, Utils
        class Header:
            def __init__(self, name, kind): self.Name, self.kind, self.disposed = name, kind, False
            def GetSpecTypeId(self): return Id(self.kind)
            def GetUnitTypeId(self): return Id('unit')
            def Dispose(self): self.disposed = True
        kinds = ['LENGTH'] * 4 + ['HVAC FLOW', 'PIPING FLOW', 'MASS', 'PRESSURE', 'CURRENCY', 'FUTURE TYPE']
        class Table:
            NumberOfColumns, NumberOfRows = 12, 9
            def __init__(self):
                self.headers = [Header('C{}'.format(i), kind) for i, kind in enumerate(kinds)] + [Header('Code', '')]
                self.headers[-1].GetSpecTypeId = lambda: empty
                self.headers[-1].GetUnitTypeId = lambda: empty
                self.disposed = False
            def GetColumnHeader(self, col): return self.headers[col-1]
            def AsValueString(self, row, col):
                return ('description {:03}'.format(row) if col == 0 else ('00{}'.format(row) if col == 11 else '1'))
            def Dispose(self): self.disposed = True
        class Manager:
            def __init__(self): self.table = Table()
            def GetSizeTable(self, name): return self.table
        manager = Manager()
        headers = model._native_schema(manager.table, DB)
        rows = [[manager.table.AsValueString(r, c) for c in range(12)] for r in range(9)]
        rows[0][7] = '1.000'
        csv_data = model.encode_csv(headers, rows)
        parsed_headers, parsed_rows, _, _, _ = model.read_revit_csv(csv_data, manager, 'BVR-R', db=DB)
        self.assertEqual((parsed_headers, parsed_rows), (headers, rows))
        self.assertTrue(manager.table.disposed and all(h.disposed for h in manager.table.headers))
        self.assertEqual(excel.parse_xlsx(excel.encode_xlsx(headers, rows), headers), (headers, rows))
        self.assertTrue(model._equal_cell('M##MASS##KG', '1,000', '1'))
        self.assertFalse(model._equal_cell('M##MASS##KG', '2', '1'))
        self.assertFalse(model._equal_cell('Code##OTHER##', '001', '1'))
        self.assertFalse(model._equal_cell('', '001', '1'))
        rows[0][7] = '2'
        with self.assertRaisesRegex(ValueError, 'Числовое'):
            model.read_revit_csv(model.encode_csv(headers, rows), Manager(), 'BVR-R', db=DB)
        for invalid in ('', 'bad'):
            table = Table()
            if invalid == '': table.headers[0].kind = ''
            else: table.headers[0].GetUnitTypeId = lambda: Id('bad')
            table.headers[0].Name = 'Диаметр'
            with self.assertRaisesRegex(ValueError, 'столбце 2.*spec=.*unit=.*catalog=') as error:
                model._native_schema(table, DB)
            self.assertIn('Диаметр', str(error.exception))
            self.assertIn('unit=' + ('unit' if invalid == '' else 'bad'), str(error.exception))
            if invalid: self.assertIn('spec=LENGTH', str(error.exception))
            self.assertTrue(table.headers[0].disposed)
        with self.assertRaises(ValueError): model.validate_headers(['', 'Bad##MASS\nX##KG'])

    def test_catalog_decimal_partition_and_verification(self):
        class Table:
            NumberOfColumns, NumberOfRows = 3, 1
            def AsValueString(self, row, col): return ['quoted,text', '1', '001'][col]
        headers = ['', 'Flow##PIPING FLOW##UNIT', 'Code##OTHER##']
        self.assertEqual(model._native_row(Table(), 0, headers, ['quoted,text', '1', '000', '001'], ','),
                         ['quoted,text', '1,000', '001'])
        self.assertIsNone(model._native_row(Table(), 0, headers, ['quoted,text', '2', '000', '001'], ','))
        class Ambiguous:
            NumberOfColumns, NumberOfRows = 2, 1
            def AsValueString(self, row, col): return ['1', '0'][col]
        self.assertIsNone(model._native_row(Ambiguous(), 0, ['First##MASS##KG', 'Flow##MASS##KG'], ['1', '0', '0'], ','))
        import tempfile
        class Manager:
            def ExportSizeTable(self, name, filename):
                with open(filename, 'wb') as stream: stream.write(b'export')
                return True
        original = model.read_revit_csv
        try:
            with tempfile.TemporaryDirectory() as temp:
                filename = str(pathlib.Path(temp) / 'verify.csv')
                model.read_revit_csv = lambda *a, **k: (headers, [['quoted,text', '1.000', '001']], ',', 'utf-8', False)
                model.verify_recovered_export(Manager(), 'T', filename, headers, [['quoted,text', '1', '001']])
                model.read_revit_csv = lambda *a, **k: (headers, [['quoted,text', '2', '001']], ',', 'utf-8', False)
                with self.assertRaises(ValueError):
                    model.verify_recovered_export(Manager(), 'T', filename, headers, [['quoted,text', '1', '001']])
                model.read_revit_csv = lambda *a, **k: (['', 'Flow##MASS##UNIT', 'Code##OTHER##'], [['quoted,text', '1', '001']], ',', 'utf-8', False)
                with self.assertRaises(ValueError):
                    model.verify_recovered_export(Manager(), 'T', filename, headers, [['quoted,text', '1', '001']])
        finally:
            model.read_revit_csv = original

    def test_legacy_additional_catalog_types(self):
        class UT: UT_Undefined, UT_Number = 'undefined', 'number'
        class DU: DUT_UNDEFINED = 'undefined'
        class Utils:
            @staticmethod
            def IsValidDisplayUnit(spec, unit): return unit == 'unit'
            @staticmethod
            def GetTypeCatalogString(value): return 'UNIT' if value == 'unit' else value
        class DB: UnitType, DisplayUnitType, UnitUtils = UT, DU, Utils
        class Header:
            Name, DisplayUnitType = 'Value', 'unit'
            def __init__(self, kind): self.UnitType, self.disposed = kind, False
            def Dispose(self): self.disposed = True
        class Table:
            NumberOfColumns = 2
            def __init__(self, kind): self.header = Header(kind)
            def GetColumnHeader(self, col): return self.header
        for kind in ('MASS', 'PIPING FLOW', 'PRESSURE', 'CURRENCY', 'FUTURE TYPE'):
            table = Table(kind)
            self.assertEqual(model._native_schema(table, DB), ['', 'Value##{}##UNIT'.format(kind)])
            self.assertTrue(table.header.disposed)

    def test_native_schema_recovery_and_disposal(self):
        class Id:
            def __init__(self, value): self.TypeId = value
        number, empty, text = Id('number'), Id(''), Id('text')
        class Spec:
            Number = number
            class String: Text = text
        class Utils:
            @staticmethod
            def IsValidUnit(spec, unit): return spec.TypeId == 'length' and unit.TypeId == 'mm'
            @staticmethod
            def GetTypeCatalogStringForSpec(spec): return 'LENGTH'
            @staticmethod
            def GetTypeCatalogStringForUnit(unit): return 'MILLIMETERS'
        class DB:
            SpecTypeId = Spec
            UnitUtils = Utils
        class Header:
            def __init__(self, name, spec, unit): self.Name, self.spec, self.unit, self.disposed = name, spec, unit, False
            def GetSpecTypeId(self): return self.spec
            def GetUnitTypeId(self): return self.unit
            def Dispose(self): self.disposed = True
        class Table:
            NumberOfColumns, NumberOfRows = 3, 1
            def __init__(self): self.headers = [Header('N', number, empty), Header('Text', text, empty)]; self.disposed = False
            def GetColumnHeader(self, col): return self.headers[col-1]
            def AsValueString(self, row, col): return ['1', '1', 'Airvent'][col]
            def Dispose(self): self.disposed = True
        class Manager:
            def __init__(self): self.table = Table()
            def GetSizeTable(self, name): return self.table
        for raw in (b',,ADSK_##OTHER##\n1,1.000000,Airvent\n', b',,\n1,1,Airvent\n', b',N,Text##OTHER##\n1,1,Airvent\n', b',N##NUMBER,Text##OTHER##\n1,1,Airvent\n', b',N##NUMBER##GENERAL,Text##OTHER##\n1,1,Airvent\n'):
            manager = Manager()
            headers, rows, _, _, _ = model.read_revit_csv(raw, manager, 'T', db=DB)
            self.assertEqual(headers, ['', 'N##NUMBER##GENERAL', 'Text##OTHER##'])
            self.assertEqual(rows[0][2], 'Airvent')
            self.assertTrue(manager.table.disposed and all(h.disposed for h in manager.table.headers))
        manager = Manager()
        with self.assertRaises(ValueError):
            model.read_revit_csv(b',N##LENGTH##MM,Text##OTHER##\n1,1,Airvent\n', manager, 'T', db=DB)
        self.assertTrue(manager.table.disposed and all(h.disposed for h in manager.table.headers))
        with self.assertRaises(ValueError): model.parse_csv(b',,\n1,1,Airvent\n')

    def test_legacy_native_schema(self):
        class UnitType:
            UT_Undefined, UT_Number = 'undefined', 'number'
        class DisplayUnitType:
            DUT_UNDEFINED = 'undefined'
        class Utils:
            @staticmethod
            def IsValidDisplayUnit(spec, unit): return (spec, unit) == ('length', 'mm')
            @staticmethod
            def GetTypeCatalogString(value): return {'length': 'LENGTH', 'mm': 'MILLIMETERS'}[value]
        class DB:
            pass
        DB.UnitType, DB.DisplayUnitType, DB.UnitUtils = UnitType, DisplayUnitType, Utils
        class Header:
            def __init__(self, name, spec, unit): self.Name, self.UnitType, self.DisplayUnitType, self.disposed = name, spec, unit, False
            def Dispose(self): self.disposed = True
        class Table:
            NumberOfColumns = 4
            def __init__(self): self.headers = [Header('N', 'number', 'undefined'), Header('L', 'length', 'mm'), Header('T', 'undefined', 'undefined')]
            def GetColumnHeader(self, col): return self.headers[col-1]
        table = Table()
        self.assertEqual(model._native_schema(table, DB), ['', 'N##NUMBER##GENERAL', 'L##LENGTH##MILLIMETERS', 'T##OTHER##'])
        self.assertTrue(all(header.disposed for header in table.headers))
        table.headers[1].DisplayUnitType = 'bad'
        with self.assertRaises(ValueError): model._native_schema(table, DB)
        self.assertTrue(table.headers[1].disposed)

    def test_legacy_lossy_export_recovers_only_from_live_native_schema(self):
        class UnitType:
            UT_Undefined, UT_Number = 'undefined', 'number'
        class DisplayUnitType:
            DUT_UNDEFINED = 'undefined'
        class DB:
            pass
        DB.UnitType, DB.DisplayUnitType, DB.UnitUtils = UnitType, DisplayUnitType, object()
        class Header:
            def __init__(self, name, spec):
                self.Name, self.UnitType = name, spec
                self.DisplayUnitType = 'undefined'
            def Dispose(self): pass
        names = ['\u0410', '\u0411'] + ['ADSK_\u0412{}'.format(i) for i in range(5)]
        native_headers = [''] + [name + '##NUMBER##GENERAL' for name in names[:2]] + [name + '##OTHER##' for name in names[2:]]
        native_rows = [[str(i), '1', '0', '\u041a\u043b\u0430\u043f\u0430\u043d', 'Model {}'.format(i), '000{}'.format(i), '\u0422\u0435\u0441\u0442', 'Type {}'.format(i)] for i in range(20)]
        class Table:
            NumberOfColumns, NumberOfRows = 8, 20
            def GetColumnHeader(self, col): return Header(names[col-1], 'number' if col<=2 else 'undefined')
            def AsValueString(self, row, col): return native_rows[row][col]
            def Dispose(self): pass
        class Manager:
            def GetSizeTable(self, name): return Table()
        lost_rows = [[value.encode('ascii','ignore').decode('ascii') for value in row] for row in native_rows]
        raw = model.encode_csv(['','','']+['ADSK_']*5, lost_rows)
        headers, rows, sep, _, recovered = model.read_revit_csv(raw, Manager(), 'Synthetic', db=DB)
        self.assertTrue(recovered)
        self.assertEqual(headers, native_headers)
        self.assertEqual(rows, native_rows)
        edited = [list(row) for row in rows]
        edited[7][4] = 'Model updated'
        for encoding in model.REVIT_CSV_ENCODINGS:
            written = model.encode_revit_csv(headers, edited, sep, encoding, for_import=True)
            self.assertEqual(model.parse_csv(written)[:2], (native_headers, edited))
        self.assertEqual(sum(a!=b for before, after in zip(rows, edited) for a,b in zip(before, after)),1)

    def test_native_decimal_partition(self):
        class Table:
            NumberOfColumns, NumberOfRows = 2, 1
            def AsValueString(self, row, col): return ['x', '1'][col]
        headers = ['', 'N##NUMBER##GENERAL']
        self.assertEqual(model._native_row(Table(), 0, headers, ['x', '1', '00'], ','), ['x', '1,00'])
        self.assertIsNone(model._native_row(Table(), 0, headers, ['x', '1', '02'], ','))
        class MixedTable:
            NumberOfColumns, NumberOfRows = 3, 1
            def AsValueString(self, row, col): return ['x,y', '1', 'a,b'][col]
        headers = ['', 'N##NUMBER##GENERAL', 'T##OTHER##']
        self.assertEqual(model._native_row(MixedTable(), 0, headers, ['x,y', '1', '00', 'a,b'], ','), ['x,y', '1,00', 'a,b'])
        self.assertEqual(model._native_row(MixedTable(), 0, headers, ['x', 'y', '1', '00', 'a,b'], ','), ['x,y', '1,00', 'a,b'])

    def test_legacy_availability_class_is_generated(self):
        manifest=(path.parent/'bundle.yaml').read_text(encoding='utf8')
        self.assertIn('context: zero-doc', manifest)
        self.assertIn('if not doc:', (path.parent/'script.py').read_text(encoding='utf8'))

    def test_roundtrip_csv(self):
        for encoding in ('utf-8', 'utf-8-sig', 'cp1251'):
            headers = ['Описание', 'Диаметр##LENGTH##MILLIMETERS']
            rows = [['труба; "А"', '1,5'], ['две\nстроки', '2']]
            data = model.encode_csv(headers, rows, ';', encoding)
            self.assertEqual(model.parse_csv(data), (headers, rows, ';', encoding))

    def test_alternate_delimiters_and_header_validation(self):
        for delimiter in ('|', ':'):
            data = model.encode_csv(['Description', 'Size##NUMBER##GENERAL'], [['x', '2']], delimiter)
            self.assertEqual(model.parse_csv(data)[2], delimiter)
        model.validate_headers(['Description', 'Size##NUMBER##GENERAL'])
        with self.assertRaises(ValueError):
            model.validate_headers(['Description', 'Bad'])
        with self.assertRaises(ValueError):
            model.validate_headers(['Description', 'X##NUMBER##GENERAL', 'X##NUMBER##GENERAL'])

    def test_autodesk_standard_header_and_empty_description(self):
        data = b',ND1##length##inches,ND2##length##inches\r\n,1,2\r\n'
        headers, rows, delimiter, encoding = model.parse_csv(data)
        self.assertEqual(headers, ['', 'ND1##length##inches', 'ND2##length##inches'])
        self.assertEqual(rows, [['', '1', '2']])
        model.validate_headers(headers)
        self.assertEqual(model.encode_csv(headers, rows, delimiter, encoding), data)

    def test_unterminated_quoted_field_rejected(self):
        data = b',A##NUMBER##GENERAL,B##NUMBER##GENERAL\r\nbroken,1,"8'
        with self.assertRaises(model.csv.Error):
            model.parse_csv(data)
        headers = ['', 'A##NUMBER##GENERAL']
        rows = [['line one\nline two', '8']]
        self.assertEqual(model.parse_csv(model.encode_csv(headers, rows))[:2], (headers, rows))

    def test_bad_rows_and_names(self):
        with self.assertRaises(ValueError):
            model.parse_csv(b'a,b\r\n1,2,3\r\n')
        for name in ('../bad', 'CON', 'a:b', 'name.'):
            with self.assertRaises(ValueError):
                model.table_name(name)

    def test_blank_lines_and_precise_mismatch(self):
        raw = b',ND##length##inches,V##other##\r\n1,2,x\r\n\r\n3,4,y\r\n\r\n'
        self.assertEqual(model.parse_csv(raw)[1], [['1','2','x'],['3','4','y']])
        with self.assertRaisesRegex(ValueError, 'строка 3.*3 столбцов.*2'):
            model.parse_csv(b',A##NUMBER##GENERAL,B##NUMBER##GENERAL\r\nx,1,2\r\ny,3\r\n')
        self.assertEqual(model.parse_csv(b',A##NUMBER##GENERAL\r\n,\r\n')[1], [['','']])

    def test_schema_beats_sniffer_and_utf16(self):
        raw = ';D##length##millimeters;X##other##\r\n;1,2;"a,b"\r\n;3,4;text\r\n'
        headers, rows, delimiter, encoding = model.parse_csv(raw.encode('utf-16'))
        self.assertEqual((delimiter,encoding), (';','utf-16'))
        self.assertEqual(rows,[['','1,2','a,b'],['','3,4','text']])

    def test_excel_roundtrip_text_and_wide_schema(self):
        headers = [''] + ['C{}##OTHER##'.format(i) for i in range(31)]
        values = ['001', '01/02', '1,25', '1.25', '=2+3', 'труба', 'foo\nbar\r', '_x0041_', '', '  x  ']
        rows = [values+['']*(len(headers)-len(values)), ['']*len(headers)]
        blob = excel.encode_xlsx(headers,rows)
        self.assertEqual(excel.parse_xlsx(blob,headers), (headers,rows))
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            sheet = z.read('xl/worksheets/sheet1.xml')
            self.assertIn(b'inlineStr',sheet)
            self.assertIn(b'AF2',sheet)
            self.assertIn(b'numFmtId="49"',z.read('xl/styles.xml'))
        model.validate_import('Lookup',headers,'Lookup.xlsx',headers)

    def test_excel_shared_strings_and_missing_cells(self):
        headers=['','Size##NUMBER##GENERAL','Note##OTHER##']
        template=excel.encode_xlsx(headers,[['','1','old']])
        output=io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(template)) as src, zipfile.ZipFile(output,'w') as dst:
            for name in src.namelist():
                if name != 'xl/worksheets/sheet1.xml': dst.writestr(name,src.read(name))
            dst.writestr('xl/worksheets/sheet1.xml', ('<worksheet xmlns="'+excel.S+'"><sheetData><row r="1"><c r="B1" t="s"><v>0</v></c><c r="C1" t="s"><v>1</v></c></row><row r="2"><c r="B2"><v>2.5</v></c></row></sheetData></worksheet>').encode())
            dst.writestr('xl/sharedStrings.xml', ('<sst xmlns="'+excel.S+'"><si><t>Size##NUMBER##GENERAL</t></si><si><t>Note##OTHER##</t></si></sst>').encode())
        self.assertEqual(excel.parse_xlsx(output.getvalue(),headers),(headers,[['','2.5','']]))

    def test_excel_reject_extra_columns_and_formula(self):
        headers=['','Value##NUMBER##GENERAL']
        for other in (b'<c r="C2" t="inlineStr"><is><t>unexpected</t></is></c>',b'<c r="B2"><f>1+2</f><v>3</v></c>'):
            source=excel.encode_xlsx(headers,[['','1']])
            result=io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(source)) as src, zipfile.ZipFile(result,'w') as dst:
                for name in src.namelist():
                    data=src.read(name)
                    if name=='xl/worksheets/sheet1.xml':
                        import xml.etree.ElementTree as ET
                        root=ET.fromstring(data)
                        row=root.find(excel.q('sheetData'))[1]
                        element=ET.fromstring(other)
                        for elem in element.iter(): elem.tag=excel.q(elem.tag)
                        row.append(element)
                        data=ET.tostring(root)
                    dst.writestr(name,data)
            with self.assertRaises(ValueError):
                excel.parse_xlsx(result.getvalue(),headers)

    def test_native_recovery_12_columns_19_fields(self):
        headers=['']+['P{}##NUMBER##GENERAL'.format(i) for i in range(10)]+['Note##OTHER##']
        normal=['A']+['1']*10+['ok']
        special=['B']+['1.00']*10+['a,b,c,d,e,f,g,h']
        raw=(','.join(headers)+'\r\n'+(','.join(normal)+'\r\n')*4161+','.join(special)+'\r\n').encode()
        with self.assertRaisesRegex(model.CsvWidthError,'строка 4163.*12 столбцов.*19'):
            model.parse_csv(raw)
        class Table:
            NumberOfColumns=12
            NumberOfRows=4162
            disposed=False
            def AsValueString(self,row,col):
                return (['B']+['1']*10+['a,b,c,d,e,f,g,h'])[col] if row==4161 else normal[col]
            def GetColumnHeader(self,col): return type("Header", (), {"Name": headers[col].split("##")[0]})()
            def Dispose(self): self.disposed=True
        table=Table()
        class Manager:
            def GetSizeTable(self,name): return table
        h,rows,d,e,recovered=model.read_revit_csv(raw,Manager(),'Lookup')
        self.assertTrue(recovered)
        self.assertTrue(table.disposed)
        self.assertEqual((h,rows[-1]),(headers,special))
        self.assertEqual(len(rows),4162)
        self.assertEqual(model.safe_revit_separator(h,rows,d),';')
        self.assertEqual(model.parse_csv(model.encode_csv(h,rows,';',e))[:2],(h,rows))

    def test_recovery_rejects_unconfirmed_join_and_wrong_count(self):
        raw=b',D##NUMBER##GENERAL,T##OTHER##\r\nx,1,a,b\r\n'
        class Table:
            NumberOfColumns=3
            NumberOfRows=1
            def AsValueString(self,row,col): return ['x','1','a,c'][col]
        with self.assertRaises(model.CsvWidthError):
            model.parse_csv(raw,native_table=Table())
        table=Table()
        table.AsValueString=lambda row,col: ['x','1','a,b'][col]
        table.NumberOfRows=2
        with self.assertRaises(model.CsvWidthError):
            model.parse_csv(raw,native_table=table)
        with self.assertRaises(model.CsvWidthError):
            model.parse_csv(raw)

    def test_recovered_verification_detects_changed_values(self):
        import tempfile
        h=['','D##NUMBER##GENERAL','T##OTHER##']
        class Manager:
            rows=[['x','1.00','hello,world']]
            def ExportSizeTable(self,name,path):
                pathlib.Path(path).write_bytes(model.encode_csv(h,self.rows,';'))
                return True
            def GetSizeTable(self,name):
                rows=self.rows
                class Table:
                    NumberOfRows=len(rows)
                    NumberOfColumns=len(h)
                    def GetColumnHeader(self,col): return type("Header", (), {"Name": h[col].split("##")[0]})()
                    def AsValueString(self,row,col): return rows[row][col]
                    def Dispose(self): pass
                return Table()
        manager=Manager()
        with tempfile.TemporaryDirectory() as path:
            filename=str(pathlib.Path(path)/'verify.csv')
            model.verify_recovered_export(manager,'Table',filename,h,[['x','1','hello,world']])
            with self.assertRaises(ValueError):
                model.verify_recovered_export(manager,'Table',filename,h,[['x','1','different']])
            with self.assertRaises(ValueError):
                model.safe_revit_separator(h,[['x','1','a,b;c:d|e']],',')

    def test_value_only_import_ignores_description_label_not_values_or_schema(self):
        import tempfile
        class Id:
            def __init__(self, value): self.TypeId = value
            def __eq__(self, other): return self.TypeId == other.TypeId
        number, empty, text = Id('number'), Id(''), Id('text')
        class Spec:
            Number = number
            class String: Text = text
        class Utils:
            @staticmethod
            def IsValidUnit(spec, unit): return (spec.TypeId, unit.TypeId) in [('length','MILLIMETERS'),('length','INCHES'),('number','PERCENTAGE')]
            @staticmethod
            def GetTypeCatalogStringForSpec(spec): return spec.TypeId.upper()
            @staticmethod
            def GetTypeCatalogStringForUnit(unit): return unit.TypeId
        class DB: SpecTypeId, UnitUtils = Spec, Utils
        headers = ['Описание', 'DN##LENGTH##MILLIMETERS', 'Код##OTHER##', 'ADSK_Наименование##OTHER##',
                   'ADSK_Наименование краткое##OTHER##', 'Размер##NUMBER##GENERAL', 'Процент##NUMBER##GENERAL', 'Примечание##OTHER##']
        source = [['ключ-'+str(i), '20.000000', '00'+str(i), 'Исходное', 'Краткое', '1', '0.5', 'Текст'] for i in range(20)]
        desired = [r[:] for r in source]
        desired[4][3] = 'Новое полное имя'; desired[4][4] = 'Новое краткое'
        class Header:
            def __init__(self, value): self.Name, self.kind, self.unit = value.split('##')
            def GetSpecTypeId(self): return text if self.kind.upper()=='OTHER' else number if self.kind.upper()=='NUMBER' else Id(self.kind.lower())
            def GetUnitTypeId(self): return empty if self.unit in ('','GENERAL') else Id(self.unit.upper())
            def Dispose(self): pass
        class Table:
            def __init__(self, columns, rows): self.columns, self.rows = columns, rows; self.NumberOfColumns, self.NumberOfRows = len(columns), len(rows)
            def GetColumnHeader(self, col): return Header(self.columns[col])
            def AsValueString(self,row,col): return self.rows[row][col]
            def Dispose(self): pass
        class Manager:
            def __init__(self, columns, values): self.columns, self.values = columns, values
            def GetSizeTable(self, name): return Table(self.columns, self.values)
            def ExportSizeTable(self, name, path): pathlib.Path(path).write_bytes(model.encode_csv(self.columns,self.values)); return True
        normalized = [''] + headers[1:]
        canonical_rows = [r[:] for r in desired]
        canonical_rows[4][1] = '20'; canonical_rows[4][5] = '1.000000'; canonical_rows[4][6] = '0.5000'
        with tempfile.TemporaryDirectory() as folder:
            filename = str(pathlib.Path(folder) / 'verify.csv')
            model.verify_recovered_export(Manager(normalized,canonical_rows), 'T', filename, headers, desired, db=DB)
            percent=list(headers); percent[6]='Процент##NUMBER##PERCENTAGE'
            model.verify_recovered_export(Manager(['']+percent[1:],canonical_rows), 'T', filename, percent, desired, db=DB)
            def check(columns, values, pattern):
                with self.assertRaisesRegex(ValueError,pattern): model.verify_recovered_export(Manager(columns,values), 'T', filename, headers, desired, db=DB)
            check(normalized,canonical_rows[:-1],r'строк.*20.*19')
            check(normalized[:-1],[r[:-1] for r in canonical_rows],r'столбцов.*8.*7')
            wrong=list(normalized); wrong[3]='Другое##OTHER##'; check(wrong,canonical_rows,r'имя столбца 4')
            wrong=list(normalized); wrong[1]='DN##LENGTH##INCHES'; check(wrong,canonical_rows,r'единица столбца 2')
            wrong=list(normalized); wrong[3]='ADSK_Наименование##NUMBER##GENERAL'; wrong_numeric=[r[:] for r in canonical_rows]
            for r in wrong_numeric: r[3]='1'
            check(wrong,wrong_numeric,r'тип столбца 4')
            for j in (0,3,4):
                wrong_rows=[r[:] for r in canonical_rows]; wrong_rows[4][j]='ошибка'
                check(normalized,wrong_rows,r'строке 6, столбце '+str(j+1))

    def test_verification_schema_casing_and_corruption(self):
        import tempfile
        from unittest.mock import patch
        expected = ['Description', 'N##NUMBER##GENERAL', 'T##OTHER##']
        rows = [['x', '1', 'text']]
        class Manager:
            def ExportSizeTable(self, name, path):
                pathlib.Path(path).write_bytes(b'export')
                return True
        with tempfile.TemporaryDirectory() as folder:
            filename = str(pathlib.Path(folder) / 'verify.csv')
            def verify(headers):
                with patch.object(model, 'read_revit_csv', return_value=(headers, rows, ',', 'utf-8', False)):
                    model.verify_recovered_export(Manager(), 'T', filename, expected, rows)
            verify(['Description', 'N##number##general', 'T##other##'])
            for headers in (['description', 'N##NUMBER##GENERAL', 'T##OTHER##'],
                            ['Description', 'n##NUMBER##GENERAL', 'T##OTHER##'],
                            ['Description', 'N##LENGTH##GENERAL', 'T##OTHER##'],
                            ['Description', 'N##NUMBER##OTHER', 'T##OTHER##']):
                with self.assertRaises(ValueError): verify(headers)

    def test_native_authority_and_progress(self):
        headers=['Описание','ADSK_Наименование##other##','Размер_А##number##general']
        exported=['Описание','ADSK_##other##','##number##general']
        native_rows=[['описание','Полное_имя', '1']] * 300
        class Table:
            NumberOfRows=len(native_rows)
            NumberOfColumns=3
            disposed=False
            calls=0
            def GetColumnHeader(self,col): return type('Header',(),{'Name': headers[col].split('##')[0]})()
            def AsValueString(self,row,col):
                self.calls+=1
                return native_rows[row][col]
            def Dispose(self): self.disposed=True
        table=Table()
        class Manager:
            def GetSizeTable(self,name): return table
        progress=[]
        result=model.read_revit_csv(model.encode_csv(exported,[['','','1,00']]*300),Manager(),'T',lambda *args: progress.append(args))
        self.assertEqual(result[0],headers)
        self.assertEqual(result[1][0],['описание','Полное_имя','1,00'])
        self.assertTrue(result[4])
        self.assertEqual(table.calls,900)
        self.assertTrue(table.disposed)
        self.assertEqual(len(progress),2)
        with self.assertRaisesRegex(ValueError,'строка 2, столбец 3'):
            model.read_revit_csv(model.encode_csv(exported,[['','','2']]*300),Manager(),'T')
        self.assertTrue(table.disposed)
        with self.assertRaises(ValueError):
            model.read_revit_csv(model.encode_csv(['','bad##invalid##x','##number##general'],[['','','1']]*300),Manager(),'T')
        with self.assertRaises(ValueError):
            model.read_revit_csv(model.encode_csv(exported,[['','','1']]),Manager(),'T')

    def test_verification_detects_native_corruption(self):
        import tempfile
        h=['','Текст##OTHER##']
        class Table:
            NumberOfRows=1
            NumberOfColumns=2
            def GetColumnHeader(self,col): return type('Header',(),{'Name':'Текст'})()
            def AsValueString(self,row,col): return ['', 'corrupt'][col]
            def Dispose(self): pass
        class Manager:
            def GetSizeTable(self,name): return Table()
            def ExportSizeTable(self,name,path):
                pathlib.Path(path).write_bytes(model.encode_csv(h,[['','expected']]))
                return True
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                model.verify_recovered_export(Manager(),'T',str(pathlib.Path(folder)/'v.csv'),h,[['','expected']])

    def test_find_replace_literal_case_whole_and_scope(self):
        rows=[['Труба, труба','ТРУБА'],['Труба','a.b'],['aXb','a.b a.b']]
        hits=model.find_replace_hits(rows,'труба','деталь')
        self.assertEqual(hits,[(0,0,'деталь, деталь',2),(0,1,'деталь',1),(1,0,'деталь',1)])
        self.assertEqual(model.find_replace_hits(rows,'Труба','X',match_case=True),[(0,0,'X, труба',1),(1,0,'X',1)])
        self.assertEqual(model.find_replace_hits(rows,'труба','X',whole_cell=True),[(0,1,'X',1),(1,0,'X',1)])
        self.assertEqual(model.find_replace_hits(rows,'a.b',r'\1',scope={(2,1)}),[(2,1,r'\1 \1',2)])
        self.assertEqual(model.find_replace_hits(rows,'a.b','',whole_cell=True),[(1,1,'',1)])
        self.assertFalse(model.find_replace_hits(rows,'','X'))
        self.assertFalse(model.find_replace_hits(rows,'a.b','X',scope=set()))
        self.assertEqual(model.next_match(hits,(0,0)),hits[1])
        self.assertEqual(model.next_match(hits,(0,0),include_current=True),hits[0])
        self.assertEqual(model.next_match(hits,(1,0)),hits[0])
        self.assertEqual(rows[0][0],'Труба, труба')

    def test_large_lookup_replacement_12481_rows(self):
        rows=[['BWM-{}'.format(i) if i<8320 else 'OTHER-{}'.format(i)]+['123.000000']*11 for i in range(12481)]
        hits=model.find_replace_hits(rows,'BWM','BWM3L')
        self.assertEqual(len(hits),8320)
        self.assertEqual(hits[0],(0,0,'BWM3L-0',1))
        self.assertEqual(hits[-1],(8319,0,'BWM3L-8319',1))
        self.assertEqual(model.find_replace_hits(rows,'BWM','new',scope={(8000,0),(8320,0),(20000,0)}),
                         [(8000,0,'new-8000',1)])
        self.assertEqual(rows[8319][0],'BWM-8319')

    def test_find_replace_only_draft_cells(self):
        rows=[['ABA','a ba'],['aba','aba']]
        hits=model.find_replace_hits(rows,'aba','aba')
        self.assertEqual(hits,[(0,0,'aba',1),(1,0,'aba',1),(1,1,'aba',1)])
        self.assertEqual(model.find_replace_hits(rows,'aba','aba',match_case=True),[(1,0,'aba',1),(1,1,'aba',1)])
        self.assertEqual(model.next_match([],(-1,-1)),None)

    def test_alignment_and_changes(self):
        baseline = [['a'], ['b'], ['b'], ['c']]
        rows = [['a'], ['new'], ['b'], ['c'], ['tail']]
        sources = model.align_rows(baseline, rows)
        self.assertEqual(sources, [0, 1, 2, 3, None])
        self.assertEqual(model.cell_changes(baseline, rows, sources), [[False], [True], [False], [False], [True]])
        rows[1] = ['b']
        self.assertFalse(model.cell_changes(baseline, rows, sources)[1][0])
        self.assertEqual(model.align_rows(baseline, [['a'], ['c']]), [0, 3])

    def test_import_identity_and_schema(self):
        headers = ['', 'ADSK_Наименование##other##']
        model.validate_headers(headers)
        model.validate_import('Таблица', headers, r'C:\dir\ТАБЛИЦА.csv', headers)
        for filename, imported in [('other.csv', headers), ('Таблица.csv', ['', 'changed'])]:
            with self.assertRaises(ValueError):
                model.validate_import('Таблица', headers, filename, imported)
        with self.assertRaises(ValueError):
            model.validate_headers(['', 'D##length##'])

    def test_failed_import_rolls_back_replacement(self):
        class Status:
            Started, Committed, RolledBack = range(3)
        class Manager:
            existing = True
            def HasSizeTable(self, name): return self.existing
            def RemoveSizeTable(self, name): self.existing = False; return True
            def ImportSizeTable(self, doc, path, info): return False
        manager = Manager()
        class Transaction:
            def __init__(self, doc, name): self.status = None
            def Start(self): self.status = Status.Started; return self.status
            def GetStatus(self): return self.status
            def RollBack(self): self.status = Status.RolledBack; manager.existing = True
        class ErrorInfo:
            FamilySizeTableErrorType = 'bad'
            InvalidRowIndex = 0
            InvalidColumnIndex = 0
            InvalidHeaderText = ''
        class Managers:
            @staticmethod
            def GetFamilySizeTableManager(doc, id): return manager
        class DB:
            TransactionStatus = Status
            FamilySizeTableManager = Managers
            FamilySizeTableErrorInfo = ErrorInfo
        DB.Transaction = Transaction
        class Owner: Id = 1
        class Doc: OwnerFamily = Owner()
        with self.assertRaises(Exception):
            model.apply_table(Doc(), DB, 'Table', 'Table.csv')
        self.assertTrue(manager.existing)
        def successful_import(doc,path,info):
            manager.existing=True
            return True
        manager.ImportSizeTable=successful_import
        def verification_failed(imported):
            raise ValueError('Values differ')
        with self.assertRaisesRegex(ValueError,'Values differ'):
            model.apply_table(Doc(),DB,'Table','Table.csv',verification_failed)
        self.assertTrue(manager.existing)


if __name__ == '__main__':
    unittest.main()
