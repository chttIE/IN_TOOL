import importlib.util
from pathlib import Path
import unittest
from types import SimpleNamespace

spec = importlib.util.spec_from_file_location('schedule_power', Path(__file__).parents[1] / 'IN_TOOL.tab/COORD.panel/SchedulePower.pushbutton/script.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class Parameter:
    def __init__(self, name, value, storage='Double', readonly=False, pid=None):
        self.Definition = SimpleNamespace(Name=name, GetDataType=lambda: 'HvacPower')
        self.value, self.StorageType, self.IsReadOnly = value, storage, readonly
        self.Id = pid or name
    @property
    def HasValue(self): return self.value is not None
    def AsDouble(self): return self.value
    def AsString(self): return self.value
    def AsInteger(self): return self.value
    def Set(self, value): self.value = value; return True

class Element:
    def __init__(self, id, params, type_id=None): self.Id, self.Parameters, self.type_id = id, params, type_id
    def GetParameters(self, name): return [p for p in self.Parameters if p.Definition.Name == name]
    def GetTypeId(self): return self.type_id

class View:
    def __init__(self, definition): self.Definition, self.Id, self.IsTemplate = definition, 1, False

class Definition:
    IncludeLinkedFiles = IsKeySchedule = IsMaterialTakeoff = HasEmbeddedSchedule = IsEmbedded = False
    IsItemized = False
    def __init__(self, fields): self.fields = fields
    def GetSortGroupFields(self): return [SimpleNamespace(FieldId=i) for i in range(len(self.fields))]
    def GetField(self, index): return self.fields[index]

def field(name='group', kind='Instance'):
    return SimpleNamespace(FieldType=kind, ParameterId=name, IsCalculatedField=False, IsCombinedParameterField=False, GetName=lambda: name)

class Collector:
    def __init__(self, doc, view): self.doc = doc
    def WhereElementIsNotElementType(self): return self
    def ToElements(self): return self.doc.elements

class DB:
    ViewSchedule = View
    FilteredElementCollector = Collector
    StorageType = SimpleNamespace(String='String', Integer='Integer', Double='Double', ElementId='ElementId')
    ScheduleFieldType = SimpleNamespace(Instance='Instance', ElementType='ElementType')
    SpecTypeId = SimpleNamespace(HvacPower='HvacPower')
    UnitTypeId = SimpleNamespace(Watts='Watts')
    UnitUtils = SimpleNamespace(ConvertFromInternalUnits=lambda x, unit: x * 10)
    TransactionStatus = SimpleNamespace(Started='started', Committed='committed')

class Doc:
    def __init__(self, elements, types=None): self.elements, self.types = elements, types or {}
    def GetElement(self, id): return self.types.get(id)

def elem(id, group, power, readonly=False):
    return Element(id, [Parameter('group', group, 'String'), Parameter(m.POWER, power), Parameter(m.NOTE, '', 'String', readonly)])

class ScheduleTests(unittest.TestCase):
    def test_group_sum_and_itemization(self):
        elements = [elem(1, 'a', 199), elem(2, 'a', 199), elem(3, 'a', 199), elem(4, 'b', 5)]
        definition = Definition([field()]); doc = Doc(elements)
        _, changes, skipped = m.calculate(doc, View(definition), DB)
        self.assertEqual([x[1] for x in changes], ['ΣQрасч=5970 Вт', 'ΣQрасч=50 Вт'])
        self.assertFalse(skipped)
        definition.IsItemized = True
        self.assertEqual(len(m.calculate(doc, View(definition), DB)[1]), 4)
    def test_type_fallback_and_group_skip(self):
        a, b = elem(1, 'a', None), elem(2, 'a', 0)
        a.Parameters = [p for p in a.Parameters if p.Definition.Name != m.POWER]
        a.type_id = 10
        doc = Doc([a, b], {10: Element(10, [Parameter(m.POWER, 3)])})
        _, changes, skipped = m.calculate(doc, View(Definition([field()])), DB)
        self.assertEqual(changes[0][1], 'ΣQрасч=30 Вт')
        b.Parameters[-1].IsReadOnly = True
        _, changes, skipped = m.calculate(doc, View(Definition([field()])), DB)
        self.assertFalse(changes); self.assertEqual(skipped[0][0], 2)
        b.Parameters[-1].IsReadOnly = False; b.Parameters[1].value = None
        self.assertFalse(m.calculate(doc, View(Definition([field()])), DB)[1])
    def test_unsupported_and_note_grouping(self):
        e = elem(1, 'a', 1)
        with self.assertRaises(ValueError): m.calculate(Doc([e]), View(Definition([field(kind='Formula')])), DB)
        with self.assertRaises(ValueError): m.calculate(Doc([e]), View(Definition([field(m.NOTE)])), DB)
        with self.assertRaises(ValueError): m.calculate(Doc([e]), View(Definition([field('missing')])), DB)
        d = Definition([]); d.IncludeLinkedFiles = True
        with self.assertRaises(ValueError): m.calculate(Doc([e]), View(d), DB)
    def test_type_field_and_duplicate_power(self):
        a, b = elem(1, 'ignored', 1), elem(2, 'ignored', 2)
        a.type_id, b.type_id = 10, 11
        doc = Doc([a, b], {10: Element(10, [Parameter('code', 'one', 'String')]),
                           11: Element(11, [Parameter('code', 'two', 'String')])})
        self.assertEqual(len(m.calculate(doc, View(Definition([field('code', 'ElementType')])), DB)[1]), 2)
        a.Parameters.append(Parameter(m.POWER, 1))
        _, changes, skipped = m.calculate(doc, View(Definition([])), DB)
        self.assertFalse(changes); self.assertIn('несколько параметров', skipped[0][1])

    def test_power_api_versions_and_dimensions(self):
        common = {name: getattr(DB, name) for name in (
            'ViewSchedule', 'FilteredElementCollector', 'StorageType', 'ScheduleFieldType')}
        def convert(value, unit):
            self.assertIn(unit, ('Watts', 'DUT_WATTS'))
            return value * 10
        common['UnitUtils'] = SimpleNamespace(ConvertFromInternalUnits=convert)
        forge_db = type('ForgeDB', (), dict(common, SpecTypeId=DB.SpecTypeId, UnitTypeId=DB.UnitTypeId))
        legacy_db = type('LegacyDB', (), dict(common, ParameterType=SimpleNamespace(HVACPower='HvacPower'),
                                               DisplayUnitType=SimpleNamespace(DUT_WATTS='DUT_WATTS')))
        for api, db in (('GetDataType', forge_db), ('GetSpecTypeId', forge_db), ('ParameterType', legacy_db)):
            for dimension in ('HvacPower', 'Length', 'Number'):
                with self.subTest(api=api, dimension=dimension):
                    elements = [elem(i, 'a', 199) for i in range(3)]
                    for element in elements:
                        definition = element.Parameters[1].Definition
                        del definition.GetDataType
                        if api == 'ParameterType':
                            definition.ParameterType = dimension
                        else:
                            setattr(definition, api, lambda: dimension)
                    _, changes, skipped = m.calculate(Doc(elements), View(Definition([field()])), db)
                    if dimension == 'HvacPower':
                        self.assertEqual(changes[0][1], 'ΣQрасч=5970 Вт')
                        self.assertFalse(skipped)
                    else:
                        self.assertFalse(changes)
                        self.assertIn('не имеет типа', skipped[0][1])

    def test_transaction_rolls_back_on_failed_set(self):
        class Transaction:
            instance = None
            def __init__(self, doc, name): self.status = None; Transaction.instance = self
            def Start(self): self.status = 'started'; return self.status
            def GetStatus(self): return self.status
            def RollBack(self): self.status = 'rolled back'
        db = type('TxDB', (DB,), {'Transaction': Transaction})
        bad = SimpleNamespace(Set=lambda value: False)
        with self.assertRaises(RuntimeError): m.apply(None, db, [([bad], 'x')])
        self.assertEqual(Transaction.instance.status, 'rolled back')

if __name__ == '__main__': unittest.main()
