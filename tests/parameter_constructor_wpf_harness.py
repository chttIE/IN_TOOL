# -*- coding: utf-8 -*-
"""Run with IronPython on Windows to exercise a real DataGrid edit and refresh."""
import clr
import os
import re
clr.AddReference('PresentationFramework')
clr.AddReference('PresentationCore')
clr.AddReference('WindowsBase')
from System.Collections.ObjectModel import ObservableCollection
from System.Windows import Point
from System.Windows.Controls import Button, DataGridCellInfo, DataGridEditingUnit, TextBox
from System.Windows.Markup import XamlReader
from System.Windows.Media import VisualTreeHelper

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
button = os.path.join(root, 'IN_TOOL.tab', 'COORD.panel', 'ParameterConstructor.pushbutton')
xaml = open(os.path.join(button, 'editor.xaml')).read().decode('utf-8-sig')
xaml = re.sub(r'\s(?:SelectionChanged|Click|CellEditEnding)="[^"]*"', '', xaml)
window = XamlReader.Parse(xaml)
window.Left = -10000
window.Top = -10000
parts = window.FindName('Parts')

class Part(object):
    label = 'source'
    prefix = ''
    suffix = ''
    separator = ''

rows = ObservableCollection[object]()
row = Part()
rows.Add(row)
parts.ItemsSource = rows
window.Show()
window.UpdateLayout()

def walk(node):
    yield node
    for index in range(VisualTreeHelper.GetChildrenCount(node)):
        for child in walk(VisualTreeHelper.GetChild(node, index)):
            yield child

parts.SelectedItem = row
parts.CurrentCell = DataGridCellInfo(row, parts.Columns[1])
assert parts.BeginEdit()
window.UpdateLayout()
editors = [node for node in walk(parts) if isinstance(node, TextBox)]
editors[0].Text = u'Пример'
source = open(os.path.join(button, 'script.py')).read().decode('utf-8-sig')
method = source[source.index('    def commit_edits(self):'):source.index('    def restore(self, data):')]
namespace = {'DataGridEditingUnit': DataGridEditingUnit}
exec ('class Controller(object):\n' + method) in namespace
controller = namespace['Controller']()
controller.Parts = parts
controller.Status = window.FindName('Status')
assert controller.commit_edits()
parts.Items.Refresh()
assert row.prefix == u'Пример'
for width in (1050, 800):
    window.Width = width
    window.UpdateLayout()
    buttons = [node for node in walk(window) if isinstance(node, Button) and node.Content in (u'↓', u'Проверить и применить')]
    assert len(buttons) == 2
    for button in buttons:
        position = button.TranslatePoint(Point(0, 0), window)
        assert position.X + button.ActualWidth <= window.ActualWidth
window.Close()
print('WPF edit and layout OK')
