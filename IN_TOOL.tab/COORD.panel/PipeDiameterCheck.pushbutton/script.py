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


def report_link(output, pipe, is_fitting):
    try:
        ids = [pipe.Id]
        for eid in fitting_ids(pipe, is_fitting):
            if eid not in ids:
                ids.append(eid)
        return output.linkify(ids, title='Труба {} + фитинги ({})'.format(pipe.Id, len(ids) - 1))
    except Exception as exc:
        return '{} — только труба; фитинги не определены: {}'.format(output.linkify(pipe.Id), exc)


def main():
    from pyrevit import revit, DB, forms, script
    from Autodesk.Revit.DB.Plumbing import Pipe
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
    is_fitting = lambda owner: owner.Category and owner.Category.Id == DB.ElementId(DB.BuiltInCategory.OST_PipeFitting)
    for p in bad:
        output.print_md('* {}'.format(report_link(output, p, is_fitting)))
    output.print_md('Нажмите ссылку одной трубы, затем штатное «Повторно применить тип»; повторите проверку.')


if __name__ == '__main__':
    main()
