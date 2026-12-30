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
c.init_selection_bridge()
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

# Family metadata classification under the deployed IronPython runtime.
class ElementId(object):
    def __init__(self, value):
        self.IntegerValue = value
class InternalDefinition(object):
    pass
class ParameterElement(object):
    def GetDefinition(self):
        return self.Definition
class GlobalParameter(ParameterElement):
    pass
class SharedParameterElement(ParameterElement):
    pass
class FamilySymbol(object):
    pass
class FamilyInstance(object):
    pass
class BuiltInParameter(object):
    INVALID = -1
class Db(object):
    pass
Db.InternalDefinition = InternalDefinition
Db.GlobalParameter = GlobalParameter
Db.ParameterElement = ParameterElement
Db.SharedParameterElement = SharedParameterElement
Db.FamilySymbol = FamilySymbol
Db.FamilyInstance = FamilyInstance
Db.BuiltInParameter = BuiltInParameter
namespace['DB'] = Db
param = Object()
param.Id = ElementId(101)
param.Definition = InternalDefinition()
param.Definition.Id = param.Id
param.Definition.Name = u'Параметр семейства QA'
param.Definition.BuiltInParameter = BuiltInParameter.INVALID
param.IsShared = False
manager = Object()
manager.GetParameters = lambda: [param]
doc = Object()
doc.IsFamilyDocument = True
doc.FamilyManager = manager
assert namespace['parameter_origin'](param, doc, False, {}) == 'family'
assert namespace['parameter_origin'](param, doc, True, {}) == 'shared'
owner = FamilySymbol()
owner.Family = Object()
owner.Family.Id = ElementId(42)
project = Object()
project.IsFamilyDocument = False
project.GetElement = lambda unused: None
project.ParameterBindings = Object()
project.ParameterBindings.Contains = lambda unused: False
class EmptyIterator(object):
    def Reset(self): pass
    def MoveNext(self): return False
    def Dispose(self): pass
project.ParameterBindings.ForwardIterator = EmptyIterator
assert namespace['parameter_origin'](param, project, False, {}, owner=owner) == 'family'
assert namespace['parameter_origin'](param, project, False, {}, owner=Object()) == 'other'
backing = ParameterElement()
backing.Id, backing.Definition = param.Id, param.Definition
project.GetElement = lambda unused: backing
assert namespace['parameter_origin'](param, project, False, {}, owner=owner) == 'family'
project.ParameterBindings.Contains = lambda definition: definition is backing.Definition
assert namespace['parameter_origin'](param, project, False, {}, owner=owner) == 'project'
print('IronPython loaded family-parameter origin checks passed')

# The production helper constructs an actual .NET generic list (Revit uses
# ElementId; Int32 stands in for it here without loading/modifying a model).
from System import Int32
original_db = namespace.get('DB')
class NativeDb(object):
    ElementId = Int32
namespace['DB'] = NativeDb
selection_target = Object()
received = []
selection_target.SetElementIds = lambda ids: received.append(ids)
uidoc = Object()
uidoc.Selection = selection_target
namespace['set_native_selection'](uidoc, Int32(42))
assert received[0].Count == 1 and received[0][0] == 42
assert namespace['selection_id'](u'9007199254740993') == u'9007199254740993'
assert namespace['selection_id'](u'٠١') is None
namespace['DB'] = original_db
print('IronPython .NET native selection list and exact IDs passed')
