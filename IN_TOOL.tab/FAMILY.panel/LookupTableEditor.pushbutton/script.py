# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import os
import shutil
import tempfile

from pyrevit import DB, forms, revit
import clr
clr.AddReference('System.Data')
from System import String
from System.Data import DataTable
from System.Windows import Clipboard, MessageBox, MessageBoxButton, MessageBoxResult
from System.Windows.Controls import DataGridTextColumn, DataGridEditingUnit
from System.Windows.Data import Binding
from Microsoft.Win32 import OpenFileDialog, SaveFileDialog

import lookup_table as model


class Editor(forms.WPFWindow):
    def __init__(self, doc):
        forms.WPFWindow.__init__(self, 'editor.xaml')
        self.doc = doc
        self.name = None
        self.headers = []
        self.delimiter = ','
        self.encoding = 'utf-8'
        self.baseline = None
        self.target = None
        self.expression = None
        self.Closing += self.on_closing
        self.update_status()

    def manager(self):
        return DB.FamilySizeTableManager.GetFamilySizeTableManager(self.doc, self.doc.OwnerFamily.Id)

    def update_status(self):
        self.Status.Text = 'Таблица: {}'.format(self.name or 'не выбрана')
        self.FormulaPreview.Text = 'Формула: {}'.format(('{}: {}'.format(self.target.Definition.Name, self.expression) if self.target else 'не задана'))

    def commit_grid(self):
        self.Grid.CommitEdit(DataGridEditingUnit.Cell, True)
        self.Grid.CommitEdit(DataGridEditingUnit.Row, True)

    def rows(self):
        self.commit_grid()
        if not self.name:
            return []
        return [[unicode(row['C{}'.format(i)]) for i in range(len(self.headers))] for row in self.data.Rows]

    def snapshot(self):
        return (list(self.headers), self.rows(), self.delimiter, self.encoding, self.target.Definition.Name if self.target else None, self.expression)

    def set_table(self, name, headers, rows, delimiter, encoding, clean=True):
        self.name, self.headers, self.delimiter, self.encoding = name, list(headers), delimiter, encoding
        self.data = DataTable()
        self.Grid.Columns.Clear()
        for i, header in enumerate(self.headers):
            key = 'C{}'.format(i)
            self.data.Columns.Add(key, String)
            col = DataGridTextColumn()
            col.Header, col.Binding = header, Binding('[' + key + ']')
            self.Grid.Columns.Add(col)
        for row in rows:
            item = self.data.NewRow()
            for i, value in enumerate(row):
                item[i] = value
            self.data.Rows.Add(item)
        self.Grid.ItemsSource = self.data.DefaultView
        if clean:
            self.target, self.expression = None, None
            self.baseline = self.snapshot()
        self.update_status()

    def dirty(self):
        return self.name is not None and self.snapshot() != self.baseline

    def may_leave(self):
        if not self.dirty():
            return True
        answer = MessageBox.Show('Применить изменения к семейству?\n«Нет» — отбросить изменения.', 'Таблицы поиска', MessageBoxButton.YesNoCancel)
        if answer == MessageBoxResult.Cancel:
            return False
        if answer == MessageBoxResult.Yes:
            return self.do_apply()
        return True

    def on_closing(self, sender, args):
        if not self.may_leave():
            args.Cancel = True

    def error(self, error):
        forms.alert(str(error), title='Таблицы поиска')

    def choose_table(self, sender, args):
        if not self.may_leave():
            return
        try:
            manager = self.manager()
            names = list(manager.GetAllSizeTableNames()) if manager else []
            if not names:
                forms.alert('В семействе нет таблиц поиска.')
                return
            name = forms.SelectFromList.show(names, title='Выберите таблицу', button_name='Открыть')
            if not name:
                return
            folder = tempfile.mkdtemp()
            try:
                path = os.path.join(folder, model.table_name(name) + '.csv')
                if not manager.ExportSizeTable(name, path):
                    raise Exception('Не удалось экспортировать таблицу из семейства')
                with open(path, 'rb') as stream:
                    headers, rows, delimiter, encoding = model.parse_csv(stream.read())
                self.set_table(name, headers, rows, delimiter, encoding)
            finally:
                shutil.rmtree(folder, ignore_errors=True)
        except Exception as error:
            self.error(error)

    def new_table(self, sender, args):
        if not self.may_leave():
            return
        name = forms.ask_for_string(prompt='Имя новой таблицы', title='Новая таблица')
        if name is None:
            return
        try:
            name = model.table_name(name)
            manager = self.manager()
            if manager and manager.HasSizeTable(name):
                raise ValueError('Таблица с таким именем уже существует; откройте её для изменения')
            self.set_table(name, ['', 'Размер##NUMBER##GENERAL'], [], ',', 'utf-8')
            self.baseline = None
        except Exception as error:
            self.error(error)

    def open_csv(self, sender, args):
        if not self.may_leave():
            return
        dialog = OpenFileDialog()
        dialog.Filter = 'CSV (*.csv)|*.csv'
        if not dialog.ShowDialog():
            return
        try:
            name = model.table_name(os.path.splitext(os.path.basename(dialog.FileName))[0])
            with open(dialog.FileName, 'rb') as stream:
                headers, rows, delimiter, encoding = model.parse_csv(stream.read())
            self.set_table(name, headers, rows, delimiter, encoding)
            self.baseline = None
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
            forms.alert('Сначала выберите или создайте таблицу.')
            return False
        folder = None
        try:
            name = model.table_name(self.name)
            model.validate_headers(self.headers)
            data = model.encode_csv(self.headers, self.rows(), self.delimiter, self.encoding)
            folder = tempfile.mkdtemp()
            path = os.path.join(folder, name + '.csv')
            with open(path, 'wb') as stream:
                stream.write(data)
            model.apply_table(self.doc, DB, name, path, self.target, self.expression)
            self.baseline = self.snapshot()
            forms.alert('Таблица применена к семейству.')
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
            self.commit_grid()
            row = self.data.NewRow()
            for i in range(len(self.headers)):
                row[i] = ''
            self.data.Rows.Add(row)

    def delete_row(self, sender, args):
        try:
            row, col = self.selected()
            self.commit_grid()
            self.data.Rows.RemoveAt(row)
        except Exception as error:
            self.error(error)

    def add_column(self, sender, args):
        if not self.name:
            return
        header = forms.ask_for_string(prompt='Заголовок: Имя##ТИП##ЕДИНИЦЫ (например, Диаметр##LENGTH##MILLIMETERS)', title='Новый столбец', default='Параметр##NUMBER##GENERAL')
        if not header:
            return
        self.target, self.expression = None, None
        rows = [r + [''] for r in self.rows()]
        self.set_table(self.name, self.headers + [header], rows, self.delimiter, self.encoding, False)

    def edit_column(self, sender, args):
        try:
            row, col = self.selected()
            header = forms.ask_for_string(prompt='Заголовок столбца', title='Заголовок', default=self.headers[col])
            if header is not None:
                self.target, self.expression = None, None
                self.update_status()
                self.headers[col] = header
                self.Grid.Columns[col].Header = header
        except Exception as error:
            self.error(error)

    def delete_column(self, sender, args):
        try:
            row, col = self.selected()
            if col == 0:
                raise ValueError('Первый столбец описания нельзя удалить')
            rows = self.rows()
            self.target, self.expression = None, None
            headers = list(self.headers)
            del headers[col]
            for r in rows:
                del r[col]
            self.set_table(self.name, headers, rows, self.delimiter, self.encoding, False)
        except Exception as error:
            self.error(error)

    def paste_cells(self, sender, args):
        try:
            row, col = self.selected()
            rows = model.paste(self.rows(), len(self.headers), row, col, Clipboard.GetText())
            self.set_table(self.name, self.headers, rows, self.delimiter, self.encoding, False)
        except Exception as error:
            self.error(error)

    def clear_formula(self, sender, args):
        self.target, self.expression = None, None
        self.update_status()

    def make_formula(self, sender, args):
        if not self.name:
            return
        try:
            params = list(self.doc.FamilyManager.Parameters)
            names = [p.Definition.Name for p in params]
            target_name = forms.SelectFromList.show(names, title='Параметр семейства для формулы', button_name='Выбрать')
            if not target_name:
                return
            result = forms.SelectFromList.show(self.headers[1:], title='Столбец результата', button_name='Выбрать')
            if not result:
                return
            default = forms.ask_for_string(prompt='Выражение по умолчанию (например, 0 mm)', title='Формула')
            if default is None:
                return
            count_text = forms.ask_for_string(prompt='Количество ключевых столбцов, начиная со второго столбца CSV', title='Ключи поиска', default='1')
            if count_text is None:
                return
            count = int(count_text)
            if count < 1 or count >= len(self.headers):
                raise ValueError('Некорректное число ключевых столбцов')
            keys = []
            for header in self.headers[1:1 + count]:
                key = forms.SelectFromList.show(names, title='Параметр поиска для столбца: ' + header, button_name='Выбрать')
                if not key:
                    return
                keys.append(key)
            expression = model.formula(self.name, result, default, keys, self.headers)
            if not forms.alert('Формула будет применена вместе с таблицей:\n\n' + expression, yes=True, no=True):
                return
            self.target = params[names.index(target_name)]
            self.expression = expression
            self.update_status()
        except Exception as error:
            self.error(error)


def main():
    doc = revit.doc
    if not doc or not doc.IsFamilyDocument:
        forms.alert('Откройте документ семейства Revit.')
        return
    Editor(doc).ShowDialog()


if __name__ == '__main__':
    main()
