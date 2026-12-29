# -*- coding: utf-8 -*-
from __future__ import unicode_literals
import os, sys, types, copy, time, tempfile, codecs
import clr
clr.AddReference('PresentationFramework')
clr.AddReference('PresentationCore')
clr.AddReference('WindowsBase')
clr.AddReferenceToFileAndPath(os.environ.get('PYREVIT_WPF_DLL') or os.path.join(os.environ['APPDATA'], 'pyRevit-Master', 'bin', 'netfx', 'engines', 'IPY2712PR', 'pyRevitLabs.IronPython.Wpf.dll'))
import wpf
# Synthetic Revit boundary; real IronPython, WPF, editor.xaml, column.xaml and Editor handlers.
# Run: ipy.exe -X:Frames tests/lookup_table_wpf_harness.py
from System import Action
from System.Windows import Window, Visibility, Rect, Point, RoutedEventArgs, DependencyProperty, WindowStartupLocation
from System.Windows.Controls import TextBlock, TextBox, DataGridCell, ContentPresenter, DataGridLength, ScrollViewer
from System.Windows.Controls.Primitives import ButtonBase, DataGridColumnHeader
from System.Windows.Input import ModifierKeys, Key
from System.Windows.Threading import DispatcherPriority
from System.Windows.Media import PixelFormats, DrawingVisual, VisualTreeHelper, VisualBrush, Stretch, BrushMappingMode
from System.Windows.Media.Imaging import RenderTargetBitmap, PngBitmapEncoder, BitmapFrame
from System.IO import FileStream, FileMode
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, 'IN_TOOL.tab', 'FAMILY.panel', 'LookupTableEditor.pushbutton')
OUT = tempfile.mkdtemp(prefix='lookup_wpf_')
sys.path.insert(0, TOOL)
sys.path.insert(0, os.path.join(ROOT, "lib"))
import lookup_table as model
import lookup_excel as excel
class Obj(object): pass
headers = ['', 'Производитель_Воздухоотводчик##NUMBER##GENERAL', 'ADSK_Наименование_полное__Ё##OTHER##', 'ADSK_Наименование краткое##OTHER##', 'ADSK_Код изделия##OTHER##', 'Размер_А##LENGTH##MILLIMETERS', 'ADSK_Масса##MASS##KILOGRAMS', 'Расход_воды##PIPING FLOW##LITERS_PER_SECOND', 'Давление##PRESSURE##PASCALS', 'Стоимость##CURRENCY##CURRENCY', 'Будущий_тип##FUTURE TYPE##FUTURE UNIT', 'Бумага##PAPER LENGTH##MILLIMETERS']
rows = [['Строка_{}'.format(i), '0.5', 'Автоматический воздухоотводчик Airvent с резьбовым присоединением_Ё_{}'.format(i), 'Краткое_имя_{}'.format(i), '001_00{}'.format(i), '25', '1.25', '0.2000000000000000001', '123456789.123456789', '1.25', '42', '1'] for i in range(9)]
exported_headers = ['', '##NUMBER##GENERAL', 'ADSK_##OTHER##', 'ADSK_##OTHER##', 'ADSK_##OTHER##', '##LENGTH##MILLIMETERS', 'ADSK_##MASS##KILOGRAMS', '##PIPING FLOW##LITERS_PER_SECOND', '##PRESSURE##PASCALS', '##CURRENCY##CURRENCY', '##FUTURE TYPE##FUTURE UNIT', '##PAPER LENGTH##MILLIMETERS']
exported_rows = [['', '0,500000', '', '', r[4], '25.000000', '1,250000', '0,2000000000000000001', '123456789,123456789', '1,250000', '42,000000', '1,000000'] for r in rows]
expected = [[r[0], e[1], r[2], r[3], r[4], e[5], e[6], e[7], e[8], e[9], e[10], e[11]] for r,e in zip(rows, exported_rows)]
name = 'Воздухоотводчик_Ё'
class Id(object):
    def __init__(self,value): self.TypeId=value
    def __eq__(self,other): return isinstance(other,Id) and self.TypeId==other.TypeId
number=Id('number'); empty=Id(''); text=Id('text')
class Spec(object):
    Number=number
    class String(object): Text=text
class Utils(object):
    @staticmethod
    def IsValidUnit(spec,unit):
        if manager.failure=='valid': raise ValueError('injected validity failure')
        return (spec.TypeId,unit.TypeId) in [('length','MILLIMETERS'),('length','INCHES'),('area','SQUARE_METERS'),('volume','CUBIC_METERS'),('angle','DEGREES'),('mass','KILOGRAMS'),('piping flow','LITERS_PER_SECOND'),('pressure','PASCALS'),('currency','CURRENCY'),('future type','FUTURE UNIT'),('paper length','MILLIMETERS')]
    @staticmethod
    def GetTypeCatalogStringForSpec(spec):
        if manager.failure=='catalog': raise ValueError('injected catalog failure')
        return spec.TypeId.upper()
    @staticmethod
    def GetTypeCatalogStringForUnit(unit): return unit.TypeId
class Header(object):
    def __init__(self,raw,owner):
        self.parts=raw.split('##'); self.Name=self.parts[0]; self.owner=owner; self.disposed=False
    def GetSpecTypeId(self):
        if self.owner.failure=='spec': raise ValueError('injected spec getter failure')
        return {'NUMBER':number,'OTHER':empty}.get(self.parts[1],Id(self.parts[1].lower()))
    def GetUnitTypeId(self):
        if self.owner.failure=='unit': raise ValueError('injected unit getter failure')
        return empty if self.parts[1] in ('NUMBER','OTHER') else Id(self.parts[2])
    def Dispose(self): self.disposed=True
