# macOS Floating HUD Panel (Full-Screen Overlay) — Design Specification

**Date:** 2026-12-26  
**Target Repository:** `imagineOvO/ok-ww-mac-test` (Apple Silicon macOS fork of OK-WW, `ok-script==3.0.34`, PySide6 + PyObjC)  
**Status:** Draft — Pending User Approval

---

## 1. Intent & Why

Users running Wuthering Waves on macOS (including native macOS Full Screen mode) want a lightweight, Gemini-on-Mac-style floating panel they can summon or hide instantly via a single global keyboard shortcut. Instead of switching Spaces back to Desktop to open the full multi-page OK-WW window, they want immediate access to:
- A master Start/Pause control for OK-WW's engine,
- Quick toggles/controls for OK-WW functions (`Triggers` and `Tasks`),
- A compact live tail of the latest log rows at the bottom, and
- Live Wuthering Waves game window status in the top-right corner,

while still being able to open the Full Window on demand whenever deeper settings (e.g., 5-card Echo Auto-Farmer, Global Configs, Diagnosis, Updates) are needed.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **Floating-first UX:** Launching OK-WW opens directly into the compact floating panel by default (`Floating Mode on Launch = True` in `macOS Config`), keeping the Full Window hidden until requested.
- **Full-screen overlay:** The floating panel stays on top of all windows and Spaces — **including native macOS Full Screen Wuthering Waves** — without forcing a Space switch when summoned or clicked.
- **Shortcut-only show/hide (globally consumed):** A configurable global keyboard shortcut (default `Option+Space`) toggles the floating panel visible/hidden from any app and consumes the keypress so it does not leak into chat or Wuthering Waves. No `×` close button on the panel.
- **Never auto-hide:** The panel stays visible where the user placed it (even when clicking outside, switching apps, or starting/pausing/stopping a task) until the user presses the toggle shortcut.
- **Compact Gemini-style layout:**
  - Top bar (draggable, no `×`): top-left `↗` button to open the Full Window; top-right compact **`▶ / ⏸` master Start/Pause button** beside the **Game Window Status pill**.
  - Middle area: two compact pill tabs — **`Triggers`** (5 background trigger switches with auto-unpause when the game is connected) and **`Tasks`** (visible one-time tasks with single-button `Start` / 1× tap `Pause` / 2× tap or 2.0s circular long-press `Stop`).
  - Bottom docked rounded card: live tail of the last ~4–5 log rows (`communicate.log`).
- **Seamless Full Window integration:** Opening the Full Window restores Dock icon + macOS menu bar (`Regular` activation policy); closing the Full Window hides it and returns to floating/menu-bar mode (`Accessory` activation policy) instead of quitting OK-WW.
- **Bilingual macOS localization:** Full `en_US`, `zh_TW`, and `zh_CN` UI strings and compiled `.mo` translations for new config keys.

### Non-Goals
- Replacing or redesigning the Full Window's task configuration editors (e.g., `EchoCardsEditor`, Global Configs, Diagnosis, Log export).
- Adding a click-through ("ghost") mode or auto-hide behavior (explicitly excluded by the user).
- Modifying `ok-script` site-packages directly — all hooks must live under `src/macos_support/` and `config.py`.
- Cross-platform Windows/Linux floating HUD support (macOS-only feature; non-macOS code paths remain unaffected, while pure-Python logic and offscreen Qt tests run on Linux CI).

### Anti-Goals (Failure Conditions)
- Pressing the toggle shortcut or clicking a toggle in full-screen Wuthering Waves kicks macOS out of the Full Screen Space back to Desktop 1.
- Pressing `Option+Space` leaks a non-breaking space (`\u00A0`) into text inputs/chat or sends `Option+Space` into Wuthering Waves.
- Flipping a Trigger switch ON while the game is already connected shows ON yet does nothing because `og.executor.paused` stayed `True`.
- Launching in floating mode prevents `ok-script`'s runtime (`og.ok.start_runtime()`, device polling, hotkeys, or background triggers) from initializing because `MainWindow.showEvent()` never fired.
- Closing the Full Window accidentally terminates OK-WW and kills running tasks.
- Switching UI language leaves orphaned floating panels, duplicate hotkey listeners, or dangling `communicate` signal connections.
- Breaking existing saved user configs in `/Users/<user>/Library/Application Support/OK-WW/configs/` or breaking `.github/scripts/build_macos_dmg.py` (mode `100755`).

---

## 3. Constraints

