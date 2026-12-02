# -*- coding: utf-8 -*-
import importlib.util
import pathlib
import unittest

path = pathlib.Path(__file__).parents[1] / 'IN_TOOL.tab/COORD.panel/FillFloor.pushbutton/script.py'
spec = importlib.util.spec_from_file_location('fill_floor', str(path))
command = importlib.util.module_from_spec(spec)
spec.loader.exec_module(command)


class Parameter:
    IsReadOnly = False
    StorageType = 'string'
    def __init__(self, value, has_value=True):
        self.value, self.HasValue, self.set_calls = value, has_value, 0
    def AsString(self): return self.value
    def AsInteger(self): return self.value
    def AsDouble(self): return self.value
    def Set(self, value):
        self.value, self.HasValue = value, True
        self.set_calls += 1
        return True


class Level:
    def __init__(self, name, parameters): self.Name, self.parameters = name, parameters
    def GetParameters(self, name): return self.parameters


class Transaction:
    fail_commit = False
    def __init__(self, doc, name): self.status = None
    def Start(self): self.status = 'started'; return self.status
    def Commit(self):
        if self.fail_commit: raise RuntimeError('commit failed')
        self.status = 'committed'; return self.status
    def GetStatus(self): return self.status
    def RollBack(self): self.status = 'rolled back'


class Collector:
    def __init__(self, doc): self.doc = doc
    def OfClass(self, cls): return self
    def ToElements(self): return self.doc


class DB:
    FilteredElementCollector = Collector
    Transaction = Transaction
    Level = Level
    class TransactionStatus:
        Started = 'started'
        Committed = 'committed'
    class StorageType:
        String = 'string'
        Integer = 'integer'
        Double = 'double'


class Tests(unittest.TestCase):
    def test_parser(self):
        for name, result in [('01 Этаж_0.000_К1', 1), ('02 Этаж_+6.105_К1', 2),
                             ('-01_этаж', -1), ('К1_02 Этаж', None), ('02 Этажность', None),
                             ('Кровля_+6.105_К1', None)]:
            self.assertEqual(command.floor_number(name), result)

    def test_writes_and_skips(self):
        change, same = Parameter('old'), Parameter('2')
        updated, unchanged, skipped = command.fill_levels([
            Level('01 Этаж_0', [change]), Level('02 Этаж_0', [same]),
            Level('03 Этаж', []), Level('04 Этаж', [Parameter('a'), Parameter('b')]),
            Level('Кровля', [Parameter('x')])], DB)
        self.assertEqual(change.value, '1')
        self.assertEqual((len(updated), len(unchanged), len(skipped)), (1, 1, 3))

    def test_unset_integer_zero_is_written(self):
        unset, assigned = Parameter(0, False), Parameter(0, True)
        unset.StorageType = assigned.StorageType = 'integer'
        updated, unchanged, skipped = command.fill_levels([
            Level('00 Этаж', [unset]), Level('0 Этаж', [assigned])], DB)
        self.assertEqual((len(updated), len(unchanged), len(skipped)), (1, 1, 0))
        self.assertEqual((unset.set_calls, assigned.set_calls), (1, 0))

    def test_double_values_and_unsupported_type(self):
        positive, negative, same = Parameter(0.0), Parameter(0.0), Parameter(-1.0)
        unset_zero, assigned_zero, unsupported = Parameter(0.0, False), Parameter(0.0), Parameter(None)
        for parameter in (positive, negative, same, unset_zero, assigned_zero):
            parameter.StorageType = 'double'
        unsupported.StorageType = 'element_id'
        updated, unchanged, skipped = command.fill_levels([
            Level('01 Этаж_0.000_СТЛБ', [positive]),
            Level('-02 Этаж_-9.900_СТЛБ', [negative]),
            Level('-01 Этаж_-6.000_СТЛБ', [same]),
            Level('00 Этаж', [unset_zero]), Level('0 Этаж', [assigned_zero]),
            Level('03 Этаж', [unsupported])], DB)
        self.assertEqual((len(updated), len(unchanged), len(skipped)), (3, 2, 1))
        self.assertEqual((positive.value, negative.value, unset_zero.value), (1.0, -2.0, 0.0))
        self.assertTrue(all(type(p.value) is float for p in (positive, negative, unset_zero)))
        self.assertEqual((same.set_calls, unset_zero.set_calls, assigned_zero.set_calls), (0, 1, 0))
        self.assertEqual(skipped[0][1], 'неподдерживаемый тип параметра')

    def test_commit_failure_is_not_reported_as_success(self):
        Transaction.fail_commit = True
        try:
            with self.assertRaises(RuntimeError): command.fill_levels([Level('01 Этаж', [Parameter('x')])], DB)
        finally:
            Transaction.fail_commit = False


if __name__ == '__main__': unittest.main()
