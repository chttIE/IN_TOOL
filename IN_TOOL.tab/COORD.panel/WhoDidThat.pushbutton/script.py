# -*- coding: utf-8 -*-
from __future__ import unicode_literals

__persistentengine__ = True

import time
from pyrevit import DB, UI, forms, HOST_APP
from pyrevit.coreutils import envvars
from System.Windows.Media import BrushConverter
import report

REGISTRY_KEY = 'IN_TOOL_WhoDidThat_Inspector'


def id_value(element_id):
    try:
        return element_id.Value
    except AttributeError:
        return element_id.IntegerValue


def selection(uiapp):
    uidoc = uiapp.ActiveUIDocument
    if not uidoc:
        return None, [], (None, ())
    doc = uidoc.Document
    ids = list(uidoc.Selection.GetElementIds())
    return doc, ids, (doc, tuple(sorted(id_value(x) for x in ids)))


def value_of(param, doc):
    try:
        value = param.AsValueString()
    except Exception:
        value = None
    if value is not None:
        return value
    storage = param.StorageType
    if storage == DB.StorageType.String:
        return param.AsString() or '—'
    if storage == DB.StorageType.Integer:
        return str(param.AsInteger())
    if storage == DB.StorageType.Double:
        return str(param.AsDouble())
    if storage == DB.StorageType.ElementId:
        element_id = param.AsElementId()
        number = id_value(element_id)
        target = doc.GetElement(element_id) if number >= 0 else None
        if target:
            try:
                return '{} (ID {})'.format(target.Name, number)
            except Exception:
                pass
        return 'ID {}'.format(number)
    return '—'


def parameters(element, doc):
    if not element:
        return []
    rows = []
    try:
        params = element.Parameters
        for param in params:
            try:
                name = param.Definition.Name
                try:
                    value = value_of(param, doc)
                except Exception as exc:
                    value = 'Не удалось прочитать: {}'.format(exc)
                rows.append({'name': name, 'value': value, 'readonly': param.IsReadOnly})
            except Exception as exc:
                rows.append({'name': 'Параметр недоступен', 'value': report.text_type(exc), 'readonly': True})
    except Exception as exc:
        rows.append({'name': 'Параметры недоступны', 'value': report.text_type(exc), 'readonly': True})
    return sorted(rows, key=lambda row: (row['name'].lower(), report.text_type(row['value']).lower()))


def collect(doc, ids):
    result = {'elements': []}
    if not doc:
        result['message'] = 'Нет активного документа. Откройте документ и нажмите «Обновить».'
        return result
    if not ids:
        result['message'] = 'Выберите элемент в модели и нажмите «Обновить».'
        return result
    for element_id in ids:
        item = {'id': id_value(element_id), 'name': 'Элемент', 'category': ''}
        try:
            element = doc.GetElement(element_id)
            if not element:
                raise ValueError('Элемент больше не доступен.')
            try:
                item['name'] = element.Name or 'Элемент'
            except Exception:
                pass
            try:
                item['category'] = element.Category.Name if element.Category else 'Без категории'
            except Exception:
                item['category'] = 'Без категории'
            item['instance'] = parameters(element, doc)
            try:
                item['type'] = parameters(doc.GetElement(element.GetTypeId()), doc)
            except Exception as exc:
                item['type'] = [{'name': 'Тип недоступен', 'value': report.text_type(exc), 'readonly': True}]
            if doc.IsWorkshared:
                try:
                    info = DB.WorksharingUtils.GetWorksharingTooltipInfo(doc, element_id)
                    item['auth'] = {'creator': info.Creator, 'owner': info.Owner, 'last': info.LastChangedBy}
                except Exception as exc:
                    item['auth_error'] = 'Авторство недоступно: {}'.format(exc)
            else:
                item['auth_error'] = 'Авторство доступно только в модели с совместной работой.'
        except Exception as exc:
            item['error'] = report.text_type(exc)
        result['elements'].append(item)
    return result


class Handler(UI.IExternalEventHandler):
    def __init__(self, controller):
        self.controller = controller

    def Execute(self, uiapp):
        controller = self.controller
        if controller is None:
            return
        if not controller.active:
            controller.cleanup()
            return
        controller.pending = False
        try:
            controller.update(uiapp)
        except Exception as exc:
            controller.show_error('Ошибка обновления: {}'.format(exc))

    def GetName(self):
        return 'IN_TOOL Inspector refresh and cleanup'


