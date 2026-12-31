"""macOS foreground Quartz CGEvent interaction backend for ok-script."""

import time

import Quartz

from ok.device.capture_methods.base import BaseCaptureMethod
from ok.device.interaction_methods.base import BaseInteraction
from ok.device.interaction_methods.drag import perform_drag
from ok.util.logger import Logger

logger = Logger.get_logger(__name__)

# macOS virtual keycodes (Carbon HIToolbox Events.h)
MAC_VK_MAP = {
    'a': 0x00, 's': 0x01, 'd': 0x02, 'f': 0x03, 'h': 0x04, 'g': 0x05,
    'z': 0x06, 'x': 0x07, 'c': 0x08, 'v': 0x09, 'b': 0x0B, 'q': 0x0C,
    'w': 0x0D, 'e': 0x0E, 'r': 0x0F, 'y': 0x10, 't': 0x11,
    '1': 0x12, '2': 0x13, '3': 0x14, '4': 0x15, '6': 0x16, '5': 0x17,
    '=': 0x18, '9': 0x19, '7': 0x1A, '-': 0x1B, '8': 0x1C, '0': 0x1D,
    ']': 0x1E, 'o': 0x1F, 'u': 0x20, '[': 0x21, 'i': 0x22, 'p': 0x23,
    'enter': 0x24, 'return': 0x24,
    'l': 0x25, 'j': 0x26, "'": 0x27, 'k': 0x28, ';': 0x29, '\\': 0x2A,
    ',': 0x2B, '/': 0x2C, 'n': 0x2D, 'm': 0x2E, '.': 0x2F,
    'tab': 0x30, 'space': 0x31, '`': 0x32,
    'backspace': 0x33, 'esc': 0x35, 'escape': 0x35,
    'rcmd': 0x36, 'cmd_r': 0x36,
    'cmd': 0x37, 'lcmd': 0x37, 'cmd_l': 0x37, 'command': 0x37,
    'win': 0x37, 'windows': 0x37, 'meta': 0x37,
    'shift': 0x38, 'lshift': 0x38, 'shift_l': 0x38,
    'capslock': 0x39, 'caps_lock': 0x39,
    'alt': 0x3A, 'lalt': 0x3A, 'alt_l': 0x3A, 'option': 0x3A,
    'ctrl': 0x3B, 'lctrl': 0x3B, 'ctrl_l': 0x3B, 'control': 0x3B, 'lcontrol': 0x3B,
    'rshift': 0x3C, 'shift_r': 0x3C,
    'ralt': 0x3D, 'alt_r': 0x3D, 'alt_gr': 0x3D, 'roption': 0x3D,
    'rctrl': 0x3E, 'ctrl_r': 0x3E, 'rcontrol': 0x3E,
    'f1': 0x7A, 'f2': 0x78, 'f3': 0x63, 'f4': 0x76, 'f5': 0x60, 'f6': 0x61,
    'f7': 0x62, 'f8': 0x64, 'f9': 0x65, 'f10': 0x6D, 'f11': 0x67, 'f12': 0x6F,
    'delete': 0x75, 'home': 0x73, 'end': 0x77,
    'pageup': 0x74, 'page_up': 0x74, 'pagedown': 0x79, 'page_down': 0x79,
    'left': 0x7B, 'right': 0x7C, 'down': 0x7D, 'up': 0x7E,
    'num0': 0x52, 'num1': 0x53, 'num2': 0x54, 'num3': 0x55, 'num4': 0x56,
    'num5': 0x57, 'num6': 0x58, 'num7': 0x59, 'num8': 0x5B, 'num9': 0x5C,
}

