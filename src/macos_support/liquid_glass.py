"""macOS AppKit window styling bridge and opaque Apple HIG theme/QSS engine."""

import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
import shiboken6

from ok.util.logger import Logger

logger = Logger.get_logger(__name__)

MACOS_BUTTON_BLUE = "#004C99"
MACOS_BUTTON_BLUE_HOVER_LIGHT = "#003B7A"
MACOS_BUTTON_BLUE_HOVER_DARK = "#0A5BB0"
MACOS_BUTTON_BLUE_PRESSED = "#002D5C"
APPLE_DEFAULT_ACCENT = MACOS_BUTTON_BLUE

MACOS_LIGHT_TOKENS = {
    "window": "#F5F5F7",
    "sidebar": "#ECECF0",
    "surface": "#FFFFFF",
    "surface_alt": "#FAFAFC",
    "control": "#FFFFFF",
    "control_hover": "#EAEAEF",
    "control_pressed": "#E0E0E6",
    "border": "#DCDCE2",
    "border_strong": "#C8C8D0",
    "separator": "#E5E5EA",
    "text": "#1D1D1F",
    "text_secondary": "#636366",
    "text_tertiary": "#8E8E93",
    "text_disabled": "#AEAEB2",
    "switch_off": "#C7C7CC",
    "scrim": "rgba(0, 0, 0, 80)",
    "shadow": "#000000",
    "success": "#1B873F",
    "warning": "#B86B00",
    "danger": "#D70015",
}

MACOS_DARK_TOKENS = {
    "window": "#1C1C1E",
    "sidebar": "#161618",
    "surface": "#2C2C2E",
    "surface_alt": "#323236",
    "control": "#3A3A3C",
    "control_hover": "#48484A",
    "control_pressed": "#2C2C2E",
    "border": "#3A3A3D",
    "border_strong": "#4E4E52",
    "separator": "#38383A",
    "text": "#F5F5F7",
    "text_secondary": "#AEAEB2",
    "text_tertiary": "#8E8E93",
    "text_disabled": "#636366",
    "switch_off": "#48484A",
    "scrim": "rgba(0, 0, 0, 140)",
    "shadow": "#000000",
    "success": "#30D158",
    "warning": "#FF9F0A",
    "danger": "#FF453A",
}


def supports_ns_glass_effect() -> bool:
    """Glass/vibrancy backdrops are disabled on macOS in favor of opaque system default."""
    return False


def is_reduced_transparency_enabled() -> bool:
    """Return True when the user enabled Reduce Transparency in Accessibility settings."""
    if sys.platform != "darwin":
        return False
    try:
        import AppKit
        ws = AppKit.NSWorkspace.sharedWorkspace()
        if ws is None:
            return False
        if hasattr(ws, "accessibilityDisplayShouldReduceTransparency"):
            return bool(ws.accessibilityDisplayShouldReduceTransparency())
        return False
    except Exception:
        return False


def is_reduced_motion_enabled() -> bool:
    """Return True when the user enabled Reduce Motion in Accessibility settings."""
    if sys.platform != "darwin":
        return False
    try:
        import AppKit
        ws = AppKit.NSWorkspace.sharedWorkspace()
        if ws is None:
            return False
        if hasattr(ws, "accessibilityDisplayShouldReduceMotion"):
            return bool(ws.accessibilityDisplayShouldReduceMotion())
        return False
    except Exception:
        return False


def get_macos_system_accent_color(dark: bool | None = None) -> QColor:
    """Return the pure darker blue accent color used for macOS buttons and highlights."""
    del dark
    return QColor(MACOS_BUTTON_BLUE)


def _rgba_css(r: int, g: int, b: int, a: float) -> str:
    return f"rgba({r}, {g}, {b}, {round(max(0.0, min(1.0, a)) * 255)})"


