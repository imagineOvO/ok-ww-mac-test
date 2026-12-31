"""Global macOS shortcuts (Control+Option+Command+1..0) to toggle Trigger Tasks."""

from PySide6.QtCore import QObject, Qt, Signal
import shiboken6

from ok.util.logger import Logger
from src.macos_support.notifications import _locale_bucket, get_ui_locale_name

logger = Logger.get_logger(__name__)

TRIGGER_SHORTCUT_MODIFIERS = ('control', 'option', 'command')

# (slot_index, shortcut_name, badge, mac_ansi_keycode)
# Note macOS ANSI keycode order swaps 5 (0x17) and 6 (0x16), and 9 (0x19) / 0 (0x1D).
TRIGGER_SHORTCUT_SLOTS: tuple[tuple[int, str, str, int], ...] = (
    (0, 'trigger_task_1', '⌃⌥⌘1', 0x12),
    (1, 'trigger_task_2', '⌃⌥⌘2', 0x13),
    (2, 'trigger_task_3', '⌃⌥⌘3', 0x14),
    (3, 'trigger_task_4', '⌃⌥⌘4', 0x15),
    (4, 'trigger_task_5', '⌃⌥⌘5', 0x17),
    (5, 'trigger_task_6', '⌃⌥⌘6', 0x16),
    (6, 'trigger_task_7', '⌃⌥⌘7', 0x1A),
    (7, 'trigger_task_8', '⌃⌥⌘8', 0x1C),
    (8, 'trigger_task_9', '⌃⌥⌘9', 0x19),
    (9, 'trigger_task_10', '⌃⌥⌘0', 0x1D),
)


def trigger_shortcut_badge(slot_index: int) -> str:
    """Return the shortcut badge (``⌃⌥⌘1``..``⌃⌥⌘0``) for a 0-based trigger slot."""
    if 0 <= int(slot_index) < len(TRIGGER_SHORTCUT_SLOTS):
        return TRIGGER_SHORTCUT_SLOTS[int(slot_index)][2]
    return ''


def collect_trigger_tasks(executor, task_manager=None) -> list:
    """Return visible trigger tasks in display order."""
    if executor is None:
        return []
    try:
        from ok.ui.qt.tasks.tasks_page import visible_tasks
        _onetime, triggers = visible_tasks(executor, task_manager)
        return list(triggers)
    except Exception:
        return [
            t for t in (getattr(executor, 'trigger_tasks', None) or ())
            if getattr(t, 'visible', True)
        ]


def should_auto_unpause_on_trigger(enabling: bool, executor_paused: bool, game_connected: bool) -> bool:
    """Unpause the executor when enabling a trigger task while paused and connected to the game."""
    return bool(enabling and executor_paused and game_connected)


def format_trigger_toggle_notification(
    task_name: str,
    badge: str,
    enabled: bool,
    locale_name: str = 'en_US',
) -> tuple[str, str]:
    """Build ``(title, body)`` for a local macOS Notification Center toggle alert."""
    bucket = _locale_bucket(locale_name)
    name = str(task_name or 'Task')
    if bucket == 'zh_TW':
        return f'{name}（{badge}）', ('已開啟' if enabled else '已關閉')
    if bucket == 'zh_CN':
        return f'{name}（{badge}）', ('已开启' if enabled else '已关闭')
    if bucket == 'ja':
        return f'{name}（{badge}）', ('有効' if enabled else '無効')
    if bucket == 'ko':
        return f'{name} ({badge})', ('켜짐' if enabled else '꺼짐')
    if bucket == 'es':
        return f'{name} ({badge})', ('Activada' if enabled else 'Desactivada')
    return f'{name} ({badge})', ('Enabled' if enabled else 'Disabled')


def _set_trigger_state(task, enabled: bool) -> None:
    try:
        from ok.ui.qt.tasks.tasks_page import set_trigger_enabled
        set_trigger_enabled(task, bool(enabled))
        return
    except Exception:
        pass
    fn = getattr(task, 'enable' if enabled else 'disable', None)
    if callable(fn):
        fn()


class MacOSTriggerShortcutsController(QObject):
    """Registers and handles global ``⌃⌥⌘1..0`` shortcuts for visible Trigger Tasks."""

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
        notification_manager = getattr(app_obj, 'notification_manager', None) if app_obj is not None else None
        return executor, task_manager, device_manager, start_controller, notification_manager

    def toggle_slot(self, slot_index: int) -> bool:
        """Toggle the visible Trigger Task at ``slot_index`` (0..9)."""
        idx = int(slot_index)
        if self._disposed or not (0 <= idx < len(TRIGGER_SHORTCUT_SLOTS)):
            return False

        executor, task_manager, device_manager, start_controller, notif_mgr = self._resolve_deps()
        tasks = collect_trigger_tasks(executor, task_manager)
        if idx >= len(tasks):
            logger.debug(f'Trigger shortcut slot {idx + 1} has no task (total={len(tasks)})')
            return False

        task = tasks[idx]
        new_enabled = not bool(getattr(task, 'enabled', False))
        _set_trigger_state(task, new_enabled)

        dev = device_manager.get_preferred_device() if device_manager is not None else None
        connected = bool(dev and dev.get('connected'))
        paused = bool(getattr(executor, 'paused', True)) if executor is not None else True
        if should_auto_unpause_on_trigger(new_enabled, paused, connected):
            start_fn = getattr(start_controller, 'start', None)
            if callable(start_fn):
                start_fn()

        from src.macos_support.tray_menu import task_display_label

        task_label = task_display_label(task)
        badge = TRIGGER_SHORTCUT_SLOTS[idx][2]
        logger.info(f'Trigger shortcut {badge} toggled {task_label}: {"ON" if new_enabled else "OFF"}')

        if notif_mgr is not None and callable(getattr(notif_mgr, 'notify_system', None)):
            title, body = format_trigger_toggle_notification(
                task_label, badge, new_enabled, get_ui_locale_name(),
            )
            try:
                notif_mgr.notify_system(title, body, error=False, tray=True)
            except Exception as error:
                logger.debug(f'Trigger shortcut notification failed: {error}')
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
    """Create and attach the global macOS Trigger Task shortcut controller."""
    if main_window is None:
        return None
    try:
        return MacOSTriggerShortcutsController(main_window)
    except Exception as error:
        logger.debug(f'Could not install macOS trigger shortcuts: {error}')
        return None
