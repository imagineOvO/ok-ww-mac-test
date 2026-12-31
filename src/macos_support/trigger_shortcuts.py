"""Global macOS shortcuts (Control+Option+Command+1..0) to start/stop On-Demand Tasks."""

from PySide6.QtCore import QObject, Qt, Signal
import shiboken6

from ok.util.logger import Logger
from src.macos_support.notifications import _locale_bucket, get_ui_locale_name

logger = Logger.get_logger(__name__)

TRIGGER_SHORTCUT_MODIFIERS = ('control', 'option', 'command')

# (slot_index, shortcut_name, badge, mac_ansi_keycode)
# Note macOS ANSI keycode order swaps 5 (0x17) and 6 (0x16), and 9 (0x19) / 0 (0x1D).
TRIGGER_SHORTCUT_SLOTS: tuple[tuple[int, str, str, int], ...] = (
    (0, 'on_demand_task_1', '⌃⌥⌘1', 0x12),
    (1, 'on_demand_task_2', '⌃⌥⌘2', 0x13),
    (2, 'on_demand_task_3', '⌃⌥⌘3', 0x14),
    (3, 'on_demand_task_4', '⌃⌥⌘4', 0x15),
    (4, 'on_demand_task_5', '⌃⌥⌘5', 0x17),
    (5, 'on_demand_task_6', '⌃⌥⌘6', 0x16),
    (6, 'on_demand_task_7', '⌃⌥⌘7', 0x1A),
    (7, 'on_demand_task_8', '⌃⌥⌘8', 0x1C),
    (8, 'on_demand_task_9', '⌃⌥⌘9', 0x19),
    (9, 'on_demand_task_10', '⌃⌥⌘0', 0x1D),
)
ON_DEMAND_SHORTCUT_SLOTS = TRIGGER_SHORTCUT_SLOTS

_ON_DEMAND_ACTION_STRINGS = {
    'zh_TW': {'started': '已開始', 'resumed': '已繼續', 'stopped': '已停止'},
    'zh_CN': {'started': '已开始', 'resumed': '已继续', 'stopped': '已停止'},
    'en': {'started': 'Started', 'resumed': 'Resumed', 'stopped': 'Stopped'},
    'es': {'started': 'Iniciada', 'resumed': 'Reanudada', 'stopped': 'Detenida'},
    'ja': {'started': '開始しました', 'resumed': '再開しました', 'stopped': '停止しました'},
    'ko': {'started': '시작됨', 'resumed': '재개됨', 'stopped': '중지됨'},
}


def trigger_shortcut_badge(slot_index: int) -> str:
    """Return the shortcut badge (``⌃⌥⌘1``..``⌃⌥⌘0``) for a 0-based on-demand task slot."""
    if 0 <= int(slot_index) < len(TRIGGER_SHORTCUT_SLOTS):
        return TRIGGER_SHORTCUT_SLOTS[int(slot_index)][2]
    return ''


on_demand_shortcut_badge = trigger_shortcut_badge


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


def format_on_demand_shortcut_notification(
    task_name: str,
    badge: str,
    action: str,
    locale_name: str = 'en_US',
) -> tuple[str, str]:
    """Build ``(title, body)`` for a local macOS Notification Center on-demand task alert."""
    bucket = _locale_bucket(locale_name)
    name = str(task_name or 'Task')
    title = f'{name}（{badge}）' if bucket in ('zh_TW', 'zh_CN', 'ja') else f'{name} ({badge})'
    strings = _ON_DEMAND_ACTION_STRINGS[bucket]
    body = strings.get(action, strings['started'])
    return title, body


def format_trigger_toggle_notification(
    task_name: str,
    badge: str,
    enabled: bool,
    locale_name: str = 'en_US',
) -> tuple[str, str]:
    """Compatibility wrapper mapping boolean toggle state to on-demand notification."""
    return format_on_demand_shortcut_notification(
        task_name,
        badge,
        'started' if enabled else 'stopped',
        locale_name,
    )


def _is_on_demand_task_active(task) -> bool:
    try:
        from ok.ui.qt.tasks.tasks_page import task_active
        return bool(task_active(task))
    except Exception:
        return bool(getattr(task, 'enabled', False) is True and getattr(task, 'paused', False) is not True)


def _needs_first_run_alert(task) -> bool:
    alert = getattr(task, 'first_run_alert', None)
    if not alert:
        return False
    cfg = getattr(task, 'config', None) or {}
    return not bool(cfg.get('_first_run_alert'))


def _show_main_window_for_alert(main_window) -> None:
    if main_window is None:
        return
    try:
        is_min = getattr(main_window, 'isMinimized', None)
        if callable(is_min) and is_min() is True and callable(getattr(main_window, 'showNormal', None)):
            main_window.showNormal()
    except Exception:
        pass
    if callable(getattr(main_window, 'show', None)):
        try:
            main_window.show()
        except Exception:
            pass
    bring = getattr(main_window, 'bring_to_front', None)
    if callable(bring):
        try:
            bring()
            return
        except Exception:
            pass
    for attr in ('raise_', 'activateWindow'):
        fn = getattr(main_window, attr, None)
        if callable(fn):
            try:
                fn()
            except Exception:
                pass


def _start_on_demand_task(task, main_window, start_controller=None) -> bool:
    had_unacked_alert = _needs_first_run_alert(task)
    if had_unacked_alert:
        _show_main_window_for_alert(main_window)
    try:
        from ok.ui.qt.tasks.tasks_page import start_task
        start_task(task, main_window)
        if had_unacked_alert and _needs_first_run_alert(task):
            return False
        return True
    except Exception:
        pass
    if getattr(task, 'enabled', False) is True and getattr(task, 'paused', False) is True:
        unpause = getattr(task, 'unpause', None)
        if callable(unpause):
            unpause()
            return True
    start_fn = getattr(start_controller, 'start', None)
    if callable(start_fn):
        start_fn(task)
        return True
    return False


