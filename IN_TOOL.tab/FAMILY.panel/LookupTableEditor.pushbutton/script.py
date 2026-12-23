# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import os
import shutil
import tempfile

from pyrevit import DB, forms, revit
import clr
clr.AddReference('System.Data')
from System import String
from System.Data import DataTable, DataRowState
from System.Windows import Clipboard, MessageBox, MessageBoxButton, MessageBoxResult, Visibility, Thickness, SystemParameters
from System.Windows.Input import Keyboard, Key, ModifierKeys
from System.Windows.Media import Brushes, SolidColorBrush, Color
from System.Windows.Controls import DataGridTextColumn, DataGridEditingUnit, DataGridLength, StackPanel, TextBlock, ComboBox, TextBox
from System.Windows.Data import Binding
from Microsoft.Win32 import OpenFileDialog, SaveFileDialog

import lookup_table as model

DELIMITERS = [(',', 'Запятая (,)'), (';', 'Точка с запятой (;)'), ('\t', 'Табуляция'), ('|', 'Вертикальная черта (|)'), (':', 'Двоеточие (:)')]
ENCODINGS = ['utf-8', 'utf-8-sig', 'cp1251']
COLUMN_TYPES = ['NUMBER', 'LENGTH', 'AREA', 'VOLUME', 'ANGLE', 'OTHER']
UNITS = ['GENERAL', 'MILLIMETERS', 'CENTIMETERS', 'METERS', 'INCHES', 'FEET', 'SQUARE_MILLIMETERS', 'SQUARE_METERS', 'CUBIC_MILLIMETERS', 'CUBIC_METERS', 'DEGREES', 'RADIANS']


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
        self.MinWidth = min(self.MinWidth, area.Width)
        self.MinHeight = min(self.MinHeight, area.Height)
        self.Width = min(self.Width, area.Width)
        self.Height = min(self.Height, area.Height)
        self.project = None if doc.IsFamilyDocument else doc
        self.doc = doc if doc.IsFamilyDocument else None
        self.owns_family = False
        self._family_id = None
        self._family_choices = []
        self._table_names = []
        self._source_name = None
        self._column_updating = False
        self.name = None
        self.headers = []
        self.delimiter = ','
        self.encoding = 'utf-8'
        self.baseline = None
        self.target = None
        self.expression = None
        self.data = None
        self._updating = False
        self._staged_draft = None
        self._key_boxes = []
        self._parameters = []
        self.FamilySubtitle.Text = self.doc.OwnerFamily.Name if self.doc else 'Выберите семейство из проекта'
        self.FamilyBar.Visibility = Visibility.Visible if self.project else Visibility.Collapsed
        self.ApplyButton.Content = 'Применить в проект' if self.project else 'Применить к семейству'
        self.FamilySearch.TextChanged += self.filter_families
        self.TableSearch.TextChanged += self.filter_tables
        self.TablePicker.SelectionChanged += self.open_selected_table
        self.ColumnPicker.SelectionChanged += self.column_changed
        self.DelimiterPicker.SelectionChanged += self.csv_settings_changed
        self.EncodingPicker.SelectionChanged += self.csv_settings_changed
        self.Grid.CurrentCellChanged += self.grid_cell_changed
        for _,label in DELIMITERS:self.DelimiterPicker.Items.Add(label)
        for enc in ENCODINGS:self.EncodingPicker.Items.Add(enc)
        for typ in COLUMN_TYPES:self.ColumnType.Items.Add(typ)
        for unit in UNITS:self.ColumnUnits.Items.Add(unit)
        self.ColumnType.Text='NUMBER';self.ColumnUnits.Text='GENERAL'
        self._updating=True
        self.DelimiterPicker.SelectedIndex=0;self.EncodingPicker.SelectedIndex=0
        self._updating=False
        if self.project:
            self._family_choices=sorted([(unicode(f.FamilyCategory.Name if f.FamilyCategory else '')+' · '+f.Name,f)
                for f in DB.FilteredElementCollector(self.project).OfClass(DB.Family) if f.IsEditable and not f.IsInPlace],
                key=lambda x:x[0].lower())
            self.filter_families(None,None)
            try:
                selected=[self.project.GetElement(i) for i in revit.uidoc.Selection.GetElementIds()]
                chosen=next((x.Symbol.Family.Id for x in selected if isinstance(x,DB.FamilyInstance)),None)
                if chosen is not None:
                    for idx,(_,family) in enumerate(self._filtered_families):
                        if family.Id==chosen:self.FamilyPicker.SelectedIndex=idx;break
            except Exception:
                pass
        else:self.refresh_tables()
        self.FormulaTarget.SelectionChanged += self.target_changed
        self.TableName.TextChanged += self.form_changed
        self.FormulaResult.SelectionChanged += self.form_changed
        self.FormulaDefault.TextChanged += self.form_changed
        self.FormulaKeyCount.SelectionChanged += self.key_count_changed
        self.PreviewKeyDown += self.on_key_down
        self.Closing += self.on_closing
        self.update_status()

    def manager(self):
        return DB.FamilySizeTableManager.GetFamilySizeTableManager(self.doc, self.doc.OwnerFamily.Id) if self.doc else None

    def notify(self, message, error=False):
        self.Notice.Text = message
        self.Notice.Foreground = SolidColorBrush(Color.FromRgb(185,28,28) if error else Color.FromRgb(8,127,91))

    def filter_families(self,sender,args):
        query=self.FamilySearch.Text.strip().lower()
        selected=self.FamilyPicker.SelectedItem
        self._filtered_families=[p for p in self._family_choices if query in p[0].lower()]
        self.FamilyPicker.Items.Clear()
        for label,_ in self._filtered_families:self.FamilyPicker.Items.Add(label)
        if selected is not None and self.FamilyPicker.Items.Contains(selected):self.FamilyPicker.SelectedItem=selected
        elif len(self._filtered_families)==1:self.FamilyPicker.SelectedIndex=0

    def open_family(self,sender,args):
        idx=self.FamilyPicker.SelectedIndex
        if idx<0:self.notify('Выберите семейство.',True);return
        family=self._filtered_families[idx][1]
        if self._family_id==family.Id:return
        if not self.may_leave():return
        new_doc=None
        try:
            new_doc=self.project.EditFamily(family)
            if self.owns_family and self.doc and not self.doc.Close(False):
                raise ValueError('Не удалось закрыть предыдущую рабочую копию семейства.')
            self.doc=new_doc;self.owns_family=True;self._family_id=family.Id
            self.reset_workspace()
            self.FamilySubtitle.Text=family.Name+' · рабочая копия проекта'
            self.refresh_tables()
            self.notify('Семейство открыто. Выберите таблицу.')
        except Exception as error:
            if new_doc is not None and new_doc is not self.doc:
                try:new_doc.Close(False)
                except Exception:pass
            self.error(error)

    def reset_workspace(self):
        self._updating=True
        self.name=None;self._source_name=None;self.headers=[];self.data=None;self.baseline=None
        self.Grid.ItemsSource=None;self.Grid.Columns.Clear()
        self.TableName.Text='';self.NewTableName.Text=''
        self._updating=False
        self.reset_formula();self.refresh_columns();self.update_status()

    def refresh_tables_click(self,sender,args):
        try:self.refresh_tables()
        except Exception as error:self.error(error)

    def refresh_tables(self):
        manager=self.manager()
        self._table_names=sorted(list(manager.GetAllSizeTableNames()) if manager else [],key=lambda x:x.lower())
        self.filter_tables(None,None)

    def filter_tables(self,sender,args):
        old=self._updating;self._updating=True
        try:
            query=self.TableSearch.Text.strip().lower()
            self.TablePicker.Items.Clear()
            for name in self._table_names:
                if query in name.lower():self.TablePicker.Items.Add(name)
            if self._source_name and self.TablePicker.Items.Contains(self._source_name):
                self.TablePicker.SelectedItem=self._source_name
        finally:self._updating=old

    def open_selected_table(self,sender,args):
        if self._updating:return
        chosen=self.TablePicker.SelectedItem
        if chosen is None or chosen==self._source_name and chosen==self.name:return
        if not self.load_table(chosen):self.filter_tables(None,None)

    def refresh_columns(self, prefer=0):
        self._column_updating=True
        try:
            self.ColumnPicker.Items.Clear()
            for i,header in enumerate(self.headers):
                self.ColumnPicker.Items.Add('{} · {}'.format(i+1,header.split('##',1)[0] or 'Описание'))
            self.ColumnPicker.SelectedIndex=min(prefer,len(self.headers)-1) if self.headers else -1
        finally:self._column_updating=False
        self.column_changed(None,None)

    def column_changed(self,sender,args):
        if self._column_updating:return
        idx=self.ColumnPicker.SelectedIndex
        if idx<0:return
        parts=self.headers[idx].split('##')
        self.ColumnName.Text=parts[0]
        self.ColumnType.Text=parts[1] if len(parts)>1 else 'NUMBER'
        self.ColumnUnits.Text=parts[2] if len(parts)>2 else 'GENERAL'
        self.ColumnType.IsEnabled=True
        self.ColumnUnits.IsEnabled=True

    def grid_cell_changed(self,sender,args):
        if self._column_updating or self._updating:return
        col=self.Grid.CurrentCell.Column
        if col:
            idx=self.Grid.Columns.IndexOf(col)
            if idx>=0:self.ColumnPicker.SelectedIndex=idx

    def csv_settings_changed(self,sender,args):
        if self._updating or self.data is None:return
        d,e=self.DelimiterPicker.SelectedIndex,self.EncodingPicker.SelectedIndex
        if d>=0:self.delimiter=DELIMITERS[d][0]
        if e>=0:self.encoding=ENCODINGS[e]
        self.update_status()

    def set_table_name(self,sender,args):
        if not self.name:return
        try:
            name=model.table_name(self.TableName.Text)
            if name==self.name:return
            manager=self.manager()
            if manager and manager.HasSizeTable(name) and name!=self._source_name:
                raise ValueError('Имя уже используется. Откройте эту таблицу для редактирования.')
            if not self.reset_formula_for_structure():self.TableName.Text=self.name;return
            self.name=name;self.TableName.Text=name;self.baseline=None;self.update_status()
            self.notify('Новое имя создаст отдельную таблицу; прежняя останется.')
        except Exception as error:self.error(error)

    def clear_cells(self,sender,args):
        try:
            self.commit_grid()
            selected=list(self.Grid.SelectedCells)
            for cell in selected:
                if cell.Column is not None and hasattr(cell.Item,'Row'):
                    idx=self.Grid.Columns.IndexOf(cell.Column)
                    if idx>=0:cell.Item.Row[idx]=''
            self.update_status()
        except Exception as error:self.error(error)


    def draft(self):
        return (self.FormulaTarget.SelectedIndex, self.FormulaResult.SelectedIndex,
                self.FormulaDefault.Text, self.FormulaKeyCount.SelectedIndex,
                tuple(box.SelectedIndex for box in self._key_boxes))

    def draft_has_input(self):
        return (self.FormulaTarget.SelectedIndex >= 0 or self.FormulaResult.SelectedIndex >= 0
                or bool(self.FormulaDefault.Text.strip()) or self.FormulaKeyCount.SelectedIndex >= 0
                or any(box.SelectedIndex >= 0 for box in self._key_boxes))

    def draft_unstaged(self):
        return (self.draft() != self._staged_draft if self._staged_draft is not None else self.draft_has_input())

    def raw_rows(self):
        if self.data is None:
            return []
        return [[unicode(row['C{}'.format(i)]) for i in range(len(self.headers))] for row in self.data.Rows if row.RowState != DataRowState.Deleted]

    def update_status(self, sender=None, args=None):
        loaded = self.name is not None
        changed = loaded and (self.baseline is None or
                  (list(self.headers), self.raw_rows(), self.delimiter, self.encoding,
                   self.target.Definition.Name if self.target else None, self.expression) != self.baseline or self.draft_unstaged())
        changed=changed or (loaded and self.TableName.Text.strip()!=self.name)
        self.Status.Text = 'Таблица: {}'.format(self.name or 'не выбрана')
        self.TableNamePanel.IsEnabled=loaded
        self.ColumnActions.IsEnabled=loaded
        self.TablePicker.IsEnabled=self.doc is not None
        self.NewButton.IsEnabled=self.doc is not None
        self.OpenButton.IsEnabled=self.doc is not None
        self.DelimiterPicker.IsEnabled=loaded;self.EncodingPicker.IsEnabled=loaded
        self.TableState.Text = ('Строк: {} · Столбцов: {}{}'.format(len(self.raw_rows()), len(self.headers), ' · есть изменения' if changed else '') if loaded else 'Таблица не выбрана')
        self.EmptyState.Visibility = Visibility.Collapsed if loaded else Visibility.Visible
        self.Grid.Visibility = Visibility.Visible if loaded else Visibility.Collapsed
        self.TableActions.IsEnabled = loaded
        self.FormulaToggleButton.IsEnabled = loaded
        self.SaveButton.IsEnabled = loaded
        self.ApplyButton.IsEnabled = loaded
        if self.draft_unstaged():
            preview = 'Черновик формулы не подготовлен'
        elif self.target:
            preview = '{}: {}'.format(self.target.Definition.Name, self.expression)
        else:
            preview = 'не задана'
        self.FormulaPreview.Text = 'Формула: ' + preview

    def commit_grid(self):
        if not self.Grid.CommitEdit(DataGridEditingUnit.Cell, True):
            raise ValueError('Завершите редактирование ячейки перед продолжением')
        if not self.Grid.CommitEdit(DataGridEditingUnit.Row, True):
            raise ValueError('Завершите редактирование строки перед продолжением')

    def rows(self):
        self.commit_grid()
        return self.raw_rows()

    def snapshot(self):
        return (list(self.headers), self.rows(), self.delimiter, self.encoding, self.target.Definition.Name if self.target else None, self.expression)

    def column_header(self, header, index):
        parts = header.split('##')
        panel = StackPanel()
        panel.ToolTip = header
        title = TextBlock()
        title.Text = parts[0] or ('Описание' if index == 0 else '')
        panel.Children.Add(title)
        if len(parts) > 1:
            detail = TextBlock()
            detail.Text = ' · '.join(parts[1:])
            detail.FontSize = 10
            detail.Foreground = Brushes.Gray
            panel.Children.Add(detail)
        return panel

    def reset_formula(self):
        self._updating = True
        self.target, self.expression, self._staged_draft = None, None, None
        self.FormulaTarget.SelectedIndex = -1
        self.FormulaResult.SelectedIndex = -1
        self.FormulaDefault.Text = ''
        self.FormulaKeyCount.SelectedIndex = -1
        self.FormulaKeys.Children.Clear()
        self._key_boxes = []
        self._updating = False

    def reset_formula_for_structure(self):
        if self.target or self.draft_has_input():
            if MessageBox.Show('Изменение столбцов сбросит подготовленную формулу и её черновик. Продолжить?', 'Таблицы поиска', MessageBoxButton.YesNo) != MessageBoxResult.Yes:
                return False
        self.reset_formula()
        return True

    def populate_formula(self):
        self._updating = True
        self._parameters = list(self.doc.FamilyManager.Parameters)
        self.FormulaTarget.Items.Clear()
        self.FormulaResult.Items.Clear()
        self.FormulaKeyCount.Items.Clear()
        for param in self._parameters:
            self.FormulaTarget.Items.Add(param.Definition.Name)
        for header in self.headers[1:]:
            self.FormulaResult.Items.Add(' · '.join(header.split('##')))
        for count in range(1, len(self.headers)):
            self.FormulaKeyCount.Items.Add(str(count))
        self._updating = False

    def target_changed(self,sender,args):
        index=self.FormulaTarget.SelectedIndex
        if index>=0 and index<len(self._parameters):
            self.ExistingFormula.Text=self._parameters[index].Formula or 'Формула не задана'
        else:self.ExistingFormula.Text='Выберите параметр'
        self.form_changed(sender,args)

    def load_existing_formula(self,sender,args):
        try:
            index=self.FormulaTarget.SelectedIndex
            if index<0:raise ValueError('Выберите параметр назначения.')
            table,column,default,keys=model.parse_lookup_formula(self._parameters[index].Formula or '')
            if table!=self.name:raise ValueError('Эта формула использует другую таблицу: '+table)
            results=[h.split('##',1)[0] for h in self.headers[1:]]
            params=[p.Definition.Name for p in self._parameters]
            if column not in results or any(key not in params for key in keys) or len(keys)>=len(self.headers):
                raise ValueError('Столбцы или параметры исходной формулы не найдены.')
            self.FormulaResult.SelectedIndex=results.index(column)
            self.FormulaDefault.Text=default
            self.FormulaKeyCount.SelectedIndex=len(keys)-1
            for box,key in zip(self._key_boxes,keys):box.SelectedIndex=params.index(key)
            self.stage_formula(None,None,True)
            self.notify('Исходная формула загружена в конструктор.')
        except Exception as error:self.error(error)

    def form_changed(self, sender=None, args=None):
        if not self._updating:
            self.update_status()

    def key_count_changed(self, sender, args):
        if self._updating:
            return
        self._updating = True
        old = [box.SelectedIndex for box in self._key_boxes]
        self.FormulaKeys.Children.Clear()
        self._key_boxes = []
        count = self.FormulaKeyCount.SelectedIndex + 1
        for i in range(count):
            label = TextBlock()
            label.Text = ' · '.join(self.headers[i + 1].split('##'))
            label.Margin = Thickness(0, 6, 0, 2)
            self.FormulaKeys.Children.Add(label)
            box = ComboBox()
            for param in self._parameters:
                box.Items.Add(param.Definition.Name)
            if i < len(old):
                box.SelectedIndex = old[i]
            box.SelectionChanged += self.form_changed
            self.FormulaKeys.Children.Add(box)
            self._key_boxes.append(box)
        self._updating = False
        self.update_status()

    def on_key_down(self, sender, args):
        if Keyboard.Modifiers != ModifierKeys.Control:
            return
        if args.Key == Key.O:
            args.Handled = True
            self.open_csv(sender, args)
        elif args.Key == Key.S:
            args.Handled = True
            self.save_csv(sender, args)
        elif args.Key == Key.Enter:
            args.Handled = True
            self.apply(sender, args)
        elif args.Key == Key.V and self.Grid.IsKeyboardFocusWithin and not isinstance(Keyboard.FocusedElement, TextBox):
            args.Handled = True
            self.paste_cells(sender, args)

    def set_table(self, name, headers, rows, delimiter, encoding, clean=True):
        self.name, self.headers, self.delimiter, self.encoding = name, list(headers), delimiter, encoding
        self._updating=True
        self.data = DataTable()
        self.Grid.Columns.Clear()
        for i, header in enumerate(self.headers):
            key = 'C{}'.format(i)
            self.data.Columns.Add(key, String)
            col = DataGridTextColumn()
            col.Header, col.Binding = self.column_header(header, i), Binding('[' + key + ']')
            col.Width = DataGridLength(180)
            self.Grid.Columns.Add(col)
        for row in rows:
            item = self.data.NewRow()
            for i, value in enumerate(row):
                item[i] = value
            self.data.Rows.Add(item)
        self.Grid.ItemsSource = self.data.DefaultView
        self.TableName.Text=self.name
        self.DelimiterPicker.SelectedIndex=next((i for i,(d,_) in enumerate(DELIMITERS) if d==self.delimiter),0)
        self.EncodingPicker.SelectedIndex=ENCODINGS.index(self.encoding) if self.encoding in ENCODINGS else 0
        self._updating=False
        self.refresh_columns()
        self.data.RowChanged += self.update_status
        self.data.RowDeleted += self.update_status
        if clean:
            self.reset_formula()
            self.populate_formula()
            self.baseline = self.snapshot()
        self.update_status()

    def dirty(self):
        return self.name is not None and (self.snapshot() != self.baseline or self.draft_unstaged() or self.TableName.Text.strip()!=self.name)

    def may_leave(self):
        try:
            if not self.dirty():
                return True
        except Exception as error:
            self.error(error)
            return False
        answer = MessageBox.Show('Применить изменения к семейству?\n«Нет» — отбросить изменения.', 'Таблицы поиска', MessageBoxButton.YesNoCancel)
        if answer == MessageBoxResult.Cancel:
            return False
        if answer == MessageBoxResult.Yes:
            return self.do_apply()
        return True

    def on_closing(self, sender, args):
        if not self.may_leave():
            args.Cancel=True;return
        if self.owns_family and self.doc:
            try:
                if not self.doc.Close(False):raise ValueError('Не удалось закрыть рабочую копию семейства.')
                self.doc=None;self.owns_family=False
            except Exception as error:
                self.error(error);args.Cancel=True

    def error(self, error):
        self.notify(str(error), True)

    def choose_table(self,sender,args):
        self.load_table(self.TablePicker.SelectedItem)

    def load_table(self,name):
        if not self.doc or not name:return False
        if not self.may_leave():return False
        try:
            manager=self.manager()
            if not manager or not manager.HasSizeTable(name):
                raise ValueError('Таблица больше не доступна. Обновите список.')
            folder=tempfile.mkdtemp()
            try:
                path=os.path.join(folder,model.table_name(name)+'.csv')
                if not manager.ExportSizeTable(name,path):raise ValueError('Не удалось экспортировать таблицу.')
                with open(path,'rb') as stream:
                    headers,rows,delimiter,encoding=model.parse_csv(stream.read())
                self.set_table(name,headers,rows,delimiter,encoding)
                self._source_name=name
                self.filter_tables(None,None)
                self.notify('Таблица открыта.')
            finally:shutil.rmtree(folder,ignore_errors=True)
            return True
        except Exception as error:
            self.error(error);return False

    def new_table(self,sender,args):
        if not self.doc or not self.may_leave():return
        try:
            name=model.table_name(self.NewTableName.Text)
            manager=self.manager()
            if manager and manager.HasSizeTable(name):
                raise ValueError('Таблица уже существует; выберите её в списке.')
            self._source_name=None
            self.set_table(name,['','Размер##NUMBER##GENERAL'],[],',','utf-8')
            self.baseline=None;self.NewTableName.Text=''
            self.filter_tables(None,None);self.update_status()
            self.notify('Создан черновик новой таблицы.')
        except Exception as error:self.error(error)

    def open_csv(self, sender, args):
        if not self.doc or not self.may_leave():
            return
        dialog = OpenFileDialog()
        dialog.Filter = 'CSV (*.csv)|*.csv'
        if not dialog.ShowDialog():
            return
        try:
            name = model.table_name(os.path.splitext(os.path.basename(dialog.FileName))[0])
            with open(dialog.FileName, 'rb') as stream:
                headers, rows, delimiter, encoding = model.parse_csv(stream.read())
            self._source_name=None
            self.set_table(name, headers, rows, delimiter, encoding)
            self.baseline = None
            self.update_status()
        except Exception as error:
            self.error(error)

    def save_csv(self, sender, args):
        if not self.name:
            return
        try:
            dialog = SaveFileDialog()
            dialog.Filter = 'CSV (*.csv)|*.csv'
            dialog.FileName = self.name + '.csv'
            if dialog.ShowDialog():
                data = model.encode_csv(self.headers, self.rows(), self.delimiter, self.encoding)
                with open(dialog.FileName, 'wb') as stream:
                    stream.write(data)
        except Exception as error:
            self.error(error)

    def do_apply(self):
        if not self.name:
            self.notify('Сначала выберите или создайте таблицу.',True)
            return False
        folder = None
        try:
            if self.TableName.Text.strip()!=self.name:
                raise ValueError('Сначала нажмите «Задать имя» или верните имя текущей таблицы.')
            if self.draft_unstaged():
                self.stage_formula(None, None, True)
            name = model.table_name(self.name)
            manager=self.manager()
            if manager and manager.HasSizeTable(name) and name!=self._source_name:
                raise ValueError('Имя уже существует. Откройте имеющуюся таблицу, чтобы изменить её, или укажите новое имя.')
            model.validate_headers(self.headers)
            data = model.encode_csv(self.headers, self.rows(), self.delimiter, self.encoding)
            folder = tempfile.mkdtemp()
            path = os.path.join(folder, name + '.csv')
            with open(path, 'wb') as stream:
                stream.write(data)
            model.apply_table(self.doc, DB, name, path, self.target, self.expression)
            self._source_name=name
            if self.project:
                loaded=self.doc.LoadFamily(self.project,SafeLoadOptions(self.doc.OwnerFamily.Name))
                if loaded is None:
                    raise ValueError('Revit не подтвердил загрузку семейства в проект. Изменения остались в рабочей копии; повторите применение.')
            self.baseline = self.snapshot()
            self.refresh_tables();self.update_status()
            self.notify('Таблица применена в проект; значения существующих типов сохранены.' if self.project else 'Таблица применена к семейству.')
            return True
        except Exception as error:
            self.error(error)
            return False
        finally:
            if folder:
                shutil.rmtree(folder, ignore_errors=True)

    def apply(self, sender, args):
        self.do_apply()

    def selected(self):
        row = self.Grid.Items.IndexOf(self.Grid.CurrentCell.Item)
        if not self.name or self.Grid.CurrentCell.Column is None or row < 0:
            raise ValueError('Выберите ячейку таблицы')
        return row, self.Grid.Columns.IndexOf(self.Grid.CurrentCell.Column)

    def add_row(self, sender, args):
        if self.name:
            try:
                self.commit_grid()
            except Exception as error:
                self.error(error)
                return
            row = self.data.NewRow()
            for i in range(len(self.headers)):
                row[i] = ''
            self.data.Rows.Add(row)

    def delete_row(self,sender,args):
        try:
            self.commit_grid()
            rows=[]
            for cell in list(self.Grid.SelectedCells):
                if hasattr(cell.Item,'Row') and cell.Item.Row not in rows:rows.append(cell.Item.Row)
            if not rows:
                row,col=self.selected();rows=[self.data.Rows[row]]
            for row in rows:self.data.Rows.Remove(row)
            self.update_status()
        except Exception as error:self.error(error)

    def column_header_input(self,description=False):
        return model.compose_header(self.ColumnName.Text,self.ColumnType.Text,self.ColumnUnits.Text,description)

    def add_column(self,sender,args):
        if not self.name:return
        try:
            header=self.column_header_input()
            headers=self.headers+[header];model.validate_headers(headers)
            rows=[r+[''] for r in self.rows()]
            if not self.reset_formula_for_structure():return
            self.set_table(self.name,headers,rows,self.delimiter,self.encoding,False)
            self.populate_formula();self.refresh_columns(len(headers)-1)
        except Exception as error:self.error(error)

    def edit_column(self,sender,args):
        try:
            col=self.ColumnPicker.SelectedIndex
            if col<0:raise ValueError('Выберите столбец.')
            header=self.column_header_input(col==0)
            headers=list(self.headers);headers[col]=header;model.validate_headers(headers)
            self.commit_grid()
            if not self.reset_formula_for_structure():return
            self.headers=headers;self.Grid.Columns[col].Header=self.column_header(header,col)
            self.populate_formula();self.refresh_columns(col);self.update_status()
        except Exception as error:self.error(error)

    def delete_column(self,sender,args):
        try:
            col=self.ColumnPicker.SelectedIndex
            if col<=0:raise ValueError('Выберите столбец данных; первый столбец описания нельзя удалить.')
            rows=self.rows();headers=list(self.headers);del headers[col];model.validate_headers(headers)
            if not self.reset_formula_for_structure():return
            for row in rows:del row[col]
            self.set_table(self.name,headers,rows,self.delimiter,self.encoding,False)
            self.populate_formula();self.refresh_columns(max(0,col-1))
        except Exception as error:self.error(error)

    def paste_cells(self, sender, args):
        try:
            if self.name and not self.raw_rows():
                row, col = 0, 0
            else:
                row, col = self.selected()
            rows = model.paste(self.rows(), len(self.headers), row, col, Clipboard.GetText())
            self.set_table(self.name, self.headers, rows, self.delimiter, self.encoding, False)
        except Exception as error:
            self.error(error)

    def clear_formula(self, sender, args):
        self.reset_formula()
        self.update_status()

    def make_formula(self, sender, args):
        if self.name:
            self.SideTabs.SelectedIndex=1

    def stage_formula(self, sender, args, raise_errors=False):
        try:
            target = self.FormulaTarget.SelectedIndex
            result = self.FormulaResult.SelectedIndex
            if target < 0 or result < 0 or not self._key_boxes or any(box.SelectedIndex < 0 for box in self._key_boxes):
                raise ValueError('Выберите целевой параметр, столбец результата и параметры всех ключей')
            keys = [self._parameters[box.SelectedIndex].Definition.Name for box in self._key_boxes]
            expression = model.formula(self.name, self.headers[result + 1], self.FormulaDefault.Text, keys, self.headers)
            self.target = self._parameters[target]
            self.expression = expression
            self._staged_draft = self.draft()
            self.update_status()
            return True
        except Exception as error:
            if raise_errors:
                raise
            self.error(error)
            return False


def main():
    doc = revit.doc
    if not doc:
        forms.alert('Откройте семейство или проект Revit.')
        return
    Editor(doc).ShowDialog()


if __name__ == '__main__':
    main()
