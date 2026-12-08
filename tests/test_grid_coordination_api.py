"""Rule and transaction checks without opening or editing a Revit document."""
import ast
import importlib.util
import json
from pathlib import Path
import types
import sys
import unittest
from unittest import mock

TOOL = Path(__file__).parents[1] / 'IN_TOOL.tab/COORD.panel/GridCoordination.pushbutton'
spec = importlib.util.spec_from_file_location('grid_model', TOOL / 'model.py')
model = importlib.util.module_from_spec(spec)
spec.loader.exec_module(model)


class NetList(list):
    @classmethod
    def __class_getitem__(cls, unused):
        return cls

    def Add(self, value):
        self.append(value)


class ApiTests(unittest.TestCase):
    def setUp(self):
        tree = ast.parse((TOOL / 'script.py').read_text(encoding='utf-8-sig'))
        nodes = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))]
        self.view = mock.Mock(UniqueId='view', Id=1)
        self.view.IsTemporaryViewPropertiesModeEnabled.return_value = False
        self.view.GetFilters.return_value = []
        self.link = mock.Mock()
        self.link.GetLinkDocument.return_value = object()
        self.doc = mock.Mock()
        self.doc.GetElement.return_value = self.link
        self.trans = mock.Mock()
        self.trans.Commit.return_value = 'Committed'
        self.trans.GetStatus.return_value = 'Started'
        self.created = mock.Mock(Id=44)
        self.factory = mock.Mock()
        self.factory.Create.return_value = self.created
        self.factory.ElementFilterIsAcceptableForParameterFilterElement.return_value = True
        self.db = types.SimpleNamespace(
            ElementId=lambda n: n, RevitLinkInstance=mock.Mock,
            BuiltInCategory=types.SimpleNamespace(OST_Grids=-1),
            FilterRule=object, ElementFilter=object, ParameterFilterElement=self.factory,
            FilteredElementCollector=lambda doc: types.SimpleNamespace(OfClass=lambda cls: []),
            ParameterFilterUtilities=types.SimpleNamespace(GetFilterableParametersInCommon=lambda doc, cats: [10, 20, -10]),
            ParameterFilterRuleFactory=types.SimpleNamespace(CreateEqualsRule=lambda pid, value, *args: ('eq', pid, value)),
            FilterInverseRule=lambda rule: ('not', rule),
            ElementParameterFilter=lambda rule: ('parameter', rule),
            LogicalOrFilter=lambda rules: ('or', list(rules)), LogicalAndFilter=lambda rules: ('and', list(rules)),
            Transaction=lambda *args: self.trans,
            TransactionStatus=types.SimpleNamespace(Committed='Committed', Started='Started'),
            OverrideGraphicSettings=mock.Mock(), Color=lambda *rgb: rgb)
        self.ns = {'DB': self.db, 'UI': types.SimpleNamespace(IExternalEventHandler=object),
                   'List': NetList, 'HashSet': NetList, 'doc': self.doc, 'model': model, 'json': json,
                   'owned_temporary_views': [], 'string_types': (str,), 're': __import__('re'), 'SCOPE_PARAMETER': 'OLP_ШифрМодели'}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(TOOL / 'script.py'), 'exec'), self.ns)
        self.rows = [{'floor': 'K0', 'name': 'A'}, {'floor': 'K1', 'name': 'B'},
                     {'floor': None, 'name': 'C'}, {'floor': '', 'name': 'D'}]
        self.ns.update(collect=lambda: {'data': {'5': self.rows}},
                       scope_for_link=lambda link: (10, 'scope-guid', ['source']),
                       host_parameter=lambda link, col: (20, 'floor-guid') if col == 'floor' else (-10, 'builtin:datum_text'),
                       needs_temporary=lambda view: False, ownership=lambda view: None,
                       read_metadata=lambda item: None, write_metadata=mock.Mock())

    def request(self, **kw):
        request = {'link': '5', 'column': 'floor', 'values': ['K1']}
        request.update(kw)
        self.ns['make_filter'](self.view, request)

    def test_hide_compiles_scope_and_complement_including_blank(self):
        self.request()
        rule = self.factory.Create.call_args.args[3]
        self.assertEqual(rule, ('and', [('parameter', ('eq', 10, 'source')),
                                      ('or', [('parameter', ('eq', 20, '')),
                                              ('parameter', [('not', ('eq', 20, 'k1'))])])]))
        self.view.SetFilterVisibility.assert_called_once_with(44, False)

    def test_blank_and_multiple_values_complement(self):
        self.assertEqual(self.ns['negative'](20, [None, '', 'K1']),
                         ('parameter', [('not', ('eq', 20, '')), ('not', ('eq', 20, 'k1'))]))

    def test_highlight_uses_selected_parameter_and_rolls_back(self):
        self.view.SetFilterVisibility.side_effect = RuntimeError('failure')
        with self.assertRaises(RuntimeError):
            self.request(action='highlight', selected={'floor': ['K1']}, color='#112233')
        rule = self.factory.Create.call_args.args[3]
        self.assertEqual(rule[1][1], ('parameter', ('eq', 20, 'k1')))
        self.trans.RollBack.assert_called_once()

    def test_preflight_failure_has_no_transaction(self):
        self.ns['scope_for_link'] = mock.Mock(side_effect=ValueError('collision'))
        with self.assertRaises(ValueError):
            self.request()
        self.trans.Start.assert_not_called()

    def test_reuse_signature_and_keep_current_attachment(self):
        existing = mock.Mock(Id=44, Name='Owned')
        self.db.FilteredElementCollector = lambda doc: types.SimpleNamespace(OfClass=lambda cls: [existing])
        signature = model.signature('scope-guid', ['source'], [('floor-guid', ['K1'])], True)
        self.ns['read_metadata'] = lambda item: {'signature': signature, 'slot': 'hide:floor'}
        self.view.GetFilters.return_value = [44]
        existing.GetCategories.return_value = [-1]
        self.ns['filter_fingerprint'] = lambda rule: 'same'
        self.request()
        self.factory.Create.assert_not_called()
        self.view.RemoveFilter.assert_not_called()
        self.view.AddFilter.assert_not_called()
        existing.SetElementFilter.assert_not_called()

    def test_changed_definition_is_not_reused(self):
        existing = mock.Mock(Id=44, Name='Owned')
        self.db.FilteredElementCollector = lambda doc: types.SimpleNamespace(OfClass=lambda cls: [existing])
        signature = model.signature('scope-guid', ['source'], [('floor-guid', ['K1'])], True)
        self.ns['read_metadata'] = lambda item: {'signature': signature, 'slot': 'hide:floor'}
        existing.GetCategories.return_value = [-1]
        self.ns['filter_fingerprint'] = mock.Mock(side_effect=['changed', 'expected'])
        self.request()
        self.factory.Create.assert_called_once()
        existing.SetElementFilter.assert_not_called()

    def test_scope_collision_and_duplicate_instances(self):
        tree = ast.parse((TOOL / 'script.py').read_text(encoding='utf-8-sig'))
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'scope_for_link')
        exec(compile(ast.Module(body=[fn], type_ignores=[]), str(TOOL / 'script.py'), 'exec'), self.ns)
        class Document:
            def __init__(self):
                self.grids, self.links = [], []
            def Equals(self, other):
                return self is other
        class Link:
            def __init__(self, linked, id):
                self.linked, self.Id = linked, id
            def GetLinkDocument(self):
                return self.linked
        class Grid:
            def __init__(self, value):
                self.value = value
            def get_Parameter(self, guid):
                return self.value
        host, selected, other = Document(), Document(), Document()
        selected.grids = [Grid('source')]
        link = Link(selected, 1)
        host.links = [link]
        self.ns['doc'] = host
        self.ns['host_parameter'] = lambda link, col: (10, 'guid')
        self.ns['grids'] = lambda document: document.grids
        self.ns['parameter_for_grid'] = lambda grid, col: grid.value
        self.ns['text_value'] = lambda param: param
        self.db.RevitLinkInstance = Link
        self.db.FilteredElementCollector = lambda document: types.SimpleNamespace(OfClass=lambda cls: document.links)
        with mock.patch.dict(sys.modules, {'System': types.SimpleNamespace(Guid=lambda value: value)}):
            self.assertEqual(self.ns['scope_for_link'](link)[2], ['source'])
            selected.grids[0].value = ''
            with self.assertRaises(ValueError):
                self.ns['scope_for_link'](link)
            selected.grids[0].value = 'source'
            host.grids = [Grid('SOURCE')]
            with self.assertRaises(ValueError):
                self.ns['scope_for_link'](link)
            host.grids = []
            host.links.append(Link(selected, 2))
            with self.assertRaises(ValueError):
                self.ns['scope_for_link'](link)
            host.links[-1] = Link(other, 2)
            other.grids = [Grid('source')]
            with self.assertRaises(ValueError):
                self.ns['scope_for_link'](link)
            other.grids = []
            nested = Document()
            nested.grids = [Grid('source')]
            other.links = [Link(nested, 3)]
            with self.assertRaises(ValueError):
                self.ns['scope_for_link'](link)

    def test_legacy_filter_from_another_view_detaches_only_current_view(self):
        legacy = mock.Mock(Id=77, Name='IN_TOOL GridCoordination 12345678-1234-1234-1234-123456789abc-00000001 floor')
        self.db.FilteredElementCollector = lambda doc: types.SimpleNamespace(OfClass=lambda cls: [legacy])
        self.view.GetFilters.return_value = [77]
        self.request()
        self.view.RemoveFilter.assert_called_once_with(77)
        self.assertIn('Этаж', legacy.Name)
        self.ns['write_metadata'].assert_any_call(legacy, 'legacy', '')

    def test_friendly_highlight_names_include_selected_columns(self):
        name = model.friendly_name('highlight', {'building': ['K1'], 'floor': ['1']})
        self.assertIn('Здание K1', name)
        self.assertIn('Этаж 1', name)

    def test_closed_handler_discards_pending_request(self):
        handler = self.ns['RequestHandler']()
        handler.pending = {'action': 'apply'}
        handler.closed = True
        self.ns['make_filter'] = mock.Mock()
        handler.Execute(mock.Mock())
        self.ns['make_filter'].assert_not_called()
        self.assertIsNone(handler.pending)

    def test_user_temporary_mode_is_never_claimed(self):
        self.view.IsTemporaryViewPropertiesModeEnabled.return_value = True
        self.request()
        self.assertFalse(self.ns['owned_temporary_views'][0]['owned'])
        self.view.EnableTemporaryViewPropertiesMode.assert_not_called()

    def test_failed_temporary_enable_rolls_back_without_claim(self):
        self.ns['needs_temporary'] = lambda view: True
        self.view.CanEnableTemporaryViewPropertiesMode.return_value = True
        self.view.EnableTemporaryViewPropertiesMode.return_value = False
        with self.assertRaises(ValueError):
            self.request()
        self.trans.RollBack.assert_called_once()
        self.assertEqual(self.ns['owned_temporary_views'], [])
        self.factory.Create.assert_not_called()

    def test_signature_and_friendly_names(self):
        self.assertEqual(model.signature('GUID', ['B', 'a'], [('P', [None, 'K1'])], True),
                         model.signature('guid', ['a', 'b'], [('p', ['k1', ''])], True))
        name = model.friendly_name('hide:building', ['K1'])
        self.assertIn('Здание K1', name)
        self.assertNotIn('GUID', name)

    def test_restore_failure_preserves_ownership(self):
        entry = {'doc': self.doc, 'view': 'view', 'owned': True}
        self.ns['ownership'] = lambda view: entry
        self.ns['owned_temporary_views'].append(entry)
        self.view.IsTemporaryViewPropertiesModeEnabled.return_value = True
        self.view.EnableTemporaryViewPropertiesMode.return_value = False
        self.db.ElementId = mock.Mock(InvalidElementId=-1)
        with self.assertRaises(ValueError):
            self.ns['restore_view'](self.view)
        self.trans.RollBack.assert_called_once()
        self.assertEqual(self.ns['owned_temporary_views'], [entry])


if __name__ == '__main__':
    unittest.main()