1. **macOS Full Screen Space Restriction (AppKit):**
   - Apple's WindowServer prevents a `NSApplicationActivationPolicyRegular` app from cleanly floating over another app's native Full Screen Space without activating and triggering a Space transition.
   - To reliably float above Full Screen Wuthering Waves, OK-WW must use **`NSApplicationActivationPolicyAccessory`** while only the floating panel/menu bar is active, backed by a **`QNSPanel`** (`Qt.WindowType.Tool | FramelessWindowHint | WindowStaysOnTopHint`, `WA_ShowWithoutActivating`) configured via PyObjC with:
     - `NSWindowStyleMaskNonactivatingPanel`,
     - `NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorFullScreenAuxiliary | NSWindowCollectionBehaviorIgnoresCycle`,
     - `NSStatusWindowLevel` (above standard and full-screen game windows),
     - `setHidesOnDeactivate_(False)`,
     - Ordered visible via `orderFrontRegardless()` (never calling `activateIgnoringOtherApps_(True)` when showing the floating panel).
2. **`ok-script 3.0.34` Runtime Bootstrap Coupling:**
   - In `ok/ui/qt/MainWindow.py:559-595`, `MainWindow.showEvent` triggers `og.ok.start_runtime()`, `self._check_okscript_args()`, and `QTimer.singleShot(POST_SHOW_STARTUP_DELAY_MS, self._post_show_startup)` only on first `show`. Launching directly into the floating panel without showing `MainWindow` MUST run this exact bootstrap once and set `main_window.shown = True` so runtime startup is never skipped or double-run when the Full Window is opened later.
   - `TaskExecutor.__init__` initializes `self.paused = True` (`ok/task/TaskExecutor.py:115`). `tasks_page.set_trigger_enabled(task, True)` calls `task.enable()` without unpausing `og.executor`, so the floating panel explicitly exposes a master `▶ / ⏸` button and auto-unpauses when a Trigger is turned ON while the game is connected.
3. **Foreground Quartz Click Behavior (Known Trade-off Accepted by User):**
   - `src/macos_support/capture.py` uses `ScreenCaptureKit` (`initWithDesktopIndependentWindow_`) and `CGWindowListCreateImage(kCGWindowListOptionIncludingWindow)`, so overlapping floating windows do **not** affect vision/OCR capture.
   - `src/macos_support/interaction.py` posts foreground `Quartz` `CGEvent` clicks to screen coordinates; because the user explicitly chose *never auto-hide*, the user drags the panel out of active click areas or toggles it with the shortcut when needed.
4. **No `ok-script` Site-Packages Modification:**
   - All monkey-patches live in `src/macos_support/` (`qt_ui.py`, `__init__.py`, `liquid_glass.py`, `tray_menu.py`, `menu_bar.py`, `floating_panel.py`).
5. **Global Hotkey Consumption & Threading (Builder Technical Call):**
   - `NSEvent.addGlobalMonitorForEventsMatchingMask_handler_` cannot swallow keystrokes in other apps, stops during Secure Input, and requires Accessibility permission.
   - Therefore, the floating panel toggle shortcut uses **Carbon `RegisterEventHotKey`** (`Carbon.framework` via `ctypes`, `InstallEventHandler` on `GetApplicationEventTarget()` for `kEventClassKeyboard`/`kEventHotKeyPressed` with a module-level strong reference to the `CFUNCTYPE` handler). This **consumes** `Option+Space` globally across all apps without leaking `\u00A0`, works without Accessibility permission, and works during Secure Input.
   - If Carbon `RegisterEventHotKey` returns a non-zero `OSStatus` (e.g., shortcut conflict), it falls back cleanly to the existing Cocoa `NSEvent` global+local monitor (with exact 4-modifier `_mac_custom_flags_match` and local event swallowing).
   - Callback dispatch to Qt widgets must be scheduled asynchronously onto the Qt main loop (`QTimer.singleShot(0, ...)` or queued Qt `Signal`), never executing layout/window-ordering re-entrantly inside the native event callback.

---

## 4. Approaches Considered

| Approach | Summary | Trade-offs | Decision |
|---|---|---|---|
| **1. Native Cocoa `QNSPanel` inside PySide6 + Dynamic `Accessory` / `Regular` Policy** | Build `FloatingHudPanel` as a frameless `Qt.Tool` widget (`QNSPanel` on macOS), apply PyObjC non-activating full-screen overlay flags + Liquid Glass, run `NSApp` as `Accessory` in floating-only mode and `Regular` when Full Window is open. | Reuses all PySide6 Liquid Glass styling, localized task widgets, and `communicate` signals with zero IPC or extra processes; Dock icon hides while in floating-only mode (tray icon stays in menu bar) and reappears whenever Full Window opens. | **Selected** |
| **2. Pure PySide6 `WindowStaysOnTopHint` (Always `Regular`)** | Keep `NSApplicationActivationPolicyRegular` permanently and rely on Qt always-on-top flags. | Simpler lifecycle, but **fails the core requirement**: macOS blocks `Regular` apps from reliably overlaying full-screen Spaces and snaps back to Desktop 1 on click. | Rejected |
| **3. Separate `LSUIElement` Helper Process + Local IPC** | Bundle a second menu-bar agent app inside `OK-WW.app` communicating over a local socket. | Keeps main app `Regular`, but requires multi-target DMG packaging/code-signing changes in `build_macos_dmg.py` and a custom IPC protocol for live tasks/logs. | Rejected |

