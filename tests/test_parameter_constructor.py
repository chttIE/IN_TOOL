import importlib.util
import ast
import pathlib
import unittest

PATH = pathlib.Path(__file__).parents[1] / 'IN_TOOL.tab/PARAMETER.panel/ParameterConstructor.pushbutton/model.py'
spec = importlib.util.spec_from_file_location('constructor_model', PATH)
model = importlib.util.module_from_spec(spec)
spec.loader.exec_module(model)


def adapter_functions(*names):
    source = (PATH.parent / 'script.py').read_text(encoding='utf-8-sig')
    tree = ast.parse(source)
    selected = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    namespace = {'unicode': str}
    exec(compile(ast.Module(body=selected, type_ignores=[]), str(PATH), 'exec'), namespace)
    return namespace


def window_methods(*names):
    source = (PATH.parent / 'script.py').read_text(encoding='utf-8-sig')
    tree = ast.parse(source)
    window = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'Window')
    methods = [node for node in window.body if isinstance(node, ast.FunctionDef) and node.name in names]
    cls = ast.ClassDef(name='Controller', bases=[], keywords=[], body=methods, decorator_list=[])
    namespace = {'unicode': str}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[])), str(PATH), 'exec'), namespace)
    return namespace['Controller'], namespace


def value(raw, storage='String', semantic='text'):
    return dict(raw=raw, text=str(raw), storage=storage, semantic=semantic, valid_id=True)


