# -*- coding: utf-8 -*-
import sys
from pyrevit import forms
from pyrevit.coreutils import envvars, git
from pyrevit.loader import sessionmgr
import System
import updater

progress = []
result = {}
reload_status = None
warning = False
try:
    root = updater.extension_root(__file__)
    result = updater.update(updater.GitBackend(git.libgit, System, root), progress.append)
    if result['status'] == 'error':
        warning = True
        message = u'Не удалось обновить: {}'.format(result.get('error', u'неизвестная ошибка'))
    else:
        version = (result.get('new') or '')[:7]
        message = (u'Файлы обновлены до {}.'.format(version) if result['status'] == 'updated'
                   else u'IN_TOOL уже актуален.')
        try:
            controller = envvars.get_pyrevit_env_var('IN_TOOL_WhoDidThat_Inspector')
            if controller is not None and controller.window is not None:
                controller.window.Close()
            original_stdout = sys.stdout
            original_stderr = sys.stderr
            try:
                sessionmgr.reload_pyrevit()
            finally:
                sys.stdout = original_stdout
                sys.stderr = original_stderr
            reload_status = u'pyRevit перезагружен.'
            message += u' ' + reload_status
        except Exception as exc:
            warning = True
            reload_status = u'Перезагрузка не выполнена: {}'.format(updater.safe_error(exc))
            message += u' Выполните pyRevit → Reload вручную.'
except Exception as exc:
    warning = True
    result.update(status='error', error=updater.safe_error(exc))
    message = u'Не удалось обновить: ' + result['error']

report = updater.format_report(result, progress, reload_status)
path = updater.save_report(report)
if path:
    report += u'\nЖурнал: ' + path
# Keep the preview compact; complete errors and diagnostics are in the tooltip/log.
short = message if len(message) <= 180 else message[:177] + u'…'
updater.notify_result(forms, short, report, warning)