class Table(object):
    def __init__(self, owner):
        self.owner=owner; self.NumberOfRows=len(owner.native_rows); self.NumberOfColumns=len(owner.native_headers); self.calls=0; self.disposed=False; self.created_headers=[]
    def GetColumnHeader(self,col):
        if self.owner.failure == 'header': raise ValueError('injected native header failure')
        result=Header(self.owner.native_headers[col], self.owner)
        self.created_headers.append(result)
        return result
    def AsValueString(self,row,col):
        self.calls+=1
        if self.owner.failure == 'cell': raise ValueError('injected native cell failure')
        return self.owner.native_rows[row][col]
    def Dispose(self): self.disposed=True
class Manager(object):
    def __init__(self): self.reset()
    def reset(self):
        self.native_headers=copy.deepcopy(headers); self.native_rows=copy.deepcopy(rows)
        self.csv_headers=copy.deepcopy(exported_headers); self.csv_rows=copy.deepcopy(exported_rows)
        self.failure=None; self.corrupt=None; self.tables=[]; self.export_calls=0; self.import_calls=0; self.existing=True
        self.export_encoding='utf-8-sig'; self.imported_encodings=[]; self.ignore_utf8_bom=False; self.rollback_pending=False; self.reject_format=None; self.reject_nonempty_first=False; self.import_formats=[]
    def GetAllSizeTableNames(self): return [u'Я_Вторая', name]
    def HasSizeTable(self,value): return self.existing and value==name
    def GetSizeTable(self,value):
        table=Table(self); self.tables.append(table); return table
    def ExportSizeTable(self,value,path):
        self.export_calls+=1
        with open(path,'wb') as stream: stream.write(model.encode_csv(self.csv_headers,self.csv_rows,';', self.export_encoding))
        return True
    def RemoveSizeTable(self,value): self.existing=False; return True
    def ImportSizeTable(self,doc,path,info):
        self.import_calls+=1
        # Match Autodesk's documented non-BOM ANSI and BOM-aware Unicode importer.
        with open(path,'rb') as stream: raw=stream.read()
        if raw.startswith(codecs.BOM_UTF8):
            self.imported_encodings.append('utf-8-sig')
            if self.ignore_utf8_bom: raw=raw[len(codecs.BOM_UTF8):].decode('cp1251','replace').encode('utf-8-sig')
        elif raw.startswith((codecs.BOM_UTF16_LE,codecs.BOM_UTF16_BE)):
            self.imported_encodings.append('utf-16')
        else:
            self.imported_encodings.append('ansi')
            raw=raw.decode('cp1251','replace').encode('utf-8-sig')
        h,r,sep,_=model.parse_csv(raw)
        encoding=self.imported_encodings[-1]; self.import_formats.append((sep, encoding))
        reason = self.reject_format(sep,encoding) if self.reject_format else None
        if self.reject_nonempty_first and h[0]: reason='InvalidHeaderSeparator'
        if reason:
            info.FamilySizeTableErrorType=reason; info.InvalidRowIndex=-1; info.InvalidColumnIndex=-1; info.InvalidHeaderText=''
            return False
        self.csv_headers=copy.deepcopy(h); self.csv_rows=copy.deepcopy(r)
        self.native_headers=copy.deepcopy(h); self.native_rows=copy.deepcopy(r); self.existing=True
        if self.corrupt=='value': self.native_rows[0][2]='CORRUPTED_NATIVE_ONLY'
        if self.corrupt=='name': self.native_headers[2]='CORRUPTED_NAME##OTHER##'
        if self.corrupt=='unit': self.native_headers[5]=self.native_headers[5].replace('MILLIMETERS','INCHES')
        if self.corrupt=='casing': self.csv_headers=[h if i==0 else '##'.join([h.split('##')[0]]+[p.lower() for p in h.split('##')[1:]]) for i,h in enumerate(self.csv_headers)]
        if self.corrupt=='description_label': self.csv_headers[0]=''; self.native_headers[0]=''
        if self.corrupt=='description_value': self.native_rows[0][0]='CORRUPTED_DESCRIPTION'
        if self.corrupt=='type': self.native_headers[2]=self.native_headers[2].split('##')[0]+'##NUMBER##GENERAL'
        if self.corrupt=='rows': self.native_rows.pop(); self.csv_rows.pop()
        if self.corrupt=='columns':
            self.native_headers.pop(); self.csv_headers.pop()
            self.native_rows=[r[:-1] for r in self.native_rows]; self.csv_rows=[r[:-1] for r in self.csv_rows]
        return True
manager=Manager()
class Status(object): Started,Committed,RolledBack,Pending=range(4)
transactions=[]
class Transaction(object):
    def __init__(self,doc,name): self.status=None; transactions.append(self)
    def Start(self):
        self.snapshot=copy.deepcopy((manager.native_headers,manager.native_rows,manager.csv_headers,manager.csv_rows,manager.existing))
        self.status=Status.Started; return self.status
    def GetStatus(self): return self.status
    def Commit(self): self.status=Status.Committed; return self.status
    def RollBack(self):
        if manager.rollback_pending:
            self.status=Status.Pending; return
        manager.native_headers,manager.native_rows,manager.csv_headers,manager.csv_rows,manager.existing=self.snapshot
        self.status=Status.RolledBack
class Managers(object):
    @staticmethod
    def GetFamilySizeTableManager(doc,identity): return manager
class WPFWindow(Window):
    def __init__(self,path): wpf.LoadComponent(self,os.path.join(TOOL,path))
