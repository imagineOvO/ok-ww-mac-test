# Running OK-WW on macOS (Apple Silicon)

[← Back to README](README.md)

This fork (`imagineOvO/ok-ww-mac-test`) provides native **Apple Silicon macOS** support for [ok-oldking/ok-wuthering-waves](https://github.com/ok-oldking/ok-wuthering-waves) (synced through upstream **`v4.0.1`**, `ok-script==3.0.34`). A single arm64 `.dmg` supports both the Mac App Store **Global** (`WutheringWaves.app`) and **CN** (`鸣潮.app`) clients.

> **Foreground mode:** Windows-only subsystems (Win32 `PostMessage`/`Pynput`, `WGC`/`BitBlt`, ADB/emulators, Cloud Game/Browser mode, OpenVINO/DirectML/CUDA, and Windows Task Scheduler) are intentionally removed. Because macOS does not allow background input injection into unfocused 3D Metal/Unreal windows, OK-WW keeps *Wuthering Waves* in the foreground and drives input via `Quartz`.

---

## 1. Prerequisites & Installation

- **Apple Silicon Mac** (M1/M2/M3/M4+) with *Wuthering Waves* installed from the Mac App Store (`/Applications/WutheringWaves.app` or `/Applications/鸣潮.app`).

### DMG Install (Recommended)

1. Download `ok-ww-macos-arm64-*.dmg` from [Releases](https://github.com/imagineOvO/ok-ww-mac-test/releases) (or the `ok-ww-macos-arm64-dmg` artifact in [Actions](https://github.com/imagineOvO/ok-ww-mac-test/actions)).
2. Mount the `.dmg` and drag `OK-WW.app` into `/Applications`.
3. If Gatekeeper blocks first launch, right-click `OK-WW.app` → **Open**, or run:
   ```bash
   xattr -cr /Applications/OK-WW.app
   ```
4. User settings, Echo builder checkpoints, and logs are saved under `~/Library/Application Support/OK-WW/`.

### Run from Source

Requires [`uv`](https://docs.astral.sh/uv/) and **Python 3.12** (`>=3.11` supported; 3.12 recommended):

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e .
.venv/bin/python main.py                  # Launch GUI (floating HUD by default)
.venv/bin/python main.py -t DailyTask -e  # Run a task directly and exit
```

### Build a Local `.dmg`

`.github/scripts/build_macos_dmg.py` requires `uv`'s managed standalone CPython 3.12 (not Python.org framework builds):

```bash
uv python install --python-preference only-managed 3.12
STANDALONE_PY=$(uv python find --no-project --python-preference only-managed 3.12)
uv run --python "$STANDALONE_PY" --no-project .github/scripts/build_macos_dmg.py \
  --python "$STANDALONE_PY" --output-dir dist --verify-dmg
```

When the `OK-WW Code Signing` identity is present in your login keychain, the build script signs the bundle with it automatically so macOS TCC permissions persist across updates; otherwise it falls back to ad-hoc signing.

---

## 2. Required macOS Permissions

OK-WW checks both permissions on **every launch** and prompts if either is missing. Enable them in **System Settings → Privacy & Security** for `OK-WW.app` (or for your terminal/IDE when running from source):

1. **Screen & System Audio Recording** — used by `ScreenCaptureKit` (`SCK`) and `CGWindow` to capture the game window.
2. **Accessibility** — used by `Quartz` (`CGEvent`) and `AXUIElement` to move/click the cursor, send keys, and raise/resize the game window.

Restart OK-WW (and your terminal/IDE if prompted) after toggling either permission. Builds signed with the persistent `OK-WW Code Signing` identity retain these TCC grants across in-app updates.

---

## 3. Floating HUD Panel & Menu Bar Controls

By default (`Floating Mode on Launch: True`), OK-WW opens directly into a compact, non-activating floating HUD overlay without stealing focus from the game:

- **Full-Screen Overlay:** Compact frameless `380×420` Liquid Glass `NSPanel` (`NSStatusWindowLevel`, joins all Spaces including full-screen *Wuthering Waves*) with slim Apple-style pill scrollbars and right-elided long task titles so toggles and action buttons never clip. It never auto-hides and has no close button — toggle visibility anytime with your global shortcut.
- **Global Shortcut (Live Hot-Swap):** Registered via native Carbon `RegisterEventHotKey` (with `NSEvent` fallback). Default is **`⌥Space`** (`Option+Space`). Click the recorder in **Settings → macOS Config → Floating Panel Shortcut** to capture any key combination (or press `Backspace` / `✕` to disable) — changes apply immediately without restarting OK-WW.
- **Header Controls & Mutual Exclusivity:**
  - Top-left **`↗`**: Opens the **Full Window** and automatically closes the Floating HUD (and clicking the **`↙`** button in the Full Window title bar — or closing the Full Window — hides the Full Window and switches back to Accessory/floating mode without quitting).
  - Top-right **`▶ / ⏸`**: Master Start/Pause toggle.
  - **Game Window Status pill**: Live connection state for *Wuthering Waves*.
- **Body Pill Tabs:**
  - **`Triggers`**: Toggle trigger tasks (`AutoCombatTask`, `AutoPickTask`, etc.); automatically unpauses when the game window connects.
  - **`Tasks`**: Launch and control one-time tasks with a single gesture button — **`1×` tap = Pause/Resume**, **`2×` tap (within `450ms`) or `2.0s` hold (circular progress ring) = Stop**.
- **Menu Bar (Tray) & Hotkeys:** Click the OK-WW menu bar icon to inspect live/paused/queued tasks and elapsed time, pause/resume/stop, launch tasks from **Start On-Demand Task**, or toggle the Floating Panel. Emergency Start/Stop hotkeys (`F9`–`F12`) remain active in **Settings → Basic Options**.

---

## 4. 5-Card Echo Auto-Farmer & Upgrader (`CharacterEchoTask`)

The legacy `EnhanceEchoTask` (`批次強化聲骸`) has been replaced with **`✨ Echo Auto-Farmer & Upgrader`** (`CharacterEchoTask`), a completely local, Prydwen-free 5-card Echo Set Builder:

- **Inline 5-Card Editor:** Configure all 5 Echo slots directly in task Settings — pick the **Sonata set** (with bundled icons from `icons/sonata/`), **4-Cost Echo**, **main stat**, and **useful substat checklist chips** (with an *Apply to all 5* shortcut and live checkpoint badges).
- **Persistent Checkpoints:** Progress saves atomically to `configs/echo_builder/checkpoint.json` (under `~/Library/Application Support/OK-WW/` when running the `.app`), surviving restarts. Use `Clear` or `Reset All Checkpoints` inside the editor whenever starting a new character build.
- **Rule Controls:** Tune `Min Useful Substats`, `Require Double Crit`, `First Substat Must Be Useful`, `Early Cut Before Double Crit`, and optional `Min Crit Value`.
- **Farming & Stamina Policy:** Automatically falls back to 4C Boss farming, daily Nightmare Nests (for Nightmare-only sets), or Tacet Suppressions when matching `+0` pieces or EXP/Tuners run low. `Backup Stamina Mode` offers a 4-way backup Waveplate policy and **never spends Astrite**.
- **Safe Recycling:** Uses salvage-only Echo recycling aligned to the Echo bag tab and stops on duplicate pages rather than discarding locked or kept pieces.

---

## 5. Recommended Game & macOS Settings

- **Display Mode:**
  - **Built-in MacBook display (`16:10`):** Windowed (e.g., `1280×800`) or fullscreen (e.g., `2560×1600` / `2940×1846`).
  - **External `16:9` display:** Windowed or fullscreen (e.g., `1280×720` or `1920×1080`).
  - OK-WW automatically strips the macOS title bar and scales `2x` Retina captures back to logical coordinates.
- **`Settings → macOS Config`:**
  - **`Game Language`:** `Auto` (default), `zh_CN`, `en_US`, or `zh_TW`. Override manually when the Mac App Store client owner name (`"WutheringWaves"`) differs from your in-game UI language.
  - **`Screen Aspect Ratio`:** `Auto` (default; accepts both `16:10` and `16:9`), or lock to `16:10` / `16:9`.
  - **`Floating Mode on Launch`:** Launch straight into the Floating HUD (`True` by default).
  - **`Floating Panel Shortcut`:** Global hotkey to show/hide the Floating HUD (`Option+Space` by default).
- **Color & Visual Quality:** Turn off HDR, Night Shift, and True Tone if template or color matching looks washed out or misses detections. Keep default game brightness and close third-party screen overlays.
- **Gameplay Requirements:**
  - Keep the game running at a stable **60 FPS**.
  - Disable **Auto-Run** in game settings.
  - Match any remapped keys in **Settings → Game Hotkey**.
  - Equip a **main Echo on every party member** so `AutoCombatTask` detects Echo skills reliably.
- **macOS Client Notes:** `DailyTask` opens Battle Pass (`先約電臺`) via the **ESC Terminal third icon** (since macOS lacks the Windows `Alt` shortcut). `MergeEchoTask` switches explicitly to the Echo tab before checking the 1000-Echo limit dialog. `AutoCombatTask` uses top-anchored Boss HP bar checks (`vcenter=False`) for `16:10` and windowed frames.

---

## 6. Architecture, Notifications, Auto-Updater & CI

- **Capture Backends:**
  - `SCK` (default): `ScreenCaptureKit` stream in sRGB BGR with cursor hidden.
  - `CGWindow`: `CGWindowListCreateImage` fallback in sRGB BGR.
- **Input Backend:** `Quartz` (`CGEvent`) foreground HID input with modifier preservation.
- **UI Styling:** Qt `Fusion` style with Apple HIG spacing, adaptive master-detail `TasksPage`, compact `?` help popovers, and macOS system fonts (`PingFang TC` / `PingFang SC` / `SF Pro Text`).
- **Notifications (macOS Notification Center):**
  - **Task Finished:** Status and elapsed time (`Glass` sound).
  - **Disruption Cautions:** Sent separately (`Basso` sound) only on warnings, errors, or mid-run stops.
- **Auto-Updater:** Checks GitHub Releases on launch (and via **OK-WW → Check for Updates…**), downloads the newer `.dmg`, verifies SHA-256, replaces `OK-WW.app`, and relaunches. Supports pre-release tags such as `v4.0.1-mac.2` (note: unversioned `dev-*` builds skip automatic update prompts to prevent loops).
- **CI/CD Workflows:**
  - [`.github/workflows/test.yml`](.github/workflows/test.yml): `Syntax Check` (`ubuntu-latest`) on push/PR; full pytest + isolated `TaskTestCase` suites + offscreen GUI smoke check + persistent signing + `--verify-dmg` on `macos-26` (or `macos-15` via `workflow_dispatch`) for `v*` tags and manual runs.
  - [`.github/workflows/publish-artifact.yml`](.github/workflows/publish-artifact.yml): Publishes a verified `.dmg` artifact from an existing Actions run to a GitHub Release tag using `ubuntu-latest`.