def build_macos_liquid_glass_qss(manager) -> str:
    """Build the opaque Apple macOS HIG QSS overlay with pure darker blue buttons."""
    dark = bool(manager.is_dark())
    btn_blue = MACOS_BUTTON_BLUE
    btn_blue_hover = MACOS_BUTTON_BLUE_HOVER_DARK if dark else MACOS_BUTTON_BLUE_HOVER_LIGHT
    btn_blue_pressed = MACOS_BUTTON_BLUE_PRESSED

    if dark:
        card_bg = "#2C2C2E"
        card_inset_bg = "#323236"
        card_border = "#3E3E42"
        ctrl_bg = "#3A3A3C"
        ctrl_hover = "#48484A"
        ctrl_pressed = "#2C2C2E"
        ctrl_border = "#545458"
        strip_bg = "#252528"
        strip_border = "#3E3E42"
        pill_bg = "#323236"
        pill_hover = "#3E3E42"
        pill_border = "#48484A"
        input_bg = "#323236"
        titlebar_bg = "#161618"
        runbar_bg = "#161618"
        runbar_border = "#2E2E30"
        sidebar_bg = "#161618"
        sidebar_border = "#2E2E30"
        root_bg = "#1C1C1E"
        floating_bg = "#2C2C2E"
        floating_border = "#48484A"
        scroll_handle = _rgba_css(255, 255, 255, 0.28)
        scroll_hover = _rgba_css(255, 255, 255, 0.45)
        chip_bg = _rgba_css(255, 255, 255, 0.10)
        chip_border = _rgba_css(255, 255, 255, 0.16)
        tonal_bg = "#1B2E47"
        tonal_hover = "#233B5C"
        tonal_border = "#2E4E7A"
        row_hover = _rgba_css(255, 255, 255, 0.08)
        row_sel = "#1C314D"
        row_sel_border = "#2F5485"
        badge_fg = "#6BA8E5"
        text_primary = "#F5F5F7"
        text_secondary = "#AEAEB2"
    else:
        card_bg = "#FFFFFF"
        card_inset_bg = "#FAFAFC"
        card_border = "#E2E2E7"
        ctrl_bg = "#FFFFFF"
        ctrl_hover = "#F0F0F5"
        ctrl_pressed = "#E4E4EA"
        ctrl_border = "#CECED6"
        strip_bg = "#EAEAEE"
        strip_border = "#DFDFE5"
        pill_bg = "#FFFFFF"
        pill_hover = "#F2F2F7"
        pill_border = "#DCDCE2"
        input_bg = "#FFFFFF"
        titlebar_bg = "#ECECF0"
        runbar_bg = "#ECECF0"
        runbar_border = "#E2E2E7"
        sidebar_bg = "#ECECF0"
        sidebar_border = "#E2E2E7"
        root_bg = "#F5F5F7"
        floating_bg = "#FFFFFF"
        floating_border = "#DCDCE2"
        scroll_handle = _rgba_css(0, 0, 0, 0.22)
        scroll_hover = _rgba_css(0, 0, 0, 0.38)
        chip_bg = _rgba_css(0, 0, 0, 0.05)
        chip_border = _rgba_css(0, 0, 0, 0.08)
        tonal_bg = "#DCE8F6"
        tonal_hover = "#C9DDF3"
        tonal_border = "#96B8E0"
        row_hover = _rgba_css(0, 0, 0, 0.04)
        row_sel = "#E1ECF8"
        row_sel_border = "#9ABAE0"
        badge_fg = btn_blue
        text_primary = "#1D1D1F"
        text_secondary = "#636366"

    return f"""
/* === Apple macOS Opaque System Default Layer === */
QWidget#kitRoot, KitWindow {{
    background: {root_bg};
}}
QWidget#kitTitleBar {{
    background: {titlebar_bg};
    border-bottom: 0;
}}
RunBar {{
    background: {runbar_bg};
    border: 0;
    border-bottom: 1px solid {runbar_border};
}}
QWidget#kitSidebar {{
    background: {sidebar_bg};
    border-right: 1px solid {sidebar_border};
}}
QWidget#kitSidebar QLabel[role="section"] {{
    color: {text_secondary};
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.3px;
}}

QLabel#titleBadge {{
    background: {chip_bg};
    border: 1px solid {chip_border};
    border-radius: 9px;
    padding: 1px 8px;
    font-size: 11px;
    font-weight: 500;
}}
QLabel[role="chip"] {{
    background: {chip_bg};
    border: 1px solid {chip_border};
    border-radius: 9px;
    padding: 1px 9px;
    font-size: 11.5px;
    font-weight: 500;
}}

ConnectionPill {{
    background: {pill_bg};
    border: 1px solid {pill_border};
    border-radius: 17px;
}}
ConnectionPill:hover {{
    background: {pill_hover};
    border-color: {pill_border};
}}
ConnectionPill[open="true"] {{
    background: {ctrl_hover};
    border-color: {tonal_border};
}}

QPushButton#macSidebarToggle {{
    background: {pill_bg};
    color: {text_primary};
    border: 1px solid {pill_border};
    border-radius: 17px;
    min-width: 32px;
    max-width: 32px;
    min-height: 32px;
    max-height: 32px;
    padding: 0;
    font-size: 14px;
    font-weight: 600;
}}
QPushButton#macSidebarToggle:hover {{
    background: {pill_hover};
    border-color: {pill_border};
}}
QPushButton#macSidebarToggle:checked {{
    background: {pill_hover};
    border-color: {tonal_border};
}}
QPushButton#macSidebarToggle:pressed {{
    background: {ctrl_pressed};
}}

QWidget#kitTitleBar ConnectionPill {{
    border-radius: 17px;
}}
QWidget#kitTitleBar ConnectionPill:pressed {{
    background: {ctrl_pressed};
}}
QWidget#kitTitleBar Button {{
    border-radius: 17px;
}}
QWidget#kitTitleBar Button[variant="tonal"] {{
    background: {tonal_bg};
    border: 1px solid {tonal_border};
}}
QWidget#kitTitleBar Button[variant="tonal"]:hover {{
    background: {tonal_hover};
}}

Card {{
    background: {card_bg};
    border: 1px solid {card_border};
    border-radius: 16px;
}}
Card[look="inset"] {{
    background: {card_inset_bg};
    border: 1px solid {card_border};
    border-radius: 12px;
}}
SettingRow[first="false"] {{
    border-top: 1px solid {runbar_border};
}}
SettingRow[indent="true"] {{
    border-left: 2px solid {tonal_border};
}}

Button {{
    background: {ctrl_bg};
    border: 1px solid {ctrl_border};
    border-radius: 14px;
}}
Button:hover {{
    background: {ctrl_hover};
}}
Button:pressed {{
    background: {ctrl_pressed};
}}
Button[variant="primary"] {{
    background: {btn_blue};
    color: #FFFFFF;
    border: 1px solid {btn_blue};
}}
Button[variant="primary"]:hover {{
    background: {btn_blue_hover};
    border: 1px solid {btn_blue_hover};
}}
Button[variant="primary"]:pressed {{
    background: {btn_blue_pressed};
    border: 1px solid {btn_blue_pressed};
}}
Button[variant="primary"]:disabled {{
    background: {ctrl_hover};
    border: 1px solid {ctrl_border};
}}
Button[variant="tonal"] {{
    background: {tonal_bg};
    border: 1px solid {tonal_border};
}}
Button[variant="tonal"]:hover {{
    background: {tonal_hover};
}}
Button[variant="subtle"] {{
    background: transparent;
    border-color: transparent;
}}
Button[variant="subtle"]:hover {{
    background: {row_hover};
}}

TabStrip {{
    background: {strip_bg};
    border: 1px solid {strip_border};
    border-radius: 16px;
}}
TabStrip[look="underline"] {{
    background: transparent;
    border: 0;
    border-bottom: 1px solid {runbar_border};
    border-radius: 0;
}}
TabItem {{
    border-radius: 13px;
}}
TabItem:hover {{
    background: {row_hover};
}}
TabItem[look="underline"] {{
    border-radius: 0;
}}
TabItem[look="underline"]:hover {{
    background: transparent;
}}

NavItem {{
    border-radius: 10px;
}}
NavItem:hover {{
    background: {row_hover};
}}
AnchorItem {{
    border-radius: 9px;
}}
AnchorItem:hover {{
    background: {row_hover};
}}
AnchorItem[current="true"] {{
    background: {pill_hover};
    color: {text_primary};
}}

TaskRow {{
    border-radius: 12px;
}}
TaskRow:hover {{
    background: {row_hover};
}}
TaskRow[selected="true"] {{
    background: {row_sel};
    border: 1px solid {row_sel_border};
}}
OptionCard {{
    border-radius: 12px;
    border: 1px solid {card_border};
    background: {card_inset_bg};
}}
OptionCard[selected="true"] {{
    background: {row_sel};
    border: 1px solid {row_sel_border};
}}

QLineEdit, QAbstractSpinBox, QTextEdit, QPlainTextEdit {{
    background: {input_bg};
    border: 1px solid {ctrl_border};
    border-radius: 10px;
}}
QLineEdit:focus, QAbstractSpinBox:focus, QTextEdit:focus, QPlainTextEdit:focus {{
    border: 1.5px solid {btn_blue};
}}
QComboBox {{
    background: {input_bg};
    border: 1px solid {ctrl_border};
    border-radius: 10px;
}}
QComboBox:hover {{
    background: {ctrl_hover};
}}
QComboBox:focus, QComboBox:on {{
    border: 1.5px solid {btn_blue};
}}
NumberBox {{
    background: {input_bg};
    border: 1px solid {ctrl_border};
    border-radius: 10px;
}}
NumberBox Button#numberMinus {{
    border-top-left-radius: 9px;
    border-bottom-left-radius: 9px;
}}
NumberBox Button#numberPlus {{
    border-top-right-radius: 9px;
    border-bottom-right-radius: 9px;
}}

QMenu, QComboBox QAbstractItemView, QListView#comboPopupList {{
    background: {floating_bg};
    border: 1px solid {floating_border};
    border-radius: 12px;
}}
Popover, DialogPanel {{
    background: {floating_bg};
    border: 1px solid {floating_border};
    border-radius: 18px;
}}
Toast {{
    background: {floating_bg};
    border: 1px solid {floating_border};
    border-radius: 14px;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 4px 1px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 8px;
    margin: 1px 4px;
}}
QScrollBar::handle:vertical {{
    background: {scroll_handle};
    border-radius: 4px;
    min-height: 28px;
    margin: 0;
}}
QScrollBar::handle:horizontal {{
    background: {scroll_handle};
    border-radius: 4px;
    min-width: 28px;
    margin: 0;
}}
QScrollBar::handle:hover {{
    background: {scroll_hover};
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0px;
    height: 0px;
    background: none;
    border: none;
}}
QScrollBar::up-arrow, QScrollBar::down-arrow {{
    width: 0px;
    height: 0px;
    background: none;
    border: none;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: none;
    border: none;
}}

/* Compact circular '?' help button */
QPushButton#macHelpButton {{
    background: {chip_bg};
    color: {text_secondary};
    border: 1px solid {pill_border};
    border-radius: 9px;
    min-width: 16px;
    max-width: 16px;
    min-height: 16px;
    max-height: 16px;
    padding: 0;
    font-size: 11px;
    font-weight: 700;
}}
QPushButton#macHelpButton:hover {{
    background: {pill_hover};
    color: {text_primary};
    border-color: {tonal_border};
}}
QPushButton#macHelpButton:pressed {{
    background: {ctrl_pressed};
}}

/* MacOSPermissionsDialog & MacOSUpdateDialog Opaque Styling */
QDialog#macosPermissionsDialog, QDialog#macosUpdateDialog {{
    background: {root_bg};
}}
QFrame#permCard {{
    background: {card_bg};
    border: 1px solid {card_border};
    border-radius: 12px;
}}
QLabel#permTitle {{
    color: {text_primary};
    font-size: 15px;
    font-weight: 700;
}}
QLabel#permDesc {{
    color: {text_secondary};
    font-size: 12px;
}}
QLabel#updateVersionBadge {{
    color: {badge_fg};
    background: {tonal_bg};
    border: 1px solid {tonal_border};
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 600;
}}
QPlainTextEdit#updateNotes {{
    background: {card_bg};
    color: {text_primary};
    border: 1px solid {card_border};
    border-radius: 12px;
    padding: 8px;
    font-size: 12px;
}}
QProgressBar#updateProgressBar {{
    background: {chip_bg};
    border: 0;
    border-radius: 3px;
}}
QProgressBar#updateProgressBar::chunk {{
    background: {btn_blue};
    border-radius: 3px;
}}
QDialog#macosPermissionsDialog QPushButton, QDialog#macosUpdateDialog QPushButton {{
    background: {ctrl_bg};
    color: {text_primary};
    border: 1px solid {ctrl_border};
    border-radius: 12px;
    padding: 4px 12px;
    font-weight: 500;
    min-height: 24px;
}}
QDialog#macosPermissionsDialog QPushButton:hover, QDialog#macosUpdateDialog QPushButton:hover {{
    background: {ctrl_hover};
}}
QDialog#macosPermissionsDialog QPushButton:pressed, QDialog#macosUpdateDialog QPushButton:pressed {{
    background: {ctrl_pressed};
}}
QDialog#macosPermissionsDialog QPushButton#permPrimaryBtn, QDialog#macosUpdateDialog QPushButton#permPrimaryBtn {{
    background: {btn_blue};
    color: #FFFFFF;
    border: 1px solid {btn_blue};
    font-weight: 600;
}}
QDialog#macosPermissionsDialog QPushButton#permPrimaryBtn:hover, QDialog#macosUpdateDialog QPushButton#permPrimaryBtn:hover {{
    background: {btn_blue_hover};
    border: 1px solid {btn_blue_hover};
}}
QDialog#macosPermissionsDialog QPushButton#permPrimaryBtn:pressed, QDialog#macosUpdateDialog QPushButton#permPrimaryBtn:pressed {{
    background: {btn_blue_pressed};
    border: 1px solid {btn_blue_pressed};
}}
"""


