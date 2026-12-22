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


def neighborhood(target, get_connectors, get_id, describe):
    found = {get_id(target.Id): target}
    direct = []
    for c in get_connectors(target):
        for ref in physical_refs(c):
            owner = ref.Owner
            key = get_id(owner.Id)
            if key not in found:
                found[key] = owner
                direct.append(owner)
    for element in direct:
        try:
            cs = get_connectors(element)
        except Exception:
            raise ValueError('Неподдерживаемый физический элемент: {}'.format(describe(element)))
        for c in cs:
            for ref in physical_refs(c):
                owner = ref.Owner
                found[get_id(owner.Id)] = owner
    return found


def verified(before, after, diameters):
    return (diameters is not None and diameters[1] > EPS and
            diameters[2] > EPS and before == after)


class FatalTransactionError(Exception):
    pass


def attempt(group, transaction, mutate, verify, committed, configure=None):
    def status(value):
        return str(value)

    def rollback(item):
        current = status(item.GetStatus())
        if current == 'Pending':
            raise FatalTransactionError('Транзакция ожидает разрешения ошибок')
        if current == 'Started':
            try:
                result = item.RollBack()
            except Exception as exc:
                raise FatalTransactionError('Ошибка отката: {}'.format(exc))
            if status(result) != 'RolledBack':
                raise FatalTransactionError('Откат не подтверждён: {}'.format(result))

    try:
        result = group.Start()
        if status(result) == 'Pending':
            raise FatalTransactionError('Группа ожидает разрешения ошибок')
        if status(result) != 'Started':
            raise ValueError('Не удалось начать группу транзакций')
        result = transaction.Start()
        if status(result) == 'Pending':
            raise FatalTransactionError('Транзакция ожидает разрешения ошибок')
        if status(result) != 'Started':
            raise ValueError('Не удалось начать транзакцию')
        if configure is not None:
            configure(transaction)
        mutate()
        result = transaction.Commit()
        if status(result) == 'Pending':
            raise FatalTransactionError('Транзакция ожидает разрешения ошибок')
        if result != committed:
            raise ValueError('Транзакция не завершена: {}'.format(result))
        if not verify():
            raise ValueError('Проверка результата не пройдена')
        result = group.Assimilate()
        if status(result) == 'Pending':
            raise FatalTransactionError('Группа транзакций ожидает разрешения ошибок')
        if result != committed:
            raise ValueError('Группа транзакций не завершена: {}'.format(result))
        return True
    except FatalTransactionError:
        raise
    except Exception:
        rollback(transaction)
        rollback(group)
        return False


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
    for p in bad:
        output.print_md('* {}'.format(output.linkify(p.Id)))
    if not bad:
        return
    action = forms.CommandSwitchWindow.show(['Выбрать трубы', 'Попробовать восстановить'], message='Действие')
    if not action:
        return
    selection = {p.Id for p in bad}
    for p in bad:
        try:
            for connector in p.ConnectorManager.Connectors:
                for ref in physical_refs(connector):
                    owner = ref.Owner
                    if owner.Category and owner.Category.Id == DB.ElementId(DB.BuiltInCategory.OST_PipeFitting):
                        selection.add(owner.Id)
        except Exception:
            output.print_md('* {}: не удалось определить все соединённые фитинги.'.format(output.linkify(p.Id)))
    uidoc.Selection.SetElementIds(List[DB.ElementId](list(selection)))
    if action == 'Выбрать трубы':
        return

    def id_value(eid):
        try:
            return eid.Value
        except AttributeError:
            return eid.IntegerValue

    def xyz(point):
        return (point.X, point.Y, point.Z)

    def connectors(element):
        if isinstance(element, Pipe):
            return list(element.ConnectorManager.Connectors)
        return list(element.MEPModel.ConnectorManager.Connectors)

    def describe(element):
        try:
            category = element.Category.Name if element.Category else 'без категории'
        except Exception:
            category = 'неизвестная категория'
        try:
            name = element.Name
        except Exception:
            name = 'без имени'
        return '{} / {} / ID {}'.format(category, name, id_value(element.Id))

    def state(element, target=False):
        location = element.Location
        if isinstance(location, DB.LocationCurve):
            curve = location.Curve
            geometry = ('curve', xyz(curve.GetEndPoint(0)), xyz(curve.GetEndPoint(1)), curve.Length)
        elif isinstance(location, DB.LocationPoint):
            geometry = ('point', xyz(location.Point), location.Rotation)
        else:
            raise ValueError('Неизвестное расположение: {}'.format(describe(element)))
        cs = []
        try:
            element_connectors = connectors(element)
        except Exception:
            raise ValueError('Неподдерживаемый физический элемент: {}'.format(describe(element)))
        for c in element_connectors:
            if not physical_connector(c):
                continue
            refs = [(id_value(ref.Owner.Id), ref.Id) for ref in physical_refs(c)]
            shape = str(c.Shape)
            if shape == 'Round':
                size = (c.Radius,)
            elif shape in ('Rectangular', 'Oval'):
                size = (c.Width, c.Height)
            else:
                raise ValueError('Неподдерживаемая форма соединителя {}: {}'.format(shape, describe(element)))
            cs.append((c.Id, xyz(c.Origin), shape, size, tuple(sorted(refs))))
        diameter = values(element) if isinstance(element, Pipe) else None
        if isinstance(element, Pipe) and diameter is None:
            raise ValueError('Параметры соседней трубы недоступны: {}'.format(describe(element)))
        if target:
            diameter = diameter[0]
        return (id_value(element.Id), id_value(element.GetTypeId()), geometry,
                tuple(sorted(cs)), diameter)

    def snapshot(pipe):
        elements = neighborhood(pipe, connectors, id_value, describe)
        return tuple(sorted(state(e, e.Id == pipe.Id) for e in elements.values()))

    class RollbackFailures(DB.IFailuresPreprocessor):
        def PreprocessFailures(self, accessor):
            if accessor.GetFailureMessages():
                return DB.FailureProcessingResult.ProceedWithRollBack
            return DB.FailureProcessingResult.Continue

    success = 0
    for pipe in bad:
        try:
            before = snapshot(pipe)
            ids = [pipe.Id]
            def mutate():
                doc.Regenerate()
                for eid in ids:
                    element = doc.GetElement(eid)
                    replacement = element.ChangeTypeId(element.GetTypeId())
                    if replacement != DB.ElementId.InvalidElementId:
                        raise ValueError('Элемент заменён')
                doc.Regenerate()
            def verify():
                current = doc.GetElement(pipe.Id)
                v = values(current)
                return verified(before, snapshot(current), v)
            tx = DB.Transaction(doc, 'Повторное применение типа')
            def configure(transaction):
                options = transaction.GetFailureHandlingOptions()
                options.SetForcedModalHandling(True)
                options.SetClearAfterRollback(True)
                options.SetFailuresPreprocessor(RollbackFailures())
                transaction.SetFailureHandlingOptions(options)
            ok = attempt(DB.TransactionGroup(doc, 'Проверка диаметров трубы'), tx, mutate, verify, DB.TransactionStatus.Committed, configure)
            if ok:
                success += 1
            else:
                output.print_md('* {}: восстановление не подтверждено; изменения отменены.'.format(output.linkify(pipe.Id)))
        except FatalTransactionError as exc:
            forms.alert('Работа остановлена: состояние транзакции не подтверждено. {}'.format(exc))
            return
        except Exception as exc:
            output.print_md('* {}: пропущено: {}'.format(output.linkify(pipe.Id), exc))
    output.print_md('Восстановлено: {} из {}. Остальные трубы и соединённые фитинги выберите и выполните «Повторно применить тип» вручную.'.format(success, len(bad)))


if __name__ == '__main__':
    main()
