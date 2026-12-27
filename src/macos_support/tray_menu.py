"""Native macOS menu bar (system tray) menu with active task status and on-demand launcher."""

import time

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QMenu
import shiboken6

from ok.util.logger import Logger
from src.macos_support.notifications import _locale_bucket, format_duration, get_ui_locale_name

logger = Logger.get_logger(__name__)

_STRINGS = {
    'zh_TW': {
        'working': '執行中：{name}（{dur}）',
        'working_no_dur': '執行中：{name}',
        'paused': '已暫停：{name}',
        'queued': '排隊中：{name}',
        'idle': '目前無執行中的任務',
        'pause': '暫停任務',
        'resume': '繼續任務',
        'stop': '停止任務',
        'cancel': '取消排隊',
        'start_on_demand': '開始手動任務',
        'no_tasks': '無可用的手動任務',
        'tag_running': '執行中',
        'tag_paused': '已暫停',
        'tag_queued': '排隊中',
        'toggle_floating': '顯示／隱藏懸浮視窗',
        'show_window': '顯示主視窗',
        'check_permissions': '檢查權限…',
        'exit': '退出',
    },
    'zh_CN': {
        'working': '运行中：{name}（{dur}）',
        'working_no_dur': '运行中：{name}',
        'paused': '已暂停：{name}',
        'queued': '排队中：{name}',
        'idle': '当前无运行中的任务',
        'pause': '暂停任务',
        'resume': '继续任务',
        'stop': '停止任务',
        'cancel': '取消排队',
        'start_on_demand': '开始手动任务',
        'no_tasks': '无可用的手动任务',
        'tag_running': '运行中',
        'tag_paused': '已暂停',
        'tag_queued': '排队中',
        'toggle_floating': '显示／隐藏悬浮窗口',
        'show_window': '显示主窗口',
        'check_permissions': '检查权限…',
        'exit': '退出',
    },
    'en': {
        'working': 'Working: {name} ({dur})',
        'working_no_dur': 'Working: {name}',
        'paused': 'Paused: {name}',
        'queued': 'Queued: {name}',
        'idle': 'No task currently working',
        'pause': 'Pause Task',
        'resume': 'Resume Task',
        'stop': 'Stop Task',
        'cancel': 'Cancel Queued Task',
        'start_on_demand': 'Start On-Demand Task',
        'no_tasks': 'No on-demand tasks available',
        'tag_running': 'Running',
        'tag_paused': 'Paused',
        'tag_queued': 'Queued',
        'toggle_floating': 'Toggle Floating Panel',
        'show_window': 'Show OK-WW',
        'check_permissions': 'Check Permissions…',
        'exit': 'Exit',
    },
}


def _tray_strings(locale_name: str) -> dict[str, str]:
    return _STRINGS[_locale_bucket(locale_name)]


def collect_on_demand_tasks(executor, task_manager=None) -> list:
    """Return visible on-demand (one-time) tasks in display order."""
    if executor is None:
        return []
    try:
        from ok.ui.qt.tasks.tasks_page import visible_tasks
        onetime, _triggers = visible_tasks(executor, task_manager)
        return list(onetime)
    except Exception:
        return [
            t for t in (getattr(executor, 'onetime_tasks', None) or ())
            if getattr(t, 'visible', True)
        ]


def _is_start_pending(task) -> bool:
    try:
        from ok.ui.qt.tasks.tasks_page import start_pending
        return bool(start_pending(task))
    except Exception:
        return False


def get_working_and_queued_tasks(executor, tasks=None):
    """Return ``(working_task, queued_tasks)`` for on-demand tasks."""
    if tasks is None:
        tasks = collect_on_demand_tasks(executor)
    onetime_set = set(id(t) for t in tasks)
    all_onetime = getattr(executor, 'onetime_tasks', None) or ()
    onetime_ids = onetime_set | {id(t) for t in all_onetime}

    working = None
    current = getattr(executor, 'current_task', None) if executor is not None else None
    if current is not None and (id(current) in onetime_ids or not onetime_ids):
        if getattr(current, 'running', False) or getattr(current, 'enabled', False) or getattr(current, 'paused', False):
            working = current

    if working is None:
        for task in tasks:
            if getattr(task, 'running', False) or (getattr(task, 'enabled', False) and getattr(task, 'paused', False)):
                working = task
                break

    queued = []
    for task in tasks:
        if task is working:
            continue
        if (getattr(task, 'enabled', False) and not getattr(task, 'running', False)) or _is_start_pending(task):
            queued.append(task)
    return working, queued


def task_display_label(task) -> str:
    """Return a clean localized task label without leading emoji."""
    try:
        from ok.ui.qt.tasks.tasks_page import display_name
        label = display_name(task)
        if label:
            return str(label)
    except Exception:
        pass
    raw = str(getattr(task, 'name', None) or type(task).__name__)
    try:
        from ok import og
        app = getattr(og, 'app', None)
        tr = getattr(app, 'tr', None)
        if callable(tr):
            return str(tr(raw))
    except Exception:
        pass
    return raw


