# -*- coding: utf-8 -*-
from __future__ import unicode_literals
import json
import copy
from pyrevit import DB, forms, script, revit
from System.Collections.ObjectModel import ObservableCollection
from System.Windows.Controls import ComboBoxItem, TextBox, TextChangedEventHandler, DataGridEditingUnit
from System.Windows.Threading import DispatcherPriority
from System import Action, Predicate
from System.Windows import SystemParameters, MessageBox, MessageBoxButton, MessageBoxResult, Visibility
from System.Windows.Input import Key
from System.Windows.Threading import DispatcherTimer
from System import TimeSpan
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
    if key.startswith('auto:'):
        obj, param = find_param(element, 'instance:' + key[5:])
        return (obj, param) if param else find_param(element, 'type:' + key[5:])
    obj = owner(element, key.split(':', 1)[0])
    if obj:
        for param in obj.Parameters:
            if param_key(param, key.split(':', 1)[0]) == key:
                return obj, param
    return obj, None


def read(element, key):
    if key.startswith('auto:'):
        value = read(element, 'instance:' + key[5:])
        return value if value is not None else read(element, 'type:' + key[5:])
    obj, param = find_param(element, key)
    if not param or not param.HasValue:
        return None
    storage = str(param.StorageType)
    if storage == 'String':
        raw = param.AsString()
        if raw is None or not raw.strip():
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
            'param': param, 'element': element, 'is_type': obj != element,
            'before': read(element, ('type:' if obj != element else 'instance:') + key.split(':', 1)[1])}


class Part(object):
    def __init__(self, data):
        self.key = data.get('key', '')
        self.label = data.get('label', self.key)
        self.prefix = data.get('prefix', '')
        self.suffix = data.get('suffix', '')
        self.separator = data.get('separator', '')
        self.can_move_up = True
        self.can_move_down = True
        self.can_remove = True

    def data(self):
        return dict(key=self.key, label=self.label, prefix=self.prefix or '', suffix=self.suffix or '', separator=self.separator or '')


def item(label, key):
    result = ComboBoxItem()
    result.Content = label
    result.Tag = key
    return result


def selected(control):
    entry = control.SelectedItem
    if not entry or (control.IsEditable and unicode(control.Text or '') != unicode(entry.Content)):
        return ''
    return unicode(entry.Tag)


def choose(control, key):
    for entry in control.Items:
        if unicode(entry.Tag) == key:
            control.SelectedItem = entry
            return True
    return False