def _stop_on_demand_task(task) -> None:
    try:
        from ok.ui.qt.tasks.tasks_page import stop_task
        stop_task(task)
        return
    except Exception:
        pass
    disable = getattr(task, 'disable', None)
    if callable(disable):
        disable()
    unpause = getattr(task, 'unpause', None)
    if callable(unpause):
        unpause()


def _notify_shortcut_action(main_window, notif_mgr, title: str, body: str, action: str) -> None:
    if notif_mgr is not None and callable(getattr(notif_mgr, 'notify_system', None)):
        try:
            notif_mgr.notify_system(title, body, error=False, tray=True)
        except Exception as error:
            logger.debug(f'On-demand shortcut notification failed: {error}')
    else:
        try:
            from src.macos_support.notifications import MacOSSystemNotifier
            MacOSSystemNotifier(app_name='OK-WW').show(title, body, error=False)
        except Exception as error:
            logger.debug(f'On-demand shortcut fallback notification failed: {error}')

    try:
        from PySide6.QtWidgets import QWidget
        if isinstance(main_window, QWidget) and main_window.isVisible():
            from ok.ui.qt.kit.feedback import show_toast
            tone = 'warning' if action == 'stopped' else 'success'
            show_toast(main_window.window(), body, title, tone, duration=4000)
    except Exception as error:
        logger.debug(f'On-demand shortcut toast failed: {error}')


class MacOSTriggerShortcutsController(QObject):
    """Registers and handles global ``⌃⌥⌘1..0`` shortcuts for visible On-Demand Tasks."""

    _slot_requested = Signal(int)

    def __init__(self, main_window):
        super().__init__(None)
        self.main_window = main_window
        self._disposed = False
        self._registered_names: list[str] = []
        self._slot_requested.connect(self.toggle_slot, Qt.ConnectionType.QueuedConnection)
        self._register_all()

    def _register_all(self) -> None:
        from src.macos_support import register_macos_shortcut

        for slot_index, name, _badge, keycode in TRIGGER_SHORTCUT_SLOTS:
            register_macos_shortcut(
                name,
                keycode,
                TRIGGER_SHORTCUT_MODIFIERS,
                lambda idx=slot_index: self._on_hotkey_fired(idx),
            )
            self._registered_names.append(name)

    def _on_hotkey_fired(self, slot_index: int) -> None:
        if self._disposed:
            return
        try:
            if not shiboken6.isValid(self):
                return
        except TypeError:
            pass
        self._slot_requested.emit(int(slot_index))

    def _resolve_deps(self):
        try:
            from ok import og
        except Exception:
            og = None

        mw = self.main_window
        executor = getattr(mw, 'executor', None) if mw is not None else None
        if executor is None and og is not None:
            executor = getattr(og, 'executor', None)

        task_manager = getattr(og, 'task_manager', None) if og is not None else None
        device_manager = getattr(og, 'device_manager', None) if og is not None else None

        app_obj = getattr(mw, 'app', None) if mw is not None else None
        if app_obj is None and og is not None:
            app_obj = getattr(og, 'app', None)

        start_controller = getattr(app_obj, 'start_controller', None) if app_obj is not None else None
        notification_manager = getattr(mw, 'notification_manager', None) if mw is not None else None
        if notification_manager is None and app_obj is not None:
            notification_manager = getattr(app_obj, 'notification_manager', None)
        return executor, task_manager, device_manager, start_controller, notification_manager

    def toggle_slot(self, slot_index: int) -> bool:
        """Start, resume, or stop the visible On-Demand Task at ``slot_index`` (0..9)."""
        idx = int(slot_index)
        if self._disposed or not (0 <= idx < len(TRIGGER_SHORTCUT_SLOTS)):
            return False

        executor, task_manager, _device_manager, start_controller, notif_mgr = self._resolve_deps()
        tasks = collect_on_demand_tasks(executor, task_manager)
        if idx >= len(tasks):
            logger.debug(f'On-demand shortcut slot {idx + 1} has no task (total={len(tasks)})')
            return False

        task = tasks[idx]
        if _is_on_demand_task_active(task):
            _stop_on_demand_task(task)
            action = 'stopped'
        else:
            was_paused = bool(getattr(task, 'enabled', False) is True and getattr(task, 'paused', False) is True)
            started = _start_on_demand_task(task, self.main_window, start_controller=start_controller)
            if not started:
                return False
            action = 'resumed' if was_paused else 'started'

        from src.macos_support.tray_menu import task_display_label

        task_label = task_display_label(task)
        badge = TRIGGER_SHORTCUT_SLOTS[idx][2]
        logger.info(f'On-demand shortcut {badge} {action} {task_label}')

        title, body = format_on_demand_shortcut_notification(
            task_label, badge, action, get_ui_locale_name(),
        )
        _notify_shortcut_action(self.main_window, notif_mgr, title, body, action)
        return True

    def dispose(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        from src.macos_support import unregister_macos_shortcut

        for name in list(self._registered_names):
            try:
                unregister_macos_shortcut(name)
            except Exception:
                pass
        self._registered_names.clear()


def install_macos_trigger_shortcuts(main_window) -> MacOSTriggerShortcutsController | None:
    """Create and attach the global macOS On-Demand Task shortcut controller."""
    if main_window is None:
        return None
    try:
        return MacOSTriggerShortcutsController(main_window)
    except Exception as error:
        logger.debug(f'Could not install macOS on-demand shortcuts: {error}')
        return None
