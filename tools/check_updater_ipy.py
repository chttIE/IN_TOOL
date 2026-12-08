# -*- coding: utf-8 -*-
import json
import os
import sys
import clr
folder = r'C:\Program Files\pyRevit-Master\bin\netfx'
os.environ['PATH'] = folder + os.pathsep + os.environ['PATH']
clr.AddReferenceToFileAndPath(os.path.join(folder, 'LibGit2Sharp.dll'))
import LibGit2Sharp
import System
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'IN_TOOL.tab', 'SERVICE.panel', 'Update.pushbutton')))
import updater
if os.environ.get('IN_TOOL_TEST_CANCEL') == '1':
    class DeadlineClock(object):
        calls = 0
        def time(self):
            self.calls += 1
            return 0 if self.calls == 1 else 61
    updater.time = DeadlineClock()
backend = updater.GitBackend(LibGit2Sharp, System, sys.argv[1], sys.argv[2])
result = updater.update(backend, lambda message: None)
print(json.dumps(result, ensure_ascii=True))
