# macOS Floating HUD Panel (Full-Screen Overlay) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a Gemini-on-Mac-style, shortcut-toggled (`Option+Space`), non-activating floating HUD panel that overlays even native macOS Full Screen Wuthering Waves, with header `↗` Full Window expand + master `▶ / ⏸` + Game Window Status pill, `Triggers` | `Tasks` pill tabs (1× tap Pause, 2× tap or 2.0s circular long-press Stop), and a bottom live log card.

**Architecture:** Use a frameless PySide6 `Qt.Tool` widget (`QNSPanel` on macOS) configured via PyObjC with `NSWindowStyleMaskNonactivatingPanel`, `CanJoinAllSpaces | FullScreenAuxiliary | IgnoresCycle`, `NSStatusWindowLevel`, and Tahoe Liquid Glass, switching `NSApp` dynamically between `Accessory` (floating-only) and `Regular` (Full Window open). Global shortcut consumption uses Carbon `RegisterEventHotKey` via `ctypes` with automatic `NSEvent` monitor fallback. Pure-Python helpers stay isolated from Qt/AppKit imports so unit tests run headlessly on Linux CI.

**Tech Stack:** Python 3.12, PySide6, PyObjC (AppKit / Cocoa), Carbon `HIToolbox` via `ctypes`, `ok-script==3.0.34`, `polib`, `unittest`.

**Spec:** `docs/superpowers/specs/2026-12-26-floating-hud-panel-design.md`

## Global Constraints

- macOS Apple Silicon fork (`ok-script==3.0.34`); never modify `ok-script` site-packages.
- Keep existing `tests/TestMacOSSupport.py` assertions intact (preserve `'Show OK-WW'` exact English tray label before `'Check Permissions…'` and existing keys in `config.macos_config_option`).
- Preserve `.github/scripts/build_macos_dmg.py` executable mode `100755`.
- No `×` close button on the floating panel; never auto-hide the panel.
- All unit tests in `tests/TestFloatingPanel.py` must run cleanly on Linux CI (`QT_QPA_PLATFORM=offscreen`) without requiring live AppKit/Quartz at import time.

## Review Focus

- **Exact 4-modifier shortcut matching:** `Cmd+Option+Space` or plain `Space` must NOT trigger `Option+Space` (Task 1).
- **2.0s long-press completion must not double-fire on release:** Holding a Running task button for `2.0s` fires `'stop'` once; releasing at `2.3s` emits `'none'` (Tasks 3 & 4).
- **Startup runtime bootstrap runs exactly once:** Launching in floating mode invokes `og.ok.start_runtime()` and `_post_show_startup()` once without showing `MainWindow`, sets `main_window.shown = True`, and opening the Full Window later does NOT re-run startup (Task 5).
- **Disconnected monitor clamping:** Restoring saved `(3400, 1800)` onto a `1440×900` screen clamps cleanly inside `availableGeometry()` (Task 3).
- **Hidden-parent dialogs & `first_run_alert`:** Starting a task with unacknowledged `first_run_alert` from the floating panel opens the Full Window first; `show_macos_permissions_dialog` / `show_macos_update_dialog` pass `parent=None` to Qt when `main_window` is hidden while still caching the reference on `main_window` (Tasks 4 & 5).

---

### Task 1: `macOS Config` Options + Carbon/NSEvent Global Shortcut Registry + Early Log Capture

**Files:**
- Modify: `config.py:90-105`
- Modify: `src/macos_support/__init__.py`
- Create: `tests/TestFloatingPanel.py`

**Interfaces:**
- Produces in `config.py`: `macos_config_option` keys `'Floating Mode on Launch': True` and `'Floating Panel Shortcut': 'Option+Space'` (`drop_down` options `['Option+Space', 'Cmd+Shift+O', 'Option+Backquote', 'Option+K', 'Disabled']`).
- Produces in `src/macos_support/__init__.py`: `register_macos_shortcut`, `unregister_macos_shortcut`, `_mac_custom_flags_match`, `get_recent_macos_logs`.

- [x] Write failing tests in `tests/TestFloatingPanel.py` (`TestMacOSShortcutAndConfig`).
- [ ] Run `QT_QPA_PLATFORM=offscreen /tmp/okvenv/bin/python -m unittest tests.TestFloatingPanel -v` and confirm FAIL.
- [ ] Implement `config.py` additions, Carbon `RegisterEventHotKey` + `NSEvent` fallback registry, and `_EARLY_LOG_BUFFER`.
- [ ] Re-run `tests.TestFloatingPanel` and confirm PASS.
- [ ] Commit Task 1.

---

### Task 2: Native macOS Full-Screen `QNSPanel` & `Accessory`/`Regular` Activation Policy Bridge

**Files:**
- Modify: `src/macos_support/liquid_glass.py`
- Modify: `tests/TestFloatingPanel.py`

