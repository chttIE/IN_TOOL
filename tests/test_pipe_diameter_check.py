import importlib.util
from pathlib import Path
import unittest

path = Path(__file__).resolve().parents[1] / 'IN_TOOL.tab/COORD.panel/PipeDiameterCheck.pushbutton/script.py'
spec = importlib.util.spec_from_file_location('diameter_check', str(path))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class Status:
    def __init__(self, value): self.value = value
    def ToString(self): return self.value
    def __str__(self): return self.value


class Transaction:
    def __init__(self): self.status = 'New'; self.rolled = False
    def Start(self): self.status = 'Started'; return 'Started'
    def Commit(self): self.status = 'Committed'; return 'Committed'
    def Assimilate(self): self.status = 'Committed'; return 'Committed'
    def GetStatus(self): return Status(self.status)
    def RollBack(self): self.status = 'RolledBack'; self.rolled = True; return 'RolledBack'


class DiameterTests(unittest.TestCase):
    def test_detection(self):
        self.assertTrue(mod.defective((1, 0, 1)))
        self.assertTrue(mod.defective((1, 1, 0)))
        self.assertFalse(mod.defective((0, 0, 0)))
        self.assertFalse(mod.defective(None))
        self.assertFalse(mod.defective((1, 1, 1)))

    def test_failed_verification_rolls_back_group(self):
        group, tx = Transaction(), Transaction()
        self.assertFalse(mod.attempt(group, tx, lambda: None, lambda: False, 'Committed'))
        self.assertTrue(group.rolled)

    def test_mutation_failure_rolls_back_both(self):
        group, tx = Transaction(), Transaction()
        def fail(): raise ValueError()
        self.assertFalse(mod.attempt(group, tx, fail, lambda: True, 'Committed'))
        self.assertTrue(tx.rolled and group.rolled)

    def test_verification_requires_stable_neighborhood_and_positive_diameters(self):
        before = ((1, 10, (0, 0), ((4, 2),), 5), (2, 20, (1, 1), ((2, 4),), None))
        self.assertTrue(mod.verified(before, before, (5, 1, 1)))
        self.assertFalse(mod.verified(before, before, (5, 0, 1)))
        self.assertFalse(mod.verified(before, before[:-1], (5, 1, 1)))
        changed = (before[0], (2, 21, (1, 1), ((2, 4),), None))
        self.assertFalse(mod.verified(before, changed, (5, 1, 1)))

    def test_pending_stops(self):
        class Pending(Transaction):
            def Commit(self): self.status = 'Pending'; return 'Pending'
        with self.assertRaises(mod.FatalTransactionError):
            mod.attempt(Transaction(), Pending(), lambda: None, lambda: True, 'Committed')

    def test_failed_rollback_is_fatal(self):
        class Failed(Transaction):
            def RollBack(self): return 'Error'
        with self.assertRaises(mod.FatalTransactionError):
            mod.attempt(Failed(), Transaction(), lambda: None, lambda: False, 'Committed')

    def test_success_and_failed_commit(self):
        self.assertTrue(mod.attempt(Transaction(), Transaction(), lambda: None, lambda: True, 'Committed'))
        class FailedCommit(Transaction):
            def Commit(self): self.status = 'RolledBack'; return 'RolledBack'
        group = Transaction()
        self.assertFalse(mod.attempt(group, FailedCommit(), lambda: None, lambda: True, 'Committed'))
        self.assertTrue(group.rolled)


    def test_configure_after_start_before_mutate(self):
        events = []
        tx = Transaction()
        def configure(t):
            self.assertEqual(t.status, 'Started')
            events.append('configure')
        self.assertTrue(mod.attempt(Transaction(), tx, lambda: events.append('mutate'), lambda: True, 'Committed', configure))
        self.assertEqual(events, ['configure', 'mutate'])

    def test_failed_start_rolls_back_group(self):
        class FailedStart(Transaction):
            def Start(self): return 'Error'
        group = Transaction()
        self.assertFalse(mod.attempt(group, FailedStart(), lambda: None, lambda: True, 'Committed'))
        self.assertTrue(group.rolled)


class Owner:
    def __init__(self, ident): self.Id = ident; self.connectors = []


class Connector:
    def __init__(self, owner, kind='End'):
        self.Owner = owner; self.ConnectorType = kind; self.AllRefs = []; self.connected = set()
        owner.connectors.append(self)
    @property
    def IsConnected(self): return bool(self.connected)
    def IsConnectedTo(self, other): return other in self.connected


def connect(a, b):
    a.AllRefs.append(b); b.AllRefs.append(a)
    a.connected.add(b); b.connected.add(a)


class PhysicalConnectionTests(unittest.TestCase):
    def test_logical_references_are_never_inspected(self):
        class Logical(Connector):
            @property
            def IsConnected(self): raise AssertionError('logical inspected')
            @property
            def Origin(self): raise AssertionError('logical geometry inspected')
            @property
            def Radius(self): raise AssertionError('logical geometry inspected')
        a, b = Owner(1), Owner(2)
        c, logical = Connector(a), Logical(b, 'Logical')
        c.AllRefs.append(logical)
        self.assertEqual(mod.physical_refs(logical), [])
        self.assertEqual(mod.physical_refs(c), [])
        self.assertEqual(list(mod.neighborhood(a, lambda x: x.connectors, lambda x: x, str)), [1])

    def test_pipe_fitting_pipe_and_direct_pipe(self):
        a, fitting, b, direct = [Owner(i) for i in range(4)]
        connect(Connector(a), Connector(fitting))
        connect(Connector(fitting), Connector(b))
        connect(Connector(a), Connector(direct))
        result = mod.neighborhood(a, lambda x: x.connectors, lambda x: x, str)
        self.assertEqual(set(result), {0, 1, 2, 3})
        logical = Connector(Owner(8), 'Logical')
        a.connectors[0].AllRefs.append(logical)
        self.assertEqual(set(mod.neighborhood(a, lambda x: x.connectors, lambda x: x, str)), set(result))

    def test_unsupported_neighbor_is_identified(self):
        a, b = Owner(1), Owner(2)
        connect(Connector(a), Connector(b))
        def get(element):
            if element.Id == 2: raise ValueError('unsupported')
            return element.connectors
        with self.assertRaisesRegex(ValueError, 'category / name / ID 2'):
            mod.neighborhood(a, get, lambda x: x, lambda e: 'category / name / ID {}'.format(e.Id))
