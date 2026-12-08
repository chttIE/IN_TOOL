# -*- coding: utf-8 -*-
from __future__ import unicode_literals

try:
    text_type = unicode
except NameError:
    text_type = str


def esc(value):
    value = '' if value is None else text_type(value)
    return (value.replace('&', '&amp;').replace('<', '&lt;')
            .replace('>', '&gt;').replace('"', '&quot;').replace("'", '&#39;'))


def page(title, body):
    return '''<!DOCTYPE html><html><head><meta http-equiv="X-UA-Compatible" content="IE=edge" /><meta charset="utf-8" /><style>
    body{font-family:Segoe UI,Arial,sans-serif;background:#f3f7f7;color:#213b40;margin:0;padding:24px;font-size:14px}
    h1{font-size:23px;margin:0 0 6px;color:#183c40} h2{font-size:17px;margin:0 0 5px} h3{font-size:14px;margin:22px 0 8px;color:#16766f}
    .intro{color:#60787a;margin:0 0 20px;line-height:1.5}.card{word-wrap:break-word;background:#fff;border:1px solid #dce8e7;border-radius:8px;padding:18px;margin:0 0 14px}
    .meta{color:#526f71;font-size:12px;margin-bottom:14px}.empty{color:#688082;padding:18px 0;line-height:1.5}
    table{width:100%%;border-collapse:collapse;table-layout:fixed}td{padding:9px 8px;border-top:1px solid #edf2f2;vertical-align:top;word-wrap:break-word}td:first-child{width:38%%;color:#526f71}.tag{color:#526f71;font-size:11px}
    </style></head><body><h1>%s</h1>%s</body></html>''' % (esc(title), body)


def card_start(item):
    return '<div class="card"><h2>%s</h2><div class="meta">ID %s · %s</div>' % (esc(item.get('name', 'Элемент')), esc(item.get('id', '—')), esc(item.get('category', '')))


def empty(snapshot):
    return '<div class="card empty">%s</div>' % esc(snapshot.get('message') or 'Выберите элементы в Revit и нажмите «Обновить».')


def render_authorship(snapshot):
    body = '<p class="intro">Данные совместной работы на момент обновления. Последнее изменение относится к сохранённому в центральной модели состоянию; это не журнал изменений.</p>'
    items = snapshot.get('elements', [])
    if not items:
        body += empty(snapshot)
    for item in items:
        body += card_start(item)
        if item.get('error') or item.get('auth_error'):
            body += '<div class="empty">%s</div>' % esc(item.get('error') or item.get('auth_error'))
        else:
            auth = item.get('auth', {})
            body += '<table>' + ''.join('<tr><td>%s</td><td>%s</td></tr>' % (esc(label), esc(auth.get(key) or '—')) for key, label in [('creator', 'Создатель'), ('owner', 'Владелец'), ('last', 'Последний изменивший в центральной модели')]) + '</table>'
        body += '</div>'
    return page('Авторство', body)


def render_properties(snapshot):
    body = '<p class="intro">Параметры экземпляра и типа на момент обновления.</p>'
    items = snapshot.get('elements', [])
    if not items:
        body += empty(snapshot)
    for item in items:
        body += card_start(item)
        if item.get('error'):
            body += '<div class="empty">%s</div>' % esc(item['error'])
        else:
            for key, label in [('instance', 'Экземпляр'), ('type', 'Тип')]:
                body += '<h3>%s</h3>' % label
                rows = item.get(key, [])
                if rows:
                    body += '<table>' + ''.join('<tr><td>%s%s</td><td>%s</td></tr>' % (esc(p.get('name')), ' <span class="tag">только чтение</span>' if p.get('readonly') else '', esc(p.get('value', '—'))) for p in rows) + '</table>'
                else:
                    body += '<div class="empty">Нет доступных параметров.</div>'
        body += '</div>'
    return page('Свойства', body)

class SelectionState(object):
    def __init__(self):
        self.snapshot = None

    def recorded(self, signature):
        self.snapshot = signature

    def stale(self, signature):
        return self.snapshot != signature
