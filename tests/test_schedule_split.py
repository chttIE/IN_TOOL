import importlib.util
import pathlib
import types
import unittest
from unittest.mock import patch

PATH = pathlib.Path(__file__).parents[1] / 'IN_TOOL.tab/COORD.panel/ScheduleSplit.pushbutton/script.py'
spec = importlib.util.spec_from_file_location('schedule_split', PATH)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


class ScheduleSplitTests(unittest.TestCase):
    def test_configurable_layout(self):
        layout=m.LayoutSettings('500','450','25','300','200,5','250')
        self.assertAlmostEqual(layout.frame_width,500*m.MM)
        self.assertAlmostEqual(layout.gap_mm,50)
        self.assertAlmostEqual(layout.first,200.5*m.MM)
        self.assertEqual(layout.heights,(layout.first,layout.following))
        for bad in ((420,410,20,285,215,240),(420,395,20,200,215,240),(420,395,20,285,'nan',240)):
            with self.assertRaises(ValueError):m.LayoutSettings(*bad)
        box=types.SimpleNamespace(Min=types.SimpleNamespace(X=0,Y=0),Max=types.SimpleNamespace(X=500*m.MM,Y=310*m.MM))
        self.assertIs(m.frame_box(types.SimpleNamespace(get_BoundingBox=lambda s:box),None,layout),box)

    def test_padding_corrects_all_edges(self):
        box = types.SimpleNamespace(Min=types.SimpleNamespace(X=1, Y=2), Max=types.SimpleNamespace(X=3, Y=4))
        self.assertEqual(m.visible_bounds(box), (1 + m.PAD, 2 + m.PAD, 3 - m.PAD, 4 - m.PAD))

    def test_2022_schedule_without_filter_property(self):
        schedule = types.SimpleNamespace(IsTemplate=False, IsTitleblockRevisionSchedule=False, Definition=types.SimpleNamespace())
        self.assertTrue(m.supported(schedule))
        schedule.Definition.IsFilteredBySheet = True
        self.assertFalse(m.supported(schedule))

    def test_oversized_frame_is_rejected(self):
        box = types.SimpleNamespace(Min=types.SimpleNamespace(X=0, Y=0),
            Max=types.SimpleNamespace(X=422*m.MM, Y=297*m.MM))
        frame = types.SimpleNamespace(get_BoundingBox=lambda sheet: box)
        with self.assertRaisesRegex(ValueError, '420'):
            m.frame_box(frame, None)

    def test_placement_validation(self):
        sheet = types.SimpleNamespace(Id=1)
        schedule = types.SimpleNamespace(GetSegmentCount=lambda: 1)
        m.validate_placements(schedule, sheet, [])
        m.validate_placements(schedule, sheet, [types.SimpleNamespace(OwnerViewId=1)])
        for items in ([types.SimpleNamespace(OwnerViewId=2)], [types.SimpleNamespace(OwnerViewId=1)] * 2):
            with self.assertRaises(ValueError): m.validate_placements(schedule, sheet, items)
        schedule.GetSegmentCount = lambda: 2
        with self.assertRaises(ValueError): m.validate_placements(schedule, sheet, [])

    def test_single_and_multiple_segments(self):
        class Schedule:
            count = 1
            def GetSegmentCount(self): return self.count
            def Split(self, values): self.count += 1
            def SplitSegment(self, index, values): self.count += 1
        doc = types.SimpleNamespace(Regenerate=lambda: None)
        schedule = Schedule()
        def render(*args):
            return [(None, (0, 0, m.WIDTH, h * m.MM)) for h in ([200] if schedule.count == 1 else [200] * (schedule.count - 1) + [500 - 200 * (schedule.count - 1)])]
        with patch.object(m, 'render', side_effect=render), patch.object(m, 'double_list', side_effect=list):
            self.assertEqual(len(m.split_to_fit(doc, None, None, schedule, (215*m.MM, 240*m.MM))), 1)
            def long_render(*args):
                return [(None, (0, 0, m.WIDTH, h * m.MM)) for h in ([600] if schedule.count == 1 else [200] * (schedule.count - 1) + [600 - 200 * (schedule.count - 1)])]
            with patch.object(m, 'render', side_effect=long_render):
                self.assertEqual(len(m.split_to_fit(doc, None, None, schedule, (215*m.MM, 240*m.MM))), 3)

    def test_wrong_width_is_rejected(self):
        inst = types.SimpleNamespace(get_BoundingBox=lambda sheet: types.SimpleNamespace(
            Min=types.SimpleNamespace(X=0, Y=0), Max=types.SimpleNamespace(X=395.1*m.MM + 2*m.PAD, Y=100*m.MM + 2*m.PAD)))
        schedule = types.SimpleNamespace(GetSegmentCount=lambda: 1, Id=7)
        db = types.SimpleNamespace(ScheduleSheetInstance=types.SimpleNamespace(Create=lambda *a: inst), XYZ=lambda *a: a)
        doc = types.SimpleNamespace(Regenerate=lambda: None)
        with patch.object(m, 'schedule_instances', return_value=[]):
            with self.assertRaisesRegex(ValueError, '395'):
                m.render(doc, db, types.SimpleNamespace(Id=1), schedule)

    def test_failure_rolls_back_transaction_and_group(self):
        log = []
        class Tx:
            def __init__(self, doc, name): self.name, self.status = name, None
            def Start(self): self.status = 'started'
            def GetStatus(self): return self.status
            def RollBack(self): self.status = 'rolled'; log.append(self.name); return self.status
        class Collector:
            def OfCategory(self, category): return self
            def WhereElementIsNotElementType(self): return []
        schedule = types.SimpleNamespace(IsTemplate=False, IsTitleblockRevisionSchedule=False,
            Definition=types.SimpleNamespace(IsFilteredBySheet=False), GetSegmentCount=lambda: 1,
            Split=lambda x: None, SplitSegment=lambda *x: None, SetSegmentHeight=lambda *x: None)
        symbol = types.SimpleNamespace(IsActive=True)
        doc = types.SimpleNamespace(Regenerate=lambda: None, Create=types.SimpleNamespace(NewFamilyInstance=lambda *x: object()))
        db = types.SimpleNamespace(TransactionGroup=Tx, Transaction=Tx, TransactionStatus=types.SimpleNamespace(Started='started', Pending='pending', RolledBack='rolled', Committed='committed'),
            FilteredElementCollector=lambda *x: Collector(), BuiltInCategory=types.SimpleNamespace(OST_TitleBlocks=1), XYZ=lambda *x: x)
        with patch.object(m, 'schedule_instances', return_value=[]), patch.object(m, 'frame_box', side_effect=ValueError('bad frame')):
            with self.assertRaisesRegex(ValueError, 'bad frame'):
                m.execute(doc, db, schedule, types.SimpleNamespace(Id=1), symbol, symbol)
        self.assertEqual(log, ['Размещение спецификации', 'Нарезка спецификации'])

    def test_pending_commit_uses_modal_handling_and_does_not_close_group(self):
        log = []
        class Options:
            def SetForcedModalHandling(self, value): log.append(('modal', value)); return self
        class Tx:
            def __init__(self, doc, name): self.name, self.status = name, None
            def Start(self): self.status = 'started'
            def GetStatus(self): return self.status
            def GetFailureHandlingOptions(self): return Options()
            def SetFailureHandlingOptions(self, options): log.append(('options', options))
            def Commit(self): self.status = 'pending'; return self.status
            def RollBack(self): log.append(('rollback', self.name)); return 'rolled'
        class Collector:
            def OfCategory(self, category): return self
            def WhereElementIsNotElementType(self): return []
        schedule = types.SimpleNamespace(IsTemplate=False, IsTitleblockRevisionSchedule=False,
            Definition=types.SimpleNamespace(), GetSegmentCount=lambda: 1,
            Split=lambda x: None, SplitSegment=lambda *x: None, SetSegmentHeight=lambda *x: None)
        doc = types.SimpleNamespace(Regenerate=lambda: None, Create=types.SimpleNamespace(NewFamilyInstance=lambda *x: object()))
        db = types.SimpleNamespace(TransactionGroup=Tx, Transaction=Tx, TransactionStatus=types.SimpleNamespace(
            Started='started', Pending='pending', RolledBack='rolled', Committed='committed'),
            FilteredElementCollector=lambda *x: Collector(), BuiltInCategory=types.SimpleNamespace(OST_TitleBlocks=1), XYZ=lambda *x: x)
        box = types.SimpleNamespace(Min=types.SimpleNamespace(X=0, Y=0))
        with patch.object(m, 'schedule_instances', return_value=[]), patch.object(m, 'frame_box', return_value=box), patch.object(m, 'split_to_fit', return_value=[]):
            with self.assertRaisesRegex(ValueError, 'обрабатывает ошибки'):
                m.execute(doc, db, schedule, types.SimpleNamespace(Id=1), types.SimpleNamespace(IsActive=True), types.SimpleNamespace(IsActive=True))
        self.assertIn(('modal', True), log)
        self.assertTrue(any(event[0] == 'options' for event in log))
        self.assertFalse(any(event[0] == 'rollback' for event in log))

    def test_oversized_header_reduces_nonfinal_segment_height(self):
        class Schedule:
            count, adjusted = 1, False
            def GetSegmentCount(self): return self.count
            def Split(self, values): self.count = 2
            def GetSegmentHeight(self, index): return 215*m.MM
            def SetSegmentHeight(self, index, height): self.adjusted = True; self.new_height = height
        schedule = Schedule()
        def render(*args):
            heights = [300] if schedule.count == 1 else ([200, 100] if schedule.adjusted else [220, 100])
            return [(None, (0, 0, m.WIDTH, h*m.MM)) for h in heights]
        with patch.object(m, 'render', side_effect=render), patch.object(m, 'double_list', side_effect=list):
            m.split_to_fit(types.SimpleNamespace(Regenerate=lambda: None), None, None, schedule, (215*m.MM, 240*m.MM))
        self.assertAlmostEqual(schedule.new_height, 209*m.MM)

    def test_reused_first_frame_aligns_another_family_by_bounds(self):
        log = []
        class Tx:
            def __init__(self, doc, name): self.status = None
            def Start(self): self.status = 'started'
            def GetStatus(self): return self.status
            def GetFailureHandlingOptions(self): return types.SimpleNamespace(SetForcedModalHandling=lambda value: None)
            def SetFailureHandlingOptions(self, options): pass
            def Commit(self): self.status = 'committed'; return self.status
            def Assimilate(self): self.status = 'committed'; return self.status
        class Frame:
            def __init__(self, x, y): self.x, self.y, self.Id = x, y, id(self)
            def ChangeTypeId(self, id): log.append(('changed', id))
        first, second = Frame(10, 20), Frame(-7, 3)
        class Collector:
            def OfCategory(self, category): return self
            def WhereElementIsNotElementType(self): return [first]
        schedule = types.SimpleNamespace(IsTemplate=False, IsTitleblockRevisionSchedule=False,
            Definition=types.SimpleNamespace(), GetSegmentCount=lambda: 1,
            Split=lambda x: None, SplitSegment=lambda *x: None, SetSegmentHeight=lambda *x: None)
        doc = types.SimpleNamespace(Regenerate=lambda: None, Create=types.SimpleNamespace(NewFamilyInstance=lambda *x: second))
        db = types.SimpleNamespace(TransactionGroup=Tx, Transaction=Tx, TransactionStatus=types.SimpleNamespace(
            Started='started', Pending='pending', RolledBack='rolled', Committed='committed'),
            FilteredElementCollector=lambda *x: Collector(), BuiltInCategory=types.SimpleNamespace(OST_TitleBlocks=1), XYZ=lambda *x: x)
        def box(frame, sheet, settings=None):
            return types.SimpleNamespace(Min=types.SimpleNamespace(X=frame.x, Y=frame.y))
        def move(doc, db, obj, dx, dy):
            obj.x += dx; obj.y += dy
            log.append(('move', obj, dx, dy))
        class Inst:
            def __init__(self): self.x, self.y = 0, 0
            def get_BoundingBox(self, sheet):
                return types.SimpleNamespace(Min=types.SimpleNamespace(X=self.x-m.PAD, Y=self.y-m.PAD),
                    Max=types.SimpleNamespace(X=self.x+m.WIDTH+m.PAD, Y=self.y+100*m.MM+m.PAD))
        inst1, inst2 = Inst(), Inst()
        parts = [(inst1, (0, 0, m.WIDTH, 100*m.MM)), (inst2, (0, 0, m.WIDTH, 100*m.MM))]
        with patch.object(m, 'schedule_instances', return_value=[]), patch.object(m, 'frame_box', side_effect=box), patch.object(m, 'split_to_fit', return_value=parts), patch.object(m, 'move', side_effect=move):
            m.execute(doc, db, schedule, types.SimpleNamespace(Id=1), types.SimpleNamespace(IsActive=True, Id=123), types.SimpleNamespace(IsActive=True, Id=456))
        self.assertIn(('changed', 123), log)
        self.assertAlmostEqual(second.x, first.x + m.PITCH)
        self.assertAlmostEqual(second.y, first.y)
        self.assertAlmostEqual(inst2.x, first.x + m.PITCH + 20*m.MM)

    def test_height_just_above_limit_requires_split(self):
        class Schedule:
            count = 1
            def GetSegmentCount(self): return self.count
            def Split(self, values): self.count = 2
        schedule = Schedule()
        def render(*args):
            heights = [215.1] if schedule.count == 1 else [200, 15]
            return [(None, (0, 0, m.WIDTH, h*m.MM)) for h in heights]
        with patch.object(m, 'render', side_effect=render), patch.object(m, 'double_list', side_effect=list):
            result = m.split_to_fit(types.SimpleNamespace(Regenerate=lambda: None), None, None, schedule, (215*m.MM, 240*m.MM))
        self.assertEqual(len(result), 2)

    def test_no_progress_fails(self):
        class Schedule:
            count = 1
            def GetSegmentCount(self): return self.count
            def Split(self, values): self.count += 1
            def SplitSegment(self, index, values): self.count += 1
        schedule = Schedule()
        def render(*args):
            return [(None, (0, 0, m.WIDTH, (100 if i < schedule.count - 1 else 300) * m.MM)) for i in range(schedule.count)]
        with patch.object(m, 'render', side_effect=render), patch.object(m, 'double_list', side_effect=list):
            with self.assertRaisesRegex(ValueError, 'строка'):
                m.split_to_fit(types.SimpleNamespace(Regenerate=lambda: None), None, None, schedule, (215*m.MM, 240*m.MM))


if __name__ == '__main__': unittest.main()
