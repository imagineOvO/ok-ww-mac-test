"""macOS Tahoe Liquid Glass AppKit bridge and Apple HIG theme/QSS engine."""

import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
import shiboken6

from ok.util.logger import Logger

logger = Logger.get_logger(__name__)

APPLE_DEFAULT_ACCENT = "#007AFF"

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
    """Return True when macOS AppKit exposes ``NSGlassEffectView`` (macOS 26+)."""
    if sys.platform != "darwin":
        return False
    try:
        import objc
        return objc.lookUpClass("NSGlassEffectView") is not None
    except Exception:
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
    """Read the live macOS accent color from AppKit, falling back to Apple System Blue."""
    if dark is None:
        dark = False
    fallback = QColor("#0A84FF" if dark else APPLE_DEFAULT_ACCENT)
    if sys.platform != "darwin":
        return fallback
    try:
        import AppKit
        ns_color = AppKit.NSColor.controlAccentColor()
        if ns_color is None:
            return fallback
        srgb_space = AppKit.NSColorSpace.sRGBColorSpace()
        srgb = ns_color.colorUsingColorSpace_(srgb_space)
        if srgb is None:
            return fallback
        r = max(0, min(255, round(float(srgb.redComponent()) * 255)))
        g = max(0, min(255, round(float(srgb.greenComponent()) * 255)))
        b = max(0, min(255, round(float(srgb.blueComponent()) * 255)))
        color = QColor(r, g, b)
        return color if color.isValid() else fallback
    except Exception:
        return fallback


def _rgba_css(r: int, g: int, b: int, a: float) -> str:
    return f"rgba({r}, {g}, {b}, {round(max(0.0, min(1.0, a)) * 255)})"


def _shift_hex(color: QColor, lightness_delta: float) -> str:
    h, s, l, a = color.getHslF()
    return QColor.fromHslF(h, s, max(0.0, min(1.0, l + lightness_delta)), a).name()


