# -*- coding: utf-8 -*-
from __future__ import unicode_literals

EPS = 1e-9


def defective(values):
    return values is not None and values[0] > EPS and (values[1] <= EPS or values[2] <= EPS)


def physical_connector(connector):
    return str(connector.ConnectorType) in ('End', 'Curve', 'Physical')


def physical_refs(connector):
    # AllRefs can include logical system connectors, whose geometry and
    # connection properties are not valid to inspect.
    if not physical_connector(connector):
        return []
    result = []
    for ref in connector.AllRefs:
        if not physical_connector(ref) or ref.Owner.Id == connector.Owner.Id:
            continue
        if connector.IsConnected and connector.IsConnectedTo(ref):
            result.append(ref)
    return result


def fitting_ids(pipe, is_fitting):
    result = []
    for connector in pipe.ConnectorManager.Connectors:
        for ref in physical_refs(connector):
            if is_fitting(ref.Owner):
                result.append(ref.Owner.Id)
    return result


def post_reapply(get_uiapp, command_id):
    try:
        uiapp = get_uiapp()
        command = command_id.LookupCommandId('ID_REAPPLY_TYPE')
        if command is None:
            return False, 'Команда Revit не найдена.'
        if not uiapp.CanPostCommand(command):
            return False, 'Команда Revit сейчас недоступна.'
        uiapp.PostCommand(command)
        return True, 'Команда передана в очередь Revit; выполнение зависит от доступности команды после завершения скрипта. Повторите проверку, чтобы оценить результат.'
    except Exception as exc:
        return False, 'Не удалось запустить команду Revit: {}'.format(exc)


def main():
    from pyrevit import revit, DB, forms, script, HOST_APP
    from Autodesk.Revit.DB.Plumbing import Pipe
    from Autodesk.Revit.UI import RevitCommandId
    from System.Collections.Generic import List
    doc = revit.doc
    uidoc = revit.uidoc
    output = script.get_output()
    params = (DB.BuiltInParameter.RBS_PIPE_DIAMETER_PARAM,
              DB.BuiltInParameter.RBS_PIPE_INNER_DIAM_PARAM,
              DB.BuiltInParameter.RBS_PIPE_OUTER_DIAMETER)

    def values(pipe):
        try:
            ps = [pipe.get_Parameter(p) for p in params]
            if any(p is None or not p.HasValue or p.StorageType != DB.StorageType.Double for p in ps):
                return None
            return tuple(p.AsDouble() for p in ps)
        except Exception:
            return None

    scope = forms.CommandSwitchWindow.show(['Выбранные трубы', 'Активный вид', 'Весь проект'], message='Область проверки')
    if not scope:
        return
    if scope == 'Выбранные трубы':
        pipes = [doc.GetElement(i) for i in uidoc.Selection.GetElementIds()]
        pipes = [p for p in pipes if isinstance(p, Pipe)]
    else:
        collector = DB.FilteredElementCollector(doc, doc.ActiveView.Id) if scope == 'Активный вид' else DB.FilteredElementCollector(doc)
        pipes = list(collector.OfClass(Pipe).WhereElementIsNotElementType())
    unreadable = sum(1 for p in pipes if values(p) is None)
    bad = [p for p in pipes if defective(values(p))]
    output.print_md('Не удалось прочитать параметры: {}'.format(unreadable))
    output.print_md('### Трубы с нулевым внутренним или наружным диаметром: {}'.format(len(bad)))
    for p in bad:
        output.print_md('* {}'.format(output.linkify(p.Id)))
    if not bad:
        return
    output.print_md('Штатная команда Revit может изменить фитинги согласно настройкам трассировки.')
    action = forms.CommandSwitchWindow.show(['Выбрать трубы', 'Повторно применить тип (Revit)'], message='Действие')
    if not action:
        return
    selection = {p.Id for p in bad}
    for p in bad:
        try:
            for eid in fitting_ids(p, lambda owner: owner.Category and owner.Category.Id == DB.ElementId(DB.BuiltInCategory.OST_PipeFitting)):
                selection.add(eid)
        except Exception:
            output.print_md('* {}: не удалось определить все соединённые фитинги.'.format(output.linkify(p.Id)))
    uidoc.Selection.SetElementIds(List[DB.ElementId](list(selection)))
    if action == 'Выбрать трубы':
        return

    ok, message = post_reapply(lambda: HOST_APP.uiapp, RevitCommandId)
    output.print_md(message)
    if not ok:
        forms.alert(message + ' Выделение сохранено; выполните «Повторно применить тип» вручную.')


if __name__ == '__main__':
    main()
