# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import os
import shutil
import tempfile

from pyrevit import DB, forms, revit
import clr
clr.AddReference('System.Data')
clr.AddReference('System.Windows.Forms')
from System import String, Array, Object, Action
from System.Data import DataTable, DataRowState
from System.Windows import MessageBoxResult, Visibility, SystemParameters, DependencyProperty, RoutedEventHandler, VerticalAlignment, FlowDirection, FontWeights, FontStyles, FontStretches, SystemColors
from System.Windows.Input import Keyboard, Key, ModifierKeys
from System.Windows.Media import Brushes, SolidColorBrush, Color, FormattedText, Typeface
from System.Globalization import CultureInfo
from System.Windows.Controls import DataGridTextColumn, DataGridEditingUnit, DataGridLength, DataGridCellInfo, TextBlock, TextBox
from System.Windows.Controls.Primitives import ButtonBase, DataGridColumnHeader
from System.Windows.Data import Binding, BindingOperations, BindingMode, MultiBinding, IMultiValueConverter
from System.Windows.Documents import Run
from System.Windows.Threading import DispatcherPriority
from Microsoft.Win32 import OpenFileDialog, SaveFileDialog

import lookup_table as model
import lookup_excel as excel
from style import apply_wpf_theme


def frozen_brush(r, g, b):
    brush = SolidColorBrush(Color.FromRgb(r, g, b)); brush.Freeze()
    return brush


CELL_TEXT = frozen_brush(24, 35, 51)
CELL_SELECTED = frozen_brush(219, 234, 254)
CELL_BORDER = frozen_brush(37, 99, 235)
# Contrast exceeds 4.5:1 for both black and white selection glyphs in different WPF hosts.
EDIT_SELECTION = frozen_brush(57, 113, 220)
ALPHABET_BRUSHES = {'cyrillic': frozen_brush(0, 122, 47), 'latin': frozen_brush(208, 0, 0)}


class AlphabetDisplayValues(IMultiValueConverter):
    def Convert(self, values, target_type, parameter, culture):
        return tuple(values)

    def ConvertBack(self, value, target_types, parameter, culture):
        raise NotImplementedError()


class AlphabetTextColumn(DataGridTextColumn):
    def __init__(self, checkbox):
        self.checkbox = checkbox

    def GenerateElement(self, cell, item):
        block = super(AlphabetTextColumn, self).GenerateElement(cell, item)
        # Bind the display separately, leaving the inherited editing and clipboard bindings intact.
        BindingOperations.ClearBinding(block, TextBlock.TextProperty)
        def render(sender, args):
            if args.Property != TextBlock.TagProperty or not block.Tag:
                return
            value, marked = block.Tag
            value = '' if value is None or value == DependencyProperty.UnsetValue else unicode(value)
            if marked != True:
                block.Inlines.Clear(); block.Text = value
                return
            block.Text = value
            block.Inlines.Clear()
            for alphabet, text in model.alphabet_runs(value):
                run = Run(text)
                if alphabet is not None:
                    run.Foreground = ALPHABET_BRUSHES[alphabet]
                block.Inlines.Add(run)
        Binding.AddTargetUpdatedHandler(block, render)
        multi = MultiBinding(); multi.Mode = BindingMode.OneWay
        multi.Converter = AlphabetDisplayValues(); multi.NotifyOnTargetUpdated = True
        multi.Bindings.Add(Binding(self.Binding.Path.Path))
        toggle = Binding('IsChecked'); toggle.Source = self.checkbox; multi.Bindings.Add(toggle)
        BindingOperations.SetBinding(block, TextBlock.TagProperty, multi)
        return block


def show_work(window, message, done=None, total=None):
    window._busy_work = True
    window.WorkBox.Visibility = Visibility.Visible
    window.WorkText.Text = (message if total is None else '{}: {} / {}'.format(message, done, total))
    window.WorkProgress.IsIndeterminate = total is None
    if total is not None:
        window.WorkProgress.Maximum = max(1,total)
        window.WorkProgress.Value = done
    # Revit API stays on its UI thread. Render the stage without pumping
    # input, so a second operation cannot interrupt an active transaction.
    window.Dispatcher.Invoke(DispatcherPriority.Render, Action(lambda: None))


def hide_work(window):
    window._busy_work = False
    window.WorkProgress.IsIndeterminate = False
    window.WorkBox.Visibility = Visibility.Collapsed


class SafeLoadOptions(DB.IFamilyLoadOptions):
    def __init__(self,target_name): self.target_name=target_name

    def OnFamilyFound(self, familyInUse, overwriteParameterValues):
        overwriteParameterValues.Value = False
        return True

    def OnSharedFamilyFound(self, sharedFamily, familyInUse, source, overwriteParameterValues):
        source.Value = DB.FamilySource.Family if sharedFamily.Name == self.target_name else DB.FamilySource.Project
        overwriteParameterValues.Value = False
        return True