class Inspector(forms.WPFWindow):
    def __init__(self, controller):
        forms.WPFWindow.__init__(self, 'window.xaml')
        self.controller = controller
        self.Refresh.Click += self.refresh_clicked
        self.Pin.Checked += self.pin_changed
        self.Pin.Unchecked += self.pin_changed
        self.Closed += self.closed
        self.Refresh.ToolTip = 'Получить данные текущего выделения'
        self.Pin.ToolTip = 'Оставить окно поверх других окон'

    def refresh_clicked(self, sender, args):
        self.controller.request()

    def pin_changed(self, sender, args):
        self.Topmost = bool(self.Pin.IsChecked)

    def closed(self, sender, args):
        self.controller.close()


class Controller(object):
    def __init__(self, uiapp):
        self.uiapp = uiapp
        self.active = True
        self.pending = False
        self.subscribed = False
        self.failed = False
        self.last_check = 0
        self.state = report.SelectionState()
        self.handler = None
        self.event = None
        self.window = None
        try:
            self.handler = Handler(self)
            self.event = UI.ExternalEvent.Create(self.handler)
            self.window = Inspector(self)
            self.uiapp.Idling += self.idling
            self.subscribed = True
            try:
                self.update(uiapp)
            except Exception as exc:
                self.show_error('Ошибка обновления: {}'.format(exc))
        except Exception:
            self.active = False
            self.cleanup()
            raise

    def show_error(self, message):
        self.failed = True
        self.window.Status.Text = message
        self.window.Refresh.Content = '⚠ Обновить'
        self.window.Refresh.Background = BrushConverter().ConvertFromString('#92400E')

    def update(self, uiapp):
        doc, ids, signature = selection(uiapp)
        snapshot = collect(doc, ids)
        self.window.AuthBrowser.NavigateToString(report.render_authorship(snapshot))
        self.window.PropertiesBrowser.NavigateToString(report.render_properties(snapshot))
        self.state.recorded(signature)
        self.failed = False
        self.window.Status.Text = 'Данные обновлены · элементов: {}'.format(len(ids))
        self.window.Refresh.Content = 'Обновить'
        self.window.Refresh.Background = BrushConverter().ConvertFromString('#167E77')

    def request(self):
        if self.pending:
            self.window.Status.Text = 'Обновление уже ожидает выполнения Revit.'
            return
        try:
            result = self.event.Raise()
            if str(result) in ('Accepted', 'Pending'):
                self.pending = True
                self.window.Status.Text = 'Ожидание обновления…'
            else:
                self.show_error('Не удалось запросить обновление: {}'.format(result))
        except Exception as exc:
            self.show_error('Не удалось запросить обновление: {}'.format(exc))

    def idling(self, sender, args):
        if not self.active:
            self.cleanup()
            return
        if self.failed:
            return
        now = time.time()
        if now - self.last_check < 0.4:
            return
        self.last_check = now
        try:
            stale = self.state.stale(selection(self.uiapp)[2])
            if stale:
                self.window.Status.Text = 'Выделение или документ изменились · нажмите «Обновить»'
                self.window.Refresh.Content = '⟳ Обновить'
                self.window.Refresh.Background = BrushConverter().ConvertFromString('#92400E')
            elif not self.pending:
                self.window.Status.Text = 'Данные соответствуют текущему выделению'
                self.window.Refresh.Content = 'Обновить'
                self.window.Refresh.Background = BrushConverter().ConvertFromString('#167E77')
        except Exception as exc:
            self.window.Status.Text = 'Не удалось проверить выделение: {}'.format(exc)

    def close(self):
        if not self.active:
            return
        self.active = False
        if envvars.get_pyrevit_env_var(REGISTRY_KEY) is self:
            envvars.set_pyrevit_env_var(REGISTRY_KEY, None)
        try:
            self.event.Raise()
        except Exception:
            pass  # Idling performs the same cleanup if the event cannot be raised.

    def cleanup(self):
        if self.subscribed:
            self.uiapp.Idling -= self.idling
            self.subscribed = False
        if self.handler is not None:
            self.handler.controller = None
            self.handler = None
        if self.event is not None:
            event = self.event
            self.event = None
            event.Dispose()
        if self.window is not None:
            self.window.controller = None
            self.window = None
        self.state.snapshot = None
        self.uiapp = None


def main():
    existing = envvars.get_pyrevit_env_var(REGISTRY_KEY)
    if existing and existing.active:
        existing.window.Show()
        existing.window.Activate()
        return
    controller = Controller(HOST_APP.uiapp)
    envvars.set_pyrevit_env_var(REGISTRY_KEY, controller)
    try:
        controller.window.show(modal=False)
    except Exception:
        controller.active = False
        if envvars.get_pyrevit_env_var(REGISTRY_KEY) is controller:
            envvars.set_pyrevit_env_var(REGISTRY_KEY, None)
        controller.cleanup()
        raise


main()
