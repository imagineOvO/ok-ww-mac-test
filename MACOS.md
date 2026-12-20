# Running OK-WW on macOS (Apple Silicon)

This fork adds native macOS (Apple Silicon) support targeting the official Mac App Store *Wuthering Waves* client (`/Applications/WutheringWaves.app`).

> **Note on foreground mode:** This fork is streamlined for macOS (Apple Silicon) and removes Windows-only features (Win32 `PostMessage`/`Pynput`, `WGC`/`BitBlt`, ADB/emulator backends, Cloud Game/Browser mode, OpenVINO/DirectML/CUDA, and Windows Task Scheduler). Because macOS does not support sending background input to 3D Metal/Unreal windows while unfocused, OK-WW keeps *Wuthering Waves* in the foreground and controls your real cursor and keyboard via `Quartz`.

---

## 1. Prerequisites & Installation

- **Apple Silicon Mac** (M1/M2/M3/M4+) with *Wuthering Waves* installed from the Mac App Store (`/Applications/WutheringWaves.app`).
- [`uv`](https://docs.astral.sh/uv/) (recommended) and **Python 3.12** (`onnxruntime`, `opencv-python`, and `OpenCC` require Python 3.11–3.14; 3.12 is recommended).

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e .
```

Launch the GUI:

```bash
.venv/bin/python main.py
```

---

## 2. Required macOS Permissions

Grant both permissions in **System Settings → Privacy & Security** to the app running `.venv/bin/python` (e.g., Terminal, iTerm2, VS Code, or Antigravity):

1. **Screen & System Audio Recording** — needed by `ScreenCaptureKit` (`SCK`) and `CGWindow` to read the game window.
2. **Accessibility** — needed by `QuartzInteraction` (`CGEvent`) and `AXUIElement` to move/click the mouse, send keys, and raise/resize the game window.

Restart OK-WW (and your terminal/IDE if prompted) after enabling either permission.

---

## 3. Recommended Game Settings

- **Display Mode:**
  - **Built-in MacBook display (`16:10`):** Windowed (e.g., `1280×800`) or fullscreen (e.g., `2560×1607` / `2940×1846`).
  - **External `16:9` display:** Windowed or fullscreen (e.g., `1280×720` or `1920×1080`).
  - OK-WW automatically strips the macOS title bar and scales `2x` Retina captures back to logical screen coordinates.
- **Screen Aspect Ratio (`Settings → macOS Config`):** Choose `Auto` (default, accepts both MacBook `16:10` and external `16:9`), or lock to `16:10` / `16:9`.
- **HDR / Night Shift / True Tone:** Turn off HDR if colors look washed out during template/color checks.
- **Hotkeys:** Keep the default PC keyboard/mouse hotkeys (or configure them in **Settings → Game Hotkey**).
- **In-Game Language (`macOS Config`):** The Mac App Store global client always uses `"WutheringWaves"` as its owner name. If your in-game UI is Simplified or Traditional Chinese, open **Settings → macOS Config** and change **Game Language** from `Auto` to `zh_CN` or `zh_TW`.

---

## 4. Capture, Input, Notifications & Menu Bar Controls

- **Capture Backends:**
  - `SCK` (default): `ScreenCaptureKit` stream in sRGB BGR with the cursor hidden so the mouse pointer never blocks template matching or OCR.
  - `CGWindow`: `CGWindowListCreateImage` fallback in sRGB BGR.
- **Input Backend:**
  - `Quartz` (default and only input backend): Foreground `Quartz` `CGEvent` injection with modifier preservation (`Alt+Click`, etc.).
- **Notifications (macOS Notification Center):**
  - **Task Finished:** Reports task status and elapsed time using the `Glass` sound.
  - **Disruption Cautions:** Sent separately with the `Basso` sound only when warnings, errors, or mid-run stops occur.
- **Menu Bar (Tray) Controls:** Click the OK-WW menu bar icon to view live running/paused/queued task status and elapsed time, pause/resume/stop or cancel the active task, and launch tasks directly from the **Start On-Demand Task** submenu.
- **UI Rendering:** Uses Qt's `Fusion` style with macOS system fonts (`PingFang TC`/`PingFang SC`/`SF Pro Text`) so checkbox groups and sidebar items render with accurate metrics and zero overlap.
- **Emergency Stop / Pause:** Use the configured **Start/Stop** global hotkey (`F9`–`F12` in **Settings → Basic Options**) at any time to pause/stop tasks.