pyrevit=types.ModuleType('pyrevit'); pyrevit.DB=Obj(); pyrevit.DB.IFamilyLoadOptions=object
pyrevit.DB.FamilySizeTableManager=Managers; pyrevit.DB.Transaction=Transaction; pyrevit.DB.TransactionStatus=Status
pyrevit.DB.FamilySizeTableErrorInfo=Obj
pyrevit.DB.SpecTypeId=Spec; pyrevit.DB.UnitUtils=Utils
pyrevit.forms=Obj(); pyrevit.forms.WPFWindow=WPFWindow; pyrevit.revit=Obj()
sys.modules['pyrevit']=pyrevit
ns={'__name__':'qa_lookup','__file__':os.path.join(TOOL,'script.py')}
exec(compile(open(ns['__file__'],'rb').read().decode('utf-8-sig'), ns['__file__'],'exec'),ns)
doc=Obj(); doc.IsFamilyDocument=True; doc.OwnerFamily=Obj(); doc.OwnerFamily.Name='QA_Семейство'; doc.OwnerFamily.Id=1
editor=ns['Editor'](doc); editor.may_leave=lambda: True
Utils.GetAllMeasurableSpecs=staticmethod(lambda: [number,Id('mass'),Id('piping flow')])
Utils.GetValidUnits=staticmethod(lambda spec: [Id('KILOGRAMS' if spec.TypeId=='mass' else 'LITERS_PER_SECOND')])


def render():
    editor.UpdateLayout(); editor.Dispatcher.Invoke(DispatcherPriority.ApplicationIdle, Action(lambda: None)); editor.UpdateLayout()


def walk(node):
    yield node
    for i in range(VisualTreeHelper.GetChildrenCount(node)):
        for child in walk(VisualTreeHelper.GetChild(node,i)): yield child


def content(row, column):
    col=editor.Grid.Columns[column]; item=editor.Grid.Items[row]
    editor.Grid.ScrollIntoView(item,col); render()
    result=col.GetCellContent(item)
    assert result is not None
    return result


def cell_container(block):
    current=block
    while current is not None and not isinstance(current,DataGridCell): current=VisualTreeHelper.GetParent(current)
    assert current is not None
    return current


def assert_colored(block, value):
    assert isinstance(block,TextBlock)
    actual=[]
    from System.Windows.Documents import Run
    for run in block.Inlines:
        assert isinstance(run,Run)
        brush=run.ReadLocalValue(Run.ForegroundProperty)
        color=None if brush == DependencyProperty.UnsetValue else str(brush.Color)
        actual.append((color,run.Text))
    assert u''.join(item[1] for item in actual)==value, actual
    expected_runs=[(str(ns['ALPHABET_BRUSHES'][kind].Color) if kind else None, text) for kind,text in model.alphabet_runs(value)]
    assert actual==expected_runs,(actual,expected_runs)


def screenshot(filename, window=None):
    window=window or editor
    panel=window.Content
    width,height=panel.ActualWidth,panel.ActualHeight
    bitmap=RenderTargetBitmap(int(width+32),int(height+32),96,96,PixelFormats.Pbgra32)
    background=DrawingVisual(); d=background.RenderOpen(); d.DrawRectangle(window.Background,None,Rect(0,0,bitmap.PixelWidth,bitmap.PixelHeight))
    brush=VisualBrush(panel); brush.Stretch=Stretch.Fill; brush.ViewboxUnits=BrushMappingMode.Absolute; brush.Viewbox=Rect(panel.Margin.Left,panel.Margin.Top,width,height)
    d.DrawRectangle(brush,None,Rect(16,16,width,height)); d.Close(); bitmap.Render(background)
    encoder=PngBitmapEncoder(); encoder.Frames.Add(BitmapFrame.Create(bitmap)); stream=FileStream(os.path.join(OUT,filename),FileMode.Create)
    try: encoder.Save(stream)
    finally: stream.Close()


