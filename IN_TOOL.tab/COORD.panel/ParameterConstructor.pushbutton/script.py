# -*- coding: utf-8 -*-
from __future__ import unicode_literals
import json
from pyrevit import DB, forms, script, revit
from System.Collections.ObjectModel import ObservableCollection
from System.Windows.Controls import ComboBoxItem, TextBox, TextChangedEventHandler, DataGridEditingUnit
from System.Windows.Threading import DispatcherPriority
from System import Action
from System.Windows import SystemParameters
import model

doc = revit.doc
uidoc = revit.uidoc
config = script.get_config('ParameterConstructor')


def idnum(eid):
    try:
        return eid.Value
    except AttributeError:
        return eid.IntegerValue


def semantic(param):
    definition = param.Definition
    for method in ('GetDataType', 'GetSpecTypeId'):
        try:
            value = getattr(definition, method)()
            token = value.TypeId
            if token:
                try:
                    return token, DB.LabelUtils.GetLabelForSpec(value)
                except Exception:
                    return token, token
        except Exception:
            pass
    try:
        token = str(definition.ParameterType)
        try:
            label = DB.LabelUtils.GetLabelFor(definition.ParameterType)
        except Exception:
            label = token
        return 'legacy:' + token, label
    except Exception:
        return '', 'Неизвестный тип'


def doc_key():
    try:
        path = doc.PathName
        if not path:
            path = 'session-' + unicode(doc.GetHashCode())
        return doc.ProjectInformation.UniqueId + ':' + path
    except Exception:
        return ''


def param_key(param, scope):
    try:
        if param.IsShared:
            return scope + ':guid:' + str(param.GUID)
    except Exception:
        pass
    number = idnum(param.Id)
    if number < 0:
        return scope + ':builtin:' + str(number)
    element = doc.GetElement(param.Id)
    if element and doc_key():
        return scope + ':local:' + doc_key() + ':' + element.UniqueId
    return None


def owner(element, scope):
    if scope == 'type':
        return doc.GetElement(element.GetTypeId())
    return element


def find_param(element, key):
    if not key or ':' not in key:
        return None, None
    obj = owner(element, key.split(':', 1)[0])
    if obj:
        for param in obj.Parameters:
            if param_key(param, key.split(':', 1)[0]) == key:
                return obj, param
    return obj, None


def read(element, key):
    obj, param = find_param(element, key)
    if not param or not param.HasValue:
        return None
    storage = str(param.StorageType)
    if storage == 'String':
        raw = param.AsString()
        if raw is None or raw == '':
            return None
    elif storage == 'Integer':
        raw = param.AsInteger()
    elif storage == 'Double':
        raw = param.AsDouble()
    elif storage == 'ElementId':
        raw = param.AsElementId()
    else:
        return None
    try:
        text = param.AsValueString()
    except Exception:
        text = None
    if text is None:
        text = unicode(idnum(raw)) if storage == 'ElementId' else unicode(raw)
    return {'storage': storage, 'semantic': semantic(param)[0], 'raw': raw,
            'text': text, 'valid_id': storage != 'ElementId' or (idnum(raw) >= 0 and doc.GetElement(raw) is not None)}


def destination(element, key):
    obj, param = find_param(element, key)
    if not param:
        return None
    return {'storage': str(param.StorageType), 'semantic': semantic(param)[0],
            'readonly': param.IsReadOnly, 'owner_key': str(idnum(obj.Id)) + ':' + key,
            'param': param, 'element': element, 'before': read(element, key)}


class Part(object):
    def __init__(self, data):
        self.key = data.get('key', '')
        self.label = data.get('label', self.key)
        self.prefix = data.get('prefix', '')
        self.suffix = data.get('suffix', '')
        self.separator = data.get('separator', '')

    def data(self):
        return dict(key=self.key, label=self.label, prefix=self.prefix or '', suffix=self.suffix or '', separator=self.separator or '')


def item(label, key):
    result = ComboBoxItem()
    result.Content = label
    result.Tag = key
    return result


def selected(control):
    return unicode(control.SelectedItem.Tag) if control.SelectedItem else ''


