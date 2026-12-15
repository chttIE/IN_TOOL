# -*- coding: utf-8 -*-
from __future__ import unicode_literals

MM = 1.0 / 304.8
PAD = 1.0 / 144.0
TOL = 0.5 * MM
EPS = 1e-6
PITCH = 420 * MM
WIDTH = 395 * MM
MAX_SEGMENTS = 100


def visible_bounds(box):
    # Revit adds an invisible 1/12-inch border on each side of schedule instances.
    return (box.Min.X + PAD, box.Min.Y + PAD, box.Max.X - PAD, box.Max.Y - PAD)


def supported(schedule):
    return not (schedule.IsTemplate or schedule.IsTitleblockRevisionSchedule or
                getattr(schedule, 'IsInternalKeynoteSchedule', False) or
                getattr(schedule.Definition, 'IsFilteredBySheet', False))


def validate_placements(schedule, sheet, instances):
    if schedule.GetSegmentCount() != 1:
        raise ValueError('Спецификация уже разделена на сегменты.')
    if len(instances) > 1 or any(x.OwnerViewId != sheet.Id for x in instances):
        raise ValueError('Спецификация уже размещена на другом листе или имеет несколько размещений.')


def move(doc, db, element, dx, dy):
    db.ElementTransformUtils.MoveElement(doc, element.Id, db.XYZ(dx, dy, 0))
    doc.Regenerate()


def frame_box(element, sheet):
    box = element.get_BoundingBox(sheet)
    if box is None or abs((box.Max.X - box.Min.X) - PITCH) > EPS or box.Max.Y - box.Min.Y < 285 * MM:
        raise ValueError('Границы основной надписи должны иметь ширину 420 мм и высоту не менее 285 мм.')
    return box


def schedule_instances(doc, db, schedule):
    return [x for x in db.FilteredElementCollector(doc).OfClass(db.ScheduleSheetInstance)
            if x.ScheduleId == schedule.Id]


def render(doc, db, sheet, schedule):
    for inst in schedule_instances(doc, db, schedule):
        if inst.OwnerViewId != sheet.Id:
            raise ValueError('Неожиданное размещение спецификации на другом листе.')
        doc.Delete(inst.Id)
    doc.Regenerate()
    count = schedule.GetSegmentCount()
    result = []
    for index in range(count):
        inst = db.ScheduleSheetInstance.Create(doc, sheet.Id, schedule.Id, db.XYZ(0, 0, 0), index if count > 1 else -1)
        doc.Regenerate()
        box = inst.get_BoundingBox(sheet)
        if box is None:
            raise ValueError('Не удалось измерить спецификацию на листе.')
        bounds = visible_bounds(box)
        width = bounds[2] - bounds[0]
        if abs(width - WIDTH) > EPS:
            raise ValueError('Ширина таблицы {:.1f} мм; требуется 395 мм для шага 420 мм и зазора 25 мм. Измените ширину столбцов вручную.'.format(width / MM))
        result.append((inst, bounds))
    return result


def double_list(values):
    from System import Double
    from System.Collections.Generic import List
    return List[Double](values)


def split_to_fit(doc, db, sheet, schedule, heights):
    previous_last = None
    for attempt in range(MAX_SEGMENTS * 8):
        parts = render(doc, db, sheet, schedule)
        count = len(parts)
        for i, (_, b) in enumerate(parts[:-1]):
            actual = b[3] - b[1]
            limit = heights[0] if i == 0 else heights[1]
            if actual > limit + EPS:
                current = schedule.GetSegmentHeight(i)
                new_height = current - (actual - limit) - MM
                if new_height <= MM:
                    raise ValueError('Заголовок или строка спецификации не помещается в допустимую высоту.')
                schedule.SetSegmentHeight(i, new_height)
                doc.Regenerate()
                break
        else:
            last_height = parts[-1][1][3] - parts[-1][1][1]
            limit = heights[0] if count == 1 else heights[1]
            if last_height <= limit + EPS:
                return parts
            if count >= MAX_SEGMENTS or (previous_last is not None and last_height >= previous_last - TOL):
                raise ValueError('Невозможно разделить спецификацию: строка или заголовок не помещается в сегмент.')
            previous_last = last_height
            values = double_list([limit])
            if count == 1:
                schedule.Split(values)
            else:
                schedule.SplitSegment(count - 1, values)
            doc.Regenerate()
    raise ValueError('Не удалось подобрать высоту сегментов спецификации.')


