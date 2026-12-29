# -*- coding: utf-8 -*-
"""Update this checkout only; LibGit2Sharp is supplied by pyRevit."""
import os
import io
import re
import time

ORIGIN = 'https://github.com/chttIE/IN_TOOL.git'


def extension_root(path):
    path = os.path.abspath(path)
    if not os.path.isdir(path):
        path = os.path.dirname(path)
    while True:
        if os.path.isfile(os.path.join(path, 'extension.json')) and os.path.isdir(os.path.join(path, 'IN_TOOL.tab')):
            return path
        parent = os.path.dirname(path)
        if parent == path:
            raise ValueError(u'Не найден корень расширения IN_TOOL.')
        path = parent


def same_path(a, b):
    return os.path.normcase(os.path.realpath(a.rstrip('/\\'))) == os.path.normcase(os.path.realpath(b.rstrip('/\\')))


def valid_origin(url):
    return bool(re.match(r'^https://github\.com/chttIE/IN_TOOL(?:\.git)?$', url or '', re.I))


def safe_error(exc, origin=None):
    try:
        message = unicode(exc)
    except NameError:
        message = str(exc)
    if origin:
        message = message.replace(origin, '[origin]')
    return re.sub(r'(?i)https?://[^\s\'"<>]+', '[URL]', message)


def format_report(result, progress, reload_status=None):
    labels = [('root', u'Каталог'), ('branch', u'Ветка'), ('remote', u'Репозиторий'),
              ('old', u'Было'), ('new', u'Получено'), ('actual', u'Текущий HEAD'),
              ('status', u'Статус'), ('error', u'Ошибка')]
    lines = [time.strftime('%Y-%m-%d %H:%M:%S')] + list(progress)
    for key, label in labels:
        if result.get(key):
            lines.append(u'{}: {}'.format(label, safe_error(result[key])))
    if reload_status:
        lines.append(reload_status)
    return u'\n'.join(lines)


def save_report(report):
    """Keep the last diagnostic report outside the Git working tree."""
    folder = os.environ.get('LOCALAPPDATA')
    if not folder:
        return None
    directory = os.path.join(folder, 'IN_TOOL', 'Update')
    try:
        if not os.path.isdir(directory):
            os.makedirs(directory)
        path = os.path.join(directory, 'last_update.log')
        with io.open(path, 'w', encoding='utf-8') as stream:
            stream.write(report)
        return path
    except (IOError, OSError):
        return None


def _show_native_balloon(message, details):
    """Use the same Revit InfoCenter API if pyRevit's wrapper fails."""
    import clr
    clr.AddReference('AdWindows')
    from Autodesk.Internal.InfoCenter import ResultItem
    from Autodesk.Windows import ComponentManager
    item = ResultItem()
    item.Category = u'IN_TOOL'
    item.Title = message
    item.TooltipText = details
    item.Group = 'IN_TOOL'
    item.IsNew = True
    ComponentManager.InfoCenterPaletteManager.ShowBalloon(item)


def notify_result(forms, message, details, warning=False):
    """Show at the top of Revit; never use the Windows taskbar toast."""
    # Do not recreate the output panel just to report the result.
    try:
        forms.show_balloon(u'IN_TOOL', message, tooltip=details, group='IN_TOOL',
                           is_new=True)
        return 'balloon'
    except Exception:
        pass
    try:
        _show_native_balloon(message, details)
        return 'native_balloon'
    except Exception:
        pass
    # If InfoCenter is unavailable, preserve the result in a Revit dialog.
    forms.alert(message + u'\n\n' + details, title='IN_TOOL', warn_icon=warning)
    return 'alert'


