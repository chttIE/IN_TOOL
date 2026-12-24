# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import os
import shutil
import tempfile

from pyrevit import DB, forms, revit
import clr
clr.AddReference('System.Data')
clr.AddReference('System.Windows.Forms')
from System import String
from System.Data import DataTable, DataRowState
from System.Windows import MessageBox, MessageBoxButton, MessageBoxResult, Visibility, SystemParameters
from System.Windows.Input import Keyboard, Key, ModifierKeys
from System.Windows.Media import Brushes, SolidColorBrush, Color
from System.Windows.Controls import DataGridTextColumn, DataGridEditingUnit, DataGridLength
from System.Windows.Data import Binding
from Microsoft.Win32 import OpenFileDialog, SaveFileDialog

import lookup_table as model
import lookup_excel as excel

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
        area = SystemParameters.WorkArea
        self.MinWidth = min(self.MinWidth, area.Width); self.MinHeight = min(self.MinHeight, area.Height)
        self.Width = min(self.Width, area.Width); self.Height = min(self.Height, area.Height)
        self.project = None if doc.IsFamilyDocument else doc
        self.doc = doc if doc.IsFamilyDocument else None
        self.owns_family = False; self._family_id = None; self._updating = False; self._finishing_cell = False
        self.name = None; self.headers = []; self.baseline = []; self.data = None
        self.delimiter = ','; self.encoding = 'utf-8'; self.recovered = False; self._family_choices = []
        self.FamilySubtitle.Text = self.doc.OwnerFamily.Name if self.doc else 'Выберите семейство из проекта'
        self.FamilyBar.Visibility = Visibility.Visible if self.project else Visibility.Collapsed
        self.ApplyButton.Content = 'Применить в проект' if self.project else 'Применить к семейству'
        self.FamilySearch.TextChanged += self.filter_families
        self.TablePicker.SelectionChanged += self.open_selected_table
        self.Grid.CellEditEnding += self.cell_edit_ending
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
            self.name = None; self.data = None; self.baseline = []; self.headers = []
            self.Grid.ItemsSource = None; self.Grid.Columns.Clear()
            self.FamilySubtitle.Text = family.Name + ' · рабочая копия проекта'
            self.refresh_tables(); self.update_status(); self.notify('Семейство открыто. Выберите таблицу.')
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
            if self.name in names: self.TablePicker.SelectedItem = self.name
        finally: self._updating = False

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

    def raw_rows(self):
        return [[unicode(row['C{}'.format(i)]) for i in range(len(self.headers))] for row in self.data.Rows if row.RowState != DataRowState.Deleted] if self.data is not None else []

    def dirty(self):
        self.commit_grid()
        return self.name is not None and self.raw_rows() != self.baseline

    def update_status(self, sender=None, args=None):
        if self._updating: return
        loaded = self.name is not None
        rows = self.raw_rows()
        if loaded:
            active = [row for row in self.data.Rows if row.RowState != DataRowState.Deleted]
            if rows == self.baseline:
                self._updating = True
                try:
                    for i, row in enumerate(active):
                        if int(row['__source']) != i: row['__source'] = i
                finally: self._updating = False
            sources = [int(row['__source']) for row in active]
            changes = model.cell_changes(self.baseline, rows, sources)
            self._updating = True
            try:
                for row, flags in zip(active, changes):
                    for i, flag in enumerate(flags): row['Changed{}'.format(i)] = bool(flag)
            finally: self._updating = False
            deleted = len(self.baseline) - len(set(x for x in sources if x >= 0))
            changed = rows != self.baseline
            self.Status.Text = 'Таблица: {} · удалено исходных строк: {}'.format(self.name, deleted)
            self.TableState.Text = 'Строк: {} · Столбцов: {}{}'.format(len(rows), len(self.headers), ' · есть изменения' if changed else '')
        else:
            self.Status.Text = 'Таблица не выбрана'; self.TableState.Text = 'Таблица не выбрана'
        self.EmptyState.Visibility = Visibility.Collapsed if loaded else Visibility.Visible
        self.Grid.Visibility = Visibility.Visible if loaded else Visibility.Collapsed
        self.TableActions.IsEnabled = loaded; self.ExportButton.IsEnabled = loaded
        self.ImportButton.IsEnabled = loaded; self.ApplyButton.IsEnabled = loaded; self.ReplaceButton.IsEnabled = loaded
        self.TablePicker.IsEnabled = self.doc is not None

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

    def set_rows(self, rows, sources):
        from System import Boolean, Int32
        from System.Windows import Style, Setter, DataTrigger, Trigger, Thickness
        from System.Windows.Controls import DataGridCell
        self._updating = True
        try:
            self.data = DataTable(); self.Grid.Columns.Clear()
            for i, header in enumerate(self.headers):
                key = 'C{}'.format(i); self.data.Columns.Add(key, String)
                self.data.Columns.Add('Changed{}'.format(i), Boolean)
                col = DataGridTextColumn(); col.Header = header.split('##', 1)[0] or 'Описание'; col.Binding = Binding('[' + key + ']'); col.Width = DataGridLength(180)
                style = Style(DataGridCell); style.Setters.Add(Setter(DataGridCell.BackgroundProperty, Brushes.Transparent))
                trigger = DataTrigger(); trigger.Binding = Binding('[Changed{}]'.format(i)); trigger.Value = True
                trigger.Setters.Add(Setter(DataGridCell.BackgroundProperty, Brushes.LightYellow)); trigger.Setters.Add(Setter(DataGridCell.ForegroundProperty, Brushes.Black)); style.Triggers.Add(trigger)
                selected = Trigger(); selected.Property = DataGridCell.IsSelectedProperty; selected.Value = True
                selected.Setters.Add(Setter(DataGridCell.BorderBrushProperty, Brushes.DodgerBlue)); selected.Setters.Add(Setter(DataGridCell.BorderThicknessProperty, Thickness(2))); style.Triggers.Add(selected)
                col.CellStyle = style; self.Grid.Columns.Add(col)
            self.data.Columns.Add('__source', Int32)
            for values, source in zip(rows, sources):
                row = self.data.NewRow()
                for i, value in enumerate(values): row['C{}'.format(i)] = value
                row['__source'] = -1 if source is None else source
                self.data.Rows.Add(row)
            self.Grid.ItemsSource = self.data.DefaultView
            self.data.RowChanged += self.update_status
        finally: self._updating = False
        self.update_status()

    def load_table(self, name):
        if not self.doc or not self.may_leave(): return False
        folder = None
        try:
            manager = self.manager()
            if not manager or not manager.HasSizeTable(name): raise ValueError('Таблица больше не доступна.')
            folder = tempfile.mkdtemp(); path = os.path.join(folder, model.table_name(name) + '.csv')
            if not manager.ExportSizeTable(name, path): raise ValueError('Не удалось экспортировать таблицу.')
            with open(path, 'rb') as stream: headers, rows, delimiter, encoding, recovered = model.read_revit_csv(stream.read(), manager, name)
            self.name = name; self.headers = list(headers); self.delimiter = delimiter; self.encoding = encoding; self.recovered = recovered
            self.baseline = [list(row) for row in rows]; self.set_rows(rows, list(range(len(rows))))
            self.notify('Таблица открыта. Границы ячеек подтверждены Revit API.' if recovered else 'Таблица открыта.'); return True
        except Exception as error: self.error(error); return False
        finally:
            if folder: shutil.rmtree(folder, ignore_errors=True)

    def may_leave(self):
        try:
            if not self.dirty(): return True
        except Exception as error: self.error(error); return False
        answer = MessageBox.Show('Применить изменения к семейству?\n«Нет» — отбросить изменения.', 'Таблицы поиска', MessageBoxButton.YesNoCancel)
        return False if answer == MessageBoxResult.Cancel else self.do_apply() if answer == MessageBoxResult.Yes else True

    def on_closing(self, sender, args):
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
            self.commit_grid(); rows = []
            for cell in list(self.Grid.SelectedCells):
                if hasattr(cell.Item, 'Row') and cell.Item.Row not in rows: rows.append(cell.Item.Row)
            if not rows and hasattr(self.Grid.CurrentCell.Item, 'Row'): rows.append(self.Grid.CurrentCell.Item.Row)
            for row in rows: self.data.Rows.Remove(row)
            self.update_status()
        except Exception as error: self.error(error)

    def import_path(self, path):
        try:
            self.commit_grid()
            with open(path, 'rb') as stream: data = stream.read()
            if os.path.splitext(path)[1].lower() == '.xlsx':
                headers, rows = excel.parse_xlsx(data, self.headers)
            else:
                headers, rows, _, _ = model.parse_csv(data, self.headers)
            model.validate_import(self.name, self.headers, path, headers)
            sources = model.align_rows(self.baseline, rows)
            if self.raw_rows() != self.baseline and MessageBox.Show('Заменить текущий черновик импортированными данными?', 'Таблицы поиска', MessageBoxButton.YesNo) != MessageBoxResult.Yes: return False
            self.set_rows(rows, sources); self.notify('Файл загружен в черновик.'); return True
        except Exception as error: self.error(error); return False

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
            rows = self.raw_rows()
            if is_excel:
                data = excel.encode_xlsx(self.headers, rows)
            else:
                separator = model.safe_revit_separator(self.headers, rows, self.delimiter) if self.recovered else self.delimiter
                data = model.encode_csv(self.headers, rows, separator, self.encoding)
            with open(path, 'wb') as stream: stream.write(data)
            self.notify('Сохранено: ' + path)
            if is_excel:
                try:
                    from System.Diagnostics import Process, ProcessStartInfo
                    info = ProcessStartInfo('excel.exe', '"' + path + '"'); info.UseShellExecute = True; Process.Start(info)
                except Exception as error: self.notify('Сохранено: {}. Excel не запущен: {}'.format(path, error), True)
        except Exception as error: self.error(error)

    def do_apply(self):
        if not self.name: return False
        folder = None
        try:
            self.commit_grid(); manager = self.manager()
            if not manager or not manager.HasSizeTable(self.name): raise ValueError('Таблица больше не доступна.')
            model.validate_headers(self.headers); rows = self.raw_rows()
            if rows == self.baseline:
                self.notify('Изменений нет.'); return True
            separator = model.safe_revit_separator(self.headers, rows, self.delimiter) if self.recovered else self.delimiter
            data = model.encode_csv(self.headers, rows, separator, self.encoding)
            folder = tempfile.mkdtemp(); path = os.path.join(folder, model.table_name(self.name) + '.csv')
            with open(path, 'wb') as stream: stream.write(data)
            verify = None
            if self.recovered:
                verify = lambda imported: model.verify_recovered_export(imported, self.name, os.path.join(folder, 'verify.csv'), self.headers, rows)
            model.apply_table(self.doc, DB, self.name, path, verify)
            if self.project and self.doc.LoadFamily(self.project, SafeLoadOptions(self.doc.OwnerFamily.Name)) is None:
                raise ValueError('Revit не подтвердил загрузку семейства в проект. Повторите применение.')
            self.baseline = [list(row) for row in rows]; self.set_rows(rows, list(range(len(rows))))
            self.notify('Таблица применена.'); return True
        except Exception as error: self.error(error); return False
        finally:
            if folder: shutil.rmtree(folder, ignore_errors=True)

    def apply(self, sender, args): self.do_apply()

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

    def replace_cells(self, hits):
        # Keep each row's original identity and update highlighting once,
        # not for every cell in large tables.
        changed = 0
        self._updating = True
        try:
            for r, c, value, _ in hits:
                row = self.Grid.Items[r].Row
                key = 'C{}'.format(c)
                if unicode(row[key]) != value:
                    row[key] = value
                    changed += 1
        finally:
            self._updating = False
            self.update_status()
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
        if Keyboard.Modifiers == ModifierKeys.Control:
            if args.Key == Key.F: self.SearchBox.Focus(); args.Handled = True
            elif args.Key == Key.H: self.open_replace(sender, args); args.Handled = True
            elif args.Key == Key.O: self.import_csv(sender, args); args.Handled = True
            elif args.Key == Key.S: self.export_csv(sender, args); args.Handled = True
            elif args.Key == Key.Enter: self.apply(sender, args); args.Handled = True
        elif args.Key == Key.Enter and self.SearchBox.IsKeyboardFocusWithin:
            self.find_next(sender, args); args.Handled = True