def execute(doc, db, schedule, sheet, first_type, next_type):
    if not all(hasattr(schedule, name) for name in ('GetSegmentCount', 'Split', 'SplitSegment', 'SetSegmentHeight')):
        raise ValueError('Требуется Revit с API разделения спецификаций (2022.1 или новее).')
    if not supported(schedule):
        raise ValueError('Этот тип спецификации или фильтрация по листу не поддерживается.')
    validate_placements(schedule, sheet, schedule_instances(doc, db, schedule))
    titleblocks = list(db.FilteredElementCollector(doc, sheet.Id).OfCategory(db.BuiltInCategory.OST_TitleBlocks).WhereElementIsNotElementType())
    if len(titleblocks) > 1:
        raise ValueError('На листе более одной основной надписи; выберите лист с одной надписью или без неё.')
    group = db.TransactionGroup(doc, 'Нарезка спецификации')
    group.Start()
    transaction = db.Transaction(doc, 'Размещение спецификации')
    try:
        transaction.Start()
        for symbol in (first_type, next_type):
            if not symbol.IsActive:
                symbol.Activate()
        doc.Regenerate()
        if titleblocks:
            first = titleblocks[0]
            first.ChangeTypeId(first_type.Id)
        else:
            first = doc.Create.NewFamilyInstance(db.XYZ(0, 0, 0), first_type, sheet)
        doc.Regenerate()
        first_box = frame_box(first, sheet)
        origin_x, origin_y = first_box.Min.X, first_box.Min.Y
        parts = split_to_fit(doc, db, sheet, schedule, (215 * MM, 240 * MM))
        for index, (inst, bounds) in enumerate(parts):
            if index:
                frame = doc.Create.NewFamilyInstance(db.XYZ(0, 0, 0), next_type, sheet)
                doc.Regenerate()
                box = frame_box(frame, sheet)
                move(doc, db, frame, origin_x + index * PITCH - box.Min.X, origin_y - box.Min.Y)
                box = frame_box(frame, sheet)
                if abs(box.Min.X - (origin_x + index * PITCH)) > TOL or abs(box.Min.Y - origin_y) > TOL:
                    raise ValueError('Не удалось выровнять основную надпись.')
            move(doc, db, inst, origin_x + index * PITCH + 20 * MM - bounds[0], origin_y + 285 * MM - bounds[3])
            actual = visible_bounds(inst.get_BoundingBox(sheet))
            if abs(actual[0] - (origin_x + index * PITCH + 20 * MM)) > TOL or abs(actual[3] - (origin_y + 285 * MM)) > TOL:
                raise ValueError('Не удалось выровнять сегмент спецификации.')
        options = transaction.GetFailureHandlingOptions()
        options.SetForcedModalHandling(True)
        transaction.SetFailureHandlingOptions(options)
        if transaction.Commit() != db.TransactionStatus.Committed:
            raise ValueError('Revit не подтвердил транзакцию.')
        if group.Assimilate() != db.TransactionStatus.Committed:
            raise ValueError('Revit не подтвердил группу транзакций.')
    except Exception as error:
        status = transaction.GetStatus()
        if status == db.TransactionStatus.Started:
            status = transaction.RollBack()
        if status == db.TransactionStatus.Pending:
            raise ValueError('Revit ещё обрабатывает ошибки транзакции. Завершите обработку в Revit и проверьте состояние листа.')
        if status not in (db.TransactionStatus.RolledBack, db.TransactionStatus.Committed):
            raise ValueError('Revit не подтвердил завершение транзакции. Проверьте состояние листа.')
        group_status = group.GetStatus()
        if group_status == db.TransactionStatus.Started:
            group_status = group.RollBack()
        if group_status != db.TransactionStatus.RolledBack:
            raise ValueError('Revit не подтвердил откат изменений. Проверьте состояние листа.')
        raise ValueError('{}\nИзменения отменены.'.format(error))


def main():
    from pyrevit import DB, forms, revit
    doc = revit.doc
    if not doc or doc.IsFamilyDocument:
        forms.alert('Откройте документ проекта.')
        return
    schedules = [s for s in DB.FilteredElementCollector(doc).OfClass(DB.ViewSchedule)
                 if supported(s)]
    sheets = [s for s in DB.FilteredElementCollector(doc).OfClass(DB.ViewSheet) if not s.IsPlaceholder]
    types = list(DB.FilteredElementCollector(doc).OfCategory(DB.BuiltInCategory.OST_TitleBlocks).WhereElementIsElementType())
    class Choice(object):
        def __init__(self, value, name):
            self.value, self.name = value, name
    def choose(values, title):
        picked = forms.SelectFromList.show(sorted(values, key=lambda x: x.name), title=title, name_attr='name', button_name='Выбрать')
        return picked.value if picked else None
    schedule = choose([Choice(s, s.Name) for s in schedules], 'Выберите спецификацию')
    if not schedule: return
    sheet = choose([Choice(s, '{} — {}'.format(s.SheetNumber, s.Name)) for s in sheets], 'Выберите существующий лист')
    if not sheet: return
    choices = [Choice(t, '{} — {}'.format(t.FamilyName, t.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM).AsString())) for t in types]
    first = choose(choices, 'Основная надпись первой части')
    if not first: return
    following = choose(choices, 'Основная надпись остальных частей')
    if not following: return
    try:
        execute(doc, DB, schedule, sheet, first, following)
        forms.alert('Спецификация размещена на листе.')
    except Exception as error:
        forms.alert('Не удалось разместить спецификацию.\n\n{}'.format(error))


if __name__ == '__main__':
    main()
