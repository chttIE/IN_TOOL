"""Independent scope guard checks; no Revit process or document is opened."""
import ast
import json
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

from test_grid_coordination_api import NetList, model, TOOL


class Parameter:
    def __init__(self, value, guid='scope-guid', shared=True, storage='String'):
        self.value, self.GUID, self.IsShared, self.StorageType = value, guid, shared, storage
        self.HasValue = value is not None

    def AsString(self):
        return self.value


class Grid:
    def __init__(self, value='selected', guid='scope-guid', present=True):
        self.parameter = Parameter(value, guid) if present else None

    def GetParameters(self, name):
        return [self.parameter] if self.parameter is not None else []

    def get_Parameter(self, guid):
        return self.parameter if self.parameter is not None and guid == self.parameter.GUID else None


class Document:
    def __init__(self, grids=()):
        self.grids, self.links = list(grids), []

    def Equals(self, other):
        return self is other


class Link:
    def __init__(self, document, link_id):
        self.document, self.Id = document, link_id

    def GetLinkDocument(self):
        return self.document


class ScopeGuardTests(unittest.TestCase):
    def setUp(self):
        self.host = Document()
        self.selected = Document([Grid()])
        self.link = Link(self.selected, 5)
        self.host.links.append(self.link)
        self.bound = True
        self.filterable = [10]
        binding = types.SimpleNamespace(Categories=types.SimpleNamespace(Contains=lambda category: self.bound))
        class Iterator:
            Key = types.SimpleNamespace(Id=10)
            Current = binding
            def __init__(self): self.first = True
            def MoveNext(self):
                result, self.first = self.first, False
                return result
        self.host.ParameterBindings = types.SimpleNamespace(ForwardIterator=Iterator)
        self.host.Settings = types.SimpleNamespace(Categories=types.SimpleNamespace(get_Item=lambda cat: cat))
        def collector(document):
            return types.SimpleNamespace(OfClass=lambda cls: document.links,
                                         OfCategory=lambda cat: types.SimpleNamespace(WhereElementIsNotElementType=lambda: document.grids))
        db = types.SimpleNamespace(FilteredElementCollector=collector, ElementId=lambda n: n,
                                   RevitLinkInstance=Link, StorageType=types.SimpleNamespace(String='String'),
                                   BuiltInCategory=types.SimpleNamespace(OST_Grids=-1),
                                   SharedParameterElement=types.SimpleNamespace(Lookup=lambda doc, guid: types.SimpleNamespace(Id=10)),
                                   ParameterFilterUtilities=types.SimpleNamespace(GetFilterableParametersInCommon=lambda doc, cats: self.filterable))
        tree = ast.parse((TOOL / 'script.py').read_text(encoding='utf-8-sig'))
        nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef)]
        self.ns = {'DB': db, 'List': NetList, 'doc': self.host, 'model': model, 'SCOPE_PARAMETER': 'OLP_ШифрМодели'}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(TOOL / 'script.py'), 'exec'), self.ns)
        self.system = mock.patch.dict(sys.modules, {'System': types.SimpleNamespace(Guid=lambda value: value)})
        self.system.start()
        self.addCleanup(self.system.stop)

    def scope(self):
        return self.ns['scope_for_link'](self.link)

    def test_valid_real_shared_scope(self):
        self.assertEqual(self.scope(), (10, 'scope-guid', ['selected']))

    def test_host_overlap_case_insensitive(self):
        self.host.grids.append(Grid('SELECTED'))
        with self.assertRaisesRegex(ValueError, 'основного проекта'): self.scope()

    def test_other_loaded_link_overlap(self):
        self.host.links.append(Link(Document([Grid()]), 6))
        with self.assertRaisesRegex(ValueError, 'другой связи'): self.scope()

    def test_nested_link_in_selected_document_overlap(self):
        self.selected.links.append(Link(Document([Grid()]), 6))
        with self.assertRaisesRegex(ValueError, 'другой связи'): self.scope()

    def test_nested_link_in_other_document_overlap(self):
        other = Document([Grid('other')])
        other.links.append(Link(Document([Grid()]), 7))
        self.host.links.append(Link(other, 6))
        with self.assertRaisesRegex(ValueError, 'другой связи'): self.scope()

    def test_duplicate_selected_instances_root_and_nested(self):
        for nested in (False, True):
            with self.subTest(nested=nested):
                self.host.links = [self.link]
                if nested:
                    other = Document([Grid('other')])
                    other.links.append(Link(self.selected, 7))
                    self.host.links.append(Link(other, 6))
                else:
                    self.host.links.append(Link(self.selected, 6))
                with self.assertRaisesRegex(ValueError, 'Несколько экземпляров'): self.scope()

    def test_unloaded_and_nonoverlapping_other_links(self):
        self.host.links += [Link(None, 6), Link(Document([Grid('other')]), 7)]
        self.assertEqual(self.scope()[2], ['selected'])

    def test_missing_empty_whitespace_or_inconsistent_guid_blocked(self):
        for grids in ([Grid(present=False)], [Grid(None)], [Grid('')], [Grid(' ')],
                      [Grid(), Grid('other', guid='different')], []):
            with self.subTest(grids=grids):
                self.selected.grids = grids
                with self.assertRaises(ValueError): self.scope()

    def test_nonshared_nonstring_unbound_unfilterable_blocked(self):
        param = self.selected.grids[0].parameter
        param.IsShared = False
        with self.assertRaises(ValueError): self.scope()
        param.IsShared, param.StorageType = True, 'Integer'
        with self.assertRaises(ValueError): self.scope()
        param.StorageType, self.bound = 'String', False
        with self.assertRaises(ValueError): self.scope()
        self.bound, self.filterable = True, []
        with self.assertRaises(ValueError): self.scope()


if __name__ == '__main__':
    unittest.main()