class GitBackend(object):
    def __init__(self, libgit, system, root, expected_origin=None):
        self.git = libgit
        self.system = system
        self.root = root
        self.expected_origin = expected_origin
        self.repo = None
        self.origin = None

    def open(self):
        if not os.path.exists(os.path.join(self.root, '.git')):
            raise ValueError(u'Нет Git-репозитория: установите IN_TOOL через менеджер расширений или клонируйте репозиторий в IN_TOOL.extension.')
        self.repo = self.git.Repository(self.root)
        if self.repo.Info.IsBare or not same_path(self.root, self.repo.Info.WorkingDirectory):
            raise ValueError(u'Каталог расширения не является корнем рабочего Git-репозитория.')
        remote = self.repo.Network.Remotes['origin']
        self.origin = remote.Url if remote else None
        allowed = self.origin == self.expected_origin if self.expected_origin is not None else valid_origin(self.origin)
        if not allowed:
            raise ValueError(u'origin не соответствует официальному GitHub IN_TOOL.')

    def branch(self):
        try:
            return self.repo.Head.FriendlyName
        except Exception:
            return None

    def snapshot(self):
        repo = self.repo
        if repo.Info.IsHeadUnborn or repo.Info.IsHeadDetached or repo.Head.FriendlyName != 'main':
            raise ValueError(u'Нужна существующая ветка main; отключённый HEAD и другие ветки не поддерживаются.')
        if repo.Info.CurrentOperation != getattr(self.git.CurrentOperation, 'None'):
            raise ValueError(u'В репозитории выполняется другая операция Git.')
        opts = self.git.StatusOptions()
        opts.IncludeUntracked = True
        opts.RecurseUntrackedDirs = True
        opts.ExcludeSubmodules = False
        opts.IncludeIgnored = False
        if repo.RetrieveStatus(opts).IsDirty:
            raise ValueError(u'Есть несохранённые в Git изменения или неотслеживаемые файлы. Сохраните их и очистите рабочее дерево самостоятельно.')
        return repo.Head.Tip.Id.Sha

    def fetch(self):
        options = self.git.FetchOptions()
        options.TagFetchMode = getattr(self.git.TagFetchMode, 'None')
        deadline = time.time() + 60
        # shortcut: deadline is checked only on progress callbacks; upgrade when libgit exposes network timeouts.
        expired = [False]
        def progress(value):
            if time.time() >= deadline:
                expired[0] = True
                return False
            return True
        options.OnProgress = self.git.Handlers.ProgressHandler(progress)
        options.OnTransferProgress = self.git.Handlers.TransferProgressHandler(progress)
        refs = self.system.Array[self.system.String](['refs/heads/main:refs/remotes/origin/main'])
        try:
            self.git.Commands.Fetch(self.repo, 'origin', refs, options, 'IN_TOOL update')
        except Exception:
            if expired[0]:
                raise ValueError(u'Получение обновлений отменено: истёк срок ожидания при передаче данных.')
            raise
        branch = self.repo.Branches['origin/main']
        if branch is None or branch.Tip is None:
            raise ValueError(u'После получения не найдена ветка origin/main.')
        return branch.Tip

    def sha(self, commit):
        return commit.Id.Sha

    def is_ancestor(self, old, target):
        base = self.repo.ObjectDatabase.FindMergeBase(self.repo.Head.Tip, target)
        return base is not None and base.Id.Sha == old

    def merge(self, target):
        options = self.git.MergeOptions()
        options.FastForwardStrategy = self.git.FastForwardStrategy.FastForwardOnly
        signature = self.git.Signature('IN_TOOL updater', 'updater@localhost', self.system.DateTimeOffset.Now)
        result = self.repo.Merge(target, signature, options)
        if result.Status not in (self.git.MergeStatus.FastForward, self.git.MergeStatus.UpToDate):
            raise ValueError(u'Git не выполнил обновление fast-forward: {}'.format(result.Status))

    def head(self):
        try:
            return self.repo.Head.Tip.Id.Sha
        except Exception:
            return None

    def close(self):
        if self.repo is not None:
            self.repo.Dispose()
            self.repo = None


def update(backend, report):
    result = {'root': backend.root, 'branch': None, 'remote': None, 'old': None, 'new': None, 'status': None}
    try:
        backend.open()
        result['remote'] = ORIGIN
        result['branch'] = backend.branch()
        result['old'] = backend.head()
        result['old'] = backend.snapshot()
        report(u'Получение изменений IN_TOOL из GitHub…')
        target = backend.fetch()
        result['new'] = backend.sha(target)
        if backend.snapshot() != result['old']:
            raise ValueError(u'HEAD изменился во время получения обновлений.')
        if result['old'] == result['new']:
            result['status'] = 'current'
        else:
            if not backend.is_ancestor(result['old'], target):
                raise ValueError(u'Локальная ветка опережает origin/main или история разошлась; автоматическое обновление невозможно.')
            backend.merge(target)
            if backend.head() != result['new']:
                raise ValueError(u'После обновления HEAD не совпадает с полученным коммитом.')
            result['status'] = 'updated'
    except Exception as exc:
        result['branch'] = backend.branch()
        result['actual'] = backend.head()
        result['error'] = safe_error(exc, backend.origin)
        result['status'] = 'error'
    finally:
        backend.close()
    return result
