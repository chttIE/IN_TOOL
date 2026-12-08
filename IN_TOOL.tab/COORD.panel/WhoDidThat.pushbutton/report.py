# -*- coding: utf-8 -*-
from __future__ import unicode_literals
import json
import re
try:
    text_type = unicode
except NameError:
    text_type = str


def json_for_html(value):
    # IronPython 2's ensure_ascii encoder misdecodes mixed Unicode strings.
    def escape(match):
        code = ord(match.group())
        if code <= 0xffff:
            return '\\u{:04x}'.format(code)
        code -= 0x10000
        return '\\u{:04x}\\u{:04x}'.format(0xd800 + (code >> 10), 0xdc00 + (code & 0x3ff))

    serialized = re.sub('[^\x00-\x7f]', escape, json.dumps(value, ensure_ascii=False))
    return (serialized.replace('<', '\\u003c')
            .replace('>', '\\u003e').replace('&', '\\u0026')
            .replace('\u2028', '\\u2028').replace('\u2029', '\\u2029'))


def template(path):
    with open(path, 'rb') as source:
        html = source.read().decode('utf-8-sig')
    return (html.split('<style>', 1)[1].split('</style>', 1)[0],
            html.split('<body>', 1)[1].split('<script>', 1)[0],
            html.split('<script>', 1)[1].split('</script>', 1)[0])


class SelectionState(object):
    def __init__(self):
        self.snapshot = None

    def recorded(self, signature):
        self.snapshot = signature

    def stale(self, signature):
        return self.snapshot != signature