MODIFIER_FLAG_MAP = {
    'shift': Quartz.kCGEventFlagMaskShift,
    'lshift': Quartz.kCGEventFlagMaskShift,
    'rshift': Quartz.kCGEventFlagMaskShift,
    'shift_l': Quartz.kCGEventFlagMaskShift,
    'shift_r': Quartz.kCGEventFlagMaskShift,
    'alt': Quartz.kCGEventFlagMaskAlternate,
    'lalt': Quartz.kCGEventFlagMaskAlternate,
    'ralt': Quartz.kCGEventFlagMaskAlternate,
    'alt_l': Quartz.kCGEventFlagMaskAlternate,
    'alt_r': Quartz.kCGEventFlagMaskAlternate,
    'alt_gr': Quartz.kCGEventFlagMaskAlternate,
    'option': Quartz.kCGEventFlagMaskAlternate,
    'roption': Quartz.kCGEventFlagMaskAlternate,
    'ctrl': Quartz.kCGEventFlagMaskControl,
    'lctrl': Quartz.kCGEventFlagMaskControl,
    'rctrl': Quartz.kCGEventFlagMaskControl,
    'ctrl_l': Quartz.kCGEventFlagMaskControl,
    'ctrl_r': Quartz.kCGEventFlagMaskControl,
    'control': Quartz.kCGEventFlagMaskControl,
    'lcontrol': Quartz.kCGEventFlagMaskControl,
    'rcontrol': Quartz.kCGEventFlagMaskControl,
    'cmd': Quartz.kCGEventFlagMaskCommand,
    'lcmd': Quartz.kCGEventFlagMaskCommand,
    'rcmd': Quartz.kCGEventFlagMaskCommand,
    'cmd_l': Quartz.kCGEventFlagMaskCommand,
    'cmd_r': Quartz.kCGEventFlagMaskCommand,
    'command': Quartz.kCGEventFlagMaskCommand,
    'win': Quartz.kCGEventFlagMaskCommand,
    'windows': Quartz.kCGEventFlagMaskCommand,
    'meta': Quartz.kCGEventFlagMaskCommand,
}

_MOUSE_BUTTON_SPECS = {
    'left': (Quartz.kCGMouseButtonLeft, Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp, Quartz.kCGEventLeftMouseDragged),
    'right': (Quartz.kCGMouseButtonRight, Quartz.kCGEventRightMouseDown, Quartz.kCGEventRightMouseUp, Quartz.kCGEventRightMouseDragged),
    'middle': (Quartz.kCGMouseButtonCenter, Quartz.kCGEventOtherMouseDown, Quartz.kCGEventOtherMouseUp, Quartz.kCGEventOtherMouseDragged),
    'mouse4': (3, Quartz.kCGEventOtherMouseDown, Quartz.kCGEventOtherMouseUp, Quartz.kCGEventOtherMouseDragged),
    'xbutton1': (3, Quartz.kCGEventOtherMouseDown, Quartz.kCGEventOtherMouseUp, Quartz.kCGEventOtherMouseDragged),
    'mouse5': (4, Quartz.kCGEventOtherMouseDown, Quartz.kCGEventOtherMouseUp, Quartz.kCGEventOtherMouseDragged),
    'xbutton2': (4, Quartz.kCGEventOtherMouseDown, Quartz.kCGEventOtherMouseUp, Quartz.kCGEventOtherMouseDragged),
}


_MOUSE_CLICK_EVENT_TYPES = {
    Quartz.kCGEventLeftMouseDown,
    Quartz.kCGEventLeftMouseUp,
    Quartz.kCGEventRightMouseDown,
    Quartz.kCGEventRightMouseUp,
    Quartz.kCGEventOtherMouseDown,
    Quartz.kCGEventOtherMouseUp,
}


def resolve_mac_keycode(key):
    if isinstance(key, int):
        return key
    key_norm = str(key).strip().lower()
    return MAC_VK_MAP.get(key_norm)


