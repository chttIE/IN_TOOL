# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import json

COLUMNS = ('workset', 'building', 'floor', 'section', 'name', 'id', 'comparison')
PARAMETERS = {'building': ('ADSK_Номер здания',), 'floor': ('OLP_Этаж',),
              'section': ('OLP_Номер секции', 'ADSK_OLP_Номер секции')}


def default_link(links):
    for link in links:
        if 'base' in link['name'].lower():
            return link['id']
    return links[0]['id'] if links else None


def choices(rows, column):
    return sorted(set(row.get(column) for row in rows),
                  key=lambda x: (x is not None, (x or '').lower(), x or ''))


def filter_rows(rows, selected):
    return [row for row in rows if all(not values or row.get(column) in values
                                        for column, values in selected.items())]


def json_for_html(value):
    return json.dumps(value, ensure_ascii=True).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')


def normalized(values):
    return sorted(set((value or '').lower() for value in values))


def rule_values(values):
    result, seen = [], set()
    for value in values:
        value = value or ''
        key = value.lower()
        if key not in seen:
            seen.add(key)
            result.append(value)
    return result


def signature(scope_guid, scope_values, conditions, hide):
    return json.dumps({'version': 1, 'category': 'grids', 'scope': [scope_guid.lower(), normalized(scope_values)],
                       'conditions': sorted([[key.lower(), normalized(values)] for key, values in conditions]),
                       'hide': hide}, ensure_ascii=True, sort_keys=True, separators=(',', ':'))


def friendly_name(slot, values):
    labels = {'building': 'Здание', 'floor': 'Этаж', 'section': 'Секция', 'name': 'Имя', 'highlight': 'Выбор'}
    column = slot.split(':')[-1]
    if slot == 'highlight':
        parts = ['{} {}'.format(labels.get(key, key), ', '.join('(пусто)' if not value else value for value in selected))
                 for key, selected in sorted(values.items()) if selected]
        name = 'IN_TOOL Оси — {} — Цвет'.format(' + '.join(parts) or 'Все')
    else:
        chosen = ', '.join('(пусто)' if not value else value for value in values) or 'все'
        name = 'IN_TOOL Оси — {} {} — Скрыть остальные'.format(labels.get(column, column), chosen)
    for char in '\\:{}[]|;<>?`~':
        name = name.replace(char, ' ')
    return name[:180].strip()


def geometry_equal(a, b):
    if a[0] != b[0]:
        return False, 'разная форма'
    tolerance = 1.0 / 304.8
    if a[0] == 'line':
        cross = abs(a[1] * b[2] - a[2] * b[1])
        if cross > 0.000001:
            return False, 'разный поворот'
        offset_a = a[1] * a[4] - a[2] * a[3]
        offset_b = b[1] * b[4] - b[2] * b[3]
        if a[1] * b[1] + a[2] * b[2] < 0:
            offset_b = -offset_b
        distance = abs(offset_a - offset_b)
        return (True, '') if distance <= tolerance else (False, 'смещение')
    distance = ((a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5
    return ((True, '') if distance <= tolerance and abs(a[3] - b[3]) <= tolerance
            else (False, 'смещение центра или разный радиус'))


def compare_grid(name, geometry, hosts):
    same = [host for host in hosts if host['name'].lower() == name.lower()]
    candidates = same if same else hosts
    details = lambda items: ', '.join('{} (ID {})'.format(item['name'], item['id']) for item in items)
    if geometry is None:
        return 'Неизвестно', 'Геометрия оси связи недоступна или не поддерживается.' + ((' Оси проекта: ' + details(same)) if same else '')
    matches, unknown, differences = [], [], []
    for host in candidates:
        if host['geometry'] is None:
            unknown.append(host)
        else:
            equal, reason = geometry_equal(geometry, host['geometry'])
            if equal:
                matches.append(host)
            elif same:
                differences.append(reason)
    if matches:
        return ('Совпадает' if same else 'Отличается'), (('Имя и положение совпадают: ' if same else 'Положение совпадает, имя отличается: ') + details(matches))
    if unknown:
        return 'Неизвестно', 'Геометрия осей проекта недоступна или не поддерживается: ' + details(unknown)
    if same:
        return 'Отличается', 'Одинаковое имя, ' + ', '.join(sorted(set(differences))) + ': ' + details(same)
    return 'Отсутствует', 'Ось с таким именем или совпадающим положением в проекте не найдена.'