assert editor.TablePicker.SelectedItem==name and manager.export_calls==0
editor.Left=-10000; editor.Top=-10000; editor.Width=1203; editor.Height=763; editor.ShowActivated=False; editor.Show(); render()
assert editor.name==name and editor.TablePicker.SelectedItem==name and manager.export_calls==1,editor.Notice.Text
assert editor.Notice.Visibility==Visibility.Collapsed and editor.Status.Visibility==Visibility.Collapsed
assert editor.AlphabetHighlight.IsChecked==False
before=editor.raw_rows(); assert before==expected and not editor.dirty()
assert editor.Grid.RowHeight==24
initial_width=editor.Grid.Columns[2].Width.Value
assert initial_width>editor.Grid.Columns[5].Width.Value and editor.Grid.Columns[0].Width.Value>=140
editor.Grid.Columns[2].Width=DataGridLength(222)
editor.set_rows(before,list(range(len(before)))); render(); assert editor.Grid.Columns[2].Width.Value==222
editor.Grid.Columns[2].Width=DataGridLength(initial_width)
block=content(0,2); assert block.Text==before[0][2] and block.VerticalAlignment.ToString()=='Center'
print('PASS: opens first sorted table, auto widths from headers and rows, manual width retained, compact centered display, quiet status')
editor.focus_cell(0,2); render()
block=content(0,2); cell=cell_container(block)
assert str(cell.Background.Color)==str(ns['CELL_SELECTED'].Color) and str(block.Foreground.Color)==str(ns['CELL_TEXT'].Color)
editor.AlphabetHighlight.IsChecked=True; render(); assert_colored(content(0,2), before[0][2])
assert editor.Grid.Columns[2].OnCopyingCellClipboardContent(editor.Grid.Items[0])==before[0][2]
assert editor.raw_rows()==before and not editor.dirty()
editor.AlphabetHighlight.IsChecked=False; render(); block=content(0,2); assert block.Text==before[0][2] and block.Inlines.Count==1
editor.AlphabetHighlight.IsChecked=True
assert editor.Grid.BeginEdit(); render(); box=content(0,2)
assert isinstance(box,TextBox) and str(box.Foreground.Color)=='#FF000000'
assert str(box.Background.Color)=='#FFFFFFFF'
assert box.VerticalContentAlignment.ToString()=='Center'
assert str(box.SelectionBrush.Color)==str(ns['EDIT_SELECTION'].Color) and box.SelectionOpacity==0.35
if hasattr(box,'SelectionTextBrush'): assert str(box.SelectionTextBrush.Color)=='#FF000000'
box.Text=u'Рaз-12, Ёёéß ΩØ'; editor.commit_grid(); render(); assert editor.raw_rows()[0][2]==box.Text
assert_colored(content(0,2),u'Рaз-12, Ёёéß ΩØ')
editor.SearchBox.Text=u'Рaз'; editor.find_next(None,None); assert editor.current_position()==(0,2)
hits=model.find_replace_hits(editor.raw_rows(),u'Рaз',u'Тeст'); assert editor.replace_cells(hits)==1
render(); assert_colored(content(0,2),u'Тeст-12, Ёёéß ΩØ')
editor.focus_cell(0,5); render(); assert editor.Grid.BeginEdit(); render(); box=content(0,5)
if hasattr(box,'IsInactiveSelectionHighlightEnabled'): box.IsInactiveSelectionHighlightEnabled=True
box.SelectAll(); render(); assert box.SelectionLength==len(box.Text)
screenshot('lookup_text_selection.png'); editor.commit_grid(); render()
print('PASS: color toggle, mixed alphabets, native editing, copy, search/replace, unchanged source data; selection contrast')

# Real routed header click; Ctrl and Shift branches are driven with their WPF modifier flags.
content(0,2)
header=next(n for n in walk(editor.Grid) if isinstance(n,DataGridColumnHeader) and n.Column==editor.Grid.Columns[2])
header.RaiseEvent(RoutedEventArgs(ButtonBase.ClickEvent,header)); render()
assert editor._selected_headers==set([2]) and editor.Grid.SelectedCells.Count==len(rows)
editor.select_header(editor.Grid.Columns[3],ModifierKeys.Control)
assert editor._selected_headers==set([2,3]) and editor.Grid.SelectedCells.Count==len(rows)*2
editor.select_header(editor.Grid.Columns[5],ModifierKeys.Shift)
assert editor._selected_headers==set([3,4,5]) and editor.Grid.SelectedCells.Count==len(rows)*3
editor.select_header(editor.Grid.Columns[4],ModifierKeys.Control)
assert editor._selected_headers==set([3,5]) and editor.Grid.SelectedCells.Count==len(rows)*2
snapshot=editor.raw_rows(); editor.delete_row(None,None); assert editor.raw_rows()==snapshot
editor.AlphabetHighlight.IsChecked=False; render(); assert editor.Grid.SelectedCells.Count==len(rows)*2
editor.AlphabetHighlight.IsChecked=True; render(); assert editor.Grid.SelectedCells.Count==len(rows)*2
print('PASS: actual header routed click, Ctrl/Shift ranges, row deletion protected, toggle retains selection')

# Compact layout and themed ComboBox, including a real drop-down and a selected item.
editor.notify(''); editor.SearchHint.Text='Найдено: 12500'
for width in (1203,900):
    editor.Width=width; render()
    for control in (editor.TablePicker,editor.TableState,editor.FamilySubtitle,editor.AlphabetHighlight,editor.AddColumnButton,editor.DeleteColumnButton,editor.SearchBox,editor.ReplaceButton):
        point=control.TranslatePoint(Point(0,0),editor)
        assert point.X>=0 and point.X+control.ActualWidth<=editor.ActualWidth+1, (width,control.Name,point.X,control.ActualWidth)
    assert editor.Grid.ActualHeight>500, (width,editor.Grid.ActualHeight)
    frame=editor.TablePicker.Template.FindName('Frame',editor.TablePicker)
    assert str(frame.Background.Color)=='#FFFFFFFF'
    shown=[c for c in walk(frame) if isinstance(c,ContentPresenter)]
    assert shown and shown[0].VerticalAlignment.ToString()=='Center'
    assert editor.TableState.VerticalAlignment.ToString()=='Center'
    picker_y=editor.TablePicker.TranslatePoint(Point(0,0),editor).Y
    search_y=editor.SearchBox.TranslatePoint(Point(0,0),editor).Y
    assert abs(picker_y-search_y)<3 and editor.TablePicker.ActualWidth<=260
    if width==900:
        editor.SearchHint.Text='Найдено: 1'; render(); screenshot('lookup_narrow.png')
editor.TablePicker.IsDropDownOpen=True; render()
assert editor.TablePicker.Template.FindName('PART_Popup',editor.TablePicker).IsOpen
editor.TablePicker.IsDropDownOpen=False; render()
editor.Width=1203; editor.focus_cell(0,2); editor.notify(''); editor.SearchHint.Text='Найдено: 1'; render()
scroll=next(n for n in walk(editor.Grid) if isinstance(n,ScrollViewer)); scroll.ScrollToHorizontalOffset(0); render(); screenshot('lookup_compact_alphabet.png')
editor.select_header(editor.Grid.Columns[3],getattr(ModifierKeys,'None')); render(); screenshot('lookup_selected_column.png')
print('PASS: compact layout 900/1203px, dropdown opens, chosen text centered, screenshot')