def _can_apply_native_glass(widget) -> bool:
    if sys.platform != "darwin" or widget is None:
        return False
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen" or os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    try:
        return bool(shiboken6.isValid(widget))
    except Exception:
        return False


def _safe_int(value, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return int(value)
    return default


def _safe_ns_size(width: float, height: float, appkit_mod):
    maker = getattr(appkit_mod, "NSMakeSize", None)
    if callable(maker):
        return maker(float(width), float(height))
    return (float(width), float(height))


def sync_macos_window_min_size(widget, min_width: int, min_height: int) -> bool:
    """Apply ``min_width`` x ``min_height`` directly on the underlying ``NSWindow``."""
    if not _can_apply_native_glass(widget):
        return False
    min_w = max(0, _safe_int(min_width))
    min_h = max(0, _safe_int(min_height))
    if min_w <= 0 or min_h <= 0:
        return False
    try:
        import AppKit
        import objc

        ns_view = objc.objc_object(c_void_p=int(widget.winId()))
        if ns_view is None:
            return False
        ns_window = ns_view.window()
        if ns_window is None:
            return False
        ns_size = _safe_ns_size(min_w, min_h, AppKit)
        if hasattr(ns_window, "setContentMinSize_"):
            ns_window.setContentMinSize_(ns_size)
        if hasattr(ns_window, "setMinSize_"):
            ns_window.setMinSize_(ns_size)
        return True
    except Exception as error:
        logger.debug(f"Could not sync NSWindow minSize for {type(widget).__name__}: {error}")
        return False


def apply_macos_liquid_glass(
    widget,
    *,
    backdrop: str = "none",
    dark: bool = False,
    unified_titlebar: bool = True,
    corner_radius: float = 16.0,
) -> bool:
    """Apply opaque system-default appearance and optional unified titlebar to ``widget``."""
    del backdrop, corner_radius
    if not _can_apply_native_glass(widget):
        return False

    try:
        import AppKit
        import objc

        ns_view = objc.objc_object(c_void_p=int(widget.winId()))
        if ns_view is None:
            return False
        ns_window = ns_view.window()
        if ns_window is None:
            return False

        # Snapshot intended Qt sizes BEFORE calling setStyleMask_, because AppKit
        # synchronously fires NSWindowDidResizeNotification with QNSWindow's stale
        # initial 640x480 frame if setStyleMask_ runs before Qt syncs the resize.
        min_w = max(0, _safe_int(widget.minimumWidth() if hasattr(widget, "minimumWidth") else 0))
        min_h = max(0, _safe_int(widget.minimumHeight() if hasattr(widget, "minimumHeight") else 0))
        cur_w = max(0, _safe_int(widget.width() if hasattr(widget, "width") else 0))
        cur_h = max(0, _safe_int(widget.height() if hasattr(widget, "height") else 0))
        target_w = max(cur_w, min_w)
        target_h = max(cur_h, min_h)

        appearance_name = getattr(
            AppKit,
            "NSAppearanceNameDarkAqua" if dark else "NSAppearanceNameAqua",
            "NSAppearanceNameDarkAqua" if dark else "NSAppearanceNameAqua",
        )
        appearance = AppKit.NSAppearance.appearanceNamed_(appearance_name)
        if appearance is not None and hasattr(ns_window, "setAppearance_"):
            ns_window.setAppearance_(appearance)

        if unified_titlebar:
            safe_area_attr = getattr(Qt.WidgetAttribute, "WA_ContentsMarginsRespectsSafeArea", None)
            if safe_area_attr is not None and hasattr(widget, "setAttribute"):
                widget.setAttribute(safe_area_attr, False)
            if (
                hasattr(ns_window, "toolbar")
                and ns_window.toolbar() is None
                and hasattr(AppKit, "NSToolbar")
                and hasattr(ns_window, "setToolbar_")
            ):
                toolbar = AppKit.NSToolbar.alloc().initWithIdentifier_("com.ok-ww.unified-toolbar")
                if hasattr(toolbar, "setDisplayMode_"):
                    toolbar.setDisplayMode_(getattr(AppKit, "NSToolbarDisplayModeIconOnly", 2))
                if hasattr(toolbar, "setShowsBaselineSeparator_"):
                    toolbar.setShowsBaselineSeparator_(False)
                if hasattr(toolbar, "setAllowsUserCustomization_"):
                    toolbar.setAllowsUserCustomization_(False)
                if hasattr(toolbar, "setAutosavesConfiguration_"):
                    toolbar.setAutosavesConfiguration_(False)
                ns_window.setToolbar_(toolbar)
            full_size_mask = int(getattr(AppKit, "NSWindowStyleMaskFullSizeContentView", 1 << 15))
            current_mask = _safe_int(ns_window.styleMask())
            if not (current_mask & full_size_mask):
                ns_window.setStyleMask_(current_mask | full_size_mask)
            if hasattr(ns_window, "setTitlebarAppearsTransparent_"):
                ns_window.setTitlebarAppearsTransparent_(True)
            if hasattr(ns_window, "setTitleVisibility_"):
                ns_window.setTitleVisibility_(getattr(AppKit, "NSWindowTitleHidden", 1))
            if hasattr(ns_window, "respondsToSelector_") and ns_window.respondsToSelector_("setToolbarStyle:"):
                ns_window.setToolbarStyle_(getattr(AppKit, "NSWindowToolbarStyleUnified", 3))
            if hasattr(ns_window, "setMovableByWindowBackground_"):
                ns_window.setMovableByWindowBackground_(False)

            if min_w > 0 and min_h > 0:
                min_ns_size = _safe_ns_size(min_w, min_h, AppKit)
                if hasattr(ns_window, "setContentMinSize_"):
                    ns_window.setContentMinSize_(min_ns_size)
                if hasattr(ns_window, "setMinSize_"):
                    ns_window.setMinSize_(min_ns_size)

            if target_w > 0 and target_h > 0:
                needs_restore = False
                if hasattr(ns_window, "frame"):
                    frame = ns_window.frame()
                    fsize = getattr(frame, "size", None)
                    fw = _safe_int(getattr(fsize, "width", None), default=target_w)
                    fh = _safe_int(getattr(fsize, "height", None), default=target_h)
                    if fw < target_w or fh < target_h:
                        needs_restore = True
                qt_w = _safe_int(widget.width() if hasattr(widget, "width") else target_w, default=target_w)
                qt_h = _safe_int(widget.height() if hasattr(widget, "height") else target_h, default=target_h)
                if qt_w < target_w or qt_h < target_h:
                    needs_restore = True
                if needs_restore:
                    if hasattr(ns_window, "setContentSize_"):
                        ns_window.setContentSize_(_safe_ns_size(target_w, target_h, AppKit))
                    if hasattr(widget, "resize"):
                        widget.resize(target_w, target_h)

        existing = getattr(widget, "_macos_glass_view", None)
        if existing is not None:
            existing.removeFromSuperview()
            widget._macos_glass_view = None
        if hasattr(widget, "setAttribute"):
            widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        ns_window.setOpaque_(True)
        ns_window.setBackgroundColor_(AppKit.NSColor.windowBackgroundColor())
        layer = ns_view.layer() if hasattr(ns_view, "layer") else None
        if layer is not None and hasattr(layer, "setOpaque_"):
            layer.setOpaque_(True)
        return True
    except Exception as error:
        logger.debug(f"Could not apply macOS window style to {type(widget).__name__}: {error}")
        return False


_LAST_ACTIVATION_POLICY: bool | None = None


def reset_cached_activation_policy() -> None:
    """Clear the cached macOS activation policy state (used by unit tests)."""
    global _LAST_ACTIVATION_POLICY
    _LAST_ACTIVATION_POLICY = None


def set_macos_activation_policy(accessory: bool) -> bool:
    """Switch ``NSApp`` between ``Accessory`` (menu-bar overlay) and ``Regular`` (Dock app)."""
    global _LAST_ACTIVATION_POLICY
    if sys.platform != "darwin":
        return False
    want_accessory = bool(accessory)
    if _LAST_ACTIVATION_POLICY is want_accessory:
        return True
    try:
        import AppKit

        ns_app = AppKit.NSApplication.sharedApplication()
        if ns_app is None:
            return False
        policy = (
            getattr(AppKit, "NSApplicationActivationPolicyAccessory", 1)
            if want_accessory
            else getattr(AppKit, "NSApplicationActivationPolicyRegular", 0)
        )
        ns_app.setActivationPolicy_(policy)
        _LAST_ACTIVATION_POLICY = want_accessory
        return True
    except Exception as error:
        logger.debug(f"Could not set macOS activation policy (accessory={want_accessory}): {error}")
        return False
