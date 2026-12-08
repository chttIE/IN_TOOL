"""API boundary checks without a Revit process or writes to project documents."""
import ast
import importlib.util
import json
import pathlib
import sys
import types
import unittest
import uuid
from unittest import mock

ROOT = pathlib.Path(__file__).parents[1]
TOOL = ROOT / 'IN_TOOL.tab/COORD.panel/GridCoordination.pushbutton'
spec = importlib.util.spec_from_file_location('grid_api_model', TOOL / 'model.py')
model = importlib.util.module_from_spec(spec)
spec.loader.exec_module(model)


class NetList(list):
    def Add(self, value):
        self.append(value)

    @classmethod
    def __class_getitem__(cls, unused):
        return cls


class Collector:
    def __init__(self, doc):
        self.doc = doc

    def OfClass(self, cls):
        return self.doc.elements.get(cls, [])

    def OfCategory(self, unused):
        return self

    def WhereElementIsNotElementType(self):
        return self.doc.grids


class Link:
    def __init__(self, linked):
        self.linked = linked

    def GetLinkDocument(self):
        return self.linked


class ApiTests(unittest.TestCase):
    def setUp(self):
        tree = ast.parse((TOOL / 'script.py').read_text(encoding='utf-8-sig'))
        definitions = ast.Module(body=[node for node in tree.body
                                      if isinstance(node, (ast.FunctionDef, ast.ClassDef))], type_ignores=[])
        self.pid = 700
        self.existing = mock.Mock(Id=71, Name='IN_TOOL GridCoordination view floor')
        self.view = mock.Mock(Id=1, UniqueId='view', IsTemplate=False, ViewTemplateId=-1)
        self.view.GetFilters.return_value = [71, 999]
        self.view.IsTemporaryViewPropertiesModeEnabled.return_value = False
        self.view.EnableTemporaryViewPropertiesMode.return_value = True
        self.doc = mock.Mock(IsValidObject=True, IsFamilyDocument=False, IsReadOnly=False)
        self.doc.elements = {}
        self.linked = types.SimpleNamespace(grids=[])
        self.link = Link(self.linked)
        self.doc.GetElement.return_value = self.link
        self.trans = mock.Mock()
        self.trans.Commit.return_value = 'Committed'
        self.trans.GetStatus.return_value = 'Started'
        element_id = mock.Mock(side_effect=lambda value: value, InvalidElementId=-1)
        self.db = types.SimpleNamespace(
            ElementId=element_id, RevitLinkInstance=Link, ParameterFilterElement=mock.Mock(), View=object,
            BuiltInParameter=types.SimpleNamespace(DATUM_TEXT=-10, VIS_GRAPHICS_FILTERS=-20),
            BuiltInCategory=types.SimpleNamespace(OST_Grids=-30),
            StorageType=types.SimpleNamespace(String='String'), FilterRule=object, ElementFilter=object,
            FilteredElementCollector=Collector, Transaction=mock.Mock(return_value=self.trans),
            TransactionStatus=types.SimpleNamespace(Committed='Committed', Started='Started'),
            ParameterFilterUtilities=types.SimpleNamespace(GetFilterableParametersInCommon=lambda doc, cats: [700, -10]),
            ParameterFilterRuleFactory=types.SimpleNamespace(
                CreateEqualsRule=lambda pid, value, *args: ('equal', pid, value),
                CreateHasNoValueParameterRule=lambda pid: ('missing', pid)),
            FilterInverseRule=lambda rule: ('inverse', rule),
            ElementParameterFilter=lambda rules: ('and', rules), LogicalOrFilter=lambda rules: ('or', rules),
            OverrideGraphicSettings=mock.Mock(), Color=lambda *rgb: rgb,
            SharedParameterElement=types.SimpleNamespace(Lookup=mock.Mock()))
        self.ns = {'DB': self.db, 'UI': types.SimpleNamespace(IExternalEventHandler=object),
                   'List': NetList, 'model': model, 'doc': self.doc, 'json': json,
                   'output': mock.Mock(), 'external_event': mock.Mock(), 'browser': mock.Mock(),
                   'owned_temporary_views': [], 'string_types': (str,), 'last_view_info': None, 'uuid': uuid}
        exec(compile(definitions, str(TOOL / 'script.py'), 'exec'), self.ns)
        self.rows = [{'name': 'A', 'floor': '1', 'id': '101', 'workset': 'W'},
                     {'name': 'B', 'floor': None, 'id': '102', 'workset': 'Z'},
                     {'name': 'C', 'floor': '', 'id': '103', 'workset': 'W'}]
        self.ns['collect'] = lambda: {'data': {'5': self.rows}}
        self.ns['host_parameter'] = mock.Mock(return_value=self.pid)
        self.ns['find_owned'] = lambda view, col: self.existing if not col.startswith('temp_') else None
        self.temp_filter = mock.Mock(Id=72)
        self.db.ParameterFilterElement.Create.return_value = self.temp_filter

    def apply(self, column='floor', values=None):
        self.ns['make_filter'](self.view, {'column': column, 'link': '5', 'values': values or ['1']})

    def test_repeat_apply_updates_only_owned_and_enables_hiding(self):
        self.apply()
        self.existing.SetElementFilter.assert_called_once()
        self.view.AddFilter.assert_not_called()
        self.view.SetIsFilterEnabled.assert_called_once_with(71, True)
        self.view.SetFilterVisibility.assert_called_once_with(71, False)
        self.trans.Commit.assert_called_once()
        self.db.ParameterFilterElement.Create.assert_not_called()

    def test_write_failure_rolls_back_and_commit_failure_is_not_success(self):
        self.view.SetFilterVisibility.side_effect = RuntimeError('write failure')
        with self.assertRaisesRegex(RuntimeError, 'write failure'):
            self.apply()
        self.trans.RollBack.assert_called_once()
        self.view.SetFilterVisibility.side_effect = None
        self.trans.Commit.return_value = 'RolledBack'
        self.trans.GetStatus.return_value = 'RolledBack'
        with self.assertRaises(ValueError):
            self.apply()

    def test_existing_filter_on_other_view_or_template_is_protected(self):
        other = mock.Mock(Id=2)
        other.GetFilters.return_value = [71]
        self.doc.elements[object] = [self.view, other]
        with self.assertRaises(ValueError):
            self.apply()
        self.db.Transaction.assert_not_called()
        self.existing.SetElementFilter.assert_not_called()

    def test_id_workset_and_missing_values_translate_to_axis_names(self):
        for column, selected, names in [('id', ['102'], ['B']), ('workset', ['W'], ['A', 'C']),
                                         ('floor', [None], ['B'])]:
            self.ns['host_parameter'].reset_mock()
            self.apply(column, selected)
            self.ns['host_parameter'].assert_called_once_with(self.link, 'name')
            combined = self.existing.SetElementFilter.call_args.args[0]
            self.assertEqual(combined[0], 'or')
            rules = combined[1][1][1]
            self.assertCountEqual([item[1][2] for item in rules], names)

    def test_case_collision_and_stale_selection_rejected_before_write(self):
        self.rows.append({'name': 'a', 'floor': 'x', 'id': '104', 'workset': 'X'})
        for column, values in [('name', ['A']), ('id', ['101']), ('floor', ['stale'])]:
            with self.assertRaises(ValueError):
                self.apply(column, values)
        self.db.Transaction.assert_not_called()

    def test_empty_string_stays_distinct_from_missing_snapshot(self):
        self.apply('floor', [''])
        self.ns['host_parameter'].assert_called_once_with(self.link, 'floor')
        combined = self.existing.SetElementFilter.call_args.args[0]
        self.assertEqual(combined, ('and', [('inverse', ('equal', 700, ''))]))

    def test_remove_detaches_only_current_view_owned_filters_and_rollback(self):
        self.doc.elements[self.db.ParameterFilterElement] = [self.existing,
            mock.Mock(Id=72, Name='IN_TOOL GridCoordination other floor'),
            mock.Mock(Id=999, Name='User filter')]
        self.ns['remove_filters'](self.view)
        self.view.RemoveFilter.assert_called_once_with(71)
        self.doc.Delete.assert_not_called()
        self.view.RemoveFilter.side_effect = RuntimeError('write failure')
        with self.assertRaises(RuntimeError):
            self.ns['remove_filters'](self.view)
        self.trans.RollBack.assert_called_once()

    def test_other_document_invalid_document_and_template_control_allowed(self):
        app = types.SimpleNamespace(ActiveUIDocument=types.SimpleNamespace(Document=self.doc, ActiveView=self.view))
        self.doc.Equals.return_value = False
        with self.assertRaises(ValueError):
            self.ns['active_view'](app)
        self.doc.Equals.return_value = True
        self.doc.IsValidObject = False
        with self.assertRaises(ValueError):
            self.ns['active_view'](app)
        self.doc.IsValidObject = True
        self.view.ViewTemplateId = 44
        template = mock.Mock()
        template.GetNonControlledTemplateParameterIds.return_value = []
        self.doc.GetElement.return_value = template
        self.assertIs(self.ns['active_view'](app), self.view)
        template.GetNonControlledTemplateParameterIds.return_value = [-20]
        self.assertIs(self.ns['active_view'](app), self.view)

    def test_templated_apply_owns_mode_only_after_commit_and_restores(self):
        self.view.ViewTemplateId = 44
        template = mock.Mock(Name='Template')
        template.GetNonControlledTemplateParameterIds.return_value = []
        self.doc.GetElement.side_effect = lambda value: template if value == 44 else self.link
        self.doc.Equals.return_value = True
        self.view.CanEnableTemporaryViewPropertiesMode.return_value = True
        self.apply()
        self.view.EnableTemporaryViewPropertiesMode.assert_called_once_with(1)
        self.assertEqual(len(self.ns['owned_temporary_views']), 1)
        self.view.IsTemporaryViewPropertiesModeEnabled.return_value = True
        self.ns['restore_view'](self.view)
        self.view.EnableTemporaryViewPropertiesMode.assert_called_with(-1)
        self.assertEqual(self.ns['owned_temporary_views'], [])

    def test_temporary_failure_and_existing_user_mode(self):
        self.view.ViewTemplateId = 44
        template = mock.Mock()
        template.GetNonControlledTemplateParameterIds.return_value = []
        self.doc.GetElement.side_effect = lambda value: template if value == 44 else self.link
        self.view.CanEnableTemporaryViewPropertiesMode.return_value = True
        self.view.SetFilterVisibility.side_effect = RuntimeError('failure')
        with self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(self.ns['owned_temporary_views'], [])
        self.trans.RollBack.assert_called_once()
        self.view.SetFilterVisibility.side_effect = None
        self.view.EnableTemporaryViewPropertiesMode.reset_mock()
        self.view.IsTemporaryViewPropertiesModeEnabled.return_value = True
        self.apply()
        self.view.EnableTemporaryViewPropertiesMode.assert_not_called()
        with self.assertRaises(ValueError):
            self.ns['restore_view'](self.view)

    def test_restore_failure_and_stale_or_other_document_ownership(self):
        self.doc.Equals.return_value = True
        self.ns['owned_temporary_views'].append({'doc': self.doc, 'view': 'view', 'token': 'abc', 'owned': True})
        self.view.IsTemporaryViewPropertiesModeEnabled.return_value = True
        self.view.EnableTemporaryViewPropertiesMode.side_effect = RuntimeError('failure')
        with self.assertRaises(RuntimeError):
            self.ns['restore_view'](self.view)
        self.assertEqual(len(self.ns['owned_temporary_views']), 1)
        self.trans.RollBack.assert_called_once()
        self.doc.Equals.return_value = False
        self.assertIsNone(self.ns['ownership'](self.view))
        self.doc.Equals.return_value = True
        self.view.IsTemporaryViewPropertiesModeEnabled.return_value = False
        self.ns['view_info'](self.view)
        self.assertEqual(self.ns['owned_temporary_views'], [])

    def test_highlight_matches_and_uses_positive_name_rules_and_color(self):
        self.ns['make_filter'](self.view, {'action': 'highlight', 'link': '5',
                                       'selected': {'workset': ['W'], 'floor': ['1', '']}, 'color': '#12aBef'})
        self.ns['host_parameter'].assert_called_once_with(self.link, 'name')
        rules = self.existing.SetElementFilter.call_args.args[0]
        self.assertEqual(rules[0], 'or')
        self.assertCountEqual([rule[1][2] for rule in rules[1]], ['A', 'C'])
        self.view.SetFilterVisibility.assert_called_once_with(71, True)
        graphics = self.db.OverrideGraphicSettings.return_value
        graphics.SetProjectionLineColor.assert_called_once_with((18, 171, 239))
        graphics.SetCutLineColor.assert_called_once_with((18, 171, 239))
        self.view.SetFilterOverrides.assert_called_once_with(71, graphics)

    def test_invalid_highlight_requests_never_write(self):
        requests = [({'floor': ['1']}, '#xyz000'), ({'floor': '1'}, '#000000'),
                    ({'unknown': ['1']}, '#000000'), ({'floor': ['stale']}, '#000000'),
                    ({'floor': ['1'], 'workset': ['Z']}, '#000000')]
        for selected, color in requests:
            with self.assertRaises(ValueError):
                self.ns['make_filter'](self.view, {'action': 'highlight', 'link': '5', 'selected': selected, 'color': color})
        self.db.Transaction.assert_not_called()

    def test_temporary_filter_isolates_baseline_and_reuses_period(self):
        self.doc.Equals.return_value = True
        self.view.IsTemporaryViewPropertiesModeEnabled.return_value = True
        self.ns['make_filter'](self.view, {'column': 'floor', 'link': '5', 'values': ['1']})
        self.existing.SetElementFilter.assert_not_called()
        self.view.RemoveFilter.assert_called_once_with(71)
        self.view.AddFilter.assert_called_once_with(72)
        created_name = self.db.ParameterFilterElement.Create.call_args.args[1]
        self.assertIn(' temp_', created_name)
        self.assertFalse(self.ns['owned_temporary_views'][0]['owned'])
        token = self.ns['owned_temporary_views'][0]['token']
        self.view.GetFilters.return_value = [72]
        self.ns['find_owned'] = lambda view, col: self.temp_filter if col == 'temp_{}_floor'.format(token) else self.existing
        self.ns['make_filter'](self.view, {'column': 'floor', 'link': '5', 'values': ['1']})
        self.temp_filter.SetElementFilter.assert_called_once()
        self.db.ParameterFilterElement.Create.assert_called_once()
        self.view.EnableTemporaryViewPropertiesMode.assert_not_called()

    def test_highlight_accepts_empty_column_selections(self):
        self.ns['make_filter'](self.view, {'action': 'highlight', 'link': '5',
                                       'selected': {'floor': [], 'name': []}, 'color': '#abcdef'})
        rules = self.existing.SetElementFilter.call_args.args[0]
        self.assertCountEqual([rule[1][2] for rule in rules[1]], ['A', 'B', 'C'])

    def test_enable_temporary_false_rolls_back_before_filter_write(self):
        self.view.ViewTemplateId = 44
        template = mock.Mock()
        template.GetNonControlledTemplateParameterIds.return_value = []
        self.doc.GetElement.side_effect = lambda value: template if value == 44 else self.link
        self.view.CanEnableTemporaryViewPropertiesMode.return_value = True
        self.view.EnableTemporaryViewPropertiesMode.return_value = False
        with self.assertRaises(ValueError):
            self.apply()
        self.trans.RollBack.assert_called_once()
        self.existing.SetElementFilter.assert_not_called()
        self.db.ParameterFilterElement.Create.assert_not_called()
        self.assertEqual(self.ns['owned_temporary_views'], [])

    def test_restore_false_rolls_back_and_keeps_ownership(self):
        self.doc.Equals.return_value = True
        self.ns['owned_temporary_views'].append({'doc': self.doc, 'view': 'view', 'token': 'abc', 'owned': True})
        self.view.IsTemporaryViewPropertiesModeEnabled.return_value = True
        self.view.EnableTemporaryViewPropertiesMode.return_value = False
        with self.assertRaises(ValueError):
            self.ns['restore_view'](self.view)
        self.trans.RollBack.assert_called_once()
        self.trans.Commit.assert_not_called()
        self.assertEqual(len(self.ns['owned_temporary_views']), 1)

    def test_guid_and_binding_are_verified_not_same_parameter_name(self):
        # Restore the actual function replaced by a spy in setup.
        tree = ast.parse((TOOL / 'script.py').read_text(encoding='utf-8-sig'))
        fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'host_parameter')
        exec(compile(ast.Module(body=[fn], type_ignores=[]), str(TOOL / 'script.py'), 'exec'), self.ns)
        param = types.SimpleNamespace(IsShared=True, StorageType='String', GUID='guid-linked')
        self.linked.grids = [mock.Mock()]
        self.ns['grid_parameter'] = lambda grid, col: param
        shared = types.SimpleNamespace(Id=700)
        self.db.SharedParameterElement.Lookup.return_value = shared
        iterator = mock.Mock(Key=types.SimpleNamespace(Id=700))
        iterator.MoveNext.return_value = True
        iterator.Current.Categories.Contains.return_value = True
        self.doc.ParameterBindings.ForwardIterator.return_value = iterator
        with mock.patch.dict(sys.modules, {'System': types.SimpleNamespace(Guid=lambda value: value)}):
            self.assertEqual(self.ns['host_parameter'](self.link, 'name'), -10)  # DATUM_TEXT, never linked IDs.
            self.assertEqual(self.ns['host_parameter'](self.link, 'floor'), 700)
            self.db.SharedParameterElement.Lookup.assert_called_once_with(self.doc, 'guid-linked')
            iterator.Current.Categories.Contains.return_value = False
            with self.assertRaises(ValueError):
                self.ns['host_parameter'](self.link, 'floor')
            self.db.SharedParameterElement.Lookup.return_value = None
            with self.assertRaises(ValueError):
                self.ns['host_parameter'](self.link, 'floor')

    def test_duplicate_parameter_name_is_rejected(self):
        grid = mock.Mock()
        grid.GetParameters.return_value = [object(), object()]
        with self.assertRaises(ValueError):
            self.ns['grid_parameter'](grid, 'floor')

    def test_closed_pending_handler_cannot_apply(self):
        handler = self.ns['RequestHandler']()
        handler.pending = {'action': 'apply'}
        handler.closed = True
        self.ns['make_filter'] = mock.Mock()
        handler.Execute(mock.Mock())
        self.ns['make_filter'].assert_not_called()
        self.assertIsNone(handler.pending)

    def test_callback_queue_validation_and_rejected_raise(self):
        handler = self.ns['RequestHandler']()
        self.ns['handler'] = handler
        self.ns['UI'].ExternalEventRequest = types.SimpleNamespace(Accepted='Accepted')
        self.ns['external_event'].Raise.return_value = 'Denied'
        self.ns['on_message'](None, types.SimpleNamespace(WebMessageAsJson='{"action":"remove"}'))
        self.assertIsNone(handler.pending)
        self.ns['output'].inject_script.assert_called_once()
        self.ns['output'].reset_mock()
        handler.pending = {'action': 'remove'}
        self.ns['on_message'](None, types.SimpleNamespace(WebMessageAsJson='{"action":"apply"}'))
        self.assertEqual(handler.pending, {'action': 'remove'})
        handler.pending = []
        handler.Execute(mock.Mock())
        self.assertIn('window.gridReply', self.ns['output'].inject_script.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