def assert_shared_combo(window, box, select_index=None, capture=None):
    window.UpdateLayout(); box.ApplyTemplate()
    frame=box.Template.FindName('Frame',box)
    popup=box.Template.FindName('PART_Popup',box)
    assert frame is not None and popup is not None
    assert str(frame.Background.Color)=='#FFFFFFFF' and frame.CornerRadius.TopLeft==5
    assert box.VerticalContentAlignment.ToString()=='Center'
    assert window.FindResource('IN_TOOL.Brush.Accent') is not None
    box.IsDropDownOpen=True; window.UpdateLayout()
    box.Dispatcher.Invoke(DispatcherPriority.ApplicationIdle, Action(lambda: None))
    assert popup.IsOpen and str(frame.BorderBrush.Color)=='#FF2563EB'
    assert str(popup.Child.Background.Color)=='#FFFFFFFF'
    if select_index is not None:
        box.SelectedIndex=select_index
        window.UpdateLayout(); box.Dispatcher.Invoke(DispatcherPriority.ApplicationIdle, Action(lambda: None))
        assert box.SelectedIndex==select_index
        item=box.ItemContainerGenerator.ContainerFromIndex(select_index)
        assert item is not None
        item.ApplyTemplate()
        item_frame=item.Template.FindName('ItemFrame',item)
        assert item_frame is not None and str(item_frame.Background.Color)=='#FFDBEAFE'
    box.IsDropDownOpen=False; window.UpdateLayout()
    assert not popup.IsOpen
    if capture: screenshot(capture,window)

# Actual modal add and guarded deletion. Existing mock transaction verifies the exact imported schema.
original_dialog=ns['ColumnDialog']
class AutoColumnDialog(original_dialog):
    def __init__(self,parent):
        original_dialog.__init__(self,parent)
        self.WindowStartupLocation=WindowStartupLocation.Manual; self.Left=-10000; self.Top=-10000; self.ShowActivated=False
        def confirm():
            assert self.ColumnType.SelectedIndex==0 and self.UnitPanel.Visibility==Visibility.Collapsed
            assert_shared_combo(self,self.ColumnType,0,'lookup_column_type_styled.png')
            self.ColumnName.Text=self.editor.headers[2].split('##')[0]; self.accept(None,None); assert self.ErrorText.Text
            self.ColumnName.Text=u'Новое поле'; self.accept(None,None)
        self.Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,Action(confirm))
ns['ColumnDialog']=AutoColumnDialog
prior_headers=list(editor.headers); prior_rows=editor.raw_rows(); baseline_headers=list(editor.baseline_headers)
editor.add_column(None,None); render()
assert editor.headers==prior_headers+[u'Новое поле##OTHER##'] and editor.raw_rows()==[r+[''] for r in prior_rows]
assert manager.import_calls==0 and editor.baseline_headers==baseline_headers and editor.dirty()
class AutoNumericDialog(original_dialog):
    def __init__(self,parent):
        original_dialog.__init__(self,parent)
        self.WindowStartupLocation=WindowStartupLocation.Manual; self.Left=-10000; self.Top=-10000; self.ShowActivated=False
        def confirm():
            self.ColumnType.SelectedIndex=next(i for i,(_,kind,_) in enumerate(self.catalog) if kind=='MASS')
            assert self.UnitPanel.Visibility==Visibility.Visible and self.ColumnUnit.SelectedIndex==-1
            self.ColumnName.Text=u'Вес'; self.accept(None,None); assert self.ErrorText.Text
            assert_shared_combo(self,self.ColumnType,self.ColumnType.SelectedIndex)
            assert_shared_combo(self,self.ColumnUnit,0,'lookup_column_unit_styled.png'); self.accept(None,None)
        self.Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,Action(confirm))
ns['ColumnDialog']=AutoNumericDialog
editor.add_column(None,None); render(); assert editor.headers[-1]==u'Вес##MASS##KILOGRAMS'
for row in editor.active_rows(): row['C{}'.format(len(editor.headers)-1)]='0'
editor.select_header(editor.Grid.Columns[0],getattr(ModifierKeys,'None')); assert not editor.DeleteColumnButton.IsEnabled
snapshot=(list(editor.headers),editor.raw_rows()); editor.delete_column(None,None); assert snapshot==(editor.headers,editor.raw_rows())
editor.select_header(editor.Grid.Columns[1],getattr(ModifierKeys,'None')); assert editor.DeleteColumnButton.IsEnabled
# Real styled dialogs and keyboard/close defaults, then deterministic outcomes for workflow checks.
original_ask=ns['ask_confirmation']; original_confirm=ns['ConfirmDialog']; Result=ns['MessageBoxResult']
for action, cancel, expected_answer in [('yes','Отмена',Result.Yes),('no','Отмена',Result.No),('cancel','Отмена',Result.Cancel),('escape','Отмена',Result.Cancel),('escape',None,Result.No),('close',None,Result.No)]:
    d=original_confirm(editor,u'Несохранённые изменения',u'В таблице есть изменения. Применить их к семейству?',u'Применить',u'Не сохранять',cancel)
    d.WindowStartupLocation=WindowStartupLocation.Manual; d.Left=-10000; d.Top=-10000; d.ShowActivated=False
    def choose_dialog():
        assert d.Owner==editor and d.safe_button.IsDefault
        assert d.CancelButton.Visibility==(Visibility.Visible if cancel else Visibility.Collapsed)
        if action=='yes': screenshot('lookup_confirm_apply.png',d)
        if action in ('yes','no','cancel'):
            button={'yes':d.YesButton,'no':d.NoButton,'cancel':d.CancelButton}[action]
            button.RaiseEvent(RoutedEventArgs(ButtonBase.ClickEvent,button))
        elif action=='escape':
            key=Obj(); key.Key=Key.Escape; key.Handled=False; d.on_key_down(None,key); assert key.Handled
        else: d.Close()
    d.Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,Action(choose_dialog)); d.ShowDialog(); assert d.answer==expected_answer,(action,d.answer)