---

## 5. User-Decided UI & Interaction Specification

### 5.1 Panel Geometry, Appearance & Dragging
- **Default size:** Compact portrait card (`360 × 480` pt, fixed compact footprint like Gemini on Mac).
- **Shape & Material:** Frameless rounded panel (`corner_radius = 20.0`), translucent macOS Tahoe Liquid Glass (`NSGlassEffectView` on macOS 26+, `NSVisualEffectView` fallback on earlier macOS) with subtle `1px` inner border, respecting `Reduce Transparency` and live Dark/Light appearance switches (`ok.ui.qt.kit.theme.theme.changed`).
- **Dragging:** Dragging anywhere on the header bar (or empty non-interactive panel chrome) moves the panel smoothly via `mousePressEvent`/`mouseMoveEvent`/`mouseReleaseEvent`.
- **Position persistence & clamping:** Last `(x, y)` position is saved atomically to `configs/floating_panel.json` on drag end and on hide. On restore, position is clamped inside the active screen's `availableGeometry()` so disconnecting an external display never leaves the panel off-screen. Default first-run position: upper-right area of the active screen with `24pt` inset from top/right edges.

### 5.2 Top Header Bar (No `×` Button)
```text
╭──────────────────────────────────────────╮
│ [ ↗ ]          [ ▶/⏸ ] [ ● 1280×832 ]    │
╰──────────────────────────────────────────╯
```
- **No `×` close button** and no traffic lights. Hide/show is exclusively via the global shortcut (or the menu bar tray item).
- **Top-left — Expand to Full Window (`↗`):** Circular translucent glass button (`30 × 30` pt). Clicking it switches `NSApp` to `Regular` and shows/raises `MainWindow` (without hiding the floating panel — the user decides when to hide it via shortcut).
- **Top-right (left of status pill) — Master Executor Start/Pause Button (`▶ / ⏸`):** Compact circular/pill button (`28 × 28` pt) wired to the exact same `RunBar` engine state machine (`ok.ui.qt.shell.run_bar.compute_run_state`):
  - `state.button == "start"` (idle or paused) → displays `▶`; click calls `og.app.start_controller.start()`.
  - `state.button == "pause"` (running) → displays `⏸`; click calls `og.executor.pause()`.
  - `state.button == "cancel"` (starting/launching) → displays `■` / cancel icon; click calls `og.app.start_controller.cancel_start()`.
  - `state.button == "disabled"` → disabled with tooltip showing `state.message`.
  - Synced live with `communicate.executor_paused`, `communicate.starting_emulator`, `communicate.window`, and `communicate.task`.
- **Top-right — Game Window Status Pill:** Compact translucent status pill subscribed to `communicate.window`, `communicate.fps`, and `og.device_manager`:
  - **Connected:** Green status dot + compact resolution or window state (e.g. `1280×832`, or `Connected` if dimensions are `0×0`).
  - **Starting / Launching:** Amber status dot + `Starting…` / `啟動中…`.
  - **Disconnected / Not Found:** Muted gray dot + `No Game` / `未偵測到遊戲`.
  - **Tooltip:** Displays full game window title, resolution, capture method (`SCK` / `CGWindow`), and live FPS when running. Informational only.

### 5.3 Middle Section — Two Compact Pill Tabs (`Triggers` | `Tasks`)
- **Segmented Pill Switcher:** Two equal-width rounded pills at the top of the body:
  - **`Triggers`** (`觸發任務` / `触发任务`, default active on first run)
  - **`Tasks`** (`單次任務` / `单次任务`; displays a tiny green/amber active indicator dot whenever any one-time task is running, paused, or queued).
- **Active tab persists** in `configs/floating_panel.json` across restarts.
- **`Triggers` Tab (scrollable list):**
  - Displays all visible `trigger_tasks` from `ok.ui.qt.tasks.tasks_page.visible_tasks(executor, task_manager)` (currently: `AutoCombatTask`, `AutoPickTask`, `AutoLoginTask`, `AutoDialogTask`, `FastTravelTask`).
  - Each row shows: task icon (`task_icon(task, is_trigger=True)` with monogram fallback), localized `display_name(task)`, and the Apple-styled `Switch` (`ok.ui.qt.kit.controls.Switch`).
  - **Toggle behavior & auto-unpause:**
    - Switching **ON** calls `tasks_page.set_trigger_enabled(task, True)` AND—if `og.executor.paused` is `True` and `device_manager.get_preferred_device()` reports `connected == True`—calls `og.app.start_controller.start()` so the newly enabled trigger executes immediately without an extra click.
    - When the game is **not** connected, flipping a trigger ON does **not** unexpectedly launch the game; the user clicks `▶` in the header when ready.
    - Switching **OFF** calls `tasks_page.set_trigger_enabled(task, False)` and never pauses the master executor.
  - Syncs live on `communicate.task` and `communicate.task_list_updated` using `QSignalBlocker` so state changed from Full Window or hotkeys updates immediately without feedback loops.