class Editor(forms.WPFWindow):
    def __init__(self, doc):
        forms.WPFWindow.__init__(self, 'editor.xaml')
        apply_wpf_theme(self)
        area = SystemParameters.WorkArea
        self.MinWidth = min(self.MinWidth, area.Width); self.MinHeight = min(self.MinHeight, area.Height)
        self.Width = min(self.Width, area.Width); self.Height = min(self.Height, area.Height)
        self.project = None if doc.IsFamilyDocument else doc
        self.doc = doc if doc.IsFamilyDocument else None
        self.owns_family = False; self._family_id = None; self._updating = False; self._finishing_cell = False
        self.name = None; self.headers = []; self.baseline_headers = []; self.baseline = []; self.data = None
        self._selected_headers = set(); self._header_anchor = None; self._selecting_header = False
        self._width_table = None; self._auto_widths = {}
        self.delimiter = ','; self.encoding = 'utf-8'; self.recovered = False; self._family_choices = []
        self.FamilySubtitle.Text = self.doc.OwnerFamily.Name if self.doc else 'Выберите семейство из проекта'
        self.FamilyBar.Visibility = Visibility.Visible if self.project else Visibility.Collapsed
        self.ApplyButton.Content = 'Применить в проект' if self.project else 'Применить к семейству'
        self.FamilySearch.TextChanged += self.filter_families
        self.TablePicker.SelectionChanged += self.open_selected_table
        self.Grid.CellEditEnding += self.cell_edit_ending
        self.Grid.SelectedCellsChanged += self.on_selected_cells_changed
        self.Grid.AddHandler(ButtonBase.ClickEvent, RoutedEventHandler(self.select_column), True)
        self.PreviewKeyDown += self.on_key_down; self.Closing += self.on_closing
        if self.project:
            self._family_choices = sorted([(unicode(f.FamilyCategory.Name if f.FamilyCategory else '') + ' · ' + f.Name, f)
                for f in DB.FilteredElementCollector(self.project).OfClass(DB.Family) if f.IsEditable and not f.IsInPlace], key=lambda x:x[0].lower())
            self.filter_families(None, None)
            try:
                selected = [self.project.GetElement(i) for i in revit.uidoc.Selection.GetElementIds()]
                chosen = next((x.Symbol.Family.Id for x in selected if isinstance(x, DB.FamilyInstance)), None)
                for i, (_, family) in enumerate(self._filtered_families):
                    if family.Id == chosen: self.FamilyPicker.SelectedIndex = i; break
            except Exception: pass
        else: self.refresh_tables()
        self.update_status()

    def manager(self):
        return DB.FamilySizeTableManager.GetFamilySizeTableManager(self.doc, self.doc.OwnerFamily.Id) if self.doc else None

    def notify(self, message, error=False):
        self.Notice.Text = unicode(message)
        self.Notice.Visibility = Visibility.Visible if message else Visibility.Collapsed
        self.Notice.Foreground = SolidColorBrush(Color.FromRgb(185, 28, 28) if error else Color.FromRgb(8, 127, 91))

    def error(self, error): self.notify(error, True)

    def filter_families(self, sender, args):
        query = self.FamilySearch.Text.strip().lower(); selected = self.FamilyPicker.SelectedItem
        self._filtered_families = [p for p in self._family_choices if query in p[0].lower()]
        self.FamilyPicker.Items.Clear()
        for label, _ in self._filtered_families: self.FamilyPicker.Items.Add(label)
        if selected is not None and self.FamilyPicker.Items.Contains(selected): self.FamilyPicker.SelectedItem = selected
        elif len(self._filtered_families) == 1: self.FamilyPicker.SelectedIndex = 0

    def open_family(self, sender, args):
        index = self.FamilyPicker.SelectedIndex
        if index < 0: self.notify('Выберите семейство.', True); return
        family = self._filtered_families[index][1]
        if family.Id == self._family_id or not self.may_leave(): return
        new_doc = None
        try:
            new_doc = self.project.EditFamily(family)
            if self.owns_family and self.doc and not self.doc.Close(False): raise ValueError('Не удалось закрыть предыдущую рабочую копию семейства.')
            self.doc = new_doc; self.owns_family = True; self._family_id = family.Id
            self.name = None; self.data = None; self.baseline = []; self.baseline_headers = []; self.headers = []
            self.Grid.ItemsSource = None; self.Grid.Columns.Clear()
            self.FamilySubtitle.Text = family.Name + ' · рабочая копия проекта'
            self._width_table = None; self._auto_widths = {}
            self.notify(''); self.refresh_tables(); self.update_status()
        except Exception as error:
            if new_doc is not None and new_doc is not self.doc:
                try: new_doc.Close(False)
                except Exception: pass
            self.error(error)

    def refresh_tables(self):
        manager = self.manager(); names = sorted(list(manager.GetAllSizeTableNames()) if manager else [], key=lambda x:x.lower())
        self._updating = True
        try:
            self.TablePicker.Items.Clear()
            for name in names: self.TablePicker.Items.Add(name)
            chosen = self.name if self.name in names else names[0] if names else None
            self.TablePicker.SelectedItem = chosen
        finally: self._updating = False
        if chosen is not None and chosen != self.name:
            if self.IsLoaded:
                self.open_selected_table(None, None)
            else:
                self.Loaded += self.open_initial_table

    def open_initial_table(self, sender, args):
        self.Loaded -= self.open_initial_table
        # Keep the loader on Revit's UI thread, but let the window paint its progress first.
        self.Dispatcher.BeginInvoke(DispatcherPriority.Background, Action(lambda: self.open_selected_table(None, None) if self.IsVisible else None))

    def open_selected_table(self, sender, args):
        if self._updating: return
        chosen = self.TablePicker.SelectedItem
        if chosen is None or chosen == self.name: return
        if not self.load_table(chosen):
            self._updating = True
            try: self.TablePicker.SelectedItem = self.name
            finally: self._updating = False

    def commit_grid(self):
        if not self.Grid.CommitEdit(DataGridEditingUnit.Cell, True) or not self.Grid.CommitEdit(DataGridEditingUnit.Row, True):
            raise ValueError('Завершите редактирование ячейки и строки.')

    def active_rows(self):
        return [r for r in self.data.Rows if r.RowState != DataRowState.Deleted] if self.data is not None else []

    def row_values(self, row):
        # C0, Changed0, C1, Changed1, ... __source. One CLR crossing per row.
        return [unicode(value) for value in row.ItemArray[:-1:2]]

    def raw_rows(self):
        return [self.row_values(row) for row in self.active_rows()]

    def baseline_for_schema(self):
        return self.baseline if self.headers == self.baseline_headers else model.project_rows(self.baseline_headers, self.baseline, self.headers)

    def dirty(self):
        self.commit_grid()
        return self.name is not None and (self.headers != self.baseline_headers or self.raw_rows() != self.baseline)

    def update_status(self, sender=None, args=None, known_rows=None, known_sources=None, flags_ready=False):
        if self._updating: return
        loaded = self.name is not None
        if loaded:
            active = self.active_rows()
            rows = known_rows if known_rows is not None else [self.row_values(row) for row in active]
            sources = known_sources if known_sources is not None else [int(row[len(self.headers)*2]) for row in active]
            changed = self.headers != self.baseline_headers or rows != self.baseline
            if not changed and sources != list(range(len(rows))):
                sources = list(range(len(rows)))
                flags_ready = False
            if not flags_ready:
                baseline = self.baseline_for_schema()
                self._updating = True
                try:
                    for row, values, source in zip(active, rows, sources):
                        data = row.ItemArray
                        modified = False
                        if int(data[-1]) != source:
                            data[-1] = source; modified = True
                        old = baseline[source] if source >= 0 else None
                        for i, value in enumerate(values):
                            flag = old is None or value != old[i]
                            if data[2*i+1] != flag:
                                data[2*i+1] = flag; modified = True
                        if modified:
                            row.ItemArray = data
                finally: self._updating = False
            deleted = len(self.baseline) - len(set(x for x in sources if x >= 0))
            self.Status.Text = 'Удалено исходных строк: {}'.format(deleted) if deleted else ''
            self.TableState.Text = 'Строк: {} · Столбцов: {}{}'.format(len(rows), len(self.headers), ' · есть изменения' if changed else '')
        else:
            self.Status.Text = ''; self.TableState.Text = 'Таблица не выбрана'
        self.Status.Visibility = Visibility.Visible if self.Status.Text else Visibility.Collapsed
        self.EmptyState.Text = 'В семействе нет таблиц поиска' if self.doc is not None and not self.TablePicker.Items.Count else 'Выберите таблицу'
        self.EmptyState.Visibility = Visibility.Collapsed if loaded else Visibility.Visible
        self.Grid.Visibility = Visibility.Visible if loaded else Visibility.Collapsed
        self.TableActions.IsEnabled = loaded; self.ExportButton.IsEnabled = loaded
        self.ImportButton.IsEnabled = loaded; self.ApplyButton.IsEnabled = loaded; self.ReplaceButton.IsEnabled = loaded
        self.SearchBox.IsEnabled = loaded; self.SearchButton.IsEnabled = loaded
        self.TablePicker.IsEnabled = self.doc is not None
        self.update_column_actions()

    def cell_edit_ending(self, sender, args):
        from System import Action
        from System.Windows.Controls import DataGridEditAction
        from System.Windows.Threading import DispatcherPriority
        if self._finishing_cell or args.EditAction != DataGridEditAction.Commit:
            return
        def finish():
            if args.Cancel or self._finishing_cell:
                return
            self._finishing_cell = True
            try:
                if self.Grid.CommitEdit(DataGridEditingUnit.Row, True):
                    self.update_status()
            except Exception as error:
                self.error(error)
            finally:
                self._finishing_cell = False
        self.Dispatcher.BeginInvoke(DispatcherPriority.Background, Action(finish))

    def column_widths(self, rows):
        manual = {}
        if self._width_table == self.name:
            for column in self.Grid.Columns:
                header = unicode(column.Header.ToolTip)
                original = self._auto_widths.get(header)
                if original is not None and column.Width.IsAbsolute and abs(column.Width.Value - original) > 0.5:
                    manual[header] = column.Width.Value
        body = Typeface(self.Grid.FontFamily, FontStyles.Normal, FontWeights.Normal, FontStretches.Normal)
        heading = Typeface(self.Grid.FontFamily, FontStyles.Normal, FontWeights.SemiBold, FontStretches.Normal)
        def measure(value, face):
            return FormattedText(value[:256], CultureInfo.CurrentCulture, FlowDirection.LeftToRight,
                                 face, self.Grid.FontSize, CELL_TEXT).WidthIncludingTrailingWhitespace
        widths = []; automatic = {}
        for i, (header, samples) in enumerate(zip(self.headers, model.column_width_samples(rows, len(self.headers)))):
            label = header.split('##', 1)[0] or 'Описание'
            required = max([measure(label, heading) + 24] + [measure(value, body) + 16 for value in samples])
            width = min(620, max(140 if i == 0 else 90, required + (24 if i == 0 else 0)))
            automatic[header] = width
            widths.append(manual.get(header, width))
        self._width_table = self.name; self._auto_widths = automatic
        return widths

    def set_rows(self, rows, sources, progress=None):
        from System import Boolean, Int32
        from System.Windows import Style, Setter, DataTrigger, Trigger, Thickness
        from System.Windows.Controls import DataGridCell
        baseline = self.baseline_for_schema()
        widths = self.column_widths(rows)
        self._updating = True
        try:
            self.Grid.ItemsSource = None
            self._selected_headers.clear(); self._header_anchor = None
            self.data = DataTable(); self.Grid.Columns.Clear()
            display = Style(TextBlock, DataGridTextColumn.DefaultElementStyle)
            display.Setters.Add(Setter(TextBlock.VerticalAlignmentProperty, VerticalAlignment.Center))
            editing = Style(TextBox, DataGridTextColumn.DefaultEditingElementStyle)
            editing.Setters.Add(Setter(TextBox.BackgroundProperty, Brushes.White))
            editing.Setters.Add(Setter(TextBox.ForegroundProperty, Brushes.Black))
            editing.Setters.Add(Setter(TextBox.VerticalContentAlignmentProperty, VerticalAlignment.Center))
            editing.Setters.Add(Setter(TextBox.MinHeightProperty, 0.0))
            editing.Setters.Add(Setter(TextBox.PaddingProperty, Thickness(2,0,2,0)))
            editing.Setters.Add(Setter(TextBox.SelectionBrushProperty, EDIT_SELECTION))
            editing.Setters.Add(Setter(TextBox.SelectionOpacityProperty, 0.35))  # Legacy WPF paints an adorner over the glyphs.
            if hasattr(TextBox, 'IsInactiveSelectionHighlightEnabledProperty'):
                editing.Setters.Add(Setter(TextBox.IsInactiveSelectionHighlightEnabledProperty, True))
            if hasattr(TextBox, 'SelectionTextBrushProperty'):
                editing.Setters.Add(Setter(TextBox.SelectionTextBrushProperty, Brushes.Black))
            # Older WPF hosts may paint selected glyphs with the system highlight foreground.
            editing.Resources[SystemColors.HighlightBrushKey] = EDIT_SELECTION
            editing.Resources[SystemColors.HighlightTextBrushKey] = Brushes.Black
            if hasattr(SystemColors, 'InactiveSelectionHighlightBrushKey'):
                editing.Resources[SystemColors.InactiveSelectionHighlightBrushKey] = EDIT_SELECTION
                editing.Resources[SystemColors.InactiveSelectionHighlightTextBrushKey] = Brushes.Black
            for i, header in enumerate(self.headers):
                key = 'C{}'.format(i); self.data.Columns.Add(key, String)
                self.data.Columns.Add('Changed{}'.format(i), Boolean).DefaultValue = False
                col = AlphabetTextColumn(self.AlphabetHighlight); label = TextBlock(); label.Text = header.split('##', 1)[0] or 'Описание'; label.ToolTip = header; col.Header = label; col.Binding = Binding('[' + key + ']'); col.Width = DataGridLength(widths[i])
                style = Style(DataGridCell); style.Setters.Add(Setter(DataGridCell.BackgroundProperty, Brushes.Transparent))
                style.Setters.Add(Setter(DataGridCell.ForegroundProperty, CELL_TEXT))
                style.Setters.Add(Setter(DataGridCell.BorderBrushProperty, Brushes.Transparent))
                style.Setters.Add(Setter(DataGridCell.BorderThicknessProperty, Thickness(1)))
                selected = Trigger(); selected.Property = DataGridCell.IsSelectedProperty; selected.Value = True
                selected.Setters.Add(Setter(DataGridCell.BackgroundProperty, CELL_SELECTED))
                selected.Setters.Add(Setter(DataGridCell.ForegroundProperty, CELL_TEXT))
                selected.Setters.Add(Setter(DataGridCell.BorderBrushProperty, CELL_BORDER)); style.Triggers.Add(selected)
                trigger = DataTrigger(); trigger.Binding = Binding('[Changed{}]'.format(i)); trigger.Value = True
                trigger.Setters.Add(Setter(DataGridCell.BackgroundProperty, Brushes.LightYellow)); style.Triggers.Add(trigger)
                col.CellStyle = style; col.ElementStyle = display; col.EditingElementStyle = editing; self.Grid.Columns.Add(col)
            self.data.Columns.Add('__source', Int32)
            sources = list(range(len(rows))) if self.headers == self.baseline_headers and rows == self.baseline else [-1 if x is None else x for x in sources]
            self.data.BeginLoadData()
            try:
                for index, (values, source) in enumerate(zip(rows, sources)):
                    old = baseline[source] if source >= 0 else None
                    fields = []
                    for i,value in enumerate(values):
                        fields.extend((value,old is None or value != old[i]))
                    fields.append(source)
                    self.data.Rows.Add(Array[Object](fields))
                    if progress and ((index+1) % 512 == 0 or index+1 == len(rows)):
                        progress('Заполнение таблицы',index+1,len(rows))
            finally:
                self.data.EndLoadData()
            self.Grid.ItemsSource = self.data.DefaultView
            self.data.RowChanged += self.update_status
        finally: self._updating = False
        self.update_status(known_rows=rows, known_sources=sources, flags_ready=True)

    def load_table(self, name):
        if not self.doc or not self.may_leave(): return False
        folder = None
        try:
            manager = self.manager()
            if not manager or not manager.HasSizeTable(name): raise ValueError('Таблица больше не доступна.')
            folder = tempfile.mkdtemp(); path = os.path.join(folder, model.table_name(name) + '.csv')
            show_work(self,'Получение таблицы из Revit…')
            if not manager.ExportSizeTable(name, path): raise ValueError('Не удалось экспортировать таблицу.')
            show_work(self,'Чтение CSV и проверка структуры…')
            with open(path, 'rb') as stream: headers, rows, delimiter, encoding, recovered = model.read_revit_csv(stream.read(), manager, name, lambda m,d,t: show_work(self,m,d,t), db=DB)
            self.name = name; self.headers = list(headers); self.delimiter = delimiter; self.encoding = encoding; self.recovered = recovered
            self.baseline_headers = list(headers); self.baseline = [list(row) for row in rows]
            self.set_rows(rows, list(range(len(rows))), lambda m,d,t: show_work(self,m,d,t))
            self.notify(''); self.SearchHint.Text = ''; return True
        except Exception as error: self.error(error); return False
        finally:
            hide_work(self)
            if folder: shutil.rmtree(folder, ignore_errors=True)

    def may_leave(self):
        try:
            if not self.dirty(): return True
        except Exception as error: self.error(error); return False
        answer = ask_confirmation(self, 'Несохранённые изменения',
                                  'В таблице есть изменения. Применить их к семейству?',
                                  'Применить', 'Не сохранять', 'Отмена')
        return False if answer == MessageBoxResult.Cancel else self.do_apply() if answer == MessageBoxResult.Yes else True

    def on_closing(self, sender, args):
        if getattr(self,'_busy_work',False): args.Cancel = True; return
        if not self.may_leave(): args.Cancel = True; return
        if self.owns_family and self.doc:
            try:
                if not self.doc.Close(False): raise ValueError('Не удалось закрыть рабочую копию семейства.')
                self.doc = None; self.owns_family = False
            except Exception as error: self.error(error); args.Cancel = True

    def add_row(self, sender, args):
        if not self.name: return
        try:
            self.commit_grid(); item = self.Grid.CurrentCell.Item
            index = self.data.Rows.IndexOf(item.Row) if hasattr(item, 'Row') else -1
            row = self.data.NewRow()
            for i in range(len(self.headers)): row['C{}'.format(i)] = ''
            row['__source'] = -1
            if index < 0: self.data.Rows.Add(row)
            else: self.data.Rows.InsertAt(row, index)
            self.update_status()
        except Exception as error: self.error(error)

    def delete_row(self, sender, args):
        try:
            if self._selected_headers:
                raise ValueError('Выбран столбец. Для удаления строк выделите ячейки или заголовки строк.')
            self.commit_grid(); rows = []
            for cell in list(self.Grid.SelectedCells):
                if hasattr(cell.Item, 'Row') and cell.Item.Row not in rows: rows.append(cell.Item.Row)
            if not rows and hasattr(self.Grid.CurrentCell.Item, 'Row'): rows.append(self.Grid.CurrentCell.Item.Row)
            for row in rows: self.data.Rows.Remove(row)
            self.update_status()
        except Exception as error: self.error(error)

    def set_selected_headers(self, indexes):
        self._selected_headers = set(indexes)
        for i, column in enumerate(self.Grid.Columns):
            column.Header.Background = CELL_SELECTED if i in self._selected_headers else Brushes.Transparent

    def on_selected_cells_changed(self, sender, args):
        if self._selecting_header or self._updating: return
        self._header_anchor = None
        self.set_selected_headers(set())
        self.update_column_actions()

    def selected_column_index(self):
        if len(self._selected_headers) > 1: return -1
        selected = self.Grid.Columns[next(iter(self._selected_headers))] if self._selected_headers else None
        for cell in self.Grid.SelectedCells:
            if selected is not None and selected != cell.Column: return -1
            selected = cell.Column
        return self.Grid.Columns.IndexOf(selected) if selected is not None else -1

    def update_column_actions(self):
        loaded = self.name is not None
        self.AddColumnButton.IsEnabled = loaded
        self.DeleteColumnButton.IsEnabled = loaded and len(self.headers) > 2 and self.selected_column_index() > 0

    def select_column(self, sender, args):
        header = args.OriginalSource
        if not isinstance(header, DataGridColumnHeader): return
        args.Handled = True
        try: self.select_header(header.Column, Keyboard.Modifiers)
        except Exception as error: self.error(error)

    def select_header(self, column, modifiers):
        if not self.name or column is None: return
        index = self.Grid.Columns.IndexOf(column)
        if index < 0: return
        self.commit_grid()
        control = (modifiers & ModifierKeys.Control) == ModifierKeys.Control
        shift = (modifiers & ModifierKeys.Shift) == ModifierKeys.Shift
        row, current = self.current_position()
        anchor = self._header_anchor if self._header_anchor is not None else current if current >= 0 else index
        indexes = range(min(anchor,index), max(anchor,index)+1) if shift else [index]
        items = list(self.Grid.Items)
        selection = self.Grid.SelectedCells
        headers = set(self._selected_headers) if control else set()
        self._selecting_header = True
        try:
            if control and not shift and index in headers:
                for cell in list(selection):
                    if cell.Column == column: selection.Remove(cell)
                headers.remove(index)
            else:
                if not control:
                    if items:
                        self.Grid.CurrentCell = DataGridCellInfo(items[max(0, row)], column)
                    selection.Clear()
                for i in indexes:
                    target = self.Grid.Columns[i]
                    for item in items:
                        cell = DataGridCellInfo(item, target)
                        if not selection.Contains(cell): selection.Add(cell)
                    headers.add(i)
            self._header_anchor = anchor if shift else index
            self.set_selected_headers(headers)
        finally:
            self._selecting_header = False
            self.update_column_actions()

    def change_columns(self, headers, rows):
        # Preserve source row identity, the original baseline and the previous draft on failure.
        previous_headers, previous_data = self.headers, self.data
        previous_width_table, previous_auto_widths = self._width_table, self._auto_widths
        previous_columns = list(self.Grid.Columns)
        sources = [int(row[len(self.headers)*2]) for row in self.active_rows()]
        try:
            show_work(self,'Обновление структуры таблицы…')
            self.headers = headers
            self.set_rows(rows, sources, lambda m,d,t: show_work(self,m,d,t))
        except Exception:
            self._updating = True
            try:
                self.Grid.ItemsSource = None; self.Grid.Columns.Clear()
                self.headers = previous_headers; self.data = previous_data
                self._width_table = previous_width_table; self._auto_widths = previous_auto_widths
                for column in previous_columns: self.Grid.Columns.Add(column)
                self.Grid.ItemsSource = previous_data.DefaultView
            finally: self._updating = False
            self.update_status()
            raise
        finally: hide_work(self)

    def add_column(self, sender, args):
        if not self.name: return
        try:
            self.commit_grid()
            dialog = ColumnDialog(self)
            if dialog.ShowDialog() != True: return
            row, _ = self.current_position()
            headers, rows = model.add_column(self.headers, self.raw_rows(), dialog.header)
            self.change_columns(headers, rows)
            if rows: self.focus_cell(max(0, row), len(headers)-1)
            else: self.select_header(self.Grid.Columns[len(headers)-1], getattr(ModifierKeys, 'None'))
            self.notify('Столбец добавлен в черновик. Заполните значения перед применением.')
        except Exception as error: self.error(error)

    def delete_column(self, sender, args):
        if not self.name: return
        try:
            self.commit_grid()
            index = self.selected_column_index()
            if index < 1:
                raise ValueError('Выберите один столбец данных. Первый столбец нельзя удалить.')
            rows = self.raw_rows()
            headers, reduced_rows = model.remove_column(self.headers, rows, index)
            if any(row[index] != '' for row in rows) or self.headers[index] in self.baseline_headers:
                message = 'Удалить столбец «{}» из черновика?\nБудут удалены его значения. Проверьте связанные формулы size_lookup перед применением.'.format(self.headers[index].split('##',1)[0])
                if ask_confirmation(self, 'Удалить столбец', message, 'Удалить', 'Отмена', danger=True) != MessageBoxResult.Yes: return
            row, _ = self.current_position()
            self.change_columns(headers, reduced_rows)
            if reduced_rows: self.focus_cell(max(0, row), min(index,len(headers)-1))
            self.notify('Столбец удалён из черновика.')
        except Exception as error: self.error(error)

    def import_path(self, path):
        try:
            self.commit_grid(); show_work(self,'Чтение файла…')
            with open(path, 'rb') as stream: data = stream.read()
            if os.path.splitext(path)[1].lower() == '.xlsx':
                headers, rows = excel.parse_xlsx(data, self.headers)
            else:
                headers, rows, _, _ = model.parse_csv(data, self.headers)
            model.validate_import(self.name, self.headers, path, headers)
            show_work(self,'Сравнение с исходной таблицей…')
            sources = model.align_rows(self.baseline_for_schema(), rows)
            if (self.headers != self.baseline_headers or self.raw_rows() != self.baseline) and ask_confirmation(
                    self, 'Заменить черновик', 'Заменить текущие правки импортированными данными?', 'Заменить', 'Отмена') != MessageBoxResult.Yes: return False
            self.set_rows(rows, sources, lambda m,d,t: show_work(self,m,d,t)); self.notify('Файл загружен в черновик.'); return True
        except Exception as error: self.error(error); return False
        finally: hide_work(self)

    def import_csv(self, sender, args):
        if not self.name: return
        try: self.commit_grid()
        except Exception as error: self.error(error); return
        dialog = OpenFileDialog(); dialog.Filter = 'Excel и CSV (*.xlsx;*.csv)|*.xlsx;*.csv|Excel (*.xlsx)|*.xlsx|CSV (*.csv)|*.csv'
        if dialog.ShowDialog(): self.import_path(dialog.FileName)

    def export_csv(self, sender, args):
        if not self.name: return
        try:
            self.commit_grid()
            dialog = SaveFileDialog()
            dialog.Filter = 'Excel (*.xlsx)|*.xlsx|CSV Revit (*.csv)|*.csv'
            dialog.FileName = model.table_name(self.name)
            dialog.DefaultExt = '.xlsx'; dialog.AddExtension = True; dialog.OverwritePrompt = True
            if not dialog.ShowDialog(): return
            path = dialog.FileName
            model.validate_import(self.name, self.headers, path, self.headers)
            is_excel = os.path.splitext(path)[1].lower() == '.xlsx'
            show_work(self,'Подготовка файла…')
            rows = self.raw_rows()
            if is_excel:
                data = excel.encode_xlsx(self.headers, rows)
            else:
                separator = model.safe_revit_separator(self.headers, rows, self.delimiter) if self.recovered else self.delimiter
                data = model.encode_revit_csv(self.headers, rows, separator)
            with open(path, 'wb') as stream: stream.write(data)
            self.notify('Сохранено: ' + path)
            if is_excel:
                try:
                    from System.Diagnostics import Process, ProcessStartInfo
                    info = ProcessStartInfo('excel.exe', '"' + path + '"'); info.UseShellExecute = True; Process.Start(info)
                except Exception as error: self.notify('Сохранено: {}. Excel не запущен: {}'.format(path, error), True)
        except Exception as error: self.error(error)
        finally: hide_work(self)

    def do_apply(self):
        if not self.name: return False
        folder = None
        try:
            self.commit_grid(); manager = self.manager()
            if not manager or not manager.HasSizeTable(self.name): raise ValueError('Таблица больше не доступна.')
            show_work(self,'Подготовка таблицы…')
            model.validate_headers(self.headers); rows = self.raw_rows()
            if self.headers == self.baseline_headers and rows == self.baseline:
                self.notify('Изменений нет.'); return True
            separator = model.safe_revit_separator(self.headers, rows, self.delimiter) if self.recovered else self.delimiter
            folder = tempfile.mkdtemp()
            version = getattr(getattr(self.doc, 'Application', None), 'VersionNumber', None)
            formats = model.revit_import_formats(self.headers, rows, separator, version)
            failures = []
            separator_rejected = False
            for i, (candidate_separator, encoding) in enumerate(formats):
                if candidate_separator != separator and not separator_rejected:
                    break
                attempt = os.path.join(folder, str(i)); os.mkdir(attempt)
                path = os.path.join(attempt, model.table_name(self.name) + '.csv')
                data = model.encode_revit_csv(self.headers, rows, candidate_separator, encoding, for_import=True)
                with open(path, 'wb') as stream: stream.write(data)
                def verify(imported):
                    show_work(self,'Контрольный экспорт Revit…')
                    model.verify_recovered_export(imported, self.name, os.path.join(attempt, 'verify.csv'), self.headers, rows, db=DB)
                label = '{} / {!r}'.format(encoding, candidate_separator)
                show_work(self,'Импорт таблицы в Revit…' if i == 0 else 'Повтор импорта: {}…'.format(label))
                try:
                    model.apply_table(self.doc, DB, self.name, path, verify)
                    failures = []
                    break
                except model.ImportFormatError as failure:
                    if isinstance(failure, model.ImportSeparatorError): separator_rejected = True
                    failures.append('{}: {}'.format(label, failure))
            if failures:
                raise ValueError('Не удалось импортировать таблицу. Все попытки отменены.\n' + '\n'.join(failures))
            if self.project:
                show_work(self,'Загрузка семейства в проект…')
                if self.doc.LoadFamily(self.project, SafeLoadOptions(self.doc.OwnerFamily.Name)) is None:
                    raise ValueError('Revit не подтвердил загрузку семейства в проект. Повторите применение.')
            show_work(self,'Обновление состояния таблицы…')
            self.mark_applied(rows)
            self.notify('Таблица применена.'); return True
        except Exception as error: self.error(error); return False
        finally:
            hide_work(self)
            if folder: shutil.rmtree(folder, ignore_errors=True)

    def apply(self, sender, args): self.do_apply()

    def mark_applied(self, rows):
        self.baseline_headers = list(self.headers)
        self.baseline = [list(row) for row in rows]
        if len(rows) < 64:
            self.update_status(known_rows=rows)
            return
        position = self.current_position()
        self.Grid.ItemsSource = None
        try:
            self.data.BeginLoadData()
            try:
                self.update_status(known_rows=rows)
            finally:
                self._updating = True
                try: self.data.EndLoadData()
                finally: self._updating = False
        finally:
            self.Grid.ItemsSource = self.data.DefaultView
        if position[0] >= 0 and position[1] >= 0:
            self.focus_cell(*position)

    def current_position(self):
        cell = self.Grid.CurrentCell
        if cell.Column is None:
            return (-1, -1)
        return (self.Grid.Items.IndexOf(cell.Item), self.Grid.Columns.IndexOf(cell.Column))

    def focus_cell(self, row, column):
        from System.Windows.Controls import DataGridCellInfo
        item = self.Grid.Items[row]; col = self.Grid.Columns[column]
        cell = DataGridCellInfo(item, col)
        self.Grid.CurrentCell = cell
        self.Grid.SelectedCells.Clear(); self.Grid.SelectedCells.Add(cell)
        self.Grid.ScrollIntoView(item, col)

    def replace_cells(self, hits, snapshot=None, progress=None):
        rows = snapshot if snapshot is not None else self.raw_rows()
        active = self.active_rows()
        sources = [int(row[len(self.headers)*2]) for row in active]
        baseline = self.baseline_for_schema()
        grouped = {}
        for r,c,value,_ in hits:
            if rows[r][c] != value:
                grouped.setdefault(r,[]).append((c,value))
        total = sum(len(items) for items in grouped.values())
        if not total:
            return 0
        changed = 0
        position = self.current_position()
        bulk = total >= 64
        if progress: progress('Замена ячеек',0,total)
        self._updating = True
        completed = False; began = False
        try:
            if bulk:
                self.Grid.ItemsSource = None
                self.data.BeginLoadData(); began = True
            try:
                for r, changes in sorted(grouped.items()):
                    row = active[r]
                    data = row.ItemArray
                    source = sources[r]
                    old = baseline[source] if source >= 0 else None
                    for c,value in changes:
                        data[2*c] = value
                        data[2*c+1] = old is None or value != old[c]
                    row.ItemArray = data
                    for c,value in changes:
                        rows[r][c] = value
                    previous = changed; changed += len(changes)
                    if progress and (changed == total or changed//512 != previous//512):
                        progress('Замена ячеек',changed,total)
            finally:
                if began: self.data.EndLoadData()
            completed = True
        finally:
            try:
                if bulk: self.Grid.ItemsSource = self.data.DefaultView
            finally:
                self._updating = False
            if completed:
                self.update_status(known_rows=rows, known_sources=sources, flags_ready=True)
            else:
                self.update_status()
            if bulk and position[0] >= 0 and position[1] >= 0:
                self.focus_cell(*position)
        return changed

    def open_replace(self, sender, args):
        if not self.name: return
        try:
            self.commit_grid()
            dialog = ReplaceDialog(self)
            dialog.ShowDialog()
        except Exception as error: self.error(error)

    def find_next(self, sender, args):
        try:
            self.commit_grid()
            hits = model.find_replace_hits(self.raw_rows(), self.SearchBox.Text)
            hit = model.next_match(hits, self.current_position())
            if hit is None:
                self.SearchHint.Text = 'Не найдено' if self.SearchBox.Text else ''
                return
            self.focus_cell(hit[0], hit[1])
            self.SearchHint.Text = 'Найдено: {}'.format(len(hits))
        except Exception as error: self.error(error)

    def on_key_down(self, sender, args):
        if getattr(self,'_busy_work',False): args.Handled = True; return
        if Keyboard.Modifiers == ModifierKeys.Control:
            if args.Key == Key.F: self.SearchBox.Focus(); args.Handled = True
            elif args.Key == Key.H: self.open_replace(sender, args); args.Handled = True
            elif args.Key == Key.O: self.import_csv(sender, args); args.Handled = True
            elif args.Key == Key.S: self.export_csv(sender, args); args.Handled = True
            elif args.Key == Key.Enter: self.apply(sender, args); args.Handled = True
        elif args.Key == Key.Enter and self.SearchBox.IsKeyboardFocusWithin:
            self.find_next(sender, args); args.Handled = True


def ask_confirmation(owner, title, prompt, yes, no, cancel=None, danger=False):
    dialog = ConfirmDialog(owner, title, prompt, yes, no, cancel, danger)
    dialog.ShowDialog()
    return dialog.answer


class ConfirmDialog(forms.WPFWindow):
    def __init__(self, owner, title, prompt, yes, no, cancel=None, danger=False):
        forms.WPFWindow.__init__(self, 'confirm.xaml')
        apply_wpf_theme(self)
        self.Owner = owner
        theme = getattr(owner, 'editor', owner)
        self.YesButton.Style = theme.Resources['Primary']
        if danger:
            self.YesButton.Background = self.YesButton.BorderBrush = frozen_brush(185, 28, 28)
        self.Title = title; self.Prompt.Text = prompt
        self.YesButton.Content = yes; self.NoButton.Content = no
        self.CancelButton.Visibility = Visibility.Visible if cancel else Visibility.Collapsed
        if cancel: self.CancelButton.Content = cancel
        self.default_answer = MessageBoxResult.Cancel if cancel else MessageBoxResult.No
        self.answer = self.default_answer
        self.safe_button = self.CancelButton if cancel else self.NoButton
        self.safe_button.IsDefault = True
        self.Loaded += self.focus_safe
        self.PreviewKeyDown += self.on_key_down

    def focus_safe(self, sender, args):
        self.safe_button.Focus()

    def choose_yes(self, sender, args): self.answer = MessageBoxResult.Yes; self.DialogResult = True
    def choose_no(self, sender, args): self.answer = MessageBoxResult.No; self.DialogResult = False
    def choose_cancel(self, sender, args): self.answer = MessageBoxResult.Cancel; self.DialogResult = False

    def on_key_down(self, sender, args):
        if args.Key == Key.Escape:
            args.Handled = True
            self.answer = self.default_answer; self.DialogResult = False


class ColumnDialog(forms.WPFWindow):
    def __init__(self, editor):
        forms.WPFWindow.__init__(self, 'column.xaml')
        apply_wpf_theme(self)
        self.Owner = editor
        self.ConfirmButton.Style = editor.Resources['Primary']
        self.editor = editor; self.header = None
        self.catalog = model.column_type_catalog(DB)
        self.ColumnType.ItemsSource = [label if kind in ('OTHER','NUMBER') else '{}  ({})'.format(label,kind) for label,kind,_ in self.catalog]
        self.ColumnType.SelectionChanged += self.type_changed
        self.ColumnType.SelectedIndex = 0
        self.ColumnName.Focus()

    def type_changed(self, sender, args):
        selected = self.ColumnType.SelectedIndex
        if selected < 0: return
        _, kind, units = self.catalog[selected]
        self.UnitPanel.Visibility = Visibility.Collapsed if kind in ('OTHER','NUMBER') else Visibility.Visible
        self.ColumnUnit.ItemsSource = ['{}  ({})'.format(label,code) if label else code for label,code in units]
        self.ColumnUnit.SelectedIndex = 0 if kind in ('OTHER','NUMBER') else -1

    def accept(self, sender, args):
        try:
            selected = self.ColumnType.SelectedIndex
            if selected < 0: raise ValueError('Выберите тип данных.')
            _, kind, units = self.catalog[selected]
            index = self.ColumnUnit.SelectedIndex
            if index < 0: raise ValueError('Выберите единицу измерения.')
            header = model.new_column_header(self.ColumnName.Text,kind,units[index][1],self.catalog)
            model.validate_headers(self.editor.headers + [header])
            self.header = header; self.DialogResult = True
        except Exception as error: self.ErrorText.Text = unicode(error)

    def cancel(self, sender, args): self.DialogResult = False


class ReplaceDialog(forms.WPFWindow):
    def __init__(self, editor):
        forms.WPFWindow.__init__(self, 'replace.xaml')
        apply_wpf_theme(self)
        self.editor = editor
        self.Owner = editor
        self._ready = False
        self.rows = editor.raw_rows()
        # The selection scope is a snapshot: navigation in the dialog must
        # not silently narrow a multi-cell selection to the current match.
        current = editor.current_position()
        self.column = current[1]
        self.selection = set()
        for cell in editor.Grid.SelectedCells:
            r = editor.Grid.Items.IndexOf(cell.Item)
            c = editor.Grid.Columns.IndexOf(cell.Column)
            if r >= 0 and c >= 0:
                self.selection.add((r,c))
        if not self.selection and current[0] >= 0 and current[1] >= 0:
            self.selection.add(current)
        self.Scope.Items.Add('Вся таблица')
        if self.column >= 0:
            self.Scope.Items.Add('Текущий столбец')
        if self.selection:
            self.Scope.Items.Add('Выбранные ячейки')
        self.Scope.SelectedIndex = 0
        self.Query.Text = editor.SearchBox.Text
        self._ready = True
        self.refresh()
        self.Loaded += self.focus_query
        self.Closing += self.close_dialog

    def focus_query(self, sender, args):
        self.Query.Focus()
        self.Query.SelectAll()

    def hits(self):
        rows = self.rows
        scope = None
        if self.Scope.SelectedItem == 'Текущий столбец':
            scope = set((r,self.column) for r in range(len(rows)))
        elif self.Scope.SelectedItem == 'Выбранные ячейки':
            scope = self.selection
        return model.find_replace_hits(rows, self.Query.Text, self.Replacement.Text,
                                       self.MatchCase.IsChecked == True,
                                       self.WholeCell.IsChecked == True, scope)

    def refresh(self, sender=None, args=None):
        if not getattr(self, '_ready', False):
            return
        hits = self.hits()
        self.Result.Text = ('Совпадений: {} • ячеек: {}'.format(sum(x[3] for x in hits), len(hits))
                            if self.Query.Text else 'Введите текст для поиска')
        self.NextButton.IsEnabled = self.OneButton.IsEnabled = self.AllButton.IsEnabled = bool(hits)
        return hits

    def find(self, sender, args):
        hits = self.refresh()
        hit = model.next_match(hits, self.editor.current_position())
        if hit is not None:
            self.editor.focus_cell(hit[0],hit[1])

    def replace_one(self, sender, args):
        hits = self.refresh()
        hit = model.next_match(hits, self.editor.current_position(), include_current=True)
        if hit is None: return
        try:
            changed = self.editor.replace_cells([hit], self.rows)
            hits = self.refresh()
            next_hit = model.next_match(hits, hit[:2])
            self.editor.focus_cell(*(next_hit[:2] if next_hit else hit[:2]))
            self.Result.Text += ' • заменено ячеек: {}'.format(changed)
        except Exception as error:
            self.rows = self.editor.raw_rows()
            self.Result.Text = unicode(error)

    def replace_all(self, sender, args):
        hits = self.refresh()
        if not hits: return
        count = len(hits)
        prompt = 'Заменить совпадения в {} ячейках? Изменится только черновик таблицы. Проверьте результат перед применением к семейству.'.format(count)
        if ask_confirmation(self, 'Заменить всё', prompt, 'Заменить всё', 'Отмена') != MessageBoxResult.Yes:
            return
        try:
            changed = self.editor.replace_cells(hits, self.rows, lambda m,d,t: show_work(self,m,d,t))
            self.refresh()
            self.Result.Text = 'Заменено ячеек: {}'.format(changed)
            self.editor.notify('Заменено ячеек: {}. Проверьте черновик перед применением.'.format(changed))
        except Exception as error:
            self.rows = self.editor.raw_rows()
            self.Result.Text = unicode(error)
        finally:
            hide_work(self)

    def close_dialog(self, sender, args):
        if getattr(self,'_busy_work',False): args.Cancel=True; return
        self.editor.SearchBox.Text = self.Query.Text


def main():
    doc = revit.doc
    if not doc:
        forms.alert('Откройте семейство или проект Revit.')
        return
    Editor(doc).ShowDialog()


if __name__ == '__main__':
    main()