replace_dialog=ns['ReplaceDialog'](editor); replace_dialog.WindowStartupLocation=WindowStartupLocation.Manual; replace_dialog.Left=-10000; replace_dialog.Top=-10000; replace_dialog.ShowActivated=False
class AutoNestedConfirm(original_confirm):
    def __init__(self,parent,*args):
        original_confirm.__init__(self,parent,*args)
        assert self.Owner==replace_dialog and self.YesButton.Style==editor.Resources['Primary']
        self.WindowStartupLocation=WindowStartupLocation.Manual; self.Left=-10000; self.Top=-10000; self.ShowActivated=False
        def choose_nested(): screenshot('lookup_confirm_replace.png',self); self.choose_no(None,None)
        self.Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,Action(choose_nested))
ns['ConfirmDialog']=AutoNestedConfirm
def nested_call():
    assert replace_dialog.Scope.Items.Count>=2
    assert_shared_combo(replace_dialog,replace_dialog.Scope,1,'lookup_scope_styled.png')
    replace_dialog.Scope.SelectedIndex=0
    answer=original_ask(replace_dialog,u'Заменить всё',u'Заменить все совпадения в черновике?',u'Заменить всё',u'Отмена'); assert answer==Result.No
    replace_dialog.Close()
replace_dialog.Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,Action(nested_call)); replace_dialog.ShowDialog(); ns['ConfirmDialog']=original_confirm
class Confirm(object):
    response=Result.No
    @staticmethod
    def Show(*args, **kwargs): return Confirm.response
ns['ask_confirmation']=Confirm.Show
Confirm.response=Result.Cancel; assert ns['Editor'].may_leave(editor)==False
Confirm.response=Result.No; assert ns['Editor'].may_leave(editor)==True
saved_apply=editor.do_apply; confirmed=[]; editor.do_apply=lambda: confirmed.append(True) or True
Confirm.response=Result.Yes; assert ns['Editor'].may_leave(editor)==True and confirmed==[True]
editor.do_apply=saved_apply; Confirm.response=Result.No
print('PASS: styled owner-modal Yes/No/Cancel, Esc and close safe defaults, nested replace owner, unsaved-choice semantics')
editor.delete_column(None,None); assert snapshot==(editor.headers,editor.raw_rows())
Confirm.response=ns['MessageBoxResult'].Yes
editor.delete_column(None,None); render()
assert editor.headers==snapshot[0][:1]+snapshot[0][2:] and editor.raw_rows()==[r[:1]+r[2:] for r in snapshot[1]]
assert editor.baseline_headers==baseline_headers and editor.dirty()
draft=(list(editor.headers),editor.raw_rows()); original_native=copy.deepcopy((manager.native_headers,manager.native_rows))
manager.corrupt='name'; assert editor.do_apply() is False and transactions[-1].status==Status.RolledBack
assert original_native==(manager.native_headers,manager.native_rows) and draft==(editor.headers,editor.raw_rows()) and editor.dirty()
manager.corrupt=None; assert editor.do_apply(),editor.Notice.Text
assert transactions[-1].status==Status.Committed and not editor.dirty()
assert editor.baseline_headers==editor.headers and manager.native_headers==editor.headers and manager.native_rows==editor.raw_rows()
print('PASS: text/mass modal, duplicate rejection, key protected, deletion cancel/confirm, structural apply and exact rollback')

# Value-only edit: Revit may canonicalize the first CSV description label but not its data.
value_headers=[u'Описание']+headers[1:8]
value_rows=[list(rows[i%len(rows)][:8]) for i in range(20)]
for i,r in enumerate(value_rows): r[0]=u'Описание строки {}'.format(i)
for mode, reason in [('description_label',''),('description_value','строке 2, столбце 1'),('name','имя столбца 3'),('type','столбец 3, тип'),('unit','столбец 6, единица'),('rows','строк ожидалось 20, получено 19'),('columns','столбцов ожидалось 8, получено 7'),('value','строке 2, столбце 3')]:
    manager.reset(); manager.native_headers=copy.deepcopy(value_headers); manager.csv_headers=copy.deepcopy(value_headers)
    manager.native_rows=copy.deepcopy(value_rows); manager.csv_rows=copy.deepcopy(value_rows)
    assert editor.load_table(name),editor.Notice.Text
    assert editor.headers==value_headers and editor.raw_rows()==value_rows
    editor.data.Rows[4]['C2']=u'Новое полное имя'; editor.data.Rows[4]['C3']=u'Новое краткое'
    draft=copy.deepcopy(editor.raw_rows()); manager.corrupt=mode
    result=editor.do_apply()
    if mode=='description_label':
        assert result and transactions[-1].status==Status.Committed,editor.Notice.Text
        assert manager.native_headers==['']+value_headers[1:] and manager.native_rows==draft and not editor.dirty()
        assert manager.native_rows[4][0]==value_rows[4][0]
    else:
        assert not result and reason in editor.Notice.Text,(mode,editor.Notice.Text)
        assert transactions[-1].status==Status.RolledBack and manager.native_headers==value_headers and manager.native_rows==value_rows
        assert editor.raw_rows()==draft and editor.dirty()
