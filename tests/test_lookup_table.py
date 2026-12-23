import importlib.util
import pathlib
import unittest

path = pathlib.Path(__file__).parents[1] / 'IN_TOOL.tab/FAMILY.panel/LookupTableEditor.pushbutton/lookup_table.py'
spec = importlib.util.spec_from_file_location('lookup_table', path)
model = importlib.util.module_from_spec(spec)
spec.loader.exec_module(model)


class ModelTests(unittest.TestCase):
    def test_legacy_availability_class_is_generated(self):
        manifest=(path.parent/'bundle.yaml').read_text(encoding='utf8')
        self.assertIn('context: zero-doc', manifest)
        self.assertIn('if not doc:', (path.parent/'script.py').read_text(encoding='utf8'))

    def test_structured_header_editor(self):
        self.assertEqual(model.compose_header(' Диаметр ','LENGTH','MILLIMETERS'),'Диаметр##LENGTH##MILLIMETERS')
        self.assertEqual(model.compose_header('Описание','','',True),'Описание')
        for args in [('','NUMBER','GENERAL'),('a##b','NUMBER','GENERAL'),('x','BOGUS','GENERAL')]:
            with self.assertRaises(ValueError):model.compose_header(*args)

    def test_existing_lookup_formula(self):
        self.assertEqual(model.parse_lookup_formula('size_lookup("T","D", if(A, 1, 2), Width, Height)'),('T','D','if(A, 1, 2)',['Width','Height']))
        for value in ('A+size_lookup("T","D",0,X)','size_lookup("T","D",0)','size_lookup("T","D",if(A, 0), X'):
            with self.assertRaises(ValueError):model.parse_lookup_formula(value)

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

    def test_quoted_spreadsheet_paste(self):
        self.assertEqual(model.paste([], 2, 0, 0, '"a\tb"\t"two\nlines"'), [['a\tb', 'two\nlines']])

    def test_autodesk_standard_header_and_empty_description(self):
        data = b',ND1##length##inches,ND2##length##inches\r\n,1,2\r\n'
        headers, rows, delimiter, encoding = model.parse_csv(data)
        self.assertEqual(headers, ['', 'ND1##length##inches', 'ND2##length##inches'])
        self.assertEqual(rows, [['', '1', '2']])
        model.validate_headers(headers)
        self.assertEqual(model.encode_csv(headers, rows, delimiter, encoding), data)

    def test_bad_rows_and_names(self):
        with self.assertRaises(ValueError):
            model.parse_csv(b'a,b\r\n1,2,3\r\n')
        for name in ('../bad', 'CON', 'a:b', 'name.'):
            with self.assertRaises(ValueError):
                model.table_name(name)

    def test_paste_adds_rows_and_rejects_overflow(self):
        self.assertEqual(model.paste([['a', 'b']], 2, 0, 0, 'x\ty\nq\tr\n'), [['x', 'y'], ['q', 'r']])
        with self.assertRaises(ValueError):
            model.paste([['a', 'b']], 2, 0, 1, 'x\ty')

    def test_formula(self):
        self.assertEqual(model.formula('Table', 'Result##NUMBER##GENERAL', '0', ['Width', 'Height'], ['Description', 'A', 'B', 'Result##NUMBER##GENERAL']), 'size_lookup("Table", "Result", 0, Width, Height)')
        with self.assertRaises(ValueError):
            model.formula('Table', 'Result', '0', [], ['Description', 'Result'])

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


if __name__ == '__main__':
    unittest.main()