- **`Tasks` Tab (scrollable list):**
  - Displays all visible `onetime_tasks` from `visible_tasks(executor, task_manager)` (e.g., `DailyTask`, `CharacterEchoTask`, `MergeEchoTask`, `FarmEchoTask`, `NightmareNestTask`, `TacetTask`, `GardenTask`, etc.).
  - Each row shows: task icon, localized `display_name(task)`, optional compact status badge (`Running` / `Paused` / `Queued` from `tasks_page.task_status`), and a **single compact action/gesture button** (`_TaskGestureButton` backed by pure-Python `TaskActionGestureController` with an injectable monotonic clock):
    - **Idle → `Start` pill (`開始` / `开始`):** Single click calls `tasks_page.start_task(task, parent)`.
      - **First-run alert edge case:** If `task.first_run_alert` has not been acknowledged yet (`not task.config.get('_first_run_alert')`), open the Full Window (`open_full_window()`) as `parent` before calling `start_task` so the modal alert is never trapped or unclickable inside a non-activating panel (same pattern already used in `tray_menu.py:333-334`).
    - **Running → circular/pill `⏸` button:**
      - **1× tap (release `< 300ms`):** Immediately pauses (`task.pause()`) and opens a `450ms` double-press escalation window.
      - **2× tap (second press within `450ms`):** Immediately escalates to **Stop** (`tasks_page.stop_task(task)`).
      - **Long press (`2.0s` hold):** Renders an animated circular progress ring (`QPainter.drawArc`, `0° → 360°` over `2000ms`, ticking at ~60fps) around the button; upon reaching `2000ms`, immediately triggers **Stop** (`tasks_page.stop_task(task)`) without firing tap-on-release. Releasing between `300ms` and `2000ms` cancels the ring cleanly with no state change.
    - **Paused → circular/pill `▶` button:**
      - If pressed within the `450ms` escalation window from the preceding pause tap → **Stop** (`tasks_page.stop_task(task)`).
      - After the `450ms` window: **1× tap** → **Resume** (`task.unpause()`); **2× tap** (within `450ms`) or **2.0s circular long press** → **Stop** (`tasks_page.stop_task(task)`).
    - **Queued → `Stop` / Cancel button:** Single tap or `2.0s` hold calls `tasks_page.stop_task(task)`.
  - Tooltip on running/paused gesture buttons briefly hints: `Tap: Pause · Double-tap or Hold 2s: Stop` (localized for `zh_TW` / `zh_CN` / `en`).
  - **Never auto-hides** the panel on any gesture.

### 5.4 Bottom Docked Log Card ("Chatbox")
- Rounded frosted inner card (`border-radius: 16px`, subtle `1px` border, fixed height ~`112–120` pt, displaying **4–5 visible lines** at ~`11pt` monospace/SF Mono or system tabular font).
- Subscribes to `communicate.log` (`(levelno, log_message)`):
  - Filters out `logging.DEBUG` (`levelno < logging.INFO`) so the compact 4–5 line window stays readable and informative.
  - Stores up to `50` formatted entries in a bounded ring buffer (`collections.deque(maxlen=50)`).
  - Formats each line concisely as `HH:MM:SS  <summary>` (extracting the message after standard logger metadata if present, single-line trimmed, preserving Chinese/English text).
  - Tints `WARNING` lines amber and `ERROR`/`CRITICAL` lines red; `INFO` lines use primary/secondary foreground.
  - Auto-scrolls to the newest line unless the user manually scrolled up; shows a subtle localized placeholder (`Ready · Press ⌥Space to hide` / `就緒 · 按 ⌥Space 隱藏`) before the first log line arrives.
  - Pre-seeds from a lightweight early log ring buffer attached during `install_macos_support()` (or `communicate.log` connection at window init) so startup logs aren't lost before the panel opens.

---

## 6. Technical Architecture & Module Boundaries