print('PASS: actual value-only Apply 20x8 accepts Revit description-label normalization; rejects first-cell, name/type/unit, row/column and text changes with exact rollback reason')

# Reproduce the actual Cyrillic corruption with no BOM, then validate the new transaction path.
enc_headers=list(value_headers); enc_headers[1]=u'Производитель_Запорный клапан##OTHER##'
enc_rows=copy.deepcopy(value_rows)
for i,r in enumerate(enc_rows): r[1]=u'Производитель ООО {}'.format(i)
def prepare_encoding_trial(ignore_utf8=False, pending=False, ascii_headers=False):
    selected_headers=([u'Description']+[u'C{}##{}'.format(i,h.split('##',1)[1]) for i,h in enumerate(enc_headers[1:],1)]) if ascii_headers else enc_headers
    manager.reset(); manager.native_headers=copy.deepcopy(selected_headers); manager.csv_headers=copy.deepcopy(selected_headers)
    manager.native_rows=copy.deepcopy(enc_rows); manager.csv_rows=copy.deepcopy(enc_rows)
    manager.export_encoding='utf-8'; manager.ignore_utf8_bom=ignore_utf8; manager.rollback_pending=pending
    assert editor.load_table(name),editor.Notice.Text
    assert editor.encoding=='utf-8' and editor.headers==selected_headers and editor.raw_rows()==enc_rows
    editor.data.Rows[4]['C2']=u'Клапан Ёж µ Ø é Ω'; editor.data.Rows[4]['C3']=u'Краткое имя ABC'
    return copy.deepcopy(editor.raw_rows())
enc_draft=prepare_encoding_trial()
legacy_path=os.path.join(OUT,model.table_name(name)+'.csv'); verification=os.path.join(OUT,'qa_verify_encoding.csv')
with open(legacy_path,'wb') as stream: stream.write(model.encode_csv(enc_headers,enc_draft,',','utf-8'))
try:
    model.apply_table(doc,pyrevit.DB,name,legacy_path,lambda manager: model.verify_recovered_export(manager,name,verification,enc_headers,enc_draft,db=pyrevit.DB))
    raise AssertionError('Unmarked UTF-8 incorrectly accepted')
except model.ImportEncodingError:
    assert transactions[-1].status==Status.RolledBack and manager.imported_encodings==['ansi']
    assert manager.native_headers==enc_headers and manager.native_rows==enc_rows
assert editor.do_apply(),editor.Notice.Text
assert manager.imported_encodings==['ansi','utf-8-sig'] and manager.native_headers==['']+enc_headers[1:] and manager.native_rows==enc_draft and not editor.dirty()
class CsvSaveDialog(object):
    def ShowDialog(self):
        self.FileName=os.path.join(OUT,model.table_name(name)+'.csv'); return True
saved_dialog=ns['SaveFileDialog']; ns['SaveFileDialog']=CsvSaveDialog
editor.export_csv(None,None); ns['SaveFileDialog']=saved_dialog
with open(os.path.join(OUT,model.table_name(name)+'.csv'),'rb') as stream: exported_csv=stream.read()
assert exported_csv.startswith(codecs.BOM_UTF8) and model.parse_csv(exported_csv)[:2]==(enc_headers,enc_draft)

enc_draft=prepare_encoding_trial(ignore_utf8=True); tx_start=len(transactions)
assert editor.do_apply(),editor.Notice.Text
assert manager.imported_encodings==['utf-8-sig','utf-16'] and [tx.status for tx in transactions[tx_start:]]==[Status.RolledBack,Status.Committed]
assert manager.native_headers==['']+enc_headers[1:] and manager.native_rows==enc_draft and not editor.dirty()
# ASCII metadata cannot trigger the header branch; test the verifier's exact text-cell detection.
enc_draft=prepare_encoding_trial(ignore_utf8=True,ascii_headers=True); ascii_schema=list(editor.headers); tx_start=len(transactions)
assert editor.do_apply(),editor.Notice.Text
assert manager.imported_encodings==['utf-8-sig','utf-16'] and [tx.status for tx in transactions[tx_start:]]==[Status.RolledBack,Status.Committed]
assert manager.native_headers==['']+ascii_schema[1:] and manager.native_rows==enc_draft and not editor.dirty()
enc_draft=prepare_encoding_trial(ignore_utf8=True,pending=True); tx_start=len(transactions)
assert not editor.do_apply() and u'Повтор импорта запрещён' in editor.Notice.Text
assert manager.imported_encodings==['utf-8-sig'] and len(transactions)==tx_start+1 and transactions[-1].status==Status.Pending and editor.dirty()
print('PASS: actual Cyrillic mojibake from unmarked UTF-8 reproduces; signed CSV export + UTF-8 BOM apply exact; UTF-16 BOM fallback on headers or text only after rollback; no retry when rollback unconfirmed')

# Real Revit 2022 requires an empty first header. U+FEFF plus BOM reproduced
# InvalidHeaderSeparator in the native API; the canonical writer fixes that case.
for first in (u'\ufeff', u'Описание'):
    enc_draft=prepare_encoding_trial(); editor.headers[0]=first; editor.baseline_headers[0]=first
    manager.reject_nonempty_first=True; tx_start=len(transactions)
    assert editor.do_apply(),editor.Notice.Text
    assert manager.native_headers==['']+enc_headers[1:] and manager.native_rows==enc_draft
    assert manager.imported_encodings==['utf-8-sig'] and len(transactions)==tx_start+1
    assert transactions[-1].status==Status.Committed