def build_macos_liquid_glass_qss(manager) -> str:
    """Build the Apple macOS HIG / Tahoe Liquid Glass QSS overlay for ``manager``."""
    from ok.ui.qt.kit.theme import Backdrop

    dark = bool(manager.is_dark())
    backdrop = manager.backdrop()
    glass_on = backdrop != Backdrop.NONE
    reduced = is_reduced_transparency_enabled()
    accent = manager.accent()
    accent_top = _shift_hex(accent, 0.08 if dark else 0.06)
    accent_bot = _shift_hex(accent, -0.05 if dark else -0.06)
    accent_hover_top = _shift_hex(accent, 0.12 if dark else 0.02)
    accent_hover_bot = _shift_hex(accent, -0.02 if dark else -0.10)
    accent_pressed = _shift_hex(accent, -0.08 if dark else -0.12)

    if dark:
        if glass_on:
            card_bg = _rgba_css(44, 44, 48, 0.72 if reduced else 0.56)
            card_inset_bg = _rgba_css(54, 54, 58, 0.68 if reduced else 0.50)
            card_border = _rgba_css(255, 255, 255, 0.16)
            ctrl_bg = _rgba_css(255, 255, 255, 0.11)
            ctrl_hover = _rgba_css(255, 255, 255, 0.18)
            ctrl_pressed = _rgba_css(255, 255, 255, 0.07)
            ctrl_border = _rgba_css(255, 255, 255, 0.18)
            strip_bg = _rgba_css(255, 255, 255, 0.09)
            strip_border = _rgba_css(255, 255, 255, 0.14)
            pill_bg = _rgba_css(255, 255, 255, 0.10)
            pill_hover = _rgba_css(255, 255, 255, 0.16)
            pill_border = _rgba_css(255, 255, 255, 0.18)
            input_bg = _rgba_css(28, 28, 32, 0.68)
            titlebar_bg = "transparent"
            runbar_bg = "transparent"
            runbar_border = _rgba_css(255, 255, 255, 0.10)
            sidebar_bg = "transparent"
            sidebar_border = _rgba_css(255, 255, 255, 0.08)
            root_bg = "transparent"
        else:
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
        floating_bg = _rgba_css(44, 44, 48, 0.96)
        floating_border = _rgba_css(255, 255, 255, 0.18)
        scroll_handle = _rgba_css(255, 255, 255, 0.28)
        scroll_hover = _rgba_css(255, 255, 255, 0.45)
        chip_bg = _rgba_css(255, 255, 255, 0.10)
        chip_border = _rgba_css(255, 255, 255, 0.16)
        tonal_bg = _rgba_css(accent.red(), accent.green(), accent.blue(), 0.24)
        tonal_hover = _rgba_css(accent.red(), accent.green(), accent.blue(), 0.34)
        tonal_border = _rgba_css(accent.red(), accent.green(), accent.blue(), 0.48)
        row_hover = _rgba_css(255, 255, 255, 0.08)
        row_sel = _rgba_css(accent.red(), accent.green(), accent.blue(), 0.22)
        row_sel_border = _rgba_css(accent.red(), accent.green(), accent.blue(), 0.42)
        text_primary = "#F5F5F7"
        text_secondary = "#AEAEB2"
    else:
        if glass_on:
            card_bg = _rgba_css(255, 255, 255, 0.86 if reduced else 0.72)
            card_inset_bg = _rgba_css(248, 248, 252, 0.82 if reduced else 0.66)
            card_border = _rgba_css(255, 255, 255, 0.72)
            ctrl_bg = _rgba_css(255, 255, 255, 0.78)
            ctrl_hover = _rgba_css(255, 255, 255, 0.94)
            ctrl_pressed = _rgba_css(228, 228, 234, 0.88)
            ctrl_border = _rgba_css(0, 0, 0, 0.11)
            strip_bg = _rgba_css(120, 120, 128, 0.12)
            strip_border = _rgba_css(255, 255, 255, 0.55)
            pill_bg = _rgba_css(255, 255, 255, 0.62)
            pill_hover = _rgba_css(255, 255, 255, 0.86)
            pill_border = _rgba_css(255, 255, 255, 0.78)
            input_bg = _rgba_css(255, 255, 255, 0.84)
            titlebar_bg = "transparent"
            runbar_bg = "transparent"
            runbar_border = _rgba_css(0, 0, 0, 0.06)
            sidebar_bg = "transparent"
            sidebar_border = _rgba_css(0, 0, 0, 0.06)
            root_bg = "transparent"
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
        floating_bg = _rgba_css(255, 255, 255, 0.96)
        floating_border = _rgba_css(0, 0, 0, 0.12)
        scroll_handle = _rgba_css(0, 0, 0, 0.22)
        scroll_hover = _rgba_css(0, 0, 0, 0.38)
        chip_bg = _rgba_css(0, 0, 0, 0.05)
        chip_border = _rgba_css(0, 0, 0, 0.08)
        tonal_bg = _rgba_css(accent.red(), accent.green(), accent.blue(), 0.14)
        tonal_hover = _rgba_css(accent.red(), accent.green(), accent.blue(), 0.22)
        tonal_border = _rgba_css(accent.red(), accent.green(), accent.blue(), 0.36)
        row_hover = _rgba_css(0, 0, 0, 0.04)
        row_sel = _rgba_css(accent.red(), accent.green(), accent.blue(), 0.13)
        row_sel_border = _rgba_css(accent.red(), accent.green(), accent.blue(), 0.30)
        text_primary = "#1D1D1F"
        text_secondary = "#636366"

    return f"""
/* === Apple macOS Tahoe Liquid Glass Layer === */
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

QPushButton#macSidebarToggle, QPushButton#macFloatingSwitchBtn {{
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
QPushButton#macSidebarToggle:hover, QPushButton#macFloatingSwitchBtn:hover {{
    background: {pill_hover};
    border-color: {pill_border};
}}
QPushButton#macSidebarToggle:checked {{
    background: {pill_hover};
    border-color: {tonal_border};
}}
QPushButton#macSidebarToggle:pressed, QPushButton#macFloatingSwitchBtn:pressed {{
    background: {ctrl_pressed};
}}

QPushButton#macShortcutRecorder {{
    background: {ctrl_bg};
    color: {text_primary};
    border: 1px solid {ctrl_border};
    border-radius: 10px;
    padding: 0 12px;
    font-size: 12px;
    font-weight: 600;
}}
QPushButton#macShortcutRecorder:hover {{
    background: {ctrl_hover};
}}
QPushButton#macShortcutRecorder[recording="true"] {{
    background: {tonal_bg};
    color: {accent.name()};
    border: 1.5px solid {accent.name()};
}}
QPushButton#macShortcutClear {{
    background: {chip_bg};
    color: {text_secondary};
    border: 1px solid {pill_border};
    border-radius: 13px;
    min-width: 24px;
    max-width: 24px;
    min-height: 24px;
    max-height: 24px;
    padding: 0;
    font-size: 11px;
    font-weight: 600;
}}
QPushButton#macShortcutClear:hover {{
    background: {pill_hover};
    color: {text_primary};
}}
QPushButton#macShortcutClear:disabled {{
    color: rgba(142, 142, 147, 0.55);
    background: transparent;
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
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {accent_top}, stop:1 {accent_bot});
    border: 1px solid {_rgba_css(255, 255, 255, 0.28)};
}}
Button[variant="primary"]:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {accent_hover_top}, stop:1 {accent_hover_bot});
    border: 1px solid {_rgba_css(255, 255, 255, 0.36)};
}}
Button[variant="primary"]:pressed {{
    background: {accent_pressed};
    border: 1px solid {accent_pressed};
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
    border: 1.5px solid {accent.name()};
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
    border: 1.5px solid {accent.name()};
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

/* MacOSPermissionsDialog & MacOSUpdateDialog Liquid Glass Styling */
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
    color: {accent.name()};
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
    background: {accent.name()};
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
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {accent_top}, stop:1 {accent_bot});
    color: #FFFFFF;
    border: 1px solid {_rgba_css(255, 255, 255, 0.28)};
    font-weight: 600;
}}
QDialog#macosPermissionsDialog QPushButton#permPrimaryBtn:hover, QDialog#macosUpdateDialog QPushButton#permPrimaryBtn:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {accent_hover_top}, stop:1 {accent_hover_bot});
}}
QDialog#macosPermissionsDialog QPushButton#permPrimaryBtn:pressed, QDialog#macosUpdateDialog QPushButton#permPrimaryBtn:pressed {{
    background: {accent_pressed};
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


def _configure_glass_view(glass_view, *, dark: bool, corner_radius: float) -> None:
    import AppKit

    if hasattr(glass_view, "setStyle_"):
        glass_view.setStyle_(0)  # NSGlassEffectViewStyleRegular
    if hasattr(glass_view, "setCornerRadius_"):
        glass_view.setCornerRadius_(float(corner_radius))
    if hasattr(glass_view, "setClipsToBounds_"):
        glass_view.setClipsToBounds_(True)
    if hasattr(glass_view, "setTintColor_"):
        reduced = is_reduced_transparency_enabled()
        if dark:
            alpha = 0.34 if reduced else 0.18
            tint = AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(0.11, 0.11, 0.14, alpha)
        else:
            alpha = 0.26 if reduced else 0.08
            tint = AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(1.0, 1.0, 1.0, alpha)
        glass_view.setTintColor_(tint)


def _configure_visual_effect_view(effect_view, *, backdrop: str) -> None:
    import AppKit

    if backdrop == "mica":
        material = getattr(AppKit, "NSVisualEffectMaterialUnderWindowBackground", 21)
    else:
        material = getattr(AppKit, "NSVisualEffectMaterialSidebar", 7)
    effect_view.setMaterial_(material)
    effect_view.setBlendingMode_(getattr(AppKit, "NSVisualEffectBlendingModeBehindWindow", 0))
    effect_view.setState_(getattr(AppKit, "NSVisualEffectStateFollowsWindowActiveState", 0))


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
    backdrop: str = "acrylic",
    dark: bool = False,
    unified_titlebar: bool = True,
    corner_radius: float = 16.0,
) -> bool:
    """Attach native macOS Liquid Glass / vibrancy behind ``widget`` without replacing Qt's contentView."""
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

        mode = str(backdrop or "none").lower()
        existing = getattr(widget, "_macos_glass_view", None)

        if mode == "none":
            if existing is not None:
                existing.removeFromSuperview()
                widget._macos_glass_view = None
            ns_window.setOpaque_(True)
            ns_window.setBackgroundColor_(AppKit.NSColor.windowBackgroundColor())
            layer = ns_view.layer() if hasattr(ns_view, "layer") else None
            if layer is not None and hasattr(layer, "setOpaque_"):
                layer.setOpaque_(True)
            return True

        widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        ns_window.setOpaque_(False)
        ns_window.setBackgroundColor_(AppKit.NSColor.clearColor())
        layer = ns_view.layer() if hasattr(ns_view, "layer") else None
        if layer is not None and hasattr(layer, "setOpaque_"):
            layer.setOpaque_(False)

        superview = ns_view.superview()
        if superview is None:
            return False

        use_ns_glass = (mode == "acrylic") and supports_ns_glass_effect()
        target_cls = objc.lookUpClass("NSGlassEffectView") if use_ns_glass else AppKit.NSVisualEffectView

        backdrop_view = existing
        if backdrop_view is None or not isinstance(backdrop_view, target_cls):
            if backdrop_view is not None:
                backdrop_view.removeFromSuperview()
            backdrop_view = target_cls.alloc().initWithFrame_(superview.bounds())
            resize_mask = (
                getattr(AppKit, "NSViewWidthSizable", 2)
                | getattr(AppKit, "NSViewHeightSizable", 16)
            )
            backdrop_view.setAutoresizingMask_(resize_mask)
            superview.addSubview_positioned_relativeTo_(
                backdrop_view,
                getattr(AppKit, "NSWindowBelow", -1),
                ns_view,
            )
            widget._macos_glass_view = backdrop_view
        else:
            backdrop_view.setFrame_(superview.bounds())

        # Re-sync after potential AppKit frame adjustment.
        if hasattr(backdrop_view, "setFrame_"):
            backdrop_view.setFrame_(superview.bounds())

        if use_ns_glass:
            _configure_glass_view(backdrop_view, dark=dark, corner_radius=corner_radius)
        else:
            _configure_visual_effect_view(backdrop_view, backdrop=mode)
        return True
    except Exception as error:
        logger.debug(f"Could not apply macOS Liquid Glass to {type(widget).__name__}: {error}")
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


