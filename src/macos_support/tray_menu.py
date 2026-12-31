"""Native macOS Dock menu with active task status and on-demand launcher (no top menu bar icon)."""

import os
import sys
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
        'show_window': 'Show OK-WW',
        'check_permissions': 'Check Permissions…',
        'exit': 'Exit',
    },
    'es': {
        'working': 'Ejecutando: {name} ({dur})',
        'working_no_dur': 'Ejecutando: {name}',
        'paused': 'En pausa: {name}',
        'queued': 'En cola: {name}',
        'idle': 'No hay tareas en ejecución',
        'pause': 'Pausar tarea',
        'resume': 'Reanudar tarea',
        'stop': 'Detener tarea',
        'cancel': 'Cancelar tarea en cola',
        'start_on_demand': 'Iniciar tarea manual',
        'no_tasks': 'No hay tareas manuales disponibles',
        'tag_running': 'En ejecución',
        'tag_paused': 'En pausa',
        'tag_queued': 'En cola',
        'show_window': 'Mostrar OK-WW',
        'check_permissions': 'Comprobar permisos…',
        'exit': 'Salir',
    },
    'ja': {
        'working': '実行中：{name}（{dur}）',
        'working_no_dur': '実行中：{name}',
        'paused': '一時停止中：{name}',
        'queued': '待機中：{name}',
        'idle': '現在実行中のタスクはありません',
        'pause': 'タスクを一時停止',
        'resume': 'タスクを再開',
        'stop': 'タスクを停止',
        'cancel': '待機タスクをキャンセル',
        'start_on_demand': '手動タスクを開始',
        'no_tasks': '利用可能な手動タスクがありません',
        'tag_running': '実行中',
        'tag_paused': '一時停止',
        'tag_queued': '待機中',
        'show_window': 'OK-WW を表示',
        'check_permissions': '権限を確認…',
        'exit': '終了',
    },
    'ko': {
        'working': '실행 중: {name} ({dur})',
        'working_no_dur': '실행 중: {name}',
        'paused': '일시 정지: {name}',
        'queued': '대기 중: {name}',
        'idle': '현재 실행 중인 작업 없음',
        'pause': '작업 일시 정지',
        'resume': '작업 재개',
        'stop': '작업 중지',
        'cancel': '대기 작업 취소',
        'start_on_demand': '수동 작업 시작',
        'no_tasks': '사용 가능한 수동 작업 없음',
        'tag_running': '실행 중',
        'tag_paused': '일시 정지',
        'tag_queued': '대기 중',
        'show_window': 'OK-WW 표시',
        'check_permissions': '권한 확인…',
        'exit': '종료',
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
    if _locale_bucket(locale_name) in ('zh_TW', 'zh_CN', 'ja'):
        return f'{base}（{tag}）'
    return f'{base} ({tag})'


_DOCK_MENU_BRIDGE_CLS = None


def _hide_tray_icon(tray) -> None:
    if tray is None:
        return
    try:
        if callable(getattr(tray, 'hide', None)):
            tray.hide()
    except Exception:
        pass
    try:
        if callable(getattr(tray, 'setVisible', None)):
            tray.setVisible(False)
    except Exception:
        pass


def _safe_trigger(fn) -> None:
    try:
        fn()
    except RuntimeError:
        pass


def _get_dock_menu_bridge_class():
    global _DOCK_MENU_BRIDGE_CLS
    if _DOCK_MENU_BRIDGE_CLS is not None:
        return _DOCK_MENU_BRIDGE_CLS
    try:
        import Foundation
        import objc

        class _OKWWDockMenuBridge(Foundation.NSObject):
            def menuWillOpen_(self, _menu):
                ctrl = getattr(self, '_ctrl', None)
                if ctrl is None or getattr(ctrl, '_disposed', True):
                    return
                try:
                    if shiboken6.isValid(ctrl):
                        ctrl.rebuild()
                except Exception:
                    pass

            def menuNeedsUpdate_(self, _menu):
                ctrl = getattr(self, '_ctrl', None)
                if ctrl is None or getattr(ctrl, '_disposed', True):
                    return
                try:
                    if shiboken6.isValid(ctrl):
                        ctrl.rebuild()
                except Exception:
                    pass

            @objc.typedSelector(b'v@:@')
            def handleDockMenuAction_(self, sender):
                ctrl = getattr(self, '_ctrl', None)
                if ctrl is None or getattr(ctrl, '_disposed', True):
                    return
                try:
                    tag = int(sender.tag())
                except Exception:
                    return
                cb = ctrl._native_callbacks.get(tag)
                if not callable(cb):
                    return
                try:
                    from PySide6.QtCore import QTimer
                    QTimer.singleShot(0, cb)
                except Exception:
                    cb()

        _DOCK_MENU_BRIDGE_CLS = _OKWWDockMenuBridge
        return _DOCK_MENU_BRIDGE_CLS
    except Exception as error:
        logger.debug(f'Could not define macOS Dock menu bridge class: {error}')
        return None


class MacOSTrayMenuController(QObject):
    """Keeps the macOS Dock menu updated with working task status and on-demand launchers."""

    _rebuild_requested = Signal()

    def __init__(self, main_window, menu: QMenu | None = None):
        super().__init__(main_window)
        self.main_window = main_window
        self.tray = getattr(main_window, 'tray', None)
        if self.tray is not None:
            _hide_tray_icon(self.tray)
        self.menu = menu if menu is not None else QMenu(main_window)

        # Keep strong Python references so PySide6 / PyObjC never GC open submenus or delegate.
        self._submenus: list[QMenu] = []
        self._ns_menu = None
        self._ns_bridge = None
        self._ns_submenus: list = []
        self._native_callbacks: dict[int, object] = {}
        self._rebuilding = False
        self._disposed = False

        self._rebuild_requested.connect(self.rebuild)
        self.menu.aboutToShow.connect(self.rebuild)
        self._connect_events()
        self._attach_native_dock_menu()
        self.rebuild()

    def _attach_native_dock_menu(self) -> bool:
        if sys.platform != 'darwin' or os.environ.get('QT_QPA_PLATFORM') == 'offscreen':
            return False
        try:
            import AppKit

            ns_app = AppKit.NSApplication.sharedApplication()
            delegate = ns_app.delegate() if ns_app is not None else None
            if delegate is not None and delegate.respondsToSelector_('setDockMenu:'):
                bridge_cls = _get_dock_menu_bridge_class()
                if bridge_cls is not None:
                    ns_menu = AppKit.NSMenu.alloc().initWithTitle_('OK-WW')
                    ns_menu.setAutoenablesItems_(False)
                    bridge = bridge_cls.alloc().init()
                    bridge._ctrl = self
                    ns_menu.setDelegate_(bridge)
                    delegate.setDockMenu_(ns_menu)
                    self._ns_menu = ns_menu
                    self._ns_bridge = bridge
                    return True
        except Exception as error:
            logger.debug(f'Could not attach native AppKit Dock menu: {error}')
        set_dock = getattr(self.menu, 'setAsDockMenu', None)
        if callable(set_dock):
            try:
                set_dock()
                return True
            except Exception as error:
                logger.debug(f'Could not call QMenu.setAsDockMenu(): {error}')
        return False

    def _sync_native_dock_menu(self) -> None:
        if self._ns_menu is None or self._disposed:
            return
        try:
            import AppKit

            self._ns_menu.removeAllItems()
            self._ns_submenus.clear()
            self._native_callbacks.clear()
            self._ns_menu.setAutoenablesItems_(False)
            on_state = getattr(AppKit, 'NSControlStateValueOn', 1)

            def _populate(qt_menu: QMenu, ns_menu) -> None:
                ns_menu.setAutoenablesItems_(False)
                for action in qt_menu.actions():
                    if action.isSeparator():
                        ns_menu.addItem_(AppKit.NSMenuItem.separatorItem())
                        continue
                    title = str(action.text() or '')
                    item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, None, '')
                    sub_qt = action.menu()
                    if sub_qt is not None:
                        sub_ns = AppKit.NSMenu.alloc().initWithTitle_(title)
                        sub_ns.setAutoenablesItems_(False)
                        _populate(sub_qt, sub_ns)
                        item.setSubmenu_(sub_ns)
                        self._ns_submenus.append(sub_ns)
                    else:
                        if action.isEnabled():
                            tag = len(self._native_callbacks) + 1
                            fn = action.trigger
                            self._native_callbacks[tag] = lambda _fn=fn: _safe_trigger(_fn)
                            item.setTag_(tag)
                            item.setTarget_(self._ns_bridge)
                            item.setAction_('handleDockMenuAction:')
                        else:
                            item.setEnabled_(False)
                        if action.isCheckable() and action.isChecked():
                            item.setState_(on_state)
                    ns_menu.addItem_(item)

            _populate(self.menu, self._ns_menu)
        except Exception as error:
            logger.debug(f'Could not sync native AppKit Dock menu: {error}')

    def dispose(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        ns_menu = self._ns_menu
        self._ns_menu = None
        if ns_menu is not None:
            try:
                ns_menu.setDelegate_(None)
            except Exception:
                pass
            try:
                import AppKit

                ns_app = AppKit.NSApplication.sharedApplication()
                delegate = ns_app.delegate() if ns_app is not None else None
                if (
                    delegate is not None
                    and delegate.respondsToSelector_('setDockMenu:')
                    and delegate.respondsToSelector_('dockMenu')
                    and delegate.dockMenu() is ns_menu
                ):
                    delegate.setDockMenu_(None)
            except Exception:
                pass
        if self._ns_bridge is not None:
            try:
                self._ns_bridge._ctrl = None
            except Exception:
                pass
        self._ns_bridge = None
        self._ns_submenus.clear()
        self._native_callbacks.clear()

    def _connect_events(self):
        from ok.core.events import communicate
        for sig_name in ('task', 'task_done', 'executor_paused', 'task_list_updated'):
            sig = getattr(communicate, sig_name, None)
            if sig is not None and hasattr(sig, 'connect'):
                sig.connect(self._on_event)

    def _on_event(self, *_args):
        if self._disposed or not shiboken6.isValid(self):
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
        if self._rebuilding or self._disposed:
            return
        if not shiboken6.isValid(self.main_window) or not shiboken6.isValid(self.menu):
            return
        self._rebuilding = True
        try:
            self._rebuild_inner()
            self._sync_native_dock_menu()
        finally:
            self._rebuilding = False

    def _rebuild_inner(self) -> None:
        self.menu.clear()
        self._submenus.clear()

        locale_name = get_ui_locale_name()
        s = _tray_strings(locale_name)
        executor = self._executor()
        on_demand_tasks = collect_on_demand_tasks(executor, self._task_manager())
        working, queued = get_working_and_queued_tasks(executor, on_demand_tasks)

        # Working task section (no app-name header; macOS Dock already identifies OK-WW)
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

        # Show Window & Check Permissions
        # (macOS Dock automatically appends Options / Show All Windows / Hide / Quit.)
        show_action = self.menu.addAction(s['show_window'])
        show_action.triggered.connect(self._show_main_window)

        perm_action = self.menu.addAction(s['check_permissions'])
        perm_action.triggered.connect(self._open_permissions_dialog)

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
    """Attach ``MacOSTrayMenuController`` as the macOS Dock menu and hide any menu bar tray icon."""
    if main_window is None:
        return None
    return MacOSTrayMenuController(main_window)


install_macos_dock_menu = install_macos_tray_menu