# Real native error now triggers confirmed rollback and an exact alternative.
enc_draft=prepare_encoding_trial(); manager.reject_format=lambda sep,enc: 'InvalidHeaderSeparator' if enc=='utf-8-sig' else None; tx_start=len(transactions)
assert editor.do_apply(),editor.Notice.Text
assert manager.imported_encodings==['utf-8-sig','utf-16'] and [tx.status for tx in transactions[tx_start:]]==[Status.RolledBack,Status.Committed]
assert manager.native_rows==enc_draft
enc_draft=prepare_encoding_trial(); editor.data.Rows[4]['C2']=u'Клапан Ёж'; enc_draft=copy.deepcopy(editor.raw_rows())
manager.reject_format=lambda sep,enc: 'InvalidHeaderSeparator' if enc!='ansi' else None; tx_start=len(transactions)
assert editor.do_apply(),editor.Notice.Text
assert manager.imported_encodings==['utf-8-sig','utf-16','ansi'] and [tx.status for tx in transactions[tx_start:]]==[Status.RolledBack,Status.RolledBack,Status.Committed]
assert manager.native_rows==enc_draft
# Revit 2020 gets the Autodesk-recommended UTF-16 BOM first, without a
# speculative failed UTF-8 import; fallback still requires a proven rollback.
doc.Application=Obj(); doc.Application.VersionNumber='2020'
try:
    enc_draft=prepare_encoding_trial(); editor.data.Rows[4]['C2']=u'Клапан Ёж'; enc_draft=copy.deepcopy(editor.raw_rows()); tx_start=len(transactions)
    manager.reject_format=lambda sep,enc: 'InvalidHeaderSeparator' if enc=='utf-16' else None
    assert editor.do_apply(),editor.Notice.Text
    assert manager.imported_encodings==['utf-16','ansi'] and [tx.status for tx in transactions[tx_start:]]==[Status.RolledBack,Status.Committed]
    assert manager.native_rows==enc_draft
finally:
    del doc.Application
enc_draft=prepare_encoding_trial(); orig=editor.delimiter
manager.reject_format=lambda sep,enc: 'InvalidHeaderSeparator' if sep==orig else None; tx_start=len(transactions)
assert editor.do_apply(),editor.Notice.Text
assert manager.imported_encodings==['utf-8-sig','utf-16','utf-8-sig'] and len(set(sep for sep,enc in manager.import_formats))==2
assert manager.native_rows==enc_draft
enc_draft=prepare_encoding_trial(pending=True); manager.reject_format=lambda sep,enc:'InvalidHeaderSeparator'; tx_start=len(transactions)
assert not editor.do_apply() and u'Повтор импорта запрещён' in editor.Notice.Text
assert len(transactions)==tx_start+1 and transactions[-1].status==Status.Pending and editor.dirty()
enc_draft=prepare_encoding_trial(); manager.reject_format=lambda sep,enc:'InvalidHeader'; tx_start=len(transactions)
assert not editor.do_apply() and len(transactions)==tx_start+1 and transactions[-1].status==Status.RolledBack and editor.dirty()
print('PASS: canonical first header, exact native separator error fallback, strict ANSI, safe alternate delimiter, unrelated errors and unconfirmed rollback stop')

editor.notify(''); manager.reset(); assert editor.load_table(name),editor.Notice.Text

# Enough data to force WPF row and column recycling; only visible display blocks are recolored.
large=[list(editor.raw_rows()[0]) for _ in range(12500)]
for i,r in enumerate(large): r[0]=u'Строка {} width'.format(i); r[2]=u'Наименование ABC-{}'.format(i)
large[0][1]=u'НачалоStart'; large[-1][1]=u'КонецEnd12'
editor.baseline_headers=list(editor.headers); editor.baseline=copy.deepcopy(large)
start=time.time(); editor.set_rows(large,list(range(len(large)))); render(); print('Large grid and automatic sizes {:.3f}s'.format(time.time()-start))
assert_colored(content(0,1),large[0][1]); assert_colored(content(len(large)-1,1),large[-1][1])
editor.AlphabetHighlight.IsChecked=False; render(); assert content(0,1).Text==large[0][1]
editor.AlphabetHighlight.IsChecked=True; render(); assert_colored(content(len(large)-1,1),large[-1][1])
start=time.time(); editor.select_header(editor.Grid.Columns[1],getattr(ModifierKeys,'None')); elapsed=time.time()-start
assert editor.Grid.SelectedCells.Count==len(large) and editor.raw_rows()==large and not editor.dirty()
print('PASS: 12500 rows, recycled content, full-column selection {:.3f}s'.format(elapsed))
# A schema-only draft is dirty even if there are no data rows, and empty columns remain selectable.
empty_headers=list(editor.headers); editor.baseline_headers=list(empty_headers); editor.baseline=[]
editor.set_rows([],[]); render()
manager.native_headers=copy.deepcopy(empty_headers); manager.csv_headers=copy.deepcopy(empty_headers)
manager.native_rows=[]; manager.csv_rows=[]
new_headers,new_rows=model.add_column(editor.headers,[],u'Пустое поле##OTHER##')
editor.change_columns(new_headers,new_rows); assert editor.raw_rows()==[] and editor.dirty()
editor.select_header(editor.Grid.Columns[len(new_headers)-1],getattr(ModifierKeys,'None')); assert editor.DeleteColumnButton.IsEnabled
editor.delete_column(None,None); assert editor.headers==empty_headers and not editor.dirty()
editor.change_columns(new_headers,new_rows); assert editor.do_apply(),editor.Notice.Text
assert editor.headers==new_headers and editor.baseline_headers==new_headers and not editor.dirty()
print('PASS: zero-row header selection, schema-only dirty detection and apply')
print(OUT); editor.Close()
