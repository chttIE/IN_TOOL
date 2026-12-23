# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import math

MM = 1.0 / 304.8
PAD = 1.0 / 144.0
TOL = 0.5 * MM
EPS = 1e-6
PITCH = 420 * MM
WIDTH = 395 * MM
MAX_SEGMENTS = 100


class LayoutSettings(object):
    DEFAULTS = (420, 395, 20, 285, 215, 240)

    def __init__(self, frame_width=420, table_width=395, left=20, top=285, first=215, following=240):
        names = ('Ширина рамки', 'Ширина таблицы', 'Левый отступ',
                 'Высота верхней границы', 'Высота первой части', 'Высота остальных частей')
        raw = (frame_width, table_width, left, top, first, following)
        values = []
        for name, value in zip(names, raw):
            try:
                value = float(str(value).strip().replace(',', '.'))
            except (TypeError, ValueError):
                raise ValueError('{}: введите число в мм.'.format(name))
            if math.isnan(value) or math.isinf(value) or value < 0 or value > 10000:
                raise ValueError('{}: недопустимое значение.'.format(name))
            values.append(value)
        self.mm = tuple(values)
        self.frame_width, self.table_width, self.left, self.top, self.first, self.following = [v * MM for v in values]
        if min(self.frame_width, self.table_width, self.top, self.first, self.following) < MM:
            raise ValueError('Размеры и высоты должны быть не менее 1 мм.')
        if self.left + self.table_width > self.frame_width + EPS:
            raise ValueError('Таблица и левый отступ выходят за ширину рамки.')
        if max(self.first, self.following) > self.top + EPS:
            raise ValueError('Высота сегмента превышает расстояние от низа рамки до верха таблицы.')

    @property
    def heights(self):
        return self.first, self.following

    @property
    def gap_mm(self):
        return self.mm[0] - self.mm[1]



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


def frame_box(element, sheet, settings=None):
    settings = settings or LayoutSettings()
    box = element.get_BoundingBox(sheet)
    if box is None or abs((box.Max.X - box.Min.X) - settings.frame_width) > EPS or box.Max.Y - box.Min.Y < settings.top:
        raise ValueError('Границы основной надписи должны иметь ширину {:.1f} мм и высоту не менее {:.1f} мм.'.format(settings.mm[0], settings.mm[3]))
    return box


def schedule_instances(doc, db, schedule):
    return [x for x in db.FilteredElementCollector(doc).OfClass(db.ScheduleSheetInstance)
            if x.ScheduleId == schedule.Id]


def render(doc, db, sheet, schedule, settings=None):
    settings = settings or LayoutSettings()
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
        if abs(width - settings.table_width) > EPS:
            raise ValueError('Ширина таблицы {:.1f} мм; требуется {:.1f} мм. Измените ширину столбцов вручную или задайте фактическую ширину в настройках.'.format(width / MM, settings.mm[1]))
        result.append((inst, bounds))
    return result


def double_list(values):
    from System import Double
    from System.Collections.Generic import List
    return List[Double](values)


def split_to_fit(doc, db, sheet, schedule, heights, settings=None):
    previous_last = None
    for attempt in range(MAX_SEGMENTS * 8):
        parts = render(doc, db, sheet, schedule, settings)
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


