# -*- coding: utf-8 -*-
from __future__ import unicode_literals
import json
import os
import sys
import System

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
path = os.path.join(root, 'IN_TOOL.tab', 'COORD.panel', 'WhoDidThat.pushbutton')
sys.path.insert(0, path)
import report

class Object(object):
    pass

ui = Object()
ui.IExternalEventHandler = object
namespace = {'UI': ui, 'report': report, 'json': json, 'time': __import__('time')}
with open(os.path.join(path, 'script.py'), 'rb') as source:
    source = source.read().decode('utf-8-sig')
source = 'from __future__ import unicode_literals\n' + source[source.index('def id_value'):source.rindex('\nmain()')]
exec(compile(source, 'script.py', 'exec'), namespace)

class Output(object):
    def __init__(self):
        self.scripts = []
    def inject_script(self, value):
        if value.startswith('window.inspectorReply('):
            assert all(ord(char) < 128 for char in value)
        self.scripts.append(value)

c = namespace['Controller'].__new__(namespace['Controller'])
c.active, c.pending, c.failed, c.bootstrapped = True, False, False, False
c.last_check, c.state, c.output = 0, report.SelectionState(), Output()
c.auto_refresh, c.pending_auto, c.attempted_signature = False, False, None
c.force_auto = False
from collections import OrderedDict
c.preview_cache = OrderedDict()
c.preview_doc = None
c.preview_queue = []
c.pending_preview = False
c.uiapp = object()
c.javascript = report.template(os.path.join(path, 'inspector.html'))[2]
model_text = System.String.Concat('Дверь · ', 'café')
snapshot = {'documentKey': '1', 'elements': [{'name': model_text, 'instance': [
    {'name': 'Параметр · длина', 'value': 'Данные · значение ² ° ± 😀 </script>& \\u0414'}],
    'category': model_text, 'auth': {'создатель ·': model_text}}]}
namespace['selection'] = lambda app: (object(), [1], ('doc', (1,)))
namespace['collect'] = lambda doc, ids: snapshot
c.update(c.uiapp)
encoded = report.json_for_html(snapshot)
assert c.bootstrapped and c.output.scripts[-2] == c.javascript.replace('__DATA__', encoded)
assert json.loads(c.output.scripts[-1][22:-2])['auto_refresh'] is False
assert json.loads(encoded) == snapshot and all(ord(char) < 128 for char in encoded)
c.update(c.uiapp)
reply = json.loads(c.output.scripts[-1][22:-2])
assert reply['data'] == snapshot and reply['status'] == ''
c.idling(None, None)
assert json.loads(c.output.scripts[-1][22:-2])['stale'] is False
c.show_error('Ошибка · Дверь')
assert json.loads(c.output.scripts[-1][22:-2])['status'] == 'Ошибка · Дверь'
print('IronPython bootstrap, refresh, idling and error round trips passed')

# Exercise the exact System.Drawing PNG encoding and bounded data URI in IronPython.
import clr
clr.AddReference('System.Drawing')
from System.Drawing import Bitmap, Color
from System import Convert
class PreviewType(object):
    def GetPreviewImage(self, size):
        assert size.Width == 64 and size.Height == 64
        image = Bitmap(size.Width, size.Height)
        image.SetPixel(0, 0, Color.Blue)
        return image
uri = namespace['preview_png'](PreviewType())
assert uri.startswith('data:image/png;base64,')
assert list(Convert.FromBase64String(uri.split(',', 1)[1]))[:8] == [137, 80, 78, 71, 13, 10, 26, 10]
assert namespace['preview_png'](object()) == ''
print('IronPython .NET Bitmap PNG and fallback checks passed')
