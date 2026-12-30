from collections import OrderedDict
import importlib.util
import pathlib
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).parents[1]
PATH = ROOT / 'IN_TOOL.tab/COORD.panel/WhoDidThat.pushbutton'
spec = importlib.util.spec_from_file_location('who_report', PATH / 'report.py')
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)
source = (PATH / 'script.py').read_text(encoding='utf-8-sig')
source = source[source.index('def id_value'):source.rindex('\nmain()')]
registry = {}
ns = {'envvars': types.SimpleNamespace(get_pyrevit_env_var=registry.get, set_pyrevit_env_var=registry.__setitem__),
      'REGISTRY_KEY': 'inspector', 'UI': types.SimpleNamespace(IExternalEventHandler=object),
      'report': report, 'time': types.SimpleNamespace(time=lambda: 1), 'json': __import__('json')}
exec(compile(source, str(PATH / 'script.py'), 'exec'), ns)
REAL_SELECTION = ns['selection']


class InspectorTests(unittest.TestCase):
    def test_json_is_script_safe(self):
        value = '</script>&\u2028\u2029 Данные · café 😀 \\x41'
        encoded = report.json_for_html({'value': value})
        self.assertTrue(encoded.isascii())
        self.assertNotIn('<', encoded)
        self.assertNotIn('&', encoded)
        self.assertEqual(__import__('json').loads(encoded)['value'], value)

    def test_raw_identity_states_and_large_ids(self):
        st = types.SimpleNamespace(String='String', Integer='Integer', Double='Double', ElementId='ElementId')
        ns['DB'] = types.SimpleNamespace(StorageType=st)
        def parameter(pid, kind, value, has=True):
            p = mock.Mock(Definition=types.SimpleNamespace(Name='Одинаковое'), Id=types.SimpleNamespace(Value=pid),
                          IsShared=False, IsReadOnly=False, StorageType=kind, HasValue=has)
            p.AsString.return_value = value
            p.AsInteger.return_value = value
            p.AsDouble.return_value = value
            p.AsElementId.return_value = types.SimpleNamespace(Value=value)
            p.AsValueString.return_value = 'одинаково'
            return p
        values = [parameter(-1, st.String, ''), parameter(-2, st.String, '', False),
                  parameter(-3, st.Double, 1.0000000000000002), parameter(-4, st.ElementId, 9007199254740993)]
        values.append(parameter(-5, st.Integer, 2))
        values[-1].AsInteger.side_effect = ValueError('bad')
        rows = ns['parameters'](types.SimpleNamespace(Parameters=values), mock.Mock(), 'instance')
        byid = {r['key']: r for r in rows}
        self.assertEqual(byid['instance:id:-1']['state'], 'value')
        self.assertEqual(byid['instance:id:-1']['token'], '')
        self.assertEqual(byid['instance:id:-2']['state'], 'unset')
        self.assertEqual(byid['instance:id:-3']['token'], '1.0000000000000002')
        self.assertEqual(byid['instance:id:-4']['token'], '9007199254740993')
        self.assertEqual(byid['instance:id:-5']['state'], 'error')
        self.assertEqual(ns['parameters'](types.SimpleNamespace(Parameters=values[:1]), mock.Mock(), 'type')[0]['key'], 'type:id:-1')
        values[0].IsShared = True
        values[0].GUID = 'guid-1'
        self.assertEqual(ns['parameters'](types.SimpleNamespace(Parameters=values[:1]), mock.Mock(), 'type')[0]['key'], 'type:guid:guid-1')

    def test_element_id_falls_back_when_referenced_name_unavailable(self):
        st = types.SimpleNamespace(String='String', Integer='Integer', Double='Double', ElementId='ElementId')
        ns['DB'] = types.SimpleNamespace(StorageType=st)
        param = mock.Mock(Definition=types.SimpleNamespace(Name='Ссылка'), Id=types.SimpleNamespace(Value=-1),
                          IsShared=False, IsReadOnly=False, StorageType=st.ElementId, HasValue=True)
        param.AsElementId.return_value = types.SimpleNamespace(Value=9007199254740993)
        param.AsValueString.return_value = None
        target = mock.Mock()
        type(target).Name = mock.PropertyMock(side_effect=RuntimeError('name unavailable'))
        doc = mock.Mock()
        doc.GetElement.return_value = target
        row = ns['parameters'](types.SimpleNamespace(Parameters=[param]), doc, 'instance')[0]
        self.assertEqual(row['state'], 'value')
        self.assertEqual(row['storage'], 'ElementId')
        self.assertEqual(row['token'], '9007199254740993')
        self.assertEqual(row['value'], 'ID 9007199254740993')

    def controller(self):
        c = ns['Controller'].__new__(ns['Controller'])
        c.active, c.pending, c.subscribed, c.failed, c.bootstrapped = True, False, False, False, True
        c.last_check, c.state = 0, report.SelectionState()
        c.auto_refresh, c.pending_auto, c.attempted_signature = False, False, None
        c.force_auto = False
        c.preview_cache = OrderedDict()
        c.preview_doc = None
        c.preview_queue = []
        c.pending_preview = False
        c.init_selection_bridge()
        c.config = mock.Mock()
        ns['script'] = types.SimpleNamespace(save_config=mock.Mock())
        c.event, c.output = mock.Mock(), mock.Mock()
        c.event.Raise.return_value = 'Accepted'
        c.handler = ns['Handler'](c)
        c.browser = c.window = None
        c.uiapp = object()
        c.message_handler, c.closed_handler, c.idling_handler = c.on_message, c.closed, c.idling
        return c

    def test_current_selection_pending_and_late_cleanup(self):
        c = self.controller()
        doc = object()
        ns['selection'] = lambda app: (doc, [], (doc, (2,)))
        original_collect = ns['collect']
        self.addCleanup(lambda: ns.__setitem__('collect', original_collect))
        ns['collect'] = lambda doc, ids: {'elements': []}
        c.state.recorded((doc, (1,)))
        c.request(); c.request()
        self.assertEqual(c.event.Raise.call_count, 1)
        c.handler.Execute(c.uiapp)
        self.assertFalse(c.state.stale((doc, (2,))))
        self.assertTrue(c.state.stale((doc, (3,))))
        event, handler, app = c.event, c.handler, c.uiapp
        c.close()
        registry['inspector'] = object()
        replacement = registry['inspector']
        handler.Execute(app)
        self.assertIs(registry['inspector'], replacement)
        event.Dispose.assert_called_once()
        c.cleanup(); event.Dispose.assert_called_once()
        registry.clear()

    def test_rejects_bad_messages_and_denied_raise(self):
        c = self.controller()
        for message in ('null', '[]', '{', '{"action":"other"}'):
            c.on_message(None, types.SimpleNamespace(TryGetWebMessageAsString=lambda: message))
        c.event.Raise.assert_not_called()
        c.event.Raise.return_value = 'Denied'
        c.on_message(None, types.SimpleNamespace(TryGetWebMessageAsString=lambda: '{"action":"refresh"}'))
        self.assertTrue(c.failed)
        self.assertIn('Denied', c.output.inject_script.call_args[0][0])

    def test_wire_message(self):
        import os
        message = os.environ.get('WHO_WIRE_MESSAGE', '{"action":"refresh"}')
        c = self.controller()
        c.on_message(None, types.SimpleNamespace(TryGetWebMessageAsString=lambda: message))
        c.event.Raise.assert_called_once()
        c.pending = False
        c.on_message(None, types.SimpleNamespace(TryGetWebMessageAsString=lambda: '{"action":"refresh","extra":1}'))
        c.event.Raise.assert_called_once()

    def test_auto_wire_message(self):
        import os
        message = os.environ.get('WHO_AUTO_WIRE_MESSAGE', '{"action":"auto_refresh","enabled":true}')
        c = self.controller()
        c.on_message(None, types.SimpleNamespace(TryGetWebMessageAsString=lambda: message))
        self.assertTrue(c.auto_refresh)
        self.assertTrue(c.force_auto)
        c.event.Raise.assert_not_called()

    def test_auto_refresh_coalescing_failure_and_disable(self):
        c = self.controller()
        doc = object()
        current = [1]
        old_selection, old_collect = ns['selection'], ns['collect']
        self.addCleanup(lambda: ns.update(selection=old_selection, collect=old_collect))
        ns['selection'] = lambda app: (doc, current[:], (doc, tuple(current)))
        ns['collect'] = lambda doc, ids: {'elements': [{'id': str(value)} for value in ids]}
        c.state.recorded((doc, (1,)))
        def message(value):
            c.on_message(None, types.SimpleNamespace(TryGetWebMessageAsString=lambda: value))
        for invalid in ('{"action":"auto_refresh","enabled":1}', '{"action":"auto_refresh","enabled":true,"extra":1}'):
            message(invalid)
        self.assertFalse(c.auto_refresh)
        message('{"action":"auto_refresh","enabled":true}')
        c.idling(None, None)
        self.assertTrue(c.pending_auto)
        current[:] = [2]
        c.idling(None, None)
        c.handler.Execute(c.uiapp)
        self.assertFalse(c.state.stale((doc, (2,))))
        c.last_check = 0
        c.idling(None, None)
        self.assertEqual(c.event.Raise.call_count, 1)
        current[:] = [3]
        c.last_check = 0
        c.idling(None, None)
        self.assertEqual(c.event.Raise.call_count, 2)
        ns['collect'] = mock.Mock(side_effect=ValueError('bad'))
        c.handler.Execute(c.uiapp)
        c.last_check = 0
        c.idling(None, None)
        self.assertEqual(c.event.Raise.call_count, 2)
        current[:] = [4]
        c.last_check = 0
        c.idling(None, None)
        self.assertEqual(c.event.Raise.call_count, 3)
        message('{"action":"auto_refresh","enabled":false}')
        c.handler.Execute(c.uiapp)
        self.assertEqual(ns['collect'].call_count, 1)
        message('{"action":"auto_refresh","enabled":true}')
        c.idling(None, None)
        message('{"action":"refresh"}')
        message('{"action":"auto_refresh","enabled":false}')
        c.handler.Execute(c.uiapp)
        self.assertEqual(ns['collect'].call_count, 2)
        c.close()
        self.assertIsNone(c.attempted_signature)
        self.assertIsNone(c.state.snapshot)

    def native_fixture(self):
        c = self.controller()
        class Id:
            def __init__(self, value):
                self.Value = value
        def element(value, unique=None):
            return types.SimpleNamespace(Id=Id(value), UniqueId=unique or 'unique-' + str(value), IsValidObject=True)
        elements = {1: element(1), 2: element(2), 3: element(3)}
        doc = types.SimpleNamespace(GetElement=lambda value: elements.get(value.Value))
        current = [1, 2]
        uidoc = types.SimpleNamespace(Document=doc, ActiveView=types.SimpleNamespace(Id=Id(50)),
                                      Selection=types.SimpleNamespace(GetElementIds=lambda: [Id(value) for value in current]))
        app = types.SimpleNamespace(ActiveUIDocument=uidoc)
        old = {key: ns.get(key) for key in ('selection', 'collect', 'set_native_selection', 'DB')}
        self.addCleanup(lambda: ns.update(old))
        ns['selection'] = REAL_SELECTION
        ns['DB'] = types.SimpleNamespace(ElementId=Id)
        ns['collect'] = lambda document, ids: {'selectedIds': [str(value.Value) for value in ids],
                                               'rootIds': [str(value.Value) for value in ids],
                                               'elements': [{'id': str(value.Value), '_uniqueId': elements[value.Value].UniqueId} for value in ids]}
        native = mock.Mock(side_effect=lambda target, eid: current.__setitem__(slice(None), [eid.Value]))
        ns['set_native_selection'] = native
        c.uiapp = app
        c.update(app)
        return c, app, uidoc, current, elements, element, native, Id

    def native_message(self, c, payload):
        c.on_message(None, types.SimpleNamespace(TryGetWebMessageAsString=lambda: __import__('json').dumps(payload)))

    def test_native_selection_wire_validation_and_exact_self_suppression(self):
        c, app, uidoc, current, _, _, native, _ = self.native_fixture()
        token = c.snapshot_token
        original = c.state.snapshot
        self.assertEqual(original[1:], ((1, 2), 50))
        self.assertEqual(c.snapshot_targets, {'1':'unique-1', '2':'unique-2'})
        self.assertNotIn('unique-1', c.output.inject_script.call_args[0][0])
        self.assertEqual(ns['selection_id']('9007199254740993'), '9007199254740993')
        for bad in (None, '', '0', '-1', '+2', '02', '١', '9223372036854775808', 2, '9' * 100):
            self.assertIsNone(ns['selection_id'](bad))
        for payload in ({'action':'select_element','snapshotToken':token,'id':2},
                        {'action':'select_element','snapshotToken':'old','id':'2'},
                        {'action':'select_element','snapshotToken':token,'id':'3'},
                        {'action':'select_element','snapshotToken':token,'id':'02'},
                        {'action':'select_element','snapshotToken':token,'id':'2','extra':1}):
            self.native_message(c, payload)
        c.event.Raise.assert_not_called()
        c.auto_refresh = True
        self.native_message(c, {'action':'select_element','snapshotToken':token,'id':'2'})
        native.assert_not_called()  # message callback did not access native selection
        c.event.Raise.assert_called_once()
        c.handler.Execute(app)
        native.assert_called_once()
        self.assertEqual(current, [2])
        self.assertEqual(c.state.snapshot, original)
        self.assertEqual(c.snapshot_token, token)
        self.assertEqual(c.own_selection_signature[1:], ((2,), 50))
        c.last_check = 0
        c.idling(None, None)
        self.assertEqual(c.event.Raise.call_count, 1)
        self.native_message(c, {'action':'auto_refresh','enabled':False})
        self.native_message(c, {'action':'auto_refresh','enabled':True})
        c.last_check = 0
        c.idling(None, None)
        self.assertEqual(c.event.Raise.call_count, 1)
        current[:] = [3]  # manual Revit selection resumes normal auto-refresh
        c.last_check = 0
        c.idling(None, None)
        self.assertEqual(c.event.Raise.call_count, 2)
        self.assertIsNone(c.own_selection_signature)
        c.handler.Execute(app)
        self.assertEqual(c.state.snapshot[1:], ((3,), 50))
        self.assertNotEqual(c.snapshot_token, token)
        self.native_message(c, {'action':'select_element','snapshotToken':token,'id':'2'})
        self.assertEqual(c.event.Raise.call_count, 2)

    def test_native_selection_rechecks_view_document_and_unique_id(self):
        c, app, uidoc, current, elements, element, native, Id = self.native_fixture()
        token = c.snapshot_token
        def queue():
            self.native_message(c, {'action':'select_element','snapshotToken':token,'id':'2'})
            self.assertTrue(c.pending)
        queue()
        uidoc.ActiveView.Id = Id(51)
        c.handler.Execute(app)
        native.assert_not_called()
        uidoc.ActiveView.Id = Id(50)
        original_doc = uidoc.Document
        queue()
        uidoc.Document = types.SimpleNamespace(GetElement=original_doc.GetElement)
        # Document identity in Revit is reference identity; give the test a distinct field.
        uidoc.Document.marker = 'other document'
        c.handler.Execute(app)
        native.assert_not_called()
        uidoc.Document = original_doc
        queue()
        elements[2] = element(2, unique='replacement')
        c.handler.Execute(app)
        native.assert_not_called()
        elements[2] = element(2)
        queue()
        elements[2].IsValidObject = False
        c.handler.Execute(app)
        native.assert_not_called()
        self.assertEqual(current, [1, 2])

    def test_native_selection_manual_snapshot_and_pending_preview(self):
        c, app, uidoc, current, _, _, native, _ = self.native_fixture()
        token = c.snapshot_token
        current[:] = [3]
        c.auto_refresh = True
        self.native_message(c, {'action':'select_element','snapshotToken':token,'id':'1'})
        c.handler.Execute(app)
        native.assert_not_called()  # stale auto-refresh list cannot overwrite a manual selection
        c.auto_refresh = False
        c.pending = c.pending_preview = True
        self.native_message(c, {'action':'select_element','snapshotToken':token,'id':'1'})
        self.assertFalse(c.pending_preview)
        c.handler.Execute(app)
        native.assert_called_once()
        self.assertEqual(current, [1])
        self.assertEqual(c.state.snapshot[1:], ((1, 2), 50))
        c.request()
        c.handler.Execute(app)
        self.assertEqual(c.state.snapshot[1:], ((1,), 50))
        self.assertIsNone(c.own_selection_signature)

    def test_error_survives_idling(self):
        c = self.controller()
        c.show_error('failure')
        count = c.output.inject_script.call_count
        c.idling(None, None)
        self.assertEqual(c.output.inject_script.call_count, count)

    def test_singleton_reuses_native_and_retires_legacy(self):
        c = self.controller()
        c.window = mock.Mock()
        registry['inspector'] = c
        ns['HOST_APP'] = types.SimpleNamespace(uiapp=object())
        original = ns['Controller']
        try:
            ns['main']()
            c.window.Show.assert_called_once()
            c.window.Activate.assert_called_once()
            legacy = types.SimpleNamespace(active=True, window=mock.Mock(), close=mock.Mock())
            registry['inspector'] = legacy
            replacement = self.controller()
            replacement.request = mock.Mock()
            class Factory:
                host_kind = 'pyrevit-output-v1'
                def __new__(cls, uiapp):
                    return replacement
            ns['Controller'] = Factory
            ns['main']()
            legacy.window.Close.assert_called_once()
            legacy.close.assert_called_once()
            self.assertIs(registry['inspector'], replacement)
            replacement.request.assert_called_once()
        finally:
            ns['Controller'] = original
            registry.clear()

    def test_startup_failure_disposes_external_event(self):
        event = mock.Mock()
        old_ui = ns['UI']
        ns['UI'] = types.SimpleNamespace(IExternalEventHandler=object,
                                         ExternalEvent=types.SimpleNamespace(Create=lambda handler: event))
        ns['script'] = types.SimpleNamespace(get_config=lambda: mock.Mock(get_option=lambda *args: True), get_output=mock.Mock(side_effect=RuntimeError('host')))
        try:
            with self.assertRaises(RuntimeError):
                ns['Controller'](object())
            event.Dispose.assert_called_once()
        finally:
            ns['UI'] = old_ui

    def test_auto_setting_persists_and_initializes_ui(self):
        saved = {}
        class Config:
            def get_option(self, key, default):
                return saved.get(key, default)
            def set_option(self, key, value):
                saved[key] = value
        config = Config()
        saves = mock.Mock()
        ns['script'] = types.SimpleNamespace(get_config=lambda: config, save_config=saves)
        old_ui = ns['UI']
        ns['UI'] = types.SimpleNamespace(IExternalEventHandler=object,
                                         ExternalEvent=types.SimpleNamespace(Create=lambda handler: (_ for _ in ()).throw(RuntimeError('stop'))))
        self.addCleanup(lambda: ns.__setitem__('UI', old_ui))
        def fresh():
            c = ns['Controller'].__new__(ns['Controller'])
            with mock.patch.object(ns['Controller'], 'cleanup'):
                with self.assertRaises(RuntimeError):
                    c.__init__(object())
            c.active, c.bootstrapped, c.output = True, False, mock.Mock()
            c.javascript = 'snapshot=__DATA__'
            c.bootstrap({'elements': []})
            self.assertIn('"auto_refresh": {}'.format(str(c.auto_refresh).lower()), c.output.inject_script.call_args[0][0])
            return c
        c = fresh()
        self.assertTrue(c.auto_refresh)
        def toggle(c, value):
            message = __import__('json').dumps({'action': 'auto_refresh', 'enabled': value})
            c.on_message(None, types.SimpleNamespace(TryGetWebMessageAsString=lambda: message))
        toggle(c, False)
        self.assertIs(saved['auto_refresh'], False)
        self.assertEqual(saves.call_count, 1)
        c = fresh()
        self.assertFalse(c.auto_refresh)
        toggle(c, False)
        self.assertEqual(saves.call_count, 1)
        toggle(c, True)
        self.assertIs(saved['auto_refresh'], True)
        self.assertTrue(fresh().auto_refresh)
        self.assertEqual(saves.call_count, 2)
        saved['auto_refresh'] = 'bad'
        self.assertTrue(fresh().auto_refresh)

    def test_shared_nested_elements_deduplicate_and_cache_types(self):
        def eid(value):
            return types.SimpleNamespace(Value=value)
        class Family:
            def __init__(self, value, shared):
                self.Id, self.Name, self.shared = eid(value), 'Family', shared
            def get_Parameter(self, param):
                if self.shared is None:
                    return None
                return types.SimpleNamespace(AsInteger=lambda: self.shared)
        shared, plain, unknown = Family(110, 1), Family(120, 0), Family(130, None)
        shared_type = types.SimpleNamespace(Id=eid(11), Name='Size', Family=shared, Parameters=[])
        plain_type = types.SimpleNamespace(Id=eid(12), Name='Size', Family=plain, Parameters=[])
        unknown_type = types.SimpleNamespace(Id=eid(13), Name='Unknown', Family=unknown, Parameters=[])
        system_type = types.SimpleNamespace(Id=eid(14), Name='Pipe 40', FamilyName='Pipes', Parameters=[])
        class Element:
            def __init__(self, value, kind, children=()):
                self.Id, self.Name, self.Symbol = eid(value), 'Element ' + str(value), kind
                self.Category = types.SimpleNamespace(Id=eid(-200), Name='Category')
                self.Parameters = []
                self.children = [eid(child) for child in children]
            def GetTypeId(self):
                return self.Symbol.Id
        class FamilyInstance(Element):
            def GetSubComponentIds(self):
                return self.children
        elements = {1: FamilyInstance(1, shared_type, (2, 2, 3, 5, 999)), 2: FamilyInstance(2, shared_type, (4,)),
                    3: FamilyInstance(3, plain_type), 4: FamilyInstance(4, shared_type, (1,)),
                    5: FamilyInstance(5, unknown_type), 6: Element(6, system_type),
                    11: shared_type, 12: plain_type, 13: unknown_type, 14: system_type}
        doc = types.SimpleNamespace(IsWorkshared=False, GetElement=lambda value: elements.get(value.Value))
        old_db, old_parameters = ns.get('DB'), ns['parameters']
        ns['DB'] = types.SimpleNamespace(FamilyInstance=FamilyInstance, BuiltInParameter=types.SimpleNamespace(FAMILY_SHARED=1))
        params = mock.Mock(return_value=[])
        ns['parameters'] = params
        try:
            result = ns['collect'](doc, [eid(1), eid(2), eid(6), eid(1)])
        finally:
            ns['DB'], ns['parameters'] = old_db, old_parameters
        rows = {item['id']:item for item in result['elements']}
        self.assertEqual(len(result['elements']), 4)
        self.assertEqual(result['selectedIds'], ['1', '2', '6'])
        self.assertEqual(set(rows), {'1', '2', '4', '6'})
        # Cyclic malformed fixture must still have a forest, not duplicate rows.
        self.assertEqual(sum(len(row['nestedIds']) for row in rows.values()), 2)
        self.assertEqual(len(result['rootIds']), 2)
        self.assertEqual(rows['1']['familyKey'], rows['2']['familyKey'])
        self.assertEqual(rows['6']['familyName'], 'Pipes')
        self.assertEqual(rows['6']['typeName'], 'Pipe 40')
        type_calls = [call for call in params.call_args_list if call.args[-1] == 'type']
        self.assertEqual(len(type_calls), 2)
        self.assertEqual(set(result['typeRows']), {'11', '14'})
        self.assertTrue(all(not row['type'] for row in rows.values()))

    def test_parameter_origin_system_shared_and_invalid_ids(self):
        old_db = ns.get('DB')
        ns['DB'] = types.SimpleNamespace(BuiltInParameter=types.SimpleNamespace(INVALID=-1))
        def param(pid, builtin=None):
            definition = types.SimpleNamespace()
            if builtin is not None:
                definition.BuiltInParameter = builtin
            return types.SimpleNamespace(Id=types.SimpleNamespace(Value=pid), Definition=definition)
        origin = ns['parameter_origin']
        try:
            self.assertEqual(origin(param(103), None, True), 'shared')
            self.assertEqual(origin(param(-100, -100), None, False), 'system')
            self.assertEqual(origin(param(-100), None, False), 'system')
            self.assertEqual(origin(param(-1, -1), None, False), 'other')
            self.assertEqual(origin(param(-100, -1), None, False), 'other')
            self.assertEqual(origin(param(101, -1), None, None), 'other')
        finally:
            ns['DB'] = old_db

    def test_family_origin_requires_explicit_metadata_and_is_family_scoped(self):
        def eid(value):
            return types.SimpleNamespace(Value=value)
        class InternalDefinition:
            def __init__(self, pid, name='Family dimension', builtin=-1):
                self.Id, self.Name, self.BuiltInParameter = eid(pid), name, builtin
        class ParameterElement:
            def __init__(self, pid, name='Family dimension'):
                self.Id = eid(pid)
                self.definition = InternalDefinition(pid, name)
            def GetDefinition(self):
                return self.definition
        class SharedParameterElement(ParameterElement): pass
        class GlobalParameter(ParameterElement): pass
        class UnknownParameter(ParameterElement): pass
        class FamilySymbol:
            def __init__(self, value):
                self.Family = types.SimpleNamespace(Id=eid(value))
        class FamilyInstance:
            def __init__(self, value):
                self.Symbol = FamilySymbol(value)
        class Iterator:
            def __init__(self, definitions): self.definitions = iter(definitions)
            def Reset(self): pass
            def MoveNext(self):
                self.Key = next(self.definitions, None)
                return self.Key is not None
            def Dispose(self): pass
        old_db = ns.get('DB')
        ns['DB'] = types.SimpleNamespace(BuiltInParameter=types.SimpleNamespace(INVALID=-1),
                                        InternalDefinition=InternalDefinition, ParameterElement=ParameterElement,
                                        GlobalParameter=GlobalParameter, SharedParameterElement=SharedParameterElement,
                                        FamilySymbol=FamilySymbol, FamilyInstance=FamilyInstance)
        def param(pid, name='Family dimension', builtin=-1):
            return types.SimpleNamespace(Id=eid(pid), Definition=InternalDefinition(pid, name, builtin))
        origin = ns['parameter_origin']
        local = param(201)
        local.IsShared = False
        mgr = mock.Mock()
        mgr.GetParameters.return_value = [local]
        family_doc = types.SimpleNamespace(IsFamilyDocument=True, FamilyManager=mgr)
        live_name = '#\u0414\u0438\u0430\u043c\u0435\u0442\u0440 \u043f\u043e\u0434\u043a\u043b\u044e\u0447\u0435\u043d\u0438\u044f DN15'
        definitions = {301: ParameterElement(301), 302: SharedParameterElement(302),
                       303: ParameterElement(303, live_name), 304: object(), 305: GlobalParameter(305),
                       306: ParameterElement(306), 307: ParameterElement(307), 308: UnknownParameter(308),
                       309: ParameterElement(309)}
        bindings = types.SimpleNamespace(Contains=lambda definition: definition is definitions[301].definition,
                    ForwardIterator=mock.Mock(side_effect=lambda: Iterator([InternalDefinition(306), InternalDefinition(309, 'conflict')])))
        project = types.SimpleNamespace(IsFamilyDocument=False, GetElement=lambda value: definitions.get(value.Value),
                                        ParameterBindings=bindings)
        try:
            cache = {}
            self.assertEqual(origin(local, family_doc, False, cache), 'family')
            self.assertEqual(origin(param(201, 'Different definition'), family_doc, False, cache), 'other')
            mgr.GetParameters.assert_called_once()
            self.assertEqual(origin(param(201), family_doc, True, cache), 'shared')
            self.assertEqual(origin(param(-100, builtin=-100), family_doc, False, cache), 'system')
            cache = {}
            self.assertEqual(origin(param(401), project, False, cache, owner=FamilyInstance(5)), 'family')
            self.assertEqual(origin(param(401), project, False, cache, owner=FamilySymbol(5)), 'family')
            self.assertEqual(origin(param(401), project, False, cache, owner=object()), 'other')
            self.assertEqual(origin(param(301), project, False, cache, owner=FamilyInstance(5)), 'project')
            self.assertEqual(origin(param(302), project, False, cache, owner=FamilyInstance(5)), 'shared')
            self.assertEqual(origin(param(303, live_name), project, False, cache, owner=FamilyInstance(5)), 'family')
            self.assertEqual(origin(param(303, live_name), project, False, cache, owner=FamilySymbol(5)), 'family')
            self.assertEqual(origin(param(303, live_name), project, False, cache, owner=object()), 'other')
            self.assertEqual(origin(param(303, 'mismatch'), project, False, cache, owner=FamilyInstance(5)), 'other')
            self.assertEqual(origin(param(304), project, False, cache, owner=FamilyInstance(5)), 'other')
            self.assertEqual(origin(param(305), project, False, cache, owner=FamilyInstance(5)), 'other')
            self.assertEqual(origin(param(306), project, False, cache, owner=FamilyInstance(5)), 'project')
            self.assertEqual(origin(param(307), project, False, cache, owner=object()), 'other')
            self.assertEqual(origin(param(308), project, False, cache, owner=FamilyInstance(5)), 'other')
            self.assertEqual(origin(param(309), project, False, cache, owner=FamilyInstance(5)), 'other')
            self.assertEqual(origin(param(-1), project, False, cache, owner=FamilyInstance(5)), 'other')
            self.assertEqual(origin(param(402), project, None, cache, owner=FamilyInstance(5)), 'other')
            bindings.ForwardIterator.assert_called_once()
            # Noncanonical definition wrapper itself may confirm the binding.
            actual = param(303, live_name)
            bindings.Contains = lambda definition: definition is actual.Definition
            self.assertEqual(origin(actual, project, False, {}, owner=FamilyInstance(5)), 'project')
            bindings.Contains = mock.Mock(side_effect=RuntimeError('unknown binding'))
            self.assertEqual(origin(param(403), project, False, {}, owner=FamilySymbol(5)), 'other')
            bindings.Contains = lambda definition: False
            bindings.ForwardIterator = mock.Mock(side_effect=RuntimeError('unknown map'))
            self.assertEqual(origin(param(303, live_name), project, False, {}, owner=FamilySymbol(5)), 'other')
        finally:
            ns['DB'] = old_db

    def test_preview_batches_cache_by_document_and_stop_on_stale_selection(self):
        c = self.controller()
        doc = types.SimpleNamespace(GetElement=lambda value: value)
        signature = (doc, (1,))
        old_selection, old_collect, old_db, old_preview = ns['selection'], ns['collect'], ns.get('DB'), ns['preview_png']
        ns['selection'] = lambda app: (doc, [], signature)
        ns['collect'] = lambda doc, ids: {'elements': [{'id': str(i), 'typeId': str(10 + i % 5)} for i in range(75)]}
        ns['DB'] = types.SimpleNamespace(ElementId=lambda value: value)
        preview = mock.Mock(side_effect=lambda kind: 'data:image/png;base64,AAAA' if kind != 13 else '')
        ns['preview_png'] = preview
        try:
            c.update(c.uiapp)
            self.assertEqual(c.preview_queue, ['10', '11', '12', '13', '14'])
            c.request_previews(); c.handler.Execute(c.uiapp)
            self.assertEqual(preview.call_count, 4)
            c.request_previews(); c.handler.Execute(c.uiapp)
            self.assertEqual(preview.call_count, 5)
            c.update(c.uiapp)
            self.assertEqual(c.preview_queue, [])
            self.assertEqual(preview.call_count, 5)
            c.preview_cache.clear();c.update(c.uiapp)
            signature = (doc, (2,))
            c.load_previews(c.uiapp)
            self.assertEqual(preview.call_count, 5)
            self.assertEqual(c.preview_queue, [])
        finally:
            ns.update(selection=old_selection, collect=old_collect, DB=old_db, preview_png=old_preview)

    def test_no_document_and_empty_selection(self):
        self.assertIn('Нет активного', ns['collect'](None, [])['message'])
        self.assertIn('Выберите', ns['collect'](object(), [])['message'])


if __name__ == '__main__':
    unittest.main()