def execute(doc, db, schedule, sheet, first_type, next_type, settings=None):
    settings = settings or LayoutSettings()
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
        first_box = frame_box(first, sheet, settings)
        origin_x, origin_y = first_box.Min.X, first_box.Min.Y
        parts = split_to_fit(doc, db, sheet, schedule, settings.heights, settings)
        for index, (inst, bounds) in enumerate(parts):
            if index:
                frame = doc.Create.NewFamilyInstance(db.XYZ(0, 0, 0), next_type, sheet)
                doc.Regenerate()
                box = frame_box(frame, sheet, settings)
                move(doc, db, frame, origin_x + index * settings.frame_width - box.Min.X, origin_y - box.Min.Y)
                box = frame_box(frame, sheet, settings)
                if abs(box.Min.X - (origin_x + index * settings.frame_width)) > TOL or abs(box.Min.Y - origin_y) > TOL:
                    raise ValueError('Не удалось выровнять основную надпись.')
            move(doc, db, inst, origin_x + index * settings.frame_width + settings.left - bounds[0], origin_y + settings.top - bounds[3])
            actual = visible_bounds(inst.get_BoundingBox(sheet))
            if abs(actual[0] - (origin_x + index * settings.frame_width + settings.left)) > TOL or abs(actual[3] - (origin_y + settings.top)) > TOL:
                raise ValueError('Не удалось выровнять сегмент спецификации.')
        options = transaction.GetFailureHandlingOptions()
        options.SetForcedModalHandling(True)
        transaction.SetFailureHandlingOptions(options)
        if transaction.Commit() != db.TransactionStatus.Committed:
            raise ValueError('Revit не подтвердил транзакцию.')
        if group.Assimilate() != db.TransactionStatus.Committed:
            raise ValueError('Revit не подтвердил группу транзакций.')
        return len(parts)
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
    from System.Windows import SystemParameters
    from System.Windows.Controls import ComboBoxItem, Canvas, TextBlock
    from System.Windows.Shapes import Rectangle
    from System.Windows.Media import SolidColorBrush, Color
    doc = revit.doc
    if not doc or doc.IsFamilyDocument:
        forms.alert('Откройте документ проекта.')
        return
    if not all(hasattr(DB.ViewSchedule, name) for name in ('GetSegmentCount', 'Split', 'SplitSegment', 'SetSegmentHeight')):
        forms.alert('Требуется Revit 2022.1 или новее с API разделения спецификаций.')
        return
    schedules = [s for s in DB.FilteredElementCollector(doc).OfClass(DB.ViewSchedule) if supported(s)]
    sheets = [s for s in DB.FilteredElementCollector(doc).OfClass(DB.ViewSheet) if not s.IsPlaceholder]
    types = list(DB.FilteredElementCollector(doc).OfCategory(DB.BuiltInCategory.OST_TitleBlocks).WhereElementIsElementType())
    placements = {}
    for inst in DB.FilteredElementCollector(doc).OfClass(DB.ScheduleSheetInstance):
        placements.setdefault(inst.ScheduleId, []).append(inst)

    def type_name(t):
        param = t.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
        return '{} — {}'.format(t.FamilyName, param.AsString() if param else t.Id)

    def brush(hex_value):
        return SolidColorBrush(Color.FromRgb(int(hex_value[0:2],16), int(hex_value[2:4],16), int(hex_value[4:6],16)))

    class Window(forms.WPFWindow):
        def __init__(self):
            self.ready = False
            self.running = False
            self.finished = False
            forms.WPFWindow.__init__(self, 'schedule_split.xaml')
            area = SystemParameters.WorkArea
            self.MinWidth = min(self.MinWidth, area.Width)
            self.MinHeight = min(self.MinHeight, area.Height)
            self.Width = min(self.Width, area.Width)
            self.Height = min(self.Height, area.Height)
            self.choices = {
                'Schedule': sorted([(s.Name, s) for s in schedules], key=lambda x:x[0].lower()),
                'Sheet': sorted([('{} — {}'.format(s.SheetNumber, s.Name), s) for s in sheets], key=lambda x:x[0].lower()),
                'First': sorted([(type_name(t),t) for t in types], key=lambda x:x[0].lower()),
                'Next': sorted([(type_name(t),t) for t in types], key=lambda x:x[0].lower())}
            self.fields = [self.FrameWidth,self.TableWidth,self.LeftOffset,self.TopOffset,self.FirstHeight,self.NextHeight]
            active = doc.ActiveView
            initially = {'Schedule': active.Id if isinstance(active,DB.ViewSchedule) else None,
                         'Sheet': active.Id if isinstance(active,DB.ViewSheet) else None}
            for key,combo in (('Schedule',self.Schedule),('Sheet',self.Sheet),('First',self.First),('Next',self.Next)):
                self.fill(key, initially.get(key))
                combo.SelectionChanged += self.changed
            self.ScheduleSearch.TextChanged += self.search_schedule
            self.SheetSearch.TextChanged += self.search_sheet
            self.FirstSearch.TextChanged += self.search_first
            self.NextSearch.TextChanged += self.search_next
            for field in self.fields:
                field.TextChanged += self.changed
            self.Reset.Click += self.reset
            self.Run.Click += self.run
            self.CloseButton.Click += self.close_window
            self.ready = True
            self.changed(None,None)

        def selected(self,key):
            item = getattr(self,key).SelectedItem
            return item.Tag if item else None

        def fill(self,key,prefer=None):
            combo = getattr(self,key)
            current = self.selected(key)
            wanted = prefer if prefer is not None else (current.Id if current else None)
            query = getattr(self,key+'Search').Text.strip().lower()
            combo.Items.Clear()
            chosen = None
            for label,element in self.choices[key]:
                if query and query not in label.lower():
                    continue
                item = ComboBoxItem();item.Content=label;item.Tag=element;item.ToolTip=label
                combo.Items.Add(item)
                if element.Id == wanted:
                    chosen=item
            if chosen is not None:
                combo.SelectedItem=chosen
            elif combo.Items.Count == 1:
                combo.SelectedIndex=0

        def filter(self,key):
            if not self.ready:return
            self.ready=False
            try:self.fill(key)
            finally:self.ready=True
            self.changed(None,None)

        def search_schedule(self,s,e): self.filter('Schedule')
        def search_sheet(self,s,e): self.filter('Sheet')
        def search_first(self,s,e): self.filter('First')
        def search_next(self,s,e): self.filter('Next')

        def reset(self,s,e):
            for field,value in zip(self.fields,LayoutSettings.DEFAULTS):
                field.Text=str(value)
            self.changed(None,None)

        def values(self):
            return LayoutSettings(*[f.Text for f in self.fields])

        def preview(self,settings):
            self.Preview.Children.Clear()
            # Schematic, not a row-count or final placement prediction.
            width,height = 292.0,148.0
            fw,tw,left,top,h1,h2=settings.mm
            scale=min((width-18)/max(1.0,2*fw), (height-28)/max(1.0,top))
            frame_height=top*scale+12
            for i,h in enumerate((h1,h2)):
                x=8+i*fw*scale;y=6
                frame=Rectangle();frame.Width=fw*scale;frame.Height=frame_height
                frame.Stroke=brush('94A3B8');frame.Fill=brush('FFFFFF');frame.StrokeThickness=1
                Canvas.SetLeft(frame,x);Canvas.SetTop(frame,y);self.Preview.Children.Add(frame)
                table=Rectangle();table.Width=tw*scale;table.Height=h*scale
                table.Stroke=brush('2563EB');table.Fill=brush('DBEAFE');table.StrokeThickness=1
                Canvas.SetLeft(table,x+left*scale);Canvas.SetTop(table,y+12);self.Preview.Children.Add(table)
                label=TextBlock();label.Text=('Первая' if i==0 else 'Далее')+' · '+str(round(h,1))+' мм';label.FontSize=10
                label.Foreground=brush('475569')
                Canvas.SetLeft(label,x+3);Canvas.SetTop(label,y+frame_height+3);self.Preview.Children.Add(label)
            self.GeometrySummary.Text='Шаг рамок: {:.1f} мм   •   Зазор таблиц: {:.1f} мм'.format(fw,settings.gap_mm)

        def validated(self):
            settings=self.values()
            schedule,sheet,first,following=[self.selected(k) for k in ('Schedule','Sheet','First','Next')]
            self.preview(settings)
            if schedule is None:raise ValueError('Выберите спецификацию.')
            if sheet is None:raise ValueError('Выберите существующий лист.')
            validate_placements(schedule,sheet,placements.get(schedule.Id,[]))
            frames=list(DB.FilteredElementCollector(doc,sheet.Id).OfCategory(DB.BuiltInCategory.OST_TitleBlocks).WhereElementIsNotElementType())
            if len(frames)>1:raise ValueError('На листе более одной основной надписи.')
            if first is None or following is None:raise ValueError('Выберите типы основной надписи для обеих частей.')
            note='Будет изменён тип существующей основной надписи.' if frames and frames[0].GetTypeId()!=first.Id else ('Существующая основная надпись будет использована.' if frames else 'Будет создана первая основная надпись.')
            return schedule,sheet,first,following,settings,note

        def changed(self,s,e):
            if not self.ready or self.running or self.finished:return
            try:
                values=self.validated();self.Status.Text='Готово к размещению. '+values[-1]
                self.Status.Foreground=brush('087F5B');self.Run.IsEnabled=True
            except Exception as error:
                self.Status.Text=str(error);self.Status.Foreground=brush('B45309');self.Run.IsEnabled=False

        def run(self,s,e):
            if self.running or self.finished:return
            try:
                schedule,sheet,first,following,settings,note=self.validated()
            except Exception as error:
                self.Status.Text=str(error);return
            self.running=True
            self.Run.IsEnabled=False;self.CloseButton.IsEnabled=False;self.Form.IsEnabled=False
            self.Status.Text='Разделение и размещение выполняются…'
            try:
                count=execute(doc,DB,schedule,sheet,first,following,settings)
                self.finished=True
                self.Status.Text='Готово. Размещено сегментов: {}. Проверьте лист {}.'.format(count,sheet.SheetNumber)
                self.Status.Foreground=brush('087F5B')
                self.CloseButton.Content='Закрыть'
            except Exception as error:
                self.Status.Text=str(error);self.Status.Foreground=brush('B91C1C')
                self.Form.IsEnabled=True
            finally:
                self.running=False;self.CloseButton.IsEnabled=True
                if not self.finished:self.Run.IsEnabled=True

        def close_window(self,s,e):
            if not self.running:self.Close()

    Window().ShowDialog()


if __name__ == '__main__':
    main()