def choose(control, key):
    for entry in control.Items:
        if unicode(entry.Tag) == key:
            control.SelectedItem = entry
            return True
    return False


class Preview(forms.WPFWindow):
    def __init__(self, text, parent):
        forms.WPFWindow.__init__(self, 'preview.xaml')
        self.Owner = parent
        self.Details.Text = text

    def accept(self, sender, args):
        self.DialogResult = True

    def cancel(self, sender, args):
        self.DialogResult = False


class Window(forms.WPFWindow):
    def __init__(self):
        self.ready = False
        self.elements = []
        self.catalog = {}
        self.rows = ObservableCollection[object]()
        self.state = {'version': 1, 'draft': {}, 'strategies': {}}
        try:
            loaded = json.loads(config.state)
            if loaded.get('version') == 1:
                self.state = loaded
        except Exception:
            pass
        forms.WPFWindow.__init__(self, 'editor.xaml')
        self.MinWidth = min(self.MinWidth, SystemParameters.WorkArea.Width)
        self.MinHeight = min(self.MinHeight, SystemParameters.WorkArea.Height)
        self.Width = min(self.Width, SystemParameters.WorkArea.Width)
        self.Height = min(self.Height, SystemParameters.WorkArea.Height)
        self.Parts.ItemsSource = self.rows
        self.Parts.AddHandler(TextBox.TextChangedEvent, TextChangedEventHandler(self.text_changed))
        self.Scope.Items.Add(item('Выбранные элементы', 'selected'))
        self.Scope.Items.Add(item('Активный вид', 'view'))
        self.Scope.Items.Add(item('Весь проект', 'project'))
        self.Scope.SelectedIndex = 0 if list(uidoc.Selection.GetElementIds()) else 1
        self.project = list(DB.FilteredElementCollector(doc).WhereElementIsNotElementType())
        categories = {}
        for element in self.project:
            if element.Category:
                categories[str(idnum(element.Category.Id))] = element.Category.Name
        for key, name in sorted(categories.items(), key=lambda x: x[1]):
            self.Category.Items.Add(item(name, key))
        self.ready = True
        self.refresh_strategies()
        self.restore(self.state.get('draft', {}))
        self.Closing += self.closed

    def refresh_strategies(self):
        self.Strategies.Items.Clear()
        for name in sorted(self.state.get('strategies', {})):
            self.Strategies.Items.Add(name)

    def persist(self):
        self.state['draft'] = self.draft()
        config.state = json.dumps(self.state, ensure_ascii=False)
        script.save_config()

    def draft(self):
        return {'category': selected(self.Category), 'scope': selected(self.Scope),
                'target': selected(self.Target) or getattr(self, 'unresolved_target', ''),
                'parts': [row.data() for row in self.rows]}

    def commit_edits(self):
        if not self.Parts.CommitEdit(DataGridEditingUnit.Cell, True) or not self.Parts.CommitEdit(DataGridEditingUnit.Row, True):
            self.Status.Text = 'Не удалось завершить редактирование строки. Исправьте значение.'
            return False
        return True

    def restore(self, data):
        self.ready = False
        self.Category.SelectedIndex = -1
        self.Target.SelectedIndex = -1
        if data.get('scope'):
            choose(self.Scope, data['scope'])
        if data.get('category') and not choose(self.Category, data['category']):
            self.Category.Items.Add(item('НЕ НАЙДЕНА категория: ' + data['category'], data['category']))
            choose(self.Category, data['category'])
        self.rows.Clear()
        for row in data.get('parts', []):
            self.rows.Add(Part(row))
        self.ready = True
        self.rebuild(data.get('target', ''))

    def rebuild(self, target_key=None):
        if not self.ready:
            return
        if not self.commit_edits():
            return
        old = selected(self.Target) if target_key is None else target_key
        category = selected(self.Category)
        scope = selected(self.Scope)
        self.Status.Text = ''
        if scope == 'selected':
            candidates = [doc.GetElement(x) for x in uidoc.Selection.GetElementIds()]
        elif scope == 'view':
            if not DB.FilteredElementCollector.IsViewValidForElementIteration(doc, doc.ActiveView.Id):
                candidates = []
                self.Status.Text = 'В активном виде нельзя собрать элементы. Выберите другую область.'
            else:
                candidates = list(DB.FilteredElementCollector(doc, doc.ActiveView.Id).WhereElementIsNotElementType())
        else:
            candidates = self.project
        self.elements = [e for e in candidates if e and e.Category and str(idnum(e.Category.Id)) == category]
        self.Count.Text = 'Элементов: {}'.format(len(self.elements))
        catalog = {}
        for element in self.elements:
            for kind in ('instance', 'type'):
                obj = owner(element, kind)
                if not obj:
                    continue
                for param in obj.Parameters:
                    key = param_key(param, kind)
                    if not key:
                        continue
                    if key not in catalog:
                        label = '{} [{}; {}; {}]'.format(param.Definition.Name, 'экземпляр' if kind == 'instance' else 'тип', semantic(param)[1], key.split(':')[-1][-12:])
                        catalog[key] = [label, 0, 0]
                    catalog[key][1] += 1
                    if param.IsReadOnly:
                        catalog[key][2] += 1
        self.catalog = catalog
        self.ready = False
        self.Source.Items.Clear()
        self.Target.Items.Clear()
        for key, (label, coverage, readonly) in sorted(catalog.items(), key=lambda x: x[1][0]):
            label += ' — {}/{}'.format(coverage, len(self.elements))
            self.Source.Items.Add(item(label, key))
            self.Target.Items.Add(item(label + ('; только чтение: {}'.format(readonly) if readonly else ''), key))
        self.unresolved_target = ''
        if old and not choose(self.Target, old):
            self.unresolved_target = old
            self.Target.Items.Add(item('НЕ НАЙДЕН: ' + old, old))
            choose(self.Target, old)
        for row in self.rows:
            label = row.label
            while label.startswith('НЕ НАЙДЕН: '):
                label = label[len('НЕ НАЙДЕН: '):]
            row.label = catalog[row.key][0] if row.key in catalog else 'НЕ НАЙДЕН: ' + label
        self.Parts.Items.Refresh()
        self.ready = True
        self.example()

    def changed(self, sender, args):
        if not self.ready:
            return
        if sender == self.Category or sender == self.Scope:
            self.rebuild()
        else:
            self.example()

    def add(self, sender, args):
        if not self.commit_edits():
            return
        key = selected(self.Source)
        if key:
            self.rows.Add(Part({'key': key, 'label': self.catalog[key][0]}))
            self.example()

    def remove(self, sender, args):
        if not self.commit_edits():
            return
        if self.Parts.SelectedItem:
            self.rows.Remove(self.Parts.SelectedItem)
            self.example()

    def move(self, offset):
        if not self.commit_edits():
            return
        index = self.Parts.SelectedIndex
        new = index + offset
        if index >= 0 and 0 <= new < self.rows.Count:
            row = self.rows[index]
            self.rows.RemoveAt(index)
            self.rows.Insert(new, row)
            self.Parts.SelectedIndex = new
            self.example()

    def up(self, sender, args):
        self.move(-1)

    def down(self, sender, args):
        self.move(1)

    def edited(self, sender, args):
        self.Dispatcher.BeginInvoke(DispatcherPriority.Background, Action(self.example))

    def text_changed(self, sender, args):
        if self.ready:
            self.Dispatcher.BeginInvoke(DispatcherPriority.Background, Action(self.example))

    def example(self):
        parts = [row.data() for row in self.rows]
        if not parts or not self.elements:
            self.Example.Text = 'Выберите категорию, область и источники.'
            return
        best, best_values, count = None, None, -1
        for element in self.elements:
            values = [read(element, part['key']) for part in parts]
            filled = sum(1 for value in values if value is not None)
            if filled > count:
                best, best_values, count = element, values, filled
            if filled == len(parts):
                break
        try:
            name = best.Name
        except Exception:
            name = best.Category.Name
        label = '{} (ID {})'.format(name, idnum(best.Id))
        if count < len(parts):
            partial = [value if value is not None else {'text': '[нет значения: ' + part['label'] + ']'} for part, value in zip(parts, best_values)]
            sample = model.compose(parts, partial)
            sample = sample['text'] if isinstance(sample, dict) else sample
            self.Example.Text = '{}: заполнено источников {}/{}. Нет полного примера: отсутствуют данные.\n{}'.format(label, count, len(parts), sample)
            return
        value = model.compose(parts, best_values)
        value = value['text'] if isinstance(value, dict) else value
        target = destination(best, selected(self.Target))
        current = read(best, selected(self.Target)) if target else None
        old = current['text'] if current else '(не заполнено или назначение не выбрано)'
        self.Example.Text = '{}\nСейчас: {} → Будет: {}'.format(label, old, value)

    def save_strategy(self, sender, args):
        if not self.commit_edits():
            return
        name = self.Strategies.Text.strip()
        if not name:
            self.Status.Text = 'Введите имя стратегии.'
            return
        self.state.setdefault('strategies', {})[name] = self.draft()
        self.persist()
        self.refresh_strategies()
        self.Strategies.Text = name
        self.Status.Text = 'Стратегия сохранена.'

    def load_strategy(self, sender, args):
        if not self.commit_edits():
            return
        data = self.state.get('strategies', {}).get(self.Strategies.Text.strip())
        if data is None:
            self.Status.Text = 'Стратегия не найдена.'
            return
        self.restore(data)
        if not self.Status.Text:
            self.Status.Text = 'Стратегия загружена; проверьте отсутствующие параметры.'

    def delete_strategy(self, sender, args):
        if not self.commit_edits():
            return
        name = self.Strategies.Text.strip()
        if name in self.state.get('strategies', {}):
            del self.state['strategies'][name]
            self.persist()
            self.refresh_strategies()
            self.Status.Text = 'Стратегия удалена.'

    def closed(self, sender, args):
        if not self.commit_edits():
            args.Cancel = True
            return
        self.persist()

    def close(self, sender, args):
        self.Close()

    def make_plan(self):
        return model.plan(self.elements, [row.data() for row in self.rows], selected(self.Target), read, destination)

    def apply(self, sender, args):
        try:
            if not self.commit_edits():
                return
            self.rebuild()
            proposals = self.make_plan()
            lines = []
            for target, value in proposals:
                current = target['before']
                before = current['text'] if current else '(не заполнено)'
                sample = model.compose([row.data() for row in self.rows], [read(target['element'], row.key) for row in self.rows])
                after = sample['text'] if isinstance(sample, dict) else sample
                lines.append('ID {}: {} → {}'.format(idnum(target['element'].Id), before, after))
            warning = '\nПараметр типа изменится у всех экземпляров этого типа, включая элементы вне выбранной области.\n' if selected(self.Target).startswith('type:') else ''
            if not Preview('Записей: {}.{}\n\n{}'.format(len(proposals), warning, '\n'.join(lines)), self).ShowDialog():
                return
            refreshed = self.make_plan()
            def signature(plan):
                def token(value, storage):
                    return unicode(idnum(value)) if storage == 'ElementId' else unicode(value)
                return sorted((target['owner_key'], token(value, target['storage']), token(target['before']['raw'], target['storage']) if target['before'] else '') for target, value in plan)
            if signature(refreshed) != signature(proposals):
                raise ValueError('Данные изменились после предварительного просмотра. Повторите проверку.')
            transaction = DB.Transaction(doc, 'Конструктор параметров')
            if transaction.Start() != DB.TransactionStatus.Started:
                raise ValueError('Не удалось начать транзакцию')
            try:
                for target, value in refreshed:
                    current = target['before']
                    if current and current['raw'] == value:
                        continue
                    if not target['param'].Set(value):
                        raise ValueError('Не удалось записать параметр элемента {}'.format(idnum(target['element'].Id)))
                if transaction.Commit() != DB.TransactionStatus.Committed:
                    raise ValueError('Не удалось завершить транзакцию')
            except Exception:
                if transaction.GetStatus() == DB.TransactionStatus.Started:
                    transaction.RollBack()
                raise
            self.Status.Text = 'Изменения применены: {} записей.'.format(len(refreshed))
            self.example()
        except Exception as exc:
            self.Status.Text = 'Изменения не применены: {}'.format(exc)


Window().ShowDialog()
