import importlib.util
import pathlib
import unittest
import types
from unittest import mock

ROOT = pathlib.Path(__file__).parents[1]
PATH = ROOT / 'IN_TOOL.tab/COORD.panel/WhoDidThat.pushbutton/report.py'
spec = importlib.util.spec_from_file_location('who_report', PATH)
report = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report)


class ContextTests(unittest.TestCase):
    def test_available_in_projects_and_families_without_selection(self):
        lines = (PATH.parent / 'bundle.yaml').read_text(encoding='utf-8').splitlines()
        start = lines.index('context:')
        self.assertEqual(lines[start:start + 4], ['context:', '  any:', '    - doc-project', '    - doc-family'])


class ReportTests(unittest.TestCase):
    def test_empty_and_unavailable(self):
        self.assertIn('Выберите', report.render_properties({'elements': []}))
        html = report.render_authorship({'elements': [{'name': 'Стена', 'id': 42, 'auth_error': 'Нет совместной работы'}]})
        self.assertIn('Нет совместной работы', html)

    def test_multiple_duplicates_and_escaping(self):
        item = {'name': '<Стена & "дом">', 'id': 1, 'category': '<script>', 'instance': [
            {'name': 'Размер', 'value': '<img src=x>', 'readonly': True},
            {'name': 'Размер', 'value': 'два & три', 'readonly': False}], 'type': []}
        html = report.render_properties({'elements': [item, {'id': 2, 'name': 'Ошибка', 'error': '<ошибка>'}]})
        self.assertEqual(html.count('Размер'), 2)
        self.assertIn('&lt;img src=x&gt;', html)
        self.assertIn('&lt;script&gt;', html)
        self.assertIn('&lt;ошибка&gt;', html)
        self.assertIn('только чтение', html)
        self.assertNotIn('<script>', html)
        self.assertIn('ID 2', html)

    def test_authorship_escapes_values(self):
        html = report.render_authorship({'elements': [{'id': 1, 'name': 'Имя', 'auth': {'creator': '<Пётр>', 'owner': 'A&B', 'last': 'C'}}]})
        self.assertIn('&lt;Пётр&gt;', html)
        self.assertIn('A&amp;B', html)
        self.assertIn('центральной модели', html)

    def test_selection_snapshot_detects_document_and_pending_changes(self):
        state = report.SelectionState()
        first_doc, second_doc = object(), object()
        state.recorded((first_doc, (1,)))
        self.assertTrue(state.stale((second_doc, (1,))))
        state.recorded((first_doc, (2,)))  # Selection at execution, not at request.
        self.assertTrue(state.stale((first_doc, (3,))))
        self.assertFalse(state.stale((first_doc, (2,))))


class RuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = (PATH.parent / 'script.py').read_text(encoding='utf-8-sig')
        source = source[source.index('def id_value'):source.rindex("\nmain()")]
        cls.registry = {}
        registry = cls.registry
        envvars = types.SimpleNamespace(get_pyrevit_env_var=registry.get, set_pyrevit_env_var=registry.__setitem__)
        namespace = {'envvars': envvars, 'REGISTRY_KEY': 'inspector', 'UI': types.SimpleNamespace(IExternalEventHandler=object),
                     'forms': types.SimpleNamespace(WPFWindow=object),
                     'report': report, 'sys': types.SimpleNamespace(),
                     'time': types.SimpleNamespace(time=lambda: 1),
                     'Brushes': types.SimpleNamespace(),
                     'BrushConverter': lambda: types.SimpleNamespace(ConvertFromString=lambda color: color)}
        exec(compile(source, str(PATH.parent / 'script.py'), 'exec'), namespace)
        cls.ns = namespace

    def controller(self):
        c = self.ns['Controller'].__new__(self.ns['Controller'])
        c.active, c.pending, c.subscribed, c.last_check = True, False, True, 0
        c.failed = False
        c.handler = self.ns['Handler'](c)
        c.state = report.SelectionState()
        c.uiapp = types.SimpleNamespace(Idling=mock.MagicMock())
        c.event = mock.Mock()
        c.event.Raise.return_value = 'Accepted'
        c.window = types.SimpleNamespace(Status=types.SimpleNamespace(Text=''),
                                         Refresh=types.SimpleNamespace(Content='', Foreground='', Background=''))
        return c

    def test_pending_refresh_uses_execution_selection_then_detects_later_change(self):
        c = self.controller()
        doc = object()
        self.ns['selection'] = lambda uiapp: (doc, [], (doc, (2,)))
        self.ns['collect'] = lambda doc, ids: {'elements': []}
        c.window.AuthBrowser = mock.Mock()
        c.window.PropertiesBrowser = mock.Mock()
        c.state.recorded((doc, (1,)))
        c.request()
        self.assertTrue(c.pending)
        self.ns['Handler'](c).Execute(c.uiapp)
        self.assertFalse(c.pending)
        self.assertFalse(c.state.stale((doc, (2,))))
        self.ns['selection'] = lambda uiapp: (doc, [], (doc, (3,)))
        c.idling(None, None)
        self.assertIn('Обновить', c.window.Status.Text)
        self.assertEqual(c.window.Refresh.Background, '#92400E')

    def test_close_cleans_subscription_once_without_touching_window(self):
        c = self.controller()
        c.pending = True
        event, handler, window, uiapp = c.event, c.handler, c.window, c.uiapp
        c.state.recorded((object(), (1,)))
        c.close()
        self.assertFalse(c.active)
        handler.Execute(uiapp)
        self.assertFalse(c.subscribed)
        event.Dispose.assert_called_once()
        self.assertEqual(window.Status.Text, '')
        self.assertIsNone(c.window)
        self.assertIsNone(c.uiapp)
        self.assertIsNone(c.state.snapshot)
        self.assertIsNone(handler.controller)
        c.cleanup()
        handler.Execute(uiapp)
        event.Dispose.assert_called_once()

    def test_rejected_raise_reports_failure(self):
        c = self.controller()
        c.event.Raise.return_value = 'Denied'
        c.request()
        self.assertFalse(c.pending)
        self.assertIn('Denied', c.window.Status.Text)


    def test_initial_update_error_keeps_window_usable(self):
        event = mock.Mock()
        self.ns['UI'].ExternalEvent = types.SimpleNamespace(Create=lambda handler: event)
        uiapp = types.SimpleNamespace(Idling=mock.MagicMock())
        window = types.SimpleNamespace(Status=types.SimpleNamespace(Text=''),
                                       Refresh=types.SimpleNamespace(Content='', Background=''))
        self.ns['Inspector'] = lambda controller: window
        with mock.patch.object(self.ns['Controller'], 'update', side_effect=ValueError('bad')):
            c = self.ns['Controller'](uiapp)
        self.assertTrue(c.active)
        self.assertTrue(c.subscribed)
        self.assertIn('bad', window.Status.Text)
        c.cleanup()
        event.Dispose.assert_called_once()

    def test_refresh_error_survives_idling_until_success(self):
        c = self.controller()
        c.state.recorded((None, ()))
        c.update = mock.Mock(side_effect=ValueError('failure'))
        self.ns['Handler'](c).Execute(c.uiapp)
        message = c.window.Status.Text
        self.assertIn('failure', message)
        self.assertEqual(c.window.Refresh.Background, '#92400E')
        c.idling(None, None)
        self.assertEqual(c.window.Status.Text, message)
        del c.update
        self.ns['selection'] = lambda uiapp: (None, [], (None, ()))
        self.ns['collect'] = lambda doc, ids: {'elements': []}
        c.window.AuthBrowser = mock.Mock()
        c.window.PropertiesBrowser = mock.Mock()
        c.update(c.uiapp)
        self.assertFalse(c.failed)



    def test_engines_share_singleton_and_old_close_preserves_reopened_window(self):
        first = self.controller()
        first.window.Show = mock.Mock()
        first.window.Activate = mock.Mock()
        self.registry['inspector'] = first
        second_engine = dict(self.ns)
        second_engine['sys'] = types.SimpleNamespace()
        second_engine['HOST_APP'] = types.SimpleNamespace(uiapp=object())
        second_engine['Controller'] = mock.Mock(side_effect=AssertionError('duplicate window'))
        exec(compile('def launch():\n' + '\n'.join('    ' + line for line in
             (PATH.parent / 'script.py').read_text(encoding='utf-8').split('def main():\n', 1)[1].rsplit('\nmain()', 1)[0].splitlines()), '<second engine>', 'exec'), second_engine)
        second_engine['launch']()
        first.window.Show.assert_called_once()
        first.window.Activate.assert_called_once()
        second_engine['Controller'].assert_not_called()
        first.close()
        replacement = self.controller()
        self.registry['inspector'] = replacement
        old_handler, old_uiapp = first.handler, first.uiapp
        old_handler.Execute(old_uiapp)
        self.assertIs(self.registry['inspector'], replacement)
        self.registry.clear()

    def test_show_failure_releases_singleton_and_resources(self):
        c = self.controller()
        c.window.show = mock.Mock(side_effect=RuntimeError('show failed'))
        event = c.event
        self.ns['HOST_APP'] = types.SimpleNamespace(uiapp=c.uiapp)
        controller_type = self.ns['Controller']
        self.ns['Controller'] = lambda uiapp: c
        try:
            with self.assertRaises(RuntimeError):
                self.ns['main']()
        finally:
            self.ns['Controller'] = controller_type
        self.assertIsNone(self.registry.get('inspector'))
        self.assertIsNone(c.window)
        self.assertFalse(c.subscribed)
        event.Dispose.assert_called_once()

    def test_collector_formatted_and_fallback_values_and_errors(self):
        storage = types.SimpleNamespace(String=1, Integer=2, Double=3, ElementId=4)
        self.ns['DB'] = types.SimpleNamespace(StorageType=storage)
        def param(name, kind, formatted, raw, readonly=False):
            p = mock.Mock(Definition=types.SimpleNamespace(Name=name), StorageType=kind, IsReadOnly=readonly)
            p.AsValueString.return_value = formatted
            p.AsInteger.return_value = raw
            p.AsDouble.return_value = raw
            return p
        formatted = param('Размер', storage.Double, '12,5 мм', 12.5)
        zero = param('Размер', storage.Integer, None, 0)
        failing = param('Ошибка', storage.Integer, None, 0)
        failing.AsValueString.side_effect = ValueError('нет формата')
        failing.AsInteger.side_effect = ValueError('ошибка чтения')
        rows = self.ns['parameters'](types.SimpleNamespace(Parameters=[formatted, zero, failing]), object())
        self.assertEqual([x['name'] for x in rows].count('Размер'), 2)
        self.assertIn('12,5 мм', [x['value'] for x in rows])
        self.assertIn('0', [x['value'] for x in rows])
        self.assertIn('ошибка чтения', rows[0]['value'])


if __name__ == '__main__':
    unittest.main()