def _task_qicon(task):
    try:
        from ok.ui.qt.tasks.tasks_page import task_icon
        icon = task_icon(task, is_trigger=False)
        if icon is not None and not icon.isNull():
            return icon
    except Exception:
        pass
    return None


def _format_tagged_label(base: str, tag: str, locale_name: str) -> str:
    if _locale_bucket(locale_name) == 'en':
        return f'{base} ({tag})'
    return f'{base}（{tag}）'


class MacOSTrayMenuController(QObject):
    """Keeps the macOS menu bar menu updated with working task status and on-demand launchers."""

    _rebuild_requested = Signal()

    def __init__(self, main_window, menu: QMenu | None = None):
        super().__init__(main_window)
        self.main_window = main_window
        self.tray = getattr(main_window, 'tray', None)
        if menu is not None:
            self.menu = menu
        else:
            existing = self.tray.contextMenu() if self.tray is not None else None
            if existing is None:
                existing = QMenu(main_window)
                if self.tray is not None:
                    self.tray.setContextMenu(existing)
            self.menu = existing

        # Keep strong Python references so PySide6 never GCs open submenus.
        self._submenus: list[QMenu] = []
        self._rebuild_requested.connect(self.rebuild)
        self.menu.aboutToShow.connect(self.rebuild)
        self._connect_events()
        self.rebuild()

    def _connect_events(self):
        from ok.core.events import communicate
        for sig_name in ('task', 'task_done', 'executor_paused', 'task_list_updated'):
            sig = getattr(communicate, sig_name, None)
            if sig is not None and hasattr(sig, 'connect'):
                sig.connect(self._on_event)

    def _on_event(self, *_args):
        if not shiboken6.isValid(self):
            return
        self._rebuild_requested.emit()

    def _executor(self):
        executor = getattr(self.main_window, 'executor', None)
        if executor is not None:
            return executor
        try:
            from ok import og
            return getattr(og, 'executor', None)
        except Exception:
            return None

    def _task_manager(self):
        try:
            from ok import og
            return getattr(og, 'task_manager', None)
        except Exception:
            return None

    def rebuild(self) -> None:
        if not shiboken6.isValid(self.main_window) or not shiboken6.isValid(self.menu):
            return

        self.menu.clear()
        self._submenus.clear()

        locale_name = get_ui_locale_name()
        s = _tray_strings(locale_name)
        executor = self._executor()
        on_demand_tasks = collect_on_demand_tasks(executor, self._task_manager())
        working, queued = get_working_and_queued_tasks(executor, on_demand_tasks)

        # Header
        app_title = getattr(self.main_window, 'title', None) or 'OK-WW'
        header_action = self.menu.addAction(str(app_title))
        win_icon = self.main_window.windowIcon() if hasattr(self.main_window, 'windowIcon') else None
        if win_icon is not None and not win_icon.isNull():
            header_action.setIcon(win_icon)
        header_action.setEnabled(False)

        self.menu.addSeparator()

        # Working task section
        if working is not None:
            w_name = task_display_label(working)
            if getattr(working, 'paused', False):
                status_action = self.menu.addAction(s['paused'].format(name=w_name))
                status_action.setEnabled(False)
                resume_action = self.menu.addAction(s['resume'])
                resume_action.triggered.connect(lambda _c=False, t=working: self._resume_task(t))
                stop_action = self.menu.addAction(s['stop'])
                stop_action.triggered.connect(lambda _c=False, t=working: self._stop_task(t))
            else:
                start_time = float(getattr(working, 'start_time', 0.0) or 0.0)
                if start_time > 0:
                    dur = format_duration(max(0.0, time.time() - start_time), locale_name)
                    status_text = s['working'].format(name=w_name, dur=dur)
                else:
                    status_text = s['working_no_dur'].format(name=w_name)
                status_action = self.menu.addAction(status_text)
                status_action.setEnabled(False)
                pause_action = self.menu.addAction(s['pause'])
                pause_action.triggered.connect(lambda _c=False, t=working: self._pause_task(t))
                stop_action = self.menu.addAction(s['stop'])
                stop_action.triggered.connect(lambda _c=False, t=working: self._stop_task(t))
            if queued:
                q_names = ', '.join(task_display_label(t) for t in queued)
                q_action = self.menu.addAction(s['queued'].format(name=q_names))
                q_action.setEnabled(False)
        elif queued:
            q_names = ', '.join(task_display_label(t) for t in queued)
            status_action = self.menu.addAction(s['queued'].format(name=q_names))
            status_action.setEnabled(False)
            cancel_action = self.menu.addAction(s['cancel'])
            cancel_action.triggered.connect(lambda _c=False, t=queued[0]: self._stop_task(t))
        else:
            idle_action = self.menu.addAction(s['idle'])
            idle_action.setEnabled(False)

        self.menu.addSeparator()

        # Start On-Demand Task submenu
        submenu = QMenu(s['start_on_demand'], self.menu)
        self._submenus.append(submenu)
        if on_demand_tasks:
            queued_set = set(id(t) for t in queued)
            for task in on_demand_tasks:
                label = task_display_label(task)
                if task is working:
                    tag = s['tag_paused'] if getattr(task, 'paused', False) else s['tag_running']
                    label = _format_tagged_label(label, tag, locale_name)
                elif id(task) in queued_set:
                    label = _format_tagged_label(label, s['tag_queued'], locale_name)
                action = submenu.addAction(label)
                icon = _task_qicon(task)
                if icon is not None:
                    action.setIcon(icon)
                if task is working:
                    action.setCheckable(True)
                    action.setChecked(True)
                action.triggered.connect(lambda _c=False, t=task: self._trigger_on_demand_task(t))
        else:
            empty_action = submenu.addAction(s['no_tasks'])
            empty_action.setEnabled(False)
        self.menu.addMenu(submenu)

        self.menu.addSeparator()

        # Toggle Floating Panel, Show Window, Check Permissions & Exit
        hud_ctrl = getattr(self.main_window, '_macos_floating_controller', None)
        if hud_ctrl is not None:
            badge = ''
            try:
                badge = str(hud_ctrl.shortcut_badge() or '')
            except Exception:
                badge = ''
            toggle_label = f"{s['toggle_floating']} ({badge})" if badge else s['toggle_floating']
            toggle_action = self.menu.addAction(toggle_label)
            toggle_action.triggered.connect(hud_ctrl.toggle_floating_panel)

        show_action = self.menu.addAction(s['show_window'])
        show_action.triggered.connect(self._show_main_window)

        perm_action = self.menu.addAction(s['check_permissions'])
        perm_action.triggered.connect(self._open_permissions_dialog)

        exit_action = self.menu.addAction(s['exit'])
        tray_quit = getattr(self.main_window, 'tray_quit', None)
        if callable(tray_quit):
            exit_action.triggered.connect(tray_quit)

    def _trigger_on_demand_task(self, task) -> None:
        if getattr(task, 'running', False) and not getattr(task, 'paused', False):
            self._show_main_window()
            show_task = getattr(self.main_window, 'show_task', None)
            if callable(show_task):
                show_task(task)
            return

        if getattr(task, 'first_run_alert', None) and not (getattr(task, 'config', None) or {}).get('_first_run_alert'):
            self._show_main_window()

        from ok.ui.qt.tasks.tasks_page import start_task
        start_task(task, self.main_window)

    def _pause_task(self, task) -> None:
        pause = getattr(task, 'pause', None)
        if callable(pause):
            pause()
        self.rebuild()

    def _resume_task(self, task) -> None:
        unpause = getattr(task, 'unpause', None)
        if callable(unpause):
            unpause()
        self.rebuild()

    def _stop_task(self, task) -> None:
        from ok.ui.qt.tasks.tasks_page import stop_task
        stop_task(task)
        self.rebuild()

    def _open_permissions_dialog(self) -> None:
        if not shiboken6.isValid(self.main_window):
            return
        from src.macos_support.permissions_ui import show_macos_permissions_dialog
        show_macos_permissions_dialog(
            self.main_window,
            auto_request=False,
            mark_completed=False,
        )

    def _show_main_window(self) -> None:
        if not shiboken6.isValid(self.main_window):
            return
        hud_ctrl = getattr(self.main_window, '_macos_floating_controller', None)
        if hud_ctrl is not None and callable(getattr(hud_ctrl, 'open_full_window', None)):
            hud_ctrl.open_full_window()
            return
        try:
            import AppKit
            ns_app = AppKit.NSApplication.sharedApplication()
            if ns_app is not None:
                ns_app.activateIgnoringOtherApps_(True)
        except Exception:
            pass
        if hasattr(self.main_window, 'isMinimized') and self.main_window.isMinimized():
            self.main_window.showNormal()
        self.main_window.show()
        bring_to_front = getattr(self.main_window, 'bring_to_front', None)
        if callable(bring_to_front):
            bring_to_front()
        else:
            self.main_window.raise_()
            self.main_window.activateWindow()


def install_macos_tray_menu(main_window) -> MacOSTrayMenuController | None:
    """Attach ``MacOSTrayMenuController`` to ``main_window.tray`` if present."""
    if main_window is None or getattr(main_window, 'tray', None) is None:
        return None
    return MacOSTrayMenuController(main_window)
