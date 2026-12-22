# -*- coding: utf-8 -*-
import clr, os, re
import copy
clr.AddReference('PresentationFramework'); clr.AddReference('PresentationCore'); clr.AddReference('WindowsBase')
from System.Collections.ObjectModel import ObservableCollection
from System.Windows.Markup import XamlReader
from System.Windows import Point
from System.Windows.Controls import Button, DataGridCellInfo, DataGridEditingUnit, TextBox
from System.Windows.Media import VisualTreeHelper
from System.Windows.Threading import DispatcherPriority
from System import Action
from System.Windows.Media import PixelFormats
from System.Windows.Media.Imaging import RenderTargetBitmap, PngBitmapEncoder, BitmapFrame
from System.IO import FileStream, FileMode
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
xaml = open(os.path.join(root, 'IN_TOOL.tab', 'PARAMETER.panel', 'ParameterConstructor.pushbutton', 'editor.xaml')).read().decode('utf-8-sig')
xaml = re.sub(r'\s(?:SelectionChanged|Click|CellEditEnding|TextChanged|KeyDown|PreviewKeyDown)="[^"]*"', '', xaml)
w = XamlReader.Parse(xaml)
w.Content.Background = w.Background
w.Left = -10000; w.Top = -10000
source = open(os.path.join(root, 'IN_TOOL.tab', 'PARAMETER.panel', 'ParameterConstructor.pushbutton', 'script.py')).read().decode('utf-8-sig')
namespace = {}
exec source[source.index('class Part(object):'):source.index('\ndef item(')] in namespace
Part = namespace['Part']
exec source[source.index('class StrategyItem(object):'):source.index('\nclass Preview(')] in namespace
StrategyItem = namespace['StrategyItem']
namespace['copy'] = copy
exec ('class BaselineCheck(object):\n' + source[source.index('    def begin_edit('):source.index('    def confirm_navigation(')]) in namespace
baseline_check = namespace['BaselineCheck'](); baseline_check.current_name = 'x'; baseline_check.editing = False
original = {'parts': [{'separator': u' · ', 'label': u'Мощность °C Ø'}]}
baseline_check.draft = lambda: original
baseline_check.set_editing = lambda value: None
baseline_check.refresh_strategies = lambda: None
baseline_check.begin_edit(None, None)
assert baseline_check.baseline == original and baseline_check.baseline is not original
rows = ObservableCollection[object]()
rows.Add(Part(dict(label=u'ADSK_Наименование', separator=u' · '))); rows.Add(Part(dict(label=u'ADSK_Номинальная мощность', suffix=u' Вт')))
rows[0].can_move_up = False; rows[1].can_move_down = False
w.FindName('Parts').ItemsSource = rows
for index, name in enumerate((u'Наименование с мощностью', u'Марка и размер', u'Описание оборудования')): w.FindName('StrategyList').Items.Add(StrategyItem(index, name, index == 0, True))
w.FindName('StrategyList').SelectedIndex = 0
for control, val in [('StrategyName', u'Наименование с мощностью'), ('EditorTitle', u'Наименование с мощностью'), ('Count', u'Элементов: 28'), ('TargetType', u'Текст'), ('ExampleCaption', u'ДЕМО · Конвектор · заполнено 2/2'), ('ExampleBefore', u'Сейчас: Конвектор'), ('Example', u'Конвектор · 3231 Вт'), ('Mode', u'Составной текст'), ('Status', u'Демонстрационные данные')]: w.FindName(control).Text = val
for control, val in [('Category', u'Оборудование'), ('Scope', u'Активный вид'), ('Target', u'ADSK_Примечание'), ('Source', u'ADSK_Наименование')]:
 box=w.FindName(control); box.Items.Add(val); box.SelectedIndex=0
w.Show(); w.UpdateLayout(); w.Dispatcher.Invoke(DispatcherPriority.ApplicationIdle, Action(lambda: None)); w.UpdateLayout()
def walk(node):
 yield node
 for index in range(VisualTreeHelper.GetChildrenCount(node)):
  for child in walk(VisualTreeHelper.GetChild(node, index)): yield child
parts = w.FindName('Parts')
parts.CurrentCell = DataGridCellInfo(rows[0], parts.Columns[0]); assert parts.BeginEdit()
w.UpdateLayout()
editors = [node for node in walk(parts) if isinstance(node, TextBox)]
editors[0].Text = u'Проверка'
assert parts.CommitEdit(DataGridEditingUnit.Cell, True) and parts.CommitEdit(DataGridEditingUnit.Row, True)
assert rows[0].prefix == u'Проверка'
rows[0].prefix = ''; parts.Items.Refresh(); w.UpdateLayout()
row_buttons = [node for node in walk(parts) if isinstance(node, Button) and node.DataContext in rows]
assert any(node.DataContext == rows[0] and not node.IsEnabled for node in row_buttons)
assert any(node.DataContext == rows[1] and not node.IsEnabled for node in row_buttons)
method_source = source[source.index('    def move(self, row, offset):'):source.index('    def on_composition_changed(')]
exec ('class Controller(object):\n' + method_source) in namespace
controller = namespace['Controller'](); controller.rows = rows; controller.Parts = parts; controller.editing = True
controller.commit_edits = lambda: True; controller.example = lambda: None
class Sender(object): pass
sender = Sender(); sender.DataContext = rows[1]; moved = rows[1]
controller.move_part_up(sender, None)
assert rows[0] == moved and not rows[0].can_move_up and not rows[1].can_move_down
controller.move_part_down(sender, None)
assert rows[1] == moved
exec ('class Modes(object):\n' + source[source.index('    def set_editing('):source.index('    def begin_edit(')]) in namespace
mode = namespace['Modes'](); mode.rows = rows; mode.current_name = u'Наименование с мощностью'; mode.update_rows = controller.update_rows
from System.Windows import Visibility
namespace['Visibility'] = Visibility
for name in ('Category', 'Scope', 'Target', 'Source', 'AddSourceButton', 'Parts', 'StrategyName', 'EditorTitle', 'EditButton', 'CancelEditButton', 'RunStrategyButton'):
 setattr(mode, name, w.FindName(name))
for editing in (False, True):
 controller.editing = editing; mode.set_editing(editing)
 listing=w.FindName('StrategyList'); listing.Items.Clear()
 for index, name in enumerate((u'Наименование с мощностью', u'Марка и размер', u'Описание оборудования')): listing.Items.Add(StrategyItem(index, name, index == 0, editing))
 listing.SelectedIndex = 0
 for width in (1160, 1000):
  w.Width = width; w.UpdateLayout(); w.Dispatcher.Invoke(DispatcherPriority.ApplicationIdle, Action(lambda: None)); w.UpdateLayout()
  button = w.FindName('RunStrategyButton'); point = button.TranslatePoint(Point(0, 0), w)
  assert point.X >= 0 and point.X + button.ActualWidth <= w.ActualWidth
  content = w.Content
  bitmap=RenderTargetBitmap(int(content.ActualWidth), int(content.ActualHeight), 96, 96, PixelFormats.Pbgra32); bitmap.Render(content)
  encoder=PngBitmapEncoder(); encoder.Frames.Add(BitmapFrame.Create(bitmap)); path=os.path.join(os.environ['TEMP'], 'parameter_constructor_demo_%s_%d.png' % ('edit' if editing else 'view', width)); stream=FileStream(path, FileMode.Create); encoder.Save(stream); stream.Close(); print(path)
w.Close()