def configure_macos_floating_panel(
    widget,
    *,
    dark: bool = False,
    corner_radius: float = 20.0,
    order_front: bool = True,
) -> bool:
    """Configure a frameless Qt Tool window as a non-activating full-screen overlay ``NSPanel``."""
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

        nonactivating = int(getattr(AppKit, "NSWindowStyleMaskNonactivatingPanel", 1 << 7))
        if hasattr(ns_window, "styleMask") and hasattr(ns_window, "setStyleMask_"):
            current_mask = _safe_int(ns_window.styleMask())
            if not (current_mask & nonactivating):
                ns_window.setStyleMask_(current_mask | nonactivating)

        if hasattr(ns_window, "setFloatingPanel_") and (
            not hasattr(ns_window, "respondsToSelector_")
            or ns_window.respondsToSelector_("setFloatingPanel:")
        ):
            ns_window.setFloatingPanel_(True)
        if hasattr(ns_window, "setHidesOnDeactivate_"):
            ns_window.setHidesOnDeactivate_(False)
        if hasattr(ns_window, "setLevel_"):
            ns_window.setLevel_(int(getattr(AppKit, "NSStatusWindowLevel", 25)))
        if hasattr(ns_window, "setCollectionBehavior_"):
            behavior = (
                int(getattr(AppKit, "NSWindowCollectionBehaviorCanJoinAllSpaces", 1 << 0))
                | int(getattr(AppKit, "NSWindowCollectionBehaviorFullScreenAuxiliary", 1 << 8))
                | int(getattr(AppKit, "NSWindowCollectionBehaviorIgnoresCycle", 1 << 6))
            )
            ns_window.setCollectionBehavior_(behavior)
        if hasattr(ns_window, "setMovableByWindowBackground_"):
            ns_window.setMovableByWindowBackground_(False)
        if hasattr(ns_window, "setHasShadow_"):
            ns_window.setHasShadow_(True)

        apply_macos_liquid_glass(
            widget,
            backdrop="acrylic",
            dark=dark,
            unified_titlebar=False,
            corner_radius=corner_radius,
        )
        if order_front and hasattr(ns_window, "orderFrontRegardless"):
            ns_window.orderFrontRegardless()
        return True
    except Exception as error:
        logger.debug(f"Could not configure macOS floating panel: {error}")
        return False


def hide_macos_floating_panel(widget) -> bool:
    """Order out the underlying ``NSPanel`` cleanly without deactivating the active app."""
    if not _can_apply_native_glass(widget):
        return False
    try:
        import objc

        ns_view = objc.objc_object(c_void_p=int(widget.winId()))
        if ns_view is None:
            return False
        ns_window = ns_view.window()
        if ns_window is None:
            return False
        if hasattr(ns_window, "orderOut_"):
            ns_window.orderOut_(None)
            return True
        return False
    except Exception as error:
        logger.debug(f"Could not hide macOS floating panel: {error}")
        return False
