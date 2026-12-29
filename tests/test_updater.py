import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).parents[1]
PATH = ROOT / 'IN_TOOL.tab/SERVICE.panel/Update.pushbutton/updater.py'
spec = importlib.util.spec_from_file_location('updater', PATH)
updater = importlib.util.module_from_spec(spec)
spec.loader.exec_module(updater)


class FakeBackend:
    root = 'extension'
    origin = updater.ORIGIN
    def __init__(self):
        self.calls = []
        self.snapshots = ['old', 'old']
        self.target = 'new'
        self.ancestor = True
        self.current = 'old'
    def open(self): self.calls.append('open')
    def branch(self): return 'main'
    def snapshot(self):
        self.calls.append('snapshot')
        return self.snapshots.pop(0)
    def fetch(self): self.calls.append('fetch'); return self.target
    def sha(self, target): return target
    def is_ancestor(self, old, target): return self.ancestor
    def merge(self, target): self.calls.append('merge'); self.current = target
    def head(self): return self.current
    def close(self): self.calls.append('close')


class UpdaterTests(unittest.TestCase):
    def test_origin_whitelist(self):
        self.assertTrue(updater.valid_origin('https://github.com/chttIE/IN_TOOL'))
        for url in ('https://github.com/chttIE/IN_TOOL.git?token=x', 'https://x@github.com/chttIE/IN_TOOL', 'http://github.com/chttIE/IN_TOOL', 'https://github.com/chttIE/IN_TOOL/evil'):
            self.assertFalse(updater.valid_origin(url))

    def test_update_and_current(self):
        for target, status in (('new', 'updated'), ('old', 'current')):
            backend = FakeBackend(); backend.target = target
            result = updater.update(backend, lambda _: None)
            self.assertEqual(result['status'], status)
            self.assertEqual(backend.calls[-1], 'close')
            self.assertEqual('merge' in backend.calls, status == 'updated')

    def test_refuses_changed_head_and_divergence(self):
        for changed in (True, False):
            backend = FakeBackend()
            if changed: backend.snapshots[1] = 'other'
            else: backend.ancestor = False
            result = updater.update(backend, lambda _: None)
            self.assertEqual(result['status'], 'error')
            self.assertNotIn('merge', backend.calls)
            self.assertEqual(backend.calls[-1], 'close')

    def test_fetch_failure_never_merges(self):
        backend = FakeBackend()
        def fail(): raise ValueError('failed https://user:secret@example.com/repo')
        backend.fetch = fail
        result = updater.update(backend, lambda _: None)
        self.assertEqual(result['status'], 'error')
        self.assertNotIn('secret', result['error'])
        self.assertNotIn('merge', backend.calls)
        self.assertEqual(backend.calls[-1], 'close')

import json
import os
import shutil
import subprocess
import tempfile