**Interfaces:**
- Produces: `configure_macos_floating_panel`, `hide_macos_floating_panel`, `set_macos_activation_policy`, `reset_cached_activation_policy`.

- [ ] Write failing mocked PyObjC tests (`TestLiquidGlassFloatingBridge`).
- [ ] Run `tests.TestFloatingPanel` and confirm FAIL.
- [ ] Implement helpers in `src/macos_support/liquid_glass.py` (passing `unified_titlebar=False, corner_radius=20.0`).
- [ ] Re-run `tests.TestFloatingPanel` and confirm PASS.
- [ ] Commit Task 2.

---

### Task 3: Pure-Python Floating Panel Core

**Files:**
- Create: `src/macos_support/floating_panel.py`
- Modify: `tests/TestFloatingPanel.py`

**Interfaces:**
- Produces: `PANEL_WIDTH`, `PANEL_HEIGHT`, `PANEL_CORNER_RADIUS`, `DEFAULT_INSET`, `SHORTCUT_PRESETS`, `resolve_shortcut_preset`, `shortcut_badge`, `FloatingPanelState`, `panel_state_path`, `load_panel_state`, `save_panel_state`, `clamp_panel_position`, `LogEntry`, `LogRingBuffer`, `GameStatusSnapshot`, `compute_game_status`, `should_auto_unpause_on_trigger`, `TaskActionGestureController`.

- [ ] Write failing tests (`TestFloatingPanelPureCore`).
- [ ] Run `tests.TestFloatingPanel` and confirm FAIL.
- [ ] Implement pure-Python core in `src/macos_support/floating_panel.py`.
- [ ] Re-run `tests.TestFloatingPanel` and confirm PASS.
- [ ] Commit Task 3.

---

### Task 4: PySide6 `FloatingHudPanel`, `_TaskGestureButton` (2.0s Circular Ring) & `FloatingHudController`

**Files:**
- Modify: `src/macos_support/floating_panel.py`
- Modify: `tests/TestFloatingPanel.py`

**Interfaces:**
- Consumes Tasks 1–3.
- Produces: `FloatingHudPanel`, `FloatingHudController`, `install_floating_hud`.

- [ ] Write failing offscreen Qt widget tests (`TestFloatingHudWidgetsOffscreen`).
- [ ] Run `tests.TestFloatingPanel` and confirm FAIL.
- [ ] Implement `_TaskGestureButton`, `FloatingHudPanel`, `FloatingHudController`, `install_floating_hud`.
- [ ] Re-run `tests.TestFloatingPanel` and confirm PASS (0 skipped).
- [ ] Commit Task 4.

---

### Task 5: Wire Launch Bootstrap, Full Window Close/Dispose, Tray, Menu Bar & Hidden-Parent Dialogs

**Files:**
- Modify: `src/macos_support/qt_ui.py`
- Modify: `src/macos_support/tray_menu.py`
- Modify: `src/macos_support/menu_bar.py`
- Modify: `src/macos_support/permissions_ui.py`
- Modify: `src/macos_support/updater.py`
- Modify: `tests/TestFloatingPanel.py`

**Interfaces:**
- Produces: `bootstrap_runtime_without_showing_main_window`, `handle_macos_main_window_close`, `_patch_floating_hud_lifecycle`.

- [ ] Write failing integration tests (`TestFloatingHudIntegration`).
- [ ] Run `tests.TestFloatingPanel` and confirm FAIL.
- [ ] Implement lifecycle, tray, menu bar, and dialog patches.
- [ ] Re-run `tests.TestFloatingPanel` and confirm PASS.
- [ ] Commit Task 5.

---

### Task 6: `zh_TW`/`zh_CN` i18n, Full Verification, Push, CI Watch, Context Update

**Files:**
- Modify: `i18n/zh_TW/LC_MESSAGES/ok.po`, `i18n/zh_TW/LC_MESSAGES/ok.mo`
- Modify: `i18n/zh_CN/LC_MESSAGES/ok.po`, `i18n/zh_CN/LC_MESSAGES/ok.mo`

- [ ] Add `zh_TW`/`zh_CN` translations via `polib`, assert 0 duplicate `msgid`s across all 5 locales, compile `.mo`, commit.
- [ ] Run `python3 -m py_compile` on all touched Python files.
- [ ] Run full runnable unit test suite (`QT_QPA_PLATFORM=offscreen /tmp/okvenv/bin/python -m unittest ...`).
- [ ] Verify `.github/scripts/build_macos_dmg.py` mode `100755` and clean `git status --short`.
- [ ] Push `origin main` (no tags/releases) and watch GitHub Actions `Syntax Check`.
- [ ] Update `ok-ww-mac-context.md` and summarize concisely for the user.
