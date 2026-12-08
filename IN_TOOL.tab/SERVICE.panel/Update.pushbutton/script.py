# -*- coding: utf-8 -*-
from xml.sax.saxutils import escape
import sys
from pyrevit import script
from pyrevit.coreutils import envvars, git
from pyrevit.loader import sessionmgr
import System
import updater

output = script.get_output()

def show(label, value):
    if value is not None:
        output.print_html(u'<p><b>{}</b> {}</p>'.format(escape(label), escape(unicode(value))))

try:
    root = updater.extension_root(__file__)
    show(u'Каталог:', root)
    result = updater.update(updater.GitBackend(git.libgit, System, root), lambda text: show(u'Состояние:', text))
    show(u'Ветка:', result.get('branch'))
    show(u'Удалённый репозиторий:', result.get('remote'))
    show(u'Было:', result.get('old'))
    show(u'Получено:', result.get('new'))
    if result['status'] == 'error':
        show(u'Ошибка:', result.get('error'))
        show(u'Текущий HEAD:', result.get('actual'))
    else:
        show(u'Состояние:', u'Файлы обновлены.' if result['status'] == 'updated' else u'Файлы уже актуальны.')
        try:
            controller = envvars.get_pyrevit_env_var('IN_TOOL_WhoDidThat_Inspector')
            if controller is not None and controller.window is not None:
                controller.window.Close()
            original_stdout = sys.stdout
            try:
                sessionmgr.reload_pyrevit()
            finally:
                sys.stdout = original_stdout
            show(u'Перезагрузка:', u'pyRevit перезагружен.')
        except Exception as exc:
            show(u'Ошибка перезагрузки:', u'Файлы проверены, но интерфейс не перезагружен. Выполните pyRevit → Reload вручную. {}'.format(updater.safe_error(exc)))
except Exception as exc:
    show(u'Ошибка:', updater.safe_error(exc))