class StrategyItem(object):
    def __init__(self, identity, name, current, editing):
        self.id = identity
        self.name = name
        self.is_current = current
        self.is_save_enabled = current and editing
        self.can_rename = not editing
        self.can_delete = not editing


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
        self.editing = False
        self.setting_strategy = False
        self.current_name = None
        self.provisional = None
        self.previous_name = None
        self.strategy_ids = {}
        self.next_strategy_id = 1
        self.baseline = None
        self.elements = []
        self.catalog = {}
        self.rows = ObservableCollection[object]()
        self.state = {'version': 2, 'draft': {}, 'strategies': {}}
        try:
            loaded = json.loads(config.state)
            if loaded.get('version') in (1, 2):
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
        self.filtering = False
        for box in (self.Category, self.Target, self.Source):
            box.AddHandler(TextBox.TextChangedEvent, TextChangedEventHandler(self.dropdown_text_changed))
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
        self.sample = None
        self.timer = DispatcherTimer()
        self.timer.Interval = TimeSpan.FromMilliseconds(200)
        self.timer.Tick += self.example_tick
        session = self.state.get('session', {})
        self.current_name = session.get('current_name')
        self.provisional = session.get('provisional')
        self.previous_name = session.get('previous_name')
        self.baseline = session.get('baseline')
        self.refresh_strategies()
        self.restore(self.state.get('draft', {}))
        self.set_editing(bool(session.get('editing')))
        self.refresh_strategies()
        self.Closing += self.closed

    def refresh_strategies(self):
        self.setting_strategy = True
        try:
            self.StrategyList.Items.Clear()
            search = unicode(self.StrategySearch.Text or '').lower()
            names = list(self.state.get('strategies', {}))
            if self.provisional:
                names.append(self.provisional)
            for name in sorted(names):
                if name not in self.strategy_ids:
                    self.strategy_ids[name] = self.next_strategy_id
                    self.next_strategy_id += 1
                if search in name.lower():
                    row = StrategyItem(self.strategy_ids[name], name, name == self.current_name, self.editing)
                    self.StrategyList.Items.Add(row)
                    if row.is_current:
                        self.StrategyList.SelectedItem = row
        finally:
            self.setting_strategy = False

    def filter_strategies(self, sender, args):
        if self.ready:
            self.refresh_strategies()

    def on_strategy_selected(self, sender, args):
        if not self.ready or self.setting_strategy:
            return
        row = self.StrategyList.SelectedItem
        if not row or row.name == self.current_name:
            return
        if not self.confirm_navigation():
            self.refresh_strategies()
            return
        self.current_name = row.name
        self.provisional = None
        self.restore(self.state['strategies'][row.name])
        self.StrategyName.Text = row.name
        self.EditorTitle.Text = row.name
        self.set_editing(False)
        self.refresh_strategies()

    def set_editing(self, editing):
        self.editing = editing
        for control in (self.Category, self.Scope, self.Target, self.Source, self.AddSourceButton):
            control.IsEnabled = editing
        self.Parts.IsReadOnly = not editing
        self.update_rows()
        self.StrategyName.Visibility = Visibility.Visible if editing else Visibility.Collapsed
        self.EditorTitle.Visibility = Visibility.Collapsed if editing else Visibility.Visible
        self.EditButton.Visibility = Visibility.Collapsed if editing else Visibility.Visible
        self.EditButton.IsEnabled = bool(self.current_name)
        self.CancelEditButton.Visibility = Visibility.Visible if editing else Visibility.Collapsed
        self.RunStrategyButton.IsEnabled = not editing and bool(self.current_name)

    def begin_edit(self, sender, args):
        if not self.current_name or self.editing:
            return
        self.baseline = copy.deepcopy(self.draft())
        self.set_editing(True)
        self.refresh_strategies()

    def confirm_navigation(self):
        if not self.editing:
            return True
        if not self.commit_edits():
            return False
        if self.provisional or self.draft() != self.baseline:
            result = MessageBox.Show('Сохранить изменения стратегии?', 'Конструктор параметров', MessageBoxButton.YesNoCancel)
            if result == MessageBoxResult.Cancel:
                return False
            if result == MessageBoxResult.Yes:
                return self.save_current()
        self.set_editing(False)
        if self.provisional:
            self.current_name = self.previous_name
        self.provisional = None
        return True

    def persist(self):
        self.state['draft'] = self.draft()
        self.state['version'] = 2
        self.state['session'] = dict(editing=self.editing, current_name=self.current_name,
                                     provisional=self.provisional, previous_name=self.previous_name,
                                     baseline=self.baseline)
        config.state = json.dumps(self.state, ensure_ascii=False)
        script.save_config()

    def draft(self):
        return {'category': selected(self.Category), 'scope': selected(self.Scope),
                'name': unicode(self.StrategyName.Text or ''),
                'target': selected(self.Target) or getattr(self, 'unresolved_target', ''),
                'parts': [row.data() for row in self.rows]}

    def commit_edits(self):
        if not self.Parts.CommitEdit(DataGridEditingUnit.Cell, True) or not self.Parts.CommitEdit(DataGridEditingUnit.Row, True):
            self.Status.Text = 'Не удалось завершить редактирование строки. Исправьте значение.'
            return False
        return True

    def restore(self, data):
        self.ready = False
        self.Category.Items.Filter = None
        self.Target.Items.Filter = None
        self.StrategyName.Text = data.get('name', '')
        self.EditorTitle.Text = 'Редактор: ' + (data.get('name') or 'новая стратегия')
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
        self.legacy_target = bool(data.get('target', '').startswith(('instance:', 'type:')))
        self.rebuild(data.get('target', ''))

    def rebuild(self, target_key=None):
        if not self.ready:
            return
        if not self.commit_edits():
            return
        old = (selected(self.Target) or getattr(self, 'unresolved_target', '')) if target_key is None else target_key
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
        seen_types = set()
        for element in self.elements:
            for kind in ('instance', 'type'):
                obj = owner(element, kind)
                if not obj:
                    continue
                if kind == 'type':
                    identity = idnum(obj.Id)
                    if identity in seen_types:
                        continue
                    seen_types.add(identity)
                for param in obj.Parameters:
                    scoped = param_key(param, kind)
                    if not scoped:
                        continue
                    key = 'auto:' + scoped.split(':', 1)[1]
                    if key not in catalog:
                        catalog[key] = [unicode(param.Definition.Name), semantic(param)[1]]
                    elif catalog[key][1] != semantic(param)[1]:
                        catalog[key][1] = 'Разные типы данных'
        names = {}
        for label, datatype in catalog.values():
            names[label] = names.get(label, 0) + 1
        original = dict((k, tuple(v)) for k, v in catalog.items())
        for key in catalog:
            label, datatype = original[key]
            if names[label] > 1:
                label += ' — ' + datatype
                same = sorted(k for k, v in original.items() if v == original[key])
                if len(same) > 1:
                    label += ' (' + str(same.index(key) + 1) + ')'
            catalog[key][0] = label
        self.catalog = catalog
        self.ready = False
        self.Target.Items.Filter = None
        self.Target.Items.Clear()
        for key, (label, datatype) in sorted(catalog.items(), key=lambda x: x[1][0]):
            self.Target.Items.Add(item(label, key))
        self.unresolved_target = ''
        if old and old.startswith(('instance:', 'type:')):
            self.unresolved_target = old
            self.legacy_target = True
        elif old and not choose(self.Target, old):
            self.unresolved_target = old
        for row in self.rows:
            lookup = 'auto:' + row.key.split(':', 1)[1] if row.key.startswith(('instance:', 'type:')) else row.key
            row.label = catalog[lookup][0] if lookup in catalog else 'НЕ НАЙДЕН: ' + row.label.replace('НЕ НАЙДЕН: ', '')
        self.Parts.Items.Refresh()
        self.ready = True
        self.Source.Items.Filter = None
        self.Source.Items.Clear()
        for key, (label, datatype) in sorted(catalog.items(), key=lambda x: x[1][0]):
            self.Source.Items.Add(item(label, key))
        self.Notice.Text = 'Выберите назначение заново для старой стратегии.' if self.legacy_target else ''
        target = selected(self.Target)
        self.TargetType.Text = catalog[target][1] if target in catalog else ''
        self.update_rows()
        self.sample = None
        self.example()

    def dropdown_text_changed(self, sender, args):
        if not self.ready or self.filtering or not isinstance(args.OriginalSource, TextBox):
            return
        editor = args.OriginalSource
        text = unicode(editor.Text or '')
        entry = sender.SelectedItem
        if entry and text == unicode(entry.Content):
            return
        caret = editor.CaretIndex
        self.filtering = True
        try:
            search = text.lower()
            sender.Items.Filter = Predicate[object](lambda entry: search in unicode(entry.Content).lower())
            editor.Text = text
            editor.CaretIndex = min(caret, len(text))
            sender.IsDropDownOpen = True
        finally:
            self.filtering = False
        if sender == self.Category:
            self.elements = []
            self.Count.Text = 'Элементов: 0'
            self.sample = None
            self.example()
        elif sender == self.Target:
            self.TargetType.Text = ''
            self.example()

    def source_key_down(self, sender, args):
        if args.Key == Key.Enter:
            self.add_source(sender, args)
            args.Handled = True

    def on_selection_changed(self, sender, args):
        if not self.ready or self.filtering:
            return
        self.Dispatcher.BeginInvoke(DispatcherPriority.Background, Action(lambda: self.finish_selection_changed(sender)))

    def finish_selection_changed(self, sender):
        if not self.ready or self.filtering:
            return
        if sender == self.Category or sender == self.Scope:
            self.rebuild()
        else:
            if sender == self.Target and selected(self.Target):
                self.legacy_target = False
                self.unresolved_target = ''
                self.Notice.Text = ''
                key = selected(self.Target)
                self.TargetType.Text = self.catalog[key][1] if key in self.catalog else ''
            self.example()

    def add_source(self, sender, args):
        if not self.commit_edits():
            return
        key = selected(self.Source)
        if key:
            if any(row.key == key for row in self.rows):
                self.Status.Text = 'Этот источник уже добавлен.'
                return
            self.rows.Add(Part({'key': key, 'label': self.catalog[key][0]}))
            self.update_rows()
            self.sample = None
            self.example()

    def remove_part(self, sender, args):
        if not self.commit_edits():
            return
        if sender.DataContext in self.rows:
            self.rows.Remove(sender.DataContext)
            self.update_rows()
            self.sample = None
            self.example()

    def move(self, row, offset):
        if not self.commit_edits():
            return
        index = self.rows.IndexOf(row)
        new = index + offset
        if index >= 0 and 0 <= new < self.rows.Count:
            row = self.rows[index]
            self.rows.RemoveAt(index)
            self.rows.Insert(new, row)
            self.Parts.SelectedIndex = new
            self.update_rows()
            self.example()

    def update_rows(self):
        for index, row in enumerate(self.rows):
            row.can_move_up = self.editing and index > 0
            row.can_move_down = self.editing and index < self.rows.Count - 1
            row.can_remove = self.editing
        self.Parts.Items.Refresh()

    def move_part_up(self, sender, args):
        self.move(sender.DataContext, -1)

    def move_part_down(self, sender, args):
        self.move(sender.DataContext, 1)

    def on_composition_changed(self, sender, args):
        self.schedule_example()

    def text_changed(self, sender, args):
        if self.ready:
            self.schedule_example()

    def schedule_example(self):
        self.timer.Stop()
        self.timer.Start()

    def example_tick(self, sender, args):
        self.timer.Stop()
        self.example()

    def example(self):
        parts = [row.data() for row in self.rows]
        if not parts or not self.elements:
            self.Example.Text = ''
            self.ExampleCaption.Text = 'Выберите категорию, область и источники.'
            self.ExampleBefore.Text = ''
            self.Mode.Text = ''
            return
        keys = tuple(p['key'] for p in parts)
        if not self.sample or self.sample[0] != keys:
            best, best_values, count = None, None, -1
            for element in self.elements:
                values = [read(element, part['key']) for part in parts]
                filled = sum(1 for value in values if value is not None)
                if filled > count:
                    best, best_values, count = element, values, filled
                if filled == len(parts):
                    break
            self.sample = (keys, best, best_values, count)
        _, best, values, count = self.sample
        partial = [v if v is not None else {'text': '[нет значения: ' + p['label'] + ']'} for p, v in zip(parts, values)]
        value = model.compose(parts, partial)
        self.Example.Text = value['text'] if isinstance(value, dict) else value
        self.ExampleCaption.Text = '{} · заполнено {}/{}'.format(model.element_label(best), count, len(parts))
        target = destination(best, selected(self.Target))
        current = target['before'] if target else None
        self.ExampleBefore.Text = 'Сейчас: ' + (current['text'] if current else '(не заполнено)')
        self.Mode.Text = 'Прямое значение' if len(parts) == 1 and not any(parts[0].get(k) for k in ('prefix', 'suffix', 'separator')) else 'Составной текст'

    def new_strategy(self, sender, args):
        if not self.confirm_navigation():
            return
        self.previous_name = self.current_name
        name = 'Новая стратегия'
        number = 2
        while name in self.state.get('strategies', {}):
            name = 'Новая стратегия {}'.format(number)
            number += 1
        self.provisional = name
        self.current_name = name
        self.restore({'scope': selected(self.Scope), 'category': selected(self.Category), 'name': name})
        self.StrategyName.Text = name
        self.baseline = None
        self.set_editing(True)
        self.refresh_strategies()

    def save_current(self):
        if not self.editing or not self.commit_edits():
            return False
        name = unicode(self.StrategyName.Text or '').strip()
        strategies = self.state.setdefault('strategies', {})
        if not name or (name != self.current_name and name in strategies):
            self.Status.Text = 'Введите свободное имя стратегии.'
            return False
        old = self.current_name
        if old in strategies and old != name:
            del strategies[old]
        strategies[name] = self.draft()
        if old in self.strategy_ids:
            self.strategy_ids[name] = self.strategy_ids.pop(old)
        self.current_name = name
        self.provisional = None
        self.EditorTitle.Text = name
        self.set_editing(False)
        self.persist()
        self.refresh_strategies()
        self.Status.Text = 'Стратегия сохранена.'
        return True

    def save_strategy(self, sender, args):
        row = sender.DataContext
        if self.editing and row and row.name == self.current_name:
            self.save_current()

    def load_strategy(self, sender, args):
        if not self.current_name or not self.confirm_navigation():
            return
        name = self.current_name
        if name in self.state.get('strategies', {}):
            self.current_name = name
            self.restore(self.state['strategies'][name])
            self.StrategyName.Text = name
            self.EditorTitle.Text = name
            self.set_editing(False)
            self.refresh_strategies()

    def cancel_edit(self, sender, args):
        if not self.editing:
            return
        if self.provisional:
            self.provisional = None
            self.current_name = self.previous_name
            data = self.state.get('strategies', {}).get(self.current_name, {})
        else:
            data = self.baseline or {}
        self.restore(data)
        if self.current_name:
            self.StrategyName.Text = self.current_name
        self.EditorTitle.Text = self.current_name or 'Новая стратегия'
        self.set_editing(False)
        self.refresh_strategies()

    def run_strategy(self, sender, args):
        if not self.editing and self.current_name in self.state.get('strategies', {}):
            self.apply(sender, args)

    def rename_strategy(self, sender, args):
        row = sender.DataContext
        if self.editing or not row:
            return
        old = row.name
        name = forms.ask_for_string(default=old, prompt='Новое название стратегии:', title='Переименовать стратегию')
        if name is None:
            return
        name = unicode(name).strip()
        strategies = self.state.get('strategies', {})
        if not name or (name != old and name in strategies):
            self.Status.Text = 'Введите свободное имя стратегии.'
            return
        strategies[name] = strategies.pop(old)
        self.strategy_ids[name] = self.strategy_ids.pop(old)
        if self.current_name == old:
            self.current_name = name
            self.StrategyName.Text = name
            self.EditorTitle.Text = name
        self.persist()
        self.refresh_strategies()

    def delete_strategy(self, sender, args):
        row = sender.DataContext
        if self.editing or not row:
            return
        name = row.name
        if MessageBox.Show('Удалить стратегию «{}»?'.format(name), 'Конструктор параметров', MessageBoxButton.YesNo) == MessageBoxResult.Yes:
            del self.state['strategies'][name]
            if self.current_name == name:
                self.current_name = None
                self.restore({})
                self.EditorTitle.Text = 'Новая стратегия'
                self.set_editing(False)
            self.persist()
            self.refresh_strategies()

    def closed(self, sender, args):
        if not self.commit_edits():
            args.Cancel = True
            return
        self.timer.Stop()
        self.persist()

    def close(self, sender, args):
        self.Close()

    def make_plan(self):
        if self.legacy_target:
            raise ValueError('Выберите назначение заново для старой стратегии')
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
            warning = '\nПараметр типа изменится у всех экземпляров этого типа, включая элементы вне выбранной области.\n' if any(target['is_type'] for target, value in proposals) else ''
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
            self.sample = None
            self.example()
        except Exception as exc:
            self.Status.Text = 'Изменения не применены: {}'.format(exc)


Window().ShowDialog()