@unittest.skipUnless(os.name == 'nt' and shutil.which('git') and pathlib.Path(r'C:\Program Files\IronPython 2.7\ipy.exe').exists(), 'IronPython and git test tools required')
class RealLibGitTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = pathlib.Path(self.temp.name)
        self.remote, self.source, self.target = base / 'remote.git', base / 'source', base / 'target'
        self.git('init', '--bare', '--initial-branch=main', self.remote)
        self.git('clone', self.remote, self.source)
        self.git('config', 'user.email', 'test@example.org', cwd=self.source)
        self.git('config', 'user.name', 'test', cwd=self.source)
        (self.source / 'file').write_text('one')
        self.git('add', 'file', cwd=self.source)
        self.git('commit', '-m', 'one', cwd=self.source)
        self.git('push', 'origin', 'main', cwd=self.source)
        self.git('clone', self.remote, self.target)
    def tearDown(self): self.temp.cleanup()
    def git(self, *args, cwd=None):
        return subprocess.check_output(['git', *map(str, args)], cwd=cwd, stderr=subprocess.STDOUT).decode().strip()
    def update(self, expected=None, cancel=False):
        cmd = [r'C:\Program Files\IronPython 2.7\ipy.exe', str(ROOT / 'tools/check_updater_ipy.py'), str(self.target), str(self.remote if expected is None else expected)]
        env = os.environ.copy()
        if cancel: env['IN_TOOL_TEST_CANCEL'] = '1'
        return json.loads(subprocess.check_output(cmd, cwd=ROOT, env=env).decode())
    def assert_rejected_unchanged(self, expected=None):
        before = self.git('rev-parse', 'HEAD', cwd=self.target)
        contents = (self.target / 'file').read_bytes()
        result = self.update(expected)
        self.assertEqual(result['status'], 'error', result)
        self.assertEqual(before, self.git('rev-parse', 'HEAD', cwd=self.target))
        self.assertEqual(contents, (self.target / 'file').read_bytes())
    def test_fast_forward_and_current(self):
        (self.source / 'file').write_text('two')
        self.git('commit', '-am', 'two', cwd=self.source)
        self.git('push', 'origin', 'main', cwd=self.source)
        result = self.update()
        self.assertEqual(result['status'], 'updated', result)
        self.assertEqual(result['new'], self.git('rev-parse', 'HEAD', cwd=self.target))
        self.assertEqual((self.target / 'file').read_text(), 'two')
        self.assertEqual(self.update()['status'], 'current')
    def test_real_fetch_callback_cancellation(self):
        (self.source / 'file').write_text('remote')
        self.git('commit', '-am', 'remote', cwd=self.source)
        self.git('push', 'origin', 'main', cwd=self.source)
        old = self.git('rev-parse', 'HEAD', cwd=self.target)
        result = self.update(cancel=True)
        self.assertEqual(result['status'], 'error', result)
        self.assertIn('истёк срок', result['error'])
        self.assertEqual(old, self.git('rev-parse', 'HEAD', cwd=self.target))
        self.assertEqual((self.target / 'file').read_text(), 'one')
    def test_dirty_staged_untracked(self):
        (self.target / 'file').write_text('dirty')
        self.assert_rejected_unchanged()
        self.git('add', 'file', cwd=self.target)
        self.assert_rejected_unchanged()
        self.git('reset', '--hard', 'HEAD', cwd=self.target)
        (self.target / 'untracked').write_text('keep')
        self.assert_rejected_unchanged()
        self.assertEqual((self.target / 'untracked').read_text(), 'keep')
    def test_branch_detached_origin_and_fetch_failure(self):
        self.git('checkout', '-b', 'other', cwd=self.target)
        self.assert_rejected_unchanged()
        self.git('checkout', '--detach', cwd=self.target)
        self.assert_rejected_unchanged()
        self.git('checkout', 'main', cwd=self.target)
        self.assert_rejected_unchanged('wrong-origin')
        self.remote.rename(self.remote.with_name("offline.git"))
        self.assert_rejected_unchanged()
    def test_ahead_and_diverged(self):
        self.git('config', 'user.email', 'test@example.org', cwd=self.target)
        self.git('config', 'user.name', 'test', cwd=self.target)
        (self.target / 'file').write_text('local')
        self.git('commit', '-am', 'local', cwd=self.target)
        self.assert_rejected_unchanged()
        (self.source / 'file').write_text('remote')
        self.git('commit', '-am', 'remote', cwd=self.source)
        self.git('push', 'origin', 'main', cwd=self.source)
        self.assert_rejected_unchanged()
    def test_missing_git(self):
        (self.target / '.git').rename(self.target / '.saved-git')
        result = self.update()
        self.assertEqual(result['status'], 'error', result)
        self.assertIn('Git', result['error'])
from types import SimpleNamespace
from unittest import mock

class CallbackTests(unittest.TestCase):
    def test_deadline_cancels_both_progress_callbacks(self):
        class Arrays:
            def __class_getitem__(cls, item): return lambda items: items
        class Options: pass
        def fetch(repo, remote, refs, options, message):
            self.assertFalse(options.OnProgress('busy'))
            self.assertFalse(options.OnTransferProgress(None))
            raise RuntimeError('cancelled')
        git = SimpleNamespace(FetchOptions=Options, TagFetchMode=SimpleNamespace(**{'None': 0}),
                              Handlers=SimpleNamespace(ProgressHandler=lambda callback: callback,
                                                       TransferProgressHandler=lambda callback: callback),
                              Commands=SimpleNamespace(Fetch=fetch))
        backend = updater.GitBackend(git, SimpleNamespace(Array=Arrays, String=str), 'test')
        backend.repo = object()
        with mock.patch.object(updater.time, 'time', side_effect=[0, 61, 61]):
            with self.assertRaisesRegex(ValueError, 'истёк срок'):
                backend.fetch()
import builtins
import contextlib
import io
import runpy
import sys
import types