class QuartzInteraction(BaseInteraction):
    """Foreground macOS input backend powered by Quartz CGEvent."""

    BRING_TO_FRONT_COOLDOWN = 0.8

    def __init__(self, capture: BaseCaptureMethod, hwnd_window, keep_on_top=True):
        super().__init__(capture)
        self.hwnd_window = hwnd_window
        self.keep_on_top = bool(keep_on_top)
        self.check_clickable = True
        self._last_bring_to_front = -self.BRING_TO_FRONT_COOLDOWN
        self._last_activated_at = 0.0
        self._held_flags = 0
        self._held_keys = set()
        self._held_buttons = set()
        self._mouse_event_number = 0
        self._logged_first_input = False
        self._event_source = self._create_event_source()

    @staticmethod
    def _create_event_source():
        try:
            Quartz.CGAssociateMouseAndMouseCursorPosition(True)
            source = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStateHIDSystemState)
            if source is not None:
                Quartz.CGEventSourceSetLocalEventsSuppressionInterval(source, 0.0)
            if hasattr(Quartz, 'CGSetLocalEventsSuppressionInterval'):
                Quartz.CGSetLocalEventsSuppressionInterval(0.0)
            return source
        except Exception:
            return None

    def _next_mouse_event_number(self):
        self._mouse_event_number += 1
        return self._mouse_event_number

    def should_capture(self):
        return True

    def _ensure_on_top(self):
        if self.hwnd_window is None:
            return False
        if self.hwnd_window.is_foreground():
            return True
        if not getattr(self.hwnd_window, 'exists', True):
            return False
        if not self.keep_on_top:
            return False
        now = time.monotonic()
        if now - self._last_bring_to_front >= self.BRING_TO_FRONT_COOLDOWN:
            self._last_bring_to_front = now
            self.hwnd_window.bring_to_front()
            deadline = time.monotonic() + 0.8
            while time.monotonic() < deadline:
                if self.hwnd_window.is_foreground():
                    self._last_activated_at = time.monotonic()
                    time.sleep(0.12)
                    return True
                time.sleep(0.02)
            from src.macos_support.permissions import has_accessibility_permission
            if not has_accessibility_permission(prompt=False):
                logger.warning(
                    'macOS Accessibility permission is not granted for this process; '
                    'cannot activate game window or deliver HID input reliably'
                )
            else:
                logger.warning(
                    f'Failed to bring game window to foreground '
                    f'(hwnd={getattr(self.hwnd_window, "hwnd", None)})'
                )
        return self.hwnd_window.is_foreground()

    def clickable(self):
        if not self.check_clickable:
            return True
        if self.hwnd_window is None:
            return True
        if self.hwnd_window.is_foreground():
            return True
        return self._ensure_on_top()

    @staticmethod
    def _current_cursor_point():
        event = Quartz.CGEventCreate(None)
        pt = Quartz.CGEventGetLocation(event)
        return float(pt.x), float(pt.y)

    def _client_bounds(self):
        hw = self.hwnd_window
        if hw is None:
            return None
        cx = getattr(hw, 'x', None)
        cy = getattr(hw, 'y', None)
        cw = getattr(hw, 'client_width', None)
        ch = getattr(hw, 'client_height', None)
        if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (cx, cy, cw, ch)):
            return None
        if cw <= 0 or ch <= 0:
            return None
        return float(cx), float(cy), float(cw), float(ch)

    def _cursor_in_client_bounds(self, cur_x: float, cur_y: float) -> bool:
        bounds = self._client_bounds()
        if bounds is None:
            return True
        cx, cy, cw, ch = bounds
        return cx <= cur_x < cx + cw and cy <= cur_y < cy + ch

    def _ensure_cursor_in_window(self):
        cur_x, cur_y = self._current_cursor_point()
        bounds = self._client_bounds()
        if bounds is not None:
            cx, cy, cw, ch = bounds
            if not (cx <= cur_x < cx + cw and cy <= cur_y < cy + ch):
                center_x = cx + cw * 0.5
                center_y = cy + ch * 0.5
                self._move_cursor_to(center_x, center_y)
                return center_x, center_y
        return cur_x, cur_y

    def _wait_activation_settle(self):
        if self._last_activated_at > 0.0:
            since_active = time.monotonic() - self._last_activated_at
            if 0.0 <= since_active < 0.15:
                time.sleep(min(0.12, 0.15 - since_active))

    def _post_event(self, event):
        if event is None:
            return
        Quartz.CGEventSetFlags(event, self._held_flags)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)

    def _post_mouse(self, event_type, x, y, button=Quartz.kCGMouseButtonLeft, click_state=None, event_number=None):
        event = Quartz.CGEventCreateMouseEvent(
            self._event_source, event_type, (float(x), float(y)), button
        )
        if event is not None:
            Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventButtonNumber, int(button))
            Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventSubtype, 0)
            if click_state is None and event_type in _MOUSE_CLICK_EVENT_TYPES:
                click_state = 1
            if click_state is not None:
                Quartz.CGEventSetIntegerValueField(
                    event, Quartz.kCGMouseEventClickState, int(click_state)
                )
            if event_number is not None:
                Quartz.CGEventSetIntegerValueField(
                    event, Quartz.kCGMouseEventNumber, int(event_number)
                )
        self._post_event(event)

    def _move_cursor_to(self, x, y):
        try:
            Quartz.CGAssociateMouseAndMouseCursorPosition(True)
        except Exception:
            pass
        warp = getattr(Quartz, 'CGWarpMouseCursorPosition', None)
        if callable(warp):
            try:
                warp((float(x), float(y)))
            except Exception:
                pass
        self._post_mouse(Quartz.kCGEventMouseMoved, x, y)

    def _post_key(self, key, is_down: bool):
        key_str = str(key).strip().lower()
        flag = MODIFIER_FLAG_MAP.get(key_str, 0)
        if is_down:
            self._held_flags |= flag
            self._held_keys.add(key_str)
        else:
            self._held_flags &= ~flag
            self._held_keys.discard(key_str)

        if key_str in ('mouse4', 'xbutton1', 'mouse5', 'xbutton2'):
            px, py = self._ensure_cursor_in_window() if is_down else self._current_cursor_point()
            btn, down_t, up_t, _ = _MOUSE_BUTTON_SPECS[key_str]
            self._post_mouse(down_t if is_down else up_t, px, py, btn)
            return

        vk = resolve_mac_keycode(key_str)
        if vk is None:
            logger.warning(f'Unknown macOS keycode for key: {key!r}')
            return
        event = Quartz.CGEventCreateKeyboardEvent(self._event_source, int(vk), bool(is_down))
        if event is not None:
            Quartz.CGEventSetFlags(event, self._held_flags)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
            if is_down and not self._logged_first_input:
                self._logged_first_input = True
                logger.info(f'QuartzInteraction first live HID key event: key={key_str!r} vk={vk}')

    def send_key(self, key, down_time=0.02):
        super().send_key(key, down_time=down_time)
        if not self.clickable():
            logger.error(f"can't send key {key}, game window not in foreground")
            return
        self._post_key(key, True)
        time.sleep(max(0.005, float(down_time)))
        self._post_key(key, False)

    def send_key_down(self, key):
        if not self.clickable():
            logger.error(f"can't key_down {key}, game window not in foreground")
            return
        self._post_key(key, True)

    def send_key_up(self, key):
        self._post_key(key, False)

    def move(self, x, y):
        if not self.clickable():
            return
        abs_x, abs_y = self.capture.get_abs_cords(x, y)
        self._move_cursor_to(abs_x, abs_y)

    def click(self, x=-1, y=-1, move_back=False, name=None, down_time=0.02, move=False, key="left"):
        super().click(x, y, name=name)
        if not self.clickable():
            logger.info("window in background, not clickable")
            return

        positioned = x != -1 and y != -1
        fast_click = (not positioned) or (not move and float(down_time) <= 0.02)
        if not fast_click:
            self._wait_activation_settle()

        prev_pos = self._current_cursor_point() if move_back else None
        if fast_click:
            if positioned:
                abs_x, abs_y = self.capture.get_abs_cords(x, y)
                try:
                    cur_x, cur_y = self._current_cursor_point()
                    if not self._cursor_in_client_bounds(cur_x, cur_y):
                        self._move_cursor_to(abs_x, abs_y)
                except Exception:
                    pass
            else:
                abs_x, abs_y = self._ensure_cursor_in_window()
            hold_time = max(0.005, float(down_time))
        else:
            abs_x, abs_y = self.capture.get_abs_cords(x, y)
            already_at_target = False
            if not move:
                try:
                    cur_x, cur_y = self._current_cursor_point()
                    already_at_target = abs(cur_x - abs_x) <= 3.0 and abs(cur_y - abs_y) <= 3.0
                except Exception:
                    already_at_target = False
            if move or not already_at_target:
                self._move_cursor_to(abs_x, abs_y)
                time.sleep(0.05)
                try:
                    cur_x, cur_y = self._current_cursor_point()
                    if abs(cur_x - abs_x) > 3.0 or abs(cur_y - abs_y) > 3.0:
                        self._move_cursor_to(abs_x, abs_y)
                        time.sleep(0.03)
                except Exception:
                    pass
            if not self.clickable():
                logger.info("window lost focus before mouse down, skipping click")
                return
            hold_time = max(0.05, float(down_time))

        if not self._logged_first_input:
            self._logged_first_input = True
            logger.info(f'QuartzInteraction first live HID click at screen=({abs_x}, {abs_y}) key={key}')

        btn, down_t, up_t, _ = _MOUSE_BUTTON_SPECS.get(str(key).lower(), _MOUSE_BUTTON_SPECS['left'])
        event_num = self._next_mouse_event_number()
        self._post_mouse(down_t, abs_x, abs_y, btn, click_state=1, event_number=event_num)
        time.sleep(hold_time)
        self._post_mouse(up_t, abs_x, abs_y, btn, click_state=1, event_number=event_num)

        if prev_pos is not None:
            self._move_cursor_to(prev_pos[0], prev_pos[1])

    def mouse_down(self, x=-1, y=-1, name=None, key="left"):
        if not self.clickable():
            return
        if x != -1 and y != -1:
            abs_x, abs_y = self.capture.get_abs_cords(x, y)
            self._move_cursor_to(abs_x, abs_y)
            time.sleep(0.015)
        else:
            abs_x, abs_y = self._ensure_cursor_in_window()
        key_l = str(key).lower()
        btn, down_t, _, _ = _MOUSE_BUTTON_SPECS.get(key_l, _MOUSE_BUTTON_SPECS['left'])
        self._held_buttons.add(key_l)
        self._post_mouse(down_t, abs_x, abs_y, btn)

    def mouse_up(self, key="left"):
        key_l = str(key).lower()
        self._held_buttons.discard(key_l)
        abs_x, abs_y = self._current_cursor_point()
        btn, _, up_t, _ = _MOUSE_BUTTON_SPECS.get(key_l, _MOUSE_BUTTON_SPECS['left'])
        self._post_mouse(up_t, abs_x, abs_y, btn)

    def swipe(self, x1, y1, x2, y2, duration, settle_time=0):
        if not self.clickable():
            return
        self._wait_activation_settle()
        btn, down_t, up_t, drag_t = _MOUSE_BUTTON_SPECS['left']
        event_num = self._next_mouse_event_number()

        def move_hover(px, py):
            ax, ay = self.capture.get_abs_cords(px, py)
            self._move_cursor_to(ax, ay)

        def move_held(px, py):
            ax, ay = self.capture.get_abs_cords(px, py)
            self._post_mouse(drag_t, ax, ay, btn, event_number=event_num)

        def down(px, py):
            ax, ay = self.capture.get_abs_cords(px, py)
            self._post_mouse(down_t, ax, ay, btn, click_state=1, event_number=event_num)

        def up(px, py):
            ax, ay = self.capture.get_abs_cords(px, py)
            self._post_mouse(up_t, ax, ay, btn, click_state=1, event_number=event_num)

        perform_drag(
            x1, y1, x2, y2, duration / 1000.0,
            settle_time=settle_time,
            move=move_hover,
            move_held=move_held,
            down=down,
            up=up,
        )

    def scroll(self, x, y, scroll_amount):
        if not self.clickable():
            return
        if x != -1 and y != -1:
            self.move(x, y)
            time.sleep(0.04)
        if scroll_amount == 0:
            return
        step = 3 if scroll_amount > 0 else -3
        for _ in range(abs(int(scroll_amount))):
            ev = Quartz.CGEventCreateScrollWheelEvent(
                self._event_source, Quartz.kCGScrollEventUnitLine, 1, step
            )
            self._post_event(ev)
            time.sleep(0.005)
        time.sleep(0.02)

    def input_text(self, text):
        if not self.clickable() or not text:
            return
        for ch in str(text):
            utf16_len = max(1, len(ch.encode('utf-16-le')) // 2)
            down = Quartz.CGEventCreateKeyboardEvent(self._event_source, 0, True)
            up = Quartz.CGEventCreateKeyboardEvent(self._event_source, 0, False)
            if down is not None:
                Quartz.CGEventSetFlags(down, 0)
                Quartz.CGEventKeyboardSetUnicodeString(down, utf16_len, ch)
                Quartz.CGEventPost(Quartz.kCGHIDEventTap, down)
            time.sleep(0.005)
            if up is not None:
                Quartz.CGEventSetFlags(up, 0)
                Quartz.CGEventKeyboardSetUnicodeString(up, utf16_len, ch)
                Quartz.CGEventPost(Quartz.kCGHIDEventTap, up)
            time.sleep(0.01)

    def on_run(self):
        self._held_flags = 0
        self._held_keys.clear()
        self._held_buttons.clear()
        if self.hwnd_window is not None:
            self._ensure_on_top()

    def on_destroy(self):
        for btn in list(self._held_buttons):
            try:
                self.mouse_up(btn)
            except Exception:
                pass
        for key in list(self._held_keys):
            try:
                self.send_key_up(key)
            except Exception:
                pass
        self._held_flags = 0