### 6.1 New Module: `src/macos_support/floating_panel.py`
Split cleanly into **pure-Python testable helpers** (zero PyObjC/Qt import at module top) + **PySide6 UI & Controller**:
- **Pure-Python helpers:**
  - `SHORTCUT_PRESETS`: maps config option strings to `(mac_keycode, modifier_mask_spec, display_badge)`:
    - `'Option+Space'` → keycode `0x31` (`Space`), modifiers `{'option'}`, badge `'⌥Space'` (default)
    - `'Cmd+Shift+O'` → keycode `0x1F` (`O`), modifiers `{'command', 'shift'}`, badge `'⌘⇧O'`
    - `'Option+Backquote'` → keycode `0x32` (`` ` ``), modifiers `{'option'}`, badge `` '⌥`' ``
    - `'Option+K'` → keycode `0x28` (`K`), modifiers `{'option'}`, badge `'⌥K'`
    - `'Disabled'` → `None`
  - `FloatingPanelState` & atomic JSON persistence (`load_panel_state(path)`, `save_panel_state(path, state)` using `.tmp` + `os.replace`, default path `configs/floating_panel.json` under `OK_WW_DATA_DIR` or `.`): stores `x: int | None`, `y: int | None`, `active_tab: Literal['triggers', 'tasks']`.
  - `clamp_panel_position(x, y, width, height, screen_rect) -> tuple[int, int]`: guarantees panel stays inside the visible screen work area.
  - `LogRingBuffer(maxlen=50)`: accepts `(levelno, raw_message, timestamp=None)`, filters `levelno < logging.INFO`, normalizes/compacts log text into `(time_str, level_tag, clean_message)` entries.
  - `compute_game_status(device_manager, window_visible=None, width=0, height=0, starting=False, fps=0) -> GameStatusSnapshot(tone, label, tooltip)`: pure logic computing the top-right status pill state from `device_manager.get_preferred_device()`, `communicate.window`, and `starting` state.
  - `should_auto_unpause_on_trigger(trigger_enabled: bool, executor_paused: bool, game_connected: bool) -> bool`: pure rule returning `True` only when `trigger_enabled and executor_paused and game_connected`.
  - `TaskActionGestureController`: pure state machine with injectable `clock=time.monotonic`, configurable `tap_max_s=0.30`, `double_tap_window_s=0.45`, `hold_stop_s=2.0`:
    - Methods: `on_press(task_state)`, `on_release(task_state)`, `tick() -> float` (returns ring progress `0.0..1.0`, emitting `'stop'` once reaching `1.0`), `reset()`.
    - Outputs action enum/strings: `'none'`, `'start'`, `'pause'`, `'resume'`, `'stop'`.
- **Qt Widgets:**
  - `_TaskGestureButton(QPushButton)`: wraps `TaskActionGestureController` with a `16ms` `QTimer` during hold, custom `paintEvent` rendering the circular progress ring (`QPainter.drawArc`, `0° → 360°`, accent-to-danger tinting), emitting `action_triggered(str)`.
  - `FloatingHudPanel(QWidget)`:
    - Window flags: `Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint`.
    - Attributes: `WA_TranslucentBackground = True`, `WA_ShowWithoutActivating = True`.
    - Implements header (`expand_button`, drag handle, `master_toggle_button`, `status_pill`), pill tab bar (`triggers_tab_btn`, `tasks_tab_btn`, `QStackedWidget`), `_TriggerRowWidget` / `_OneTimeTaskRowWidget` builders, and bottom log viewer.
    - Public API: `show_floating()`, `hide_floating()`, `toggle_floating()`, `dispose()`.
- **Controller (`FloatingHudController(QObject)`):**
  - Owns `FloatingHudPanel`, coordinates `MainWindow` vs Floating Panel transitions, handles `Accessory` ↔ `Regular` activation policy switching, wires master `▶ / ⏸` button to `RunBar` / `start_controller` / `executor`, handles auto-unpause on trigger ON when connected, and manages the global toggle shortcut registration + live config changes.
  - Exposes: `open_full_window()`, `close_full_window_to_floating()`, `toggle_floating_panel()`, `sync_shortcut_from_config()`, `dispose()`.

### 6.2 `src/macos_support/liquid_glass.py` — Native Full-Screen Panel & Activation Policy Bridge
Add two focused, mock-testable AppKit helpers:
1. `configure_macos_floating_panel(widget, *, dark: bool = False, corner_radius: float = 20.0) -> bool`:
   - Guards `sys.platform == 'darwin'`, non-offscreen, `shiboken6.isValid(widget)`.
   - Fetches `ns_view` / `ns_window` from `widget.winId()`.
   - Applies non-activating full-screen overlay properties:
     - Style mask: ORs `NSWindowStyleMaskNonactivatingPanel` (`1 << 7`) if `ns_window` is an `NSPanel` (checked safely via `isinstance` / `respondsToSelector_` / `setFloatingPanel_`).
     - `setFloatingPanel_(True)` if supported; `setHidesOnDeactivate_(False)`.
     - `setLevel_(getattr(AppKit, 'NSStatusWindowLevel', 25))` (floats above full-screen games).
     - `setCollectionBehavior_(CanJoinAllSpaces | FullScreenAuxiliary | IgnoresCycle)`.
     - `setMovableByWindowBackground_(False)` (Qt handles smooth dragging directly without conflicting with controls).
     - `setHasShadow_(True)`.
   - Applies rounded Liquid Glass backdrop (`NSGlassEffectView` / `NSVisualEffectView`, `corner_radius=20.0`, `unified_titlebar=False`).
   - Re-orders front via `orderFrontRegardless()` when requested (without activating `NSApp`).
2. `set_macos_activation_policy(accessory: bool) -> bool`:
   - Calls `NSApp.setActivationPolicy_(NSApplicationActivationPolicyAccessory if accessory else NSApplicationActivationPolicyRegular)`.
   - Tracks current policy to avoid redundant AppKit transitions (no-op if already in target policy).
   - When switching to `Regular` (`accessory=False`), callers subsequently invoke `NSApp.activateIgnoringOtherApps_(True)` and raise `MainWindow`.

### 6.3 `src/macos_support/__init__.py` — Carbon Global Shortcut Registry + `NSEvent` Fallback
Extend macOS global shortcut handling cleanly without breaking the existing `RegisterHotKey` (`F9`–`F12`, `D`, `S`) Win32 shim:
- Add `_CARBON_HOTKEYS: dict[int, tuple[str, object, Callable[[], None]]]` and `_CUSTOM_SHORTCUTS: dict[str, tuple[int, frozenset[str], Callable[[], None]]]` guarded by `_HOTKEY_LOCK`.
- Add `register_macos_shortcut(name: str, keycode: int, modifiers: Iterable[str], callback: Callable[[], None]) -> str` (returns `'carbon'` or `'nsevent'`) and `unregister_macos_shortcut(name: str) -> None`:
  - **Primary (`carbon`):** Uses `ctypes` against `/System/Library/Frameworks/Carbon.framework/Carbon` (`GetApplicationEventTarget`, `InstallEventHandler` for `kEventClassKeyboard`/`kEventHotKeyPressed`, `RegisterEventHotKey`, `UnregisterEventHotKey`, keeping a module-level strong reference to the `CFUNCTYPE` handler and mapping `{'option': optionKey, 'control': controlKey, 'shift': shiftKey, 'command': cmdKey}`). Consumes the keypress globally across all apps (including Secure Input and without Accessibility permission).
  - **Fallback (`nsevent`):** If Carbon fails to load or `RegisterEventHotKey` returns non-zero `OSStatus`, registers in `_CUSTOM_SHORTCUTS` backed by `ensure_cocoa_hotkey_monitor()`. Uses `_mac_custom_flags_match(required_modifiers, ns_flags)` checking all 4 modifiers masked by `NSEventModifierFlagDeviceIndependentFlagsMask`. Local monitor returns `None` to swallow matched events.
- `FloatingHudController` wraps its callback in `QTimer.singleShot(0, ...)` so native event callbacks never manipulate Qt widgets re-entrantly.

### 6.4 `config.py` — `macOS Config` Additions
Extend `macos_config_option` in `config.py` (preserving existing keys `'Game Language'` and `'Screen Aspect Ratio'`):
- `'Floating Mode on Launch': True` (bool switch)
- `'Floating Panel Shortcut': 'Option+Space'` (`drop_down` with options `['Option+Space', 'Cmd+Shift+O', 'Option+Backquote', 'Option+K', 'Disabled']`)
- Matching `config_description` entries for both keys.

### 6.5 `src/macos_support/qt_ui.py` — Startup, Full Window Close, Language Rebuild, Dialogs
1. **Attach `FloatingHudController` inside `mac_mw_init`:**
   - Creates `self._macos_floating_controller = install_floating_hud(self)`.
   - Updates `tray_menu.py` and `menu_bar.py` integration.
2. **Startup intercept (`App.do_show_main` patch in `qt_ui.py`):**
   - When `Floating Mode on Launch` is `True` (read from `self.global_config.get_config('macOS Config')`):
     - Calls `self._create_main_window()`.
     - Runs the one-time runtime bootstrap normally performed by `MainWindow.showEvent` (`self.main_window.shown = True`, `og.ok.start_runtime()`, `self.main_window._check_okscript_args()`, `QTimer.singleShot(POST_SHOW_STARTUP_DELAY_MS, self.main_window._post_show_startup)`), plus kills launcher if `KILL_LAUNCHER_AFTER_START` is set.
     - Does **not** show `MainWindow`; instead calls `self.main_window._macos_floating_controller.enter_floating_mode_on_launch()` (switches `NSApp` to `Accessory` and shows the floating panel).
   - When `Floating Mode on Launch` is `False`: runs original `do_show_main()` unchanged (opens Full Window normally, while the floating panel remains available anytime via shortcut or tray).
3. **Full Window `closeEvent` intercept (`mac_mw_close_event`):**
   - If `self.app.exit_event.is_set()` (true app quit via tray Quit / `⌘Q` / menu bar Quit): disposes `_macos_floating_controller` and calls original `closeEvent`.
   - Otherwise, when floating HUD controller is installed: ignores close, hides `MainWindow`, and calls `_macos_floating_controller.on_full_window_hidden()` (switches `NSApp` back to `Accessory` so the floating panel continues floating above full-screen games).
4. **Full Window `dispose()` intercept (for language switching `App._apply_language`):**
   - Calls `_macos_floating_controller.dispose()` before `orig_mw_dispose(self)` so old `FloatingHudPanel`, `communicate` connections, and shortcut callbacks are cleanly destroyed before the replacement `MainWindow` is constructed.
5. **Startup permission & update dialogs when in Floating Mode:**
   - If `check_permissions_on_launch` detects missing Screen Recording / Accessibility permissions (or `check_for_updates_on_launch` finds a new version) while `MainWindow` is hidden in `Accessory` mode: pass `parent=None` (or temporarily switch to `Regular` while the modal dialog is open and restore `Accessory` when closed if `MainWindow` is still hidden) so the dialog is visible and clickable rather than hidden behind an invisible parent `MainWindow`.

### 6.6 `src/macos_support/tray_menu.py` & `src/macos_support/menu_bar.py`
- **`tray_menu.py`:**
  - Add **`Toggle Floating Panel (⌥Space)`** (`顯示／隱藏懸浮視窗` / `显示／隐藏悬浮窗口`) action right above **`Show Full Window`** (`顯示完整視窗` / `显示完整窗口`), showing the live configured shortcut hint.
  - Ensure `_show_main_window()` routes through `main_window._macos_floating_controller.open_full_window()` when installed so it switches `NSApp` to `Regular` before showing `MainWindow`.
- **`menu_bar.py`:**
  - Under the `Window` menu, add **`Toggle Floating Panel`** (`顯示／隱藏懸浮視窗` / `显示／隐藏悬浮窗口`).

### 6.7 Internationalization (`i18n/zh_TW` & `i18n/zh_CN`)
- Add `zh_TW` and `zh_CN` translations in `i18n/zh_TW/LC_MESSAGES/ok.po` and `i18n/zh_CN/LC_MESSAGES/ok.po` (and compile `.mo`) for the new `macOS Config` keys, descriptions, and dropdown options (`Floating Mode on Launch`, `Floating Panel Shortcut`, `Option+Space`, `Cmd+Shift+O`, `Option+Backquote`, `Option+K`, `Disabled`).
- Keep `FloatingHudPanel` internal UI labels localized via `_STRINGS` dictionary (`en` / `zh_TW` / `zh_CN`) using `get_ui_locale_name()` (matching `tray_menu.py` and `menu_bar.py` conventions).

---

## 7. Lifecycle & Edge Case Matrix

| Scenario | Expected Behavior |
|---|---|
| App launch (`Floating Mode on Launch = True`) | `MainWindow` created hidden; `og.ok.start_runtime()` & `_post_show_startup()` run once; `NSApp` set to `Accessory`; `FloatingHudPanel` shown on top of current Space (including full-screen game). |
| Press `⌥Space` while Wuthering Waves is in native macOS Full Screen | Carbon hotkey consumes `⌥Space` (no `\u00A0` leak) and toggles panel shown/hidden right over the full-screen game Space without switching Spaces or deactivating the game. |
| Click header `▶ / ⏸` button | Mirrors `RunBar`: starts/unpauses engine when idle/paused, pauses when running, cancels when launching. |
| Flip a Trigger switch ON while game is connected & engine is paused | Enables trigger AND auto-unpauses engine via `start_controller.start()` so it runs immediately. |
| Flip a Trigger switch ON while game is disconnected | Enables trigger without launching the game unexpectedly; user clicks header `▶` when ready. |
| One-Time Task Running: 1× tap vs 2× tap vs 2.0s hold | 1× tap (<300ms) pauses immediately; 2× tap within 450ms stops; holding 2.0s fills circular progress ring to 360° and stops (releasing at 1.2s cancels ring with no state change). |
| One-Time Task Paused: 1× tap (after 450ms) vs 2× tap / 2.0s hold | 1× tap resumes; 2× tap within 450ms or 2.0s hold stops. |
| Click `Start` on a task with unacknowledged `first_run_alert` | Opens Full Window (`Regular` policy) to present the confirmation modal cleanly, then runs the task. |
| Click `↗` (Expand) or tray `Show Full Window` | Switches `NSApp` to `Regular`, activates OK-WW, shows & raises `MainWindow`. Floating panel visibility is preserved (not force-hidden). |
| Click red close button on Full Window | Hides `MainWindow`, switches `NSApp` back to `Accessory` (background tasks & floating panel keep running). |
| Click tray `Exit` or press `⌘Q` (Full Window focused) | Sets `exit_event`, disposes `FloatingHudPanel` & Carbon/NSEvent shortcuts, quits OK-WW cleanly. |
| Change `Floating Panel Shortcut` in `macOS Config` | Immediately unregisters old shortcut, registers new shortcut, and updates tray label & log placeholder without restart. |
| Change UI Language in Settings | `MainWindow.dispose()` tears down old `FloatingHudPanel` & listeners; new `MainWindow` installs a fresh localized `FloatingHudPanel` preserving visibility state. |
| External monitor unplugged between sessions | `clamp_panel_position` clamps restored `(x, y)` inside the current screen's `availableGeometry()`. |
| Missing Screen Recording / Accessibility permission on launch | Permission dialog opens visibly on screen (not hidden under invisible `MainWindow`); once dismissed, returns to `Accessory` if Full Window stays hidden. |

---

## 8. Testing & Verification Strategy

1. **Pure-Python Unit Tests (`tests/TestFloatingPanel.py`):**
   - `SHORTCUT_PRESETS` parsing, `_mac_custom_flags_match` exact modifier matching (negative case: `Cmd+Option+Space` must not match `Option+Space`), and mocked Carbon `RegisterEventHotKey` + `NSEvent` fallback registration/unregistration.
   - `FloatingPanelState` atomic save/load round-trip and corrupt-JSON fallback.
   - `clamp_panel_position` across normal, negative/off-screen, and shrunk-monitor geometries.
   - `LogRingBuffer` filtering (`DEBUG` dropped, `INFO`/`WARNING`/`ERROR` retained, capped at `maxlen=50`, prefix stripping, Chinese/English UTF-8 preservation).
   - `compute_game_status` across disconnected, starting, connected with resolution, connected without resolution, and FPS tooltip states.
   - `should_auto_unpause_on_trigger` across connected/disconnected and paused/running combinations.
   - `TaskActionGestureController` (deterministic fake clock): 1× tap pause, 2× tap within `450ms` stop, `2.0s` long-press ring progress & completion stop (no double trigger on release), early release cancel at `1.2s`, paused 1× resume vs paused 2×/2.0s stop, queued cancel.
   - Mocked PyObjC tests for `configure_macos_floating_panel` (verifies `NonactivatingPanel`, `NSStatusWindowLevel`, `CanJoinAllSpaces | FullScreenAuxiliary`, `setHidesOnDeactivate_(False)`, `orderFrontRegardless`) and `set_macos_activation_policy` (`Accessory` ↔ `Regular` deduplication).
2. **Offscreen PySide6 Widget Tests (`QT_QPA_PLATFORM=offscreen` in `tests/TestFloatingPanel.py`):**
   - `FloatingHudPanel` builds with zero `×` button, has `expand_button`, `master_toggle_button`, `status_pill`, `Triggers` | `Tasks` pill tabs, and bottom log viewer.
   - Switching tabs flips `QStackedWidget` index and updates persisted tab state.
   - Toggling a Trigger switch calls `set_trigger_enabled` (and auto-unpauses when connected + paused); external `communicate.task` updates switch state silently without recursion.
   - One-Time Task `_TaskGestureButton` triggers `start_task`, 1× `pause`, 2×/hold `stop`, and **never hides** the panel.
   - Emitting `communicate.log` appends formatted rows to the bottom log card.
   - `FloatingHudController` lifecycle: launch bootstrap runs `start_runtime()` once without showing `MainWindow`; `open_full_window()` switches policy to `Regular` and shows `MainWindow`; closing `MainWindow` hides it and returns to `Accessory`; `dispose()` cleans up signals and shortcuts.
3. **Syntax & Regression Checks:**
   - `python3 -m py_compile` on all modified/created `.py` files.
   - `polib` duplicate-free check + `.mo` compilation across all 5 `i18n/*/LC_MESSAGES/ok.po` files.
   - Run existing macOS & task test suites + GitHub Actions `Syntax Check`.

---

## 9. Left to the Builder & Summary of Builder Calls

### Summary of Builder Calls Made (please double-check while reviewing)
- **Global shortcut consumption:** Carbon `RegisterEventHotKey` is the primary backend so `Option+Space` is consumed globally without leaking `\u00A0`, with automatic fallback to `NSEvent` if registration conflicts.
- **Single-button Pause/Stop timing:** Release `< 300ms` pauses immediately and opens a `450ms` double-tap escalation window to Stop; holding `2.0s` draws a circular ring and stops immediately on completion (releasing between `300ms` and `2000ms` cancels safely).
- **Auto-unpause guard:** Flipping a Trigger switch ON only calls `start_controller.start()` when Wuthering Waves is already connected (so enabling a trigger with the game closed won't unexpectedly launch it).
- **Dedicated persistence file:** Panel `(x, y)` and active tab live in atomic `configs/floating_panel.json` rather than `ok_config`, so `ok-script`'s `Config.verify_config()` never strips custom keys.

### Implementation Details Left to the Builder
- Exact QSS color tokens, shadow alpha, pill corner radii, icon glyphs (e.g., SF-style vector / Unicode / `ok.ui.qt.kit.icons` glyphs), circular ring stroke width/colors, and row padding within the `360 × 480` compact card.
- Whether the bottom log card uses a read-only `QPlainTextEdit` with `QTextCharFormat` coloring or stacked `QLabel` rows inside a `QScrollArea`.
- Exact spacing between the `Triggers` and `Tasks` rows and subtle fade/hover styles.
- How `communicate.global_config` (or `Config.__setitem__`) triggers `sync_shortcut_from_config()` on live shortcut edits.
