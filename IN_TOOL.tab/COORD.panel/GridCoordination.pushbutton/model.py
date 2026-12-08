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
