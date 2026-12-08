# -*- coding: utf-8 -*-
from __future__ import unicode_literals

import json

COLUMNS = ('workset', 'building', 'floor', 'section', 'name', 'id')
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