class ReplaceDialog(forms.WPFWindow):
    def __init__(self, editor):
        forms.WPFWindow.__init__(self, 'replace.xaml')
        self.editor = editor
        self.Owner = editor
        self._ready = False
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
        rows = self.editor.raw_rows()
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
            changed = self.editor.replace_cells([hit])
            hits = self.refresh()
            next_hit = model.next_match(hits, hit[:2])
            self.editor.focus_cell(*(next_hit[:2] if next_hit else hit[:2]))
            self.Result.Text += ' • заменено ячеек: {}'.format(changed)
        except Exception as error:
            self.Result.Text = unicode(error)

    def replace_all(self, sender, args):
        hits = self.refresh()
        if not hits: return
        count = len(hits)
        prompt = 'Заменить совпадения в {} ячейках? Изменится только черновик таблицы. Проверьте результат перед применением к семейству.'.format(count)
        if MessageBox.Show(self, prompt, 'Заменить все', MessageBoxButton.YesNo) != MessageBoxResult.Yes:
            return
        try:
            changed = self.editor.replace_cells(hits)
            self.refresh()
            self.Result.Text = 'Заменено ячеек: {}'.format(changed)
            self.editor.notify('Заменено ячеек: {}. Проверьте черновик перед применением.'.format(changed))
        except Exception as error:
            self.Result.Text = unicode(error)

    def close_dialog(self, sender, args):
        self.editor.SearchBox.Text = self.Query.Text


def main():
    doc = revit.doc
    if not doc:
        forms.alert('Откройте семейство или проект Revit.')
        return
    Editor(doc).ShowDialog()


if __name__ == '__main__':
    main()
