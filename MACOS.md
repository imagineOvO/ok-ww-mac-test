# Running OK-WW on macOS (Apple Silicon)

This fork adds native macOS (Apple Silicon) support targeting the official Mac App Store *Wuthering Waves* client (`/Applications/WutheringWaves.app`).

> **Note on foreground mode:** Unlike Windows (`PostMessage`), macOS does not support sending background input to 3D Metal/Unreal windows while unfocused. While tasks are running on macOS, OK-WW keeps *Wuthering Waves* in the foreground and controls your real cursor and keyboard.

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

- **Display Mode:** Windowed at a `16:9` aspect ratio (e.g., `1280×720` or `1920×1080`). OK-WW automatically strips the macOS title bar and scales `2x` Retina captures back to logical screen coordinates.
- **HDR / Night Shift / True Tone:** Turn off HDR if colors look washed out during template/color checks.
- **Hotkeys:** Keep the default PC keyboard/mouse hotkeys (or configure them in **Settings → Game Hotkey**).
- **In-Game Language (`macOS Config`):** The Mac App Store global client always uses `"WutheringWaves"` as its owner name. If your in-game UI is Simplified or Traditional Chinese, open **Settings → macOS Config** and change **Game Language** from `Auto` to `zh_CN` or `zh_TW`.

---

## 4. Capture, Input & Stopping Tasks

- **Capture Backends:**
  - `SCK` (default): `ScreenCaptureKit` stream in sRGB BGR with the cursor hidden so the mouse pointer never blocks template matching or OCR.
  - `CGWindow`: `CGWindowListCreateImage` fallback in sRGB BGR.
- **Input Backend:**
  - `Quartz` (default): Foreground `Quartz` `CGEvent` injection with modifier preservation (`Alt+Click`, etc.).
- **Emergency Stop / Pause:** Use the configured **Start/Stop** global hotkey (`F9`–`F12` in **Settings → Basic Options**) at any time to pause/stop tasks.