class ConstructorTests(unittest.TestCase):
    def test_auto_lookup_preserves_identity_and_existing_instance(self):
        from types import SimpleNamespace
        instance = SimpleNamespace(Parameters=[SimpleNamespace(key='instance:guid:a', IsReadOnly=True)])
        typ = SimpleNamespace(Parameters=[SimpleNamespace(key='type:guid:a'), SimpleNamespace(key='type:guid:b')])
        ns = adapter_functions('find_param')
        ns['owner'] = lambda e, scope: instance if scope == 'instance' else typ
        ns['param_key'] = lambda param, scope: param.key
        obj, param = ns['find_param'](instance, 'auto:guid:a')
        self.assertIs(obj, instance)
        self.assertTrue(param.IsReadOnly)
        obj, param = ns['find_param'](instance, 'auto:guid:b')
        self.assertIs(obj, typ)
        self.assertEqual(param.key, 'type:guid:b')
        self.assertIsNone(ns['find_param'](instance, 'auto:guid:c')[1])

    def test_legacy_destination_must_be_reselected(self):
        Controller, ns = window_methods('make_plan')
        controller = Controller()
        controller.legacy_target = True
        with self.assertRaisesRegex(ValueError, 'заново'):
            controller.make_plan()

    def test_rename_rejects_collision_without_data_loss(self):
        from types import SimpleNamespace
        Controller, ns = window_methods('rename_strategy')
        controller = Controller()
        controller.editing = False
        ns['forms'] = SimpleNamespace(ask_for_string=lambda **kwargs: 'existing')
        controller.Status = SimpleNamespace(Text='')
        controller.state = {'strategies': {'old': {'parts': [1]}, 'existing': {'parts': [2]}}}
        controller.rename_strategy(SimpleNamespace(DataContext=SimpleNamespace(name='old')), None)
        self.assertEqual(controller.state['strategies'], {'old': {'parts': [1]}, 'existing': {'parts': [2]}})
        self.assertIn('свободное имя', controller.Status.Text)

    def test_auto_source_prefers_filled_instance_and_accepts_zero(self):
        class Parameter:
            HasValue = True
            def __init__(self, storage, raw):
                self.StorageType, self.raw = storage, raw
            def AsString(self): return self.raw
            def AsInteger(self): return self.raw
            def AsValueString(self): return None
        ns = adapter_functions('read')
        ns['semantic'] = lambda p: ('type', 'type')
        parameters = {'instance:guid:a': Parameter('String', '   '), 'type:guid:a': Parameter('String', 'type')}
        ns['find_param'] = lambda e, k: (e, parameters.get(k))
        self.assertEqual(ns['read'](1, 'auto:guid:a')['raw'], 'type')
        parameters['instance:guid:a'] = Parameter('Integer', 0)
        self.assertEqual(ns['read'](1, 'auto:guid:a')['raw'], 0)
        parameters['instance:guid:a'] = Parameter('String', 'instance')
        self.assertEqual(ns['read'](1, 'auto:guid:a')['raw'], 'instance')

    def test_auto_destination_keeps_readonly_and_exact_before(self):
        class Id:
            IntegerValue = 1
        class Obj:
            pass
        class Parameter:
            StorageType = 'String'
            IsReadOnly = True
        element, other, param = Obj(), Obj(), Parameter()
        element.Id = other.Id = Id()
        ns = adapter_functions('destination')
        ns['find_param'] = lambda e, k: (element, param)
        ns['idnum'] = lambda eid: eid.IntegerValue
        ns['semantic'] = lambda p: ('text', 'text')
        calls = []
        ns['read'] = lambda e, k: calls.append(k) or (None if k.startswith('instance:') else value('type'))
        target = ns['destination'](element, 'auto:guid:a')
        self.assertTrue(target['readonly'])
        self.assertIsNone(target['before'])
        self.assertEqual(calls, ['instance:guid:a'])
        ns['find_param'] = lambda e, k: (other, param)
        self.assertTrue(ns['destination'](element, 'auto:guid:a')['is_type'])

    def test_adapter_read_accepts_zero_and_rejects_empty_string(self):
        class Parameter:
            HasValue = True
            def __init__(self, storage, raw):
                self.StorageType, self.raw = storage, raw
            def AsString(self):
                return self.raw
            def AsInteger(self):
                return self.raw
            def AsValueString(self):
                return None
        ns = adapter_functions('read')
        ns['semantic'] = lambda p: ('type', 'type')
        ns['find_param'] = lambda e, k: (e, Parameter('Integer', 0))
        self.assertEqual(ns['read'](1, 'key')['raw'], 0)
        ns['find_param'] = lambda e, k: (e, Parameter('String', ''))
        self.assertIsNone(ns['read'](1, 'key'))
        ns['find_param'] = lambda e, k: (e, Parameter('String', 'Привет'))
        self.assertEqual(ns['read'](1, 'key')['text'], 'Привет')

    def test_direct_and_composition(self):
        parts = [dict(key='a', prefix='', suffix='', separator='')]
        self.assertEqual(model.compose(parts, [value(0, 'Integer', 'number')])['raw'], 0)
        parts[0]['prefix'] = '№ '
        self.assertEqual(model.compose(parts, [value(0)]), '№ 0')
        parts.append(dict(key='b', prefix='(', suffix=')', separator=''))
        parts[0]['separator'] = ' / '
        self.assertEqual(model.compose(parts, [value('А'), value('Б')]), '№ А / (Б)')
        with self.assertRaises(ValueError):
            model.compose(parts, [value('А'), None])

    def test_conversions(self):
        self.assertEqual(model.convert(value(0, 'Integer', 'yesno'), dict(storage='String')), '0')
        self.assertEqual(model.convert(value(1.25, 'Double', 'length'), dict(storage='Double', semantic='length')), 1.25)
        with self.assertRaises(ValueError):
            model.convert(value(1, 'Integer', 'yesno'), dict(storage='Integer', semantic='number'))
        with self.assertRaises(ValueError):
            model.convert('1', dict(storage='Double', semantic='length'))
        invalid = value(5, 'ElementId', 'reference')
        invalid['valid_id'] = False
        with self.assertRaises(ValueError):
            model.convert(invalid, dict(storage='ElementId', semantic='reference'))

    def test_type_owner_conflict_and_missing_block_batch(self):
        parts = [dict(key='a')]
        target = lambda element, key: dict(storage='String', semantic='text', readonly=False, owner_key='type')
        self.assertEqual(len(model.plan([1, 2], parts, 't', lambda e, k: value('same'), target)), 1)
        with self.assertRaises(ValueError):
            model.plan([1, 2], parts, 't', lambda e, k: value(e), target)
        with self.assertRaises(ValueError):
            model.plan([1, 2], parts, 't', lambda e, k: None if e == 2 else value(e), target)
        with self.assertRaises(ValueError):
            model.plan([1], parts, 't', lambda e, k: value(e), lambda e, k: dict(storage='String', readonly=True))

    def test_error_identifies_element(self):
        class ElementId:
            IntegerValue = 42
        class Element:
            Id = ElementId()
            Name = 'Стена'
        with self.assertRaisesRegex(ValueError, 'Стена.*42'):
            model.plan([Element()], [dict(key='a')], 't', lambda e, k: None, lambda e, k: None)


if __name__ == '__main__':
    unittest.main()
