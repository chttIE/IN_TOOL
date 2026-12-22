import importlib.util
from pathlib import Path
import unittest

path = Path(__file__).resolve().parents[1] / 'IN_TOOL.tab/COORD.panel/PipeDiameterCheck.pushbutton/script.py'
spec = importlib.util.spec_from_file_location('diameter_check', str(path))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class Commands:
    calls = []
    result = object()
    @classmethod
    def LookupCommandId(cls, name):
        cls.calls.append(name)
        return cls.result

class UI:
    def __init__(self, can=True, fail=None): self.can = can; self.fail = fail; self.posted = []
    def CanPostCommand(self, cmd):
        if self.fail == 'can': raise ValueError('can failed')
        return self.can
    def PostCommand(self, cmd):
        if self.fail == 'post': raise ValueError('post failed')
        self.posted.append(cmd)

class Owner:
    def __init__(self, ident, fitting=False): self.Id = ident; self.fitting = fitting
class Connector:
    def __init__(self, owner, kind='End'):
        self.Owner = owner; self.ConnectorType = kind; self.AllRefs = []; self.connected = set()
    @property
    def IsConnected(self): return bool(self.connected)
    def IsConnectedTo(self, other): return other in self.connected

class Tests(unittest.TestCase):
    def setUp(self): Commands.calls = []; Commands.result = object()
    def test_detect(self):
        self.assertTrue(mod.defective((1, 0, 1)))
        self.assertFalse(mod.defective((1, 1, 1)))
        self.assertFalse(mod.defective(None))
    def test_post_once(self):
        ui = UI()
        self.assertTrue(mod.post_reapply(lambda: ui, Commands)[0])
        self.assertEqual(Commands.calls, ['ID_REAPPLY_TYPE'])
        self.assertEqual(ui.posted, [Commands.result])
    def test_unavailable(self):
        Commands.result = None
        self.assertFalse(mod.post_reapply(lambda: UI(), Commands)[0])
        Commands.result = object()
        for ui in (UI(False), UI(fail='can'), UI(fail='post')):
            self.assertFalse(mod.post_reapply(lambda: ui, Commands)[0])
            self.assertEqual(ui.posted, [])
    def test_physical_fitting_selection(self):
        pipe, fitting, logical = Owner(1), Owner(2, True), Owner(3, True)
        c, f, l = Connector(pipe), Connector(fitting), Connector(logical, 'Logical')
        c.AllRefs = [f, l]; c.connected.add(f)
        pipe.ConnectorManager = type('Manager', (), {'Connectors': [c]})()
        self.assertEqual(mod.fitting_ids(pipe, lambda x: x.fitting), [2])
        self.assertEqual(mod.physical_refs(l), [])
    def test_no_transactions(self):
        self.assertNotIn('DB.Transaction', path.read_text(encoding='utf-8'))

    def test_uiapp_resolution_error_is_reported(self):
        def unavailable(): raise ValueError('host unavailable')
        ok, message = mod.post_reapply(unavailable, Commands)
        self.assertFalse(ok)
        self.assertIn('host unavailable', message)
