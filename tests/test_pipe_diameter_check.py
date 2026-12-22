import importlib.util
from pathlib import Path
import unittest

path = Path(__file__).resolve().parents[1] / 'IN_TOOL.tab/OTHER.panel/Tools.pulldown/PipeDiameterCheck.pushbutton/script.py'
spec = importlib.util.spec_from_file_location('diameter_check', str(path))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class Owner:
    def __init__(self, ident, fitting=False): self.Id = ident; self.fitting = fitting
class Connector:
    def __init__(self, owner, kind='End'):
        self.Owner = owner; self.ConnectorType = kind; self.AllRefs = []; self.connected = set()
    @property
    def IsConnected(self): return bool(self.connected)
    def IsConnectedTo(self, other): return other in self.connected

class Tests(unittest.TestCase):
    def test_detect(self):
        self.assertTrue(mod.defective((1, 0, 1)))
        self.assertFalse(mod.defective((1, 1, 1)))
        self.assertFalse(mod.defective(None))
    def test_physical_fitting_selection(self):
        pipe, fitting, logical = Owner(1), Owner(2, True), Owner(3, True)
        c, f, l = Connector(pipe), Connector(fitting), Connector(logical, 'Logical')
        c.AllRefs = [f, l]; c.connected.add(f)
        pipe.ConnectorManager = type('Manager', (), {'Connectors': [c]})()
        self.assertEqual(mod.fitting_ids(pipe, lambda x: x.fitting), [2])
        self.assertEqual(mod.physical_refs(l), [])
    def test_no_transactions(self):
        self.assertNotIn('DB.Transaction', path.read_text(encoding='utf-8'))

    def test_report_group_and_incomplete(self):
        class Output:
            def __init__(self): self.calls = []
            def linkify(self, ids, title=None): self.calls.append((ids, title)); return 'link'
        pipe, fitting, logical, other = Owner(1), Owner(2, True), Owner(3, True), Owner(4)
        c, f, l, o = Connector(pipe), Connector(fitting), Connector(logical, 'Logical'), Connector(other)
        c.AllRefs = [f, f, l, o]; c.connected.update([f, o])
        pipe.ConnectorManager = type('Manager', (), {'Connectors': [c]})()
        output = Output()
        mod.report_link(output, pipe, lambda owner: owner.fitting)
        self.assertEqual(output.calls[0][0], [1, 2])
        c.AllRefs = []
        mod.report_link(output, pipe, lambda owner: owner.fitting)
        self.assertEqual(output.calls[-1][0], [1])
        pipe.ConnectorManager = None
        self.assertIn('только труба', mod.report_link(output, pipe, lambda owner: owner.fitting))
        self.assertEqual(output.calls[-1][0], 1)
