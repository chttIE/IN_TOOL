# -*- coding: utf-8 -*-
from __future__ import unicode_literals


def compose(parts, values):
    if not parts or len(parts) != len(values):
        raise ValueError('Добавьте хотя бы один источник')
    if any(value is None for value in values):
        raise ValueError('Источник отсутствует или не заполнен')
    if len(parts) == 1 and not any(parts[0].get(k, '') for k in ('prefix', 'suffix', 'separator')):
        return values[0]
    return ''.join(p.get('prefix', '') + v['text'] + p.get('suffix', '') + (p.get('separator', '') if i < len(parts) - 1 else '') for i, (p, v) in enumerate(zip(parts, values)))


def convert(result, target):
    if isinstance(result, dict):
        if target['storage'] == 'String':
            return result['text']
        if result['storage'] != target['storage'] or not result['semantic'] or result['semantic'] != target['semantic']:
            raise ValueError('Несовместимые типы данных источника и назначения')
        if result['storage'] == 'ElementId' and not result.get('valid_id'):
            raise ValueError('Недопустимая ссылка ElementId')
        return result['raw']
    if target['storage'] != 'String':
        raise ValueError('Составное значение можно записать только в текстовый параметр')
    return result


def element_label(element):
    try:
        try:
            number = element.Id.Value
        except AttributeError:
            number = element.Id.IntegerValue
        try:
            return '{} (ID {})'.format(element.Name, number)
        except Exception:
            return 'ID {}'.format(number)
    except Exception:
        return '{}'.format(element)


def plan(elements, parts, target_key, read, destination):
    if not elements or not parts or not target_key:
        raise ValueError('Выберите элементы, источники и параметр назначения')
    proposals = {}
    for element in elements:
        values = [read(element, p['key']) for p in parts]
        if any(v is None for v in values):
            raise ValueError('Элемент {}: источник отсутствует или не заполнен'.format(element_label(element)))
        target = destination(element, target_key)
        if not target or target['readonly']:
            raise ValueError('Элемент {}: назначение отсутствует или доступно только для чтения'.format(element_label(element)))
        try:
            value = convert(compose(parts, values), target)
        except ValueError as exc:
            raise ValueError('Элемент {}: {}'.format(element_label(element), exc))
        key = target['owner_key']
        if key in proposals and proposals[key][1] != value:
            raise ValueError('Конфликт значений для общего параметра типа: {}'.format(element_label(element)))
        proposals[key] = (target, value)
    return list(proposals.values())