class RegressionTests(unittest.TestCase):
    def test_error_reports_branch_after_fetch_race(self):
        backend = FakeBackend()
        branches = iter(['main', 'other'])
        backend.branch = lambda: next(branches)
        snapshots = iter(['old', ValueError('branch changed')])
        def snapshot():
            value = next(snapshots)
            if isinstance(value, Exception): raise value
            return value
        backend.snapshot = snapshot
        result = updater.update(backend, lambda _: None)
        self.assertEqual(result['status'], 'error')
        self.assertEqual(result['branch'], 'other')
        self.assertEqual(result['actual'], 'old')
        self.assertNotIn('merge', backend.calls)

    def test_reload_restores_stdout_for_success_and_failure(self):
        for failure in (False, True):
            notifications = []
            def reload():
                sys.stdout = None
                sys.stderr = None
                if failure: raise RuntimeError('reload failed')
            pyrevit = types.ModuleType('pyrevit')
            pyrevit.forms = SimpleNamespace(show_balloon=lambda header,text,**kwargs: notifications.append((header,text,kwargs)))
            coreutils = types.ModuleType('pyrevit.coreutils')
            coreutils.envvars = SimpleNamespace(get_pyrevit_env_var=lambda key: None)
            coreutils.git = SimpleNamespace(libgit=None)
            loader = types.ModuleType('pyrevit.loader')
            loader.sessionmgr = SimpleNamespace(reload_pyrevit=reload)
            fake_updater = SimpleNamespace(extension_root=lambda path: 'root',
                GitBackend=lambda *args: object(),
                update=lambda backend, report: {'status': 'current', 'branch': 'main'},
                safe_error=updater.safe_error, format_report=updater.format_report,
                save_report=lambda report: None, notify_result=updater.notify_result)
            modules = {'pyrevit': pyrevit, 'pyrevit.coreutils': coreutils,
                       'pyrevit.loader': loader, 'System': types.ModuleType('System'),
                       'updater': fake_updater}
            output_buffer = io.StringIO()
            error_buffer = io.StringIO()
            with mock.patch.dict(sys.modules, modules), contextlib.redirect_stdout(output_buffer), contextlib.redirect_stderr(error_buffer):
                runpy.run_path(str(PATH.with_name('script.py')))
                self.assertIs(sys.stdout,output_buffer)
                self.assertIs(sys.stderr,error_buffer)
            self.assertEqual(len(notifications),1)
            self.assertTrue(notifications[0][2]['is_new'])
            self.assertIn('Reload вручную' if failure else 'pyRevit перезагружен',notifications[0][1])
            self.assertEqual(output_buffer.getvalue(),'')
            self.assertEqual(error_buffer.getvalue(),'')

    def test_balloon_fallback_and_diagnostic_report(self):
        forms=SimpleNamespace(show_balloon=mock.Mock(side_effect=AttributeError('unavailable')),
                              toast=mock.Mock(), alert=mock.Mock())
        with mock.patch.object(updater, '_show_native_balloon', create=True) as native:
            self.assertEqual(updater.notify_result(forms,'OK','details'),'native_balloon')
            native.assert_called_once_with('OK','details')
            self.assertTrue(forms.show_balloon.call_args.kwargs['is_new'])
            forms.alert.assert_not_called()
            native.side_effect=RuntimeError('InfoCenter unavailable')
            self.assertEqual(updater.notify_result(forms,'ERROR','details',True),'alert')
            self.assertEqual(updater.notify_result(forms,'OK','details'),'alert')
            self.assertEqual(forms.alert.call_count,2)
            forms.toast.assert_not_called()
        report=updater.format_report({'status':'error','error':'failed https://user:secret@example.com'},['fetch failed'])
        self.assertNotIn('secret',report)
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ,{'LOCALAPPDATA':folder}):
            path=pathlib.Path(updater.save_report(report))
            self.assertEqual(path.parent.parent.name,'IN_TOOL')
            self.assertEqual(path.read_text(encoding='utf-8'),report)

    def test_native_balloon_uses_infocenter_not_windows_toast(self):
        item=SimpleNamespace()
        show=mock.Mock()
        clr=SimpleNamespace(AddReference=mock.Mock())
        modules={'clr':clr,
                 'Autodesk.Internal.InfoCenter':SimpleNamespace(ResultItem=lambda:item),
                 'Autodesk.Windows':SimpleNamespace(ComponentManager=SimpleNamespace(
                     InfoCenterPaletteManager=SimpleNamespace(ShowBalloon=show)))}
        with mock.patch.dict(sys.modules,modules):
            updater._show_native_balloon('OK','details')
        clr.AddReference.assert_called_once_with('AdWindows')
        show.assert_called_once_with(item)
        self.assertEqual((item.Category,item.Title,item.TooltipText,item.Group,item.IsNew),
                         ('IN_TOOL','OK','details','IN_TOOL',True))

    def test_error_notification_does_not_reload(self):
        calls=[]
        pyrevit=types.ModuleType('pyrevit')
        pyrevit.forms=SimpleNamespace(show_balloon=lambda header,text,**kw:calls.append((text,kw)))
        coreutils=types.ModuleType('pyrevit.coreutils')
        coreutils.envvars=SimpleNamespace(get_pyrevit_env_var=lambda key: None)
        coreutils.git=SimpleNamespace(libgit=None)
        loader=types.ModuleType('pyrevit.loader')
        reload=mock.Mock()
        loader.sessionmgr=SimpleNamespace(reload_pyrevit=reload)
        fake_updater=SimpleNamespace(extension_root=lambda path:'root',GitBackend=lambda *a:object(),
            update=lambda backend,report:{'status':'error','error':'network failure'},
            safe_error=updater.safe_error,format_report=updater.format_report,save_report=lambda report:None,
            notify_result=updater.notify_result)
        with mock.patch.dict(sys.modules,{'pyrevit':pyrevit,'pyrevit.coreutils':coreutils,'pyrevit.loader':loader,'System':types.ModuleType('System'),'updater':fake_updater}):
            runpy.run_path(str(PATH.with_name('script.py')))
        reload.assert_not_called()
        self.assertEqual(len(calls),1)
        self.assertIn('network failure',calls[0][0])
        self.assertIn('network failure',calls[0][1]['tooltip'])
