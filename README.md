<div align="center">
  <img src="icons/icon.png" width="140" alt="OK-WW logo"/>
  <h1>OK-WW for macOS (Apple Silicon)</h1>
  <p>
    Native Apple Silicon macOS port of <a href="https://github.com/ok-oldking/ok-wuthering-waves">ok-wuthering-waves</a> — image-recognition automation for <em>Wuthering Waves</em> powered by <a href="https://ok-script.com">ok-script</a>.
    <br/>
    <a href="https://github.com/ok-oldking/ok-wuthering-waves">ok-wuthering-waves</a> 的原生 <strong>macOS (Apple Silicon)</strong> 移植版，基于图像识别与 <a href="https://ok-script.com">ok-script</a> 实现《鸣潮》自动化。
  </p>

  <p>
    <img src="https://img.shields.io/badge/platform-macOS%20Apple%20Silicon-black?logo=apple" alt="macOS Apple Silicon"/>
    <img src="https://img.shields.io/badge/python-3.12-3776AB?logo=python&logoColor=white" alt="Python 3.12"/>
    <img src="https://img.shields.io/badge/upstream-v4.0.1-0A7ACA" alt="Upstream v4.0.1"/>
    <a href="https://github.com/imagineOvO/ok-ww-mac-test/releases"><img src="https://img.shields.io/badge/downloads-Releases-2EA043?logo=github" alt="Releases"/></a>
    <a href="https://discord.gg/vVyCatEBgA"><img src="https://img.shields.io/discord/296598043787132928?color=5865f2&label=Discord" alt="Discord"/></a>
  </p>

  <p>
    <a href="#english">English</a> |
    <a href="#中文说明">中文说明</a> |
    <a href="MACOS.md">Detailed macOS Guide (MACOS.md)</a> |
    <a href="https://github.com/imagineOvO/ok-ww-mac-test/releases">Releases</a> |
    <a href="https://github.com/imagineOvO/ok-ww-mac-test/actions">Actions</a> |
    <a href="https://github.com/imagineOvO/ok-ww-mac-test/commits/main">Commits</a>
  </p>
</div>

---

## English

### Overview

This repository is the **macOS (Apple Silicon)** fork of [ok-oldking/ok-wuthering-waves](https://github.com/ok-oldking/ok-wuthering-waves) (synced through upstream **`v4.0.1`** and `ok-script==3.0.34`). A single arm64 `.dmg` build supports both the Mac App Store **Global** (`WutheringWaves.app`) and **CN** (`鸣潮.app`) clients.

All automation runs purely via screen capture and simulated UI input — **no memory reading, no game file modification**. Windows-only subsystems (Win32 `PostMessage`/`Pynput`, `WGC`/`BitBlt`, ADB/emulators, Cloud Game/Browser mode, OpenVINO/DirectML/CUDA, and Windows Task Scheduler) are intentionally removed for a clean native macOS experience.

### Key Features

- **Floating HUD Panel (Full-Screen Overlay)**
  - Compact frameless `380×420` Liquid Glass `NSPanel` (`NSStatusWindowLevel`) with Apple-style pill scrollbars that floats above *Wuthering Waves* even in full-screen Spaces and never auto-hides.
  - Record **any** global shortcut freely in **Settings → macOS Config** (default **`⌥Space`**) — hot-swaps immediately with no restart required.
  - Mutually exclusive with the Full Window: **`↗`** opens the Full Window and hides the HUD; the matching **`↙`** toolbar button in the Full Window switches straight back to the HUD. Provides master **`▶ / ⏸`**, live **Game Window Status** pill, **`Triggers`** (auto-unpauses when connected), and **`Tasks`** (`1×` tap Pause, `2×` tap or `2.0s` hold circular ring Stop).
- **5-Card Character Echo Auto-Farmer & Upgrader (`CharacterEchoTask`)**
  - Replaced legacy `EnhanceEchoTask` with a fully local, Prydwen-free 5-card Echo Set Builder (`configs/echo_builder/`).
  - Pick each slot's Sonata set (with bundled icons), 4-Cost Echo, main stat, and useful substat checklist chips directly inside Settings.
  - Supports persistent checkpoints across restarts, a 4-way backup Waveplate policy (**never spends Astrite**), and salvage-only recycling.
- **Native macOS Capture, Input & Display Adaptation**
  - Captures via `ScreenCaptureKit` (`SCK`, cursor hidden, sRGB BGR) with `CGWindow` fallback; drives foreground input via `Quartz` (`CGEvent`) and manages windows via `AXUIElement` with automatic title-bar stripping and `2x` Retina scaling.
  - Supports MacBook **`16:10`** and external **`16:9`** monitors (`Auto`, `16:10`, or `16:9`), plus macOS-specific game fixes (Battle Pass via ESC Terminal third icon, Echo bag tab switching, top-anchored `16:10` Boss HP bar & Abyss start marker guards, and Anna Sub-DPS rotation).
- **Apple HIG UI, Notifications, Persistent Signing & Auto-Updater**
  - Qt `Fusion` UI with macOS system fonts (`PingFang TC` / `PingFang SC` / `SF Pro Text`), adaptive master-detail layouts, and separated Notification Center alerts (`Glass` sound for completed tasks, `Basso` sound for warnings/errors/mid-run stops).
  - Persistent `OK-WW Code Signing` keeps Screen Recording and Accessibility TCC permissions intact across updates, paired with a built-in launch update checker and direct `.dmg` self-updater (**OK-WW → Check for Updates…**).

### Installation & Usage

#### Option 1: DMG Install (Recommended)

1. Download `ok-ww-macos-arm64-*.dmg` from [Releases](https://github.com/imagineOvO/ok-ww-mac-test/releases) (or the latest [Actions](https://github.com/imagineOvO/ok-ww-mac-test/actions) artifact `ok-ww-macos-arm64-dmg`).
2. Open the `.dmg` and drag `OK-WW.app` into `/Applications`.
3. If macOS Gatekeeper blocks the first launch, right-click `OK-WW.app` → **Open**, or run:
   ```bash
   xattr -cr /Applications/OK-WW.app
   ```
4. Grant **Screen & System Audio Recording** and **Accessibility** permissions in **System Settings → Privacy & Security**. OK-WW checks both on every launch.

User configs, Echo builder checkpoints, and logs are stored in `~/Library/Application Support/OK-WW/`.

#### Option 2: Run from Source

Requires an Apple Silicon Mac (M1+) with [`uv`](https://docs.astral.sh/uv/) and **Python 3.12** (`>=3.11` supported; 3.12 recommended):

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e .
.venv/bin/python main.py                  # Launch GUI (floating HUD by default)
.venv/bin/python main.py -t DailyTask -e  # Run a task directly and exit
```

#### Option 3: Build a Local `.dmg`

Local `.dmg` packaging requires `uv`'s managed standalone CPython 3.12:

```bash
uv python install --python-preference only-managed 3.12
STANDALONE_PY=$(uv python find --no-project --python-preference only-managed 3.12)
uv run --python "$STANDALONE_PY" --no-project .github/scripts/build_macos_dmg.py \
  --python "$STANDALONE_PY" --output-dir dist --verify-dmg
```

For GitHub Actions builds, see [`.github/workflows/test.yml`](.github/workflows/test.yml) (build/test/sign/verify) and [`.github/workflows/publish-artifact.yml`](.github/workflows/publish-artifact.yml) (publish an existing artifact to a release tag).

### Tasks & CLI

Run any registered task headlessly from the CLI with `-t <TaskClass>` (and optional `-e` to exit when finished):

```bash
/Applications/OK-WW.app/Contents/MacOS/OK-WW -t DailyTask -e
```

**One-Time Tasks (`onetime_tasks`)**

| Class | Task Name |
| --- | --- |
| `DailyTask` | 📅 Daily Task |
| `FarmEchoTask` | 🌀 Farm 4C Echo in Dungeon/World |
| `NightmareNestTask` | 🌙 Nightmare Nest Task |
| `TacetTask` | 🌊 Tacet Suppression |
| `ForgeryTask` | ⚒️ Forgery Challenge |
| `SimulationTask` | 🧪 Simulation Challenge |
| `CultivationTask` | Cultivation Resource Farm |
| `MultiAccountDailyTask` | 👥 Multi Account Daily Task |
| `MultiAccountConfigTask` | Multi Account Config Task |
| `MergeEchoTask` | ♻️ Merge Discarded Echoes |
| `CharacterEchoTask` | ✨ Echo Auto-Farmer & Upgrader |
| `ChangeEchoTask` | 🎛️ 批量修改声骸主属性(仅支持简中游戏语言) |
| `GardenTask` | 🎡 自动周常乐园 |

**Trigger Tasks (`trigger_tasks`)**

| Class | Task Name |
| --- | --- |
| `AutoCombatTask` | ⚔️ Auto Combat |
| `AutoPickTask` | 🌸 Auto Pick |
| `AutoLoginTask` | 🔑 Auto Login |
| `AutoDialogTask` | ⏭️ Skip Dialog during Quests |
| `FastTravelTask` | ✈️ Fast Travel |

### Notes & Troubleshooting

- **Foreground mode:** macOS does not allow background input injection into unfocused 3D Metal/Unreal windows. Keep *Wuthering Waves* in the foreground while tasks run; pause or stop anytime with `F9`–`F12`, the Floating HUD (`⌥Space`), or the menu bar icon.
- **`Settings → macOS Config`:** Configure `Game Language` (`Auto`, `zh_CN`, `en_US`, `zh_TW`), `Screen Aspect Ratio` (`Auto`, `16:10`, `16:9`), `Floating Mode on Launch`, and `Floating Panel Shortcut`.
- **Display & color:** Disable HDR, Night Shift, and True Tone if template or color matching behaves unexpectedly. Keep default game brightness and turn off extra overlays.
- **In-game requirements:** Keep a stable **60 FPS**, turn **Auto-Run** off, match any customized hotkeys in **Settings → Game Hotkey**, and equip a **main Echo on every party member** (required for `AutoCombatTask`).

See **[MACOS.md](MACOS.md)** for full setup details, Echo Auto-Farmer notes, and architecture documentation.

---

## 中文说明

### 简介

本仓库是 [ok-oldking/ok-wuthering-waves](https://github.com/ok-oldking/ok-wuthering-waves) 的 **macOS (Apple Silicon)** 原生移植分支（已同步上游至 **`v4.0.1`**，`ok-script==3.0.34`）。单个 arm64 `.dmg` 安装包同时兼容 Mac App Store **国际服**（`WutheringWaves.app`）与 **国服**（`鸣潮.app`）客户端。

程序完全基于图像识别与系统级 UI 输入模拟运行——**无内存读取、无游戏文件修改**。已移除 Windows 专属模块（Win32 `PostMessage`/`Pynput`、`WGC`/`BitBlt`、ADB/模拟器、云游戏/浏览器模式、OpenVINO/DirectML/CUDA 以及 Windows 计划任务），提供精简的原生 macOS 体验。

### 核心特性

- **悬浮 HUD 面板（全屏置顶覆盖）**
  - 紧凑无边框 `380×420` 液态玻璃 `NSPanel`（`NSStatusWindowLevel`），配备 Apple 风格圆角滚动条，即使《鸣潮》处于全屏模式也可稳定悬浮在游戏上方，且不会自动隐藏。
  - 可在 **Settings → macOS Config** 中自由录制**任意**全局快捷键（默认 **`⌥Space`**），修改后立即生效，无需重启。
  - 与完整窗口互斥切换：**`↗`** 打开完整窗口并自动隐藏悬浮窗；完整窗口标题栏的 **`↙`** 按钮可一键切回悬浮窗。提供主 **`▶ / ⏸`** 按钮、实时**游戏窗口状态**胶囊、**`Triggers`**（连接游戏后自动取消暂停）与 **`Tasks`**（单击暂停、双击或长按 `2.0s` 进度环停止）。
- **5 卡位声骸自动刷取与强化（`CharacterEchoTask`）**
  - 移除旧版 `EnhanceEchoTask`（批量强化声骸），替换为纯本地、无 Prydwen 依赖的 5 卡位声骸套装构建器（数据保存于 `configs/echo_builder/`）。
  - 在设置页中直接为 5 个槽位选择套装（内置套装图标）、4C 声骸、主词条与有效副词条勾选清单。
  - 支持重启后断点续跑、4 档备用结晶波片策略（**绝不消耗星声**）以及仅分解（salvage-only）安全回收。
- **原生捕获、输入与显示适配**
  - 使用 `ScreenCaptureKit`（`SCK`，隐藏鼠标指针、sRGB BGR）捕获画面并提供 `CGWindow` 回退；通过 `Quartz`（`CGEvent`）执行前台键鼠操作，配合 `AXUIElement` 自动剥离标题栏并处理 `2x` Retina 缩放。
  - 同时支持 MacBook **`16:10`** 与外接 **`16:9`** 显示器（`Auto` / `16:10` / `16:9`），并包含多项 macOS 客户端修复（经由 `ESC` 终端第三图标进入先約電臺、合成声骸前切换声骸页签、`16:10` 顶部对齐 Boss 血条与深境起点模板保护，以及安娜副 C 循环优化）。
- **Apple HIG 界面、原生通知、持久签名与自动更新**
  - 采用 Qt `Fusion` 样式与系统字体（`PingFang TC` / `PingFang SC` / `SF Pro Text`），适配自适应分栏布局；接入原生通知中心并区分完成通知（`Glass`）与异常中断警告（`Basso`）。
  - 使用持久 `OK-WW Code Signing` 签名以在更新后保留录屏与辅助功能权限（TCC），内置启动更新检测与 `.dmg` 直连自更新器（**OK-WW → Check for Updates…**）。

### 安装与运行

#### 方式一：DMG 安装（推荐）

1. 从 [Releases](https://github.com/imagineOvO/ok-ww-mac-test/releases)（或最新 [Actions](https://github.com/imagineOvO/ok-ww-mac-test/actions) 构建产物 `ok-ww-macos-arm64-dmg`）下载 `ok-ww-macos-arm64-*.dmg`。
2. 打开 `.dmg`，将 `OK-WW.app` 拖入 `/Applications`。
3. 首次启动若被 Gatekeeper 拦截，右键选择「打开」，或在终端执行：
   ```bash
   xattr -cr /Applications/OK-WW.app
   ```
4. 在 **系统设置 → 隐私与安全性** 中授权 **录屏与系统录音** 与 **辅助功能**（每次启动均会自动检测）。

用户配置、声骸构建检查点与日志保存在 `~/Library/Application Support/OK-WW/`。

#### 方式二：源码运行

需要 Apple Silicon Mac（M1+）、[`uv`](https://docs.astral.sh/uv/) 与 **Python 3.12**（支持 `>=3.11`，推荐 3.12）：

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e .
.venv/bin/python main.py                  # 启动 GUI（默认悬浮 HUD）
.venv/bin/python main.py -t DailyTask -e  # 直接运行任务并在结束后退出
```

#### 方式三：本地打包 `.dmg`

本地打包需使用 `uv` 托管的独立 CPython 3.12：

```bash
uv python install --python-preference only-managed 3.12
STANDALONE_PY=$(uv python find --no-project --python-preference only-managed 3.12)
uv run --python "$STANDALONE_PY" --no-project .github/scripts/build_macos_dmg.py \
  --python "$STANDALONE_PY" --output-dir dist --verify-dmg
```

云端构建与发布工作流见 [`.github/workflows/test.yml`](.github/workflows/test.yml)（测试/构建/签名/验证）与 [`.github/workflows/publish-artifact.yml`](.github/workflows/publish-artifact.yml)（从已有构建产物发布 Release）。

### 支持任务与命令行

可通过 `-t <类名>`（配合 `-e` 完成后退出）直接从命令行启动任务：

```bash
/Applications/OK-WW.app/Contents/MacOS/OK-WW -t DailyTask -e
```

**一次性任务（`onetime_tasks`）**

| 类名 | 任务名称 |
| --- | --- |
| `DailyTask` | 📅 Daily Task（日常一条龙） |
| `FarmEchoTask` | 🌀 Farm 4C Echo in Dungeon/World（刷 4C 声骸） |
| `NightmareNestTask` | 🌙 Nightmare Nest Task（梦魇巢穴） |
| `TacetTask` | 🌊 Tacet Suppression（无音区） |
| `ForgeryTask` | ⚒️ Forgery Challenge（凝素领域） |
| `SimulationTask` | 🧪 Simulation Challenge（模拟领域） |
| `CultivationTask` | Cultivation Resource Farm（刷共鸣者材料） |
| `MultiAccountDailyTask` | 👥 Multi Account Daily Task（多账号一条龙） |
| `MultiAccountConfigTask` | Multi Account Config Task（多账号配置执行） |
| `MergeEchoTask` | ♻️ Merge Discarded Echoes（融合已弃置声骸） |
| `CharacterEchoTask` | ✨ Echo Auto-Farmer & Upgrader（5 卡位声骸自动刷取与强化） |
| `ChangeEchoTask` | 🎛️ 批量修改声骸主属性(仅支持简中游戏语言) |
| `GardenTask` | 🎡 自动周常乐园 |

**后台触发任务（`trigger_tasks`）**

| 类名 | 任务名称 |
| --- | --- |
| `AutoCombatTask` | ⚔️ Auto Combat（自动战斗） |
| `AutoPickTask` | 🌸 Auto Pick（自动拾取） |
| `AutoLoginTask` | 🔑 Auto Login（自动登录） |
| `AutoDialogTask` | ⏭️ Skip Dialog during Quests（跳过对话） |
| `FastTravelTask` | ✈️ Fast Travel（快速传送） |

### 注意事项与排错

- **前台运行模式**：macOS 暂不支持向未聚焦的 Metal/Unreal 3D 窗口发送后台输入，运行时请保持《鸣潮》处于前台；可随时通过热键 `F9`–`F12`、悬浮 HUD（`⌥Space`）或菜单栏图标暂停/停止。
- **`Settings → macOS Config`**：可配置 `Game Language`（`Auto`、`zh_CN`、`en_US`、`zh_TW`）、`Screen Aspect Ratio`（`Auto`、`16:10`、`16:9`）、`Floating Mode on Launch` 与 `Floating Panel Shortcut`。
- **显示与色彩**：若图像或颜色识别异常，请关闭 HDR、夜览（Night Shift）与原彩显示（True Tone），使用默认游戏亮度并关闭额外叠加层。
- **游戏内设置**：保持稳定 **60 FPS**，关闭**自动奔跑**；若修改过键位请在 **Settings → Game Hotkey** 同步配置；确保队伍中**每位角色都已装备主声骸**（否则 `AutoCombatTask` 无法正常运行）。

完整英文配置与架构说明请参阅 **[MACOS.md](MACOS.md)**。

---

## Disclaimer, Upstream & Credits / 免责声明与致谢

### Disclaimer / 免责声明

This software is free, open-source, and intended solely for personal learning and research (computer vision, Python, and UI automation). It interacts with the game purely by simulating standard user interface input and **never modifies game files or reads memory**. Commercial use is strictly prohibited.

本软件免费开源，仅供个人学习与交流使用，严禁用于任何商业或营利性目的。程序仅模拟常规界面交互，无内存读取、无文件修改。

> Per Kuro Games' *Wuthering Waves* Fair Play Notice / 根据库洛官方《鸣潮》公平运营声明：
> Third-party tools that disrupt fair gameplay (including automated farming, macros, speed hacks, or data modification) are strictly prohibited and may result in deducted rewards, temporary suspension, or permanent account bans.
> 严禁利用任何第三方工具破坏游戏体验（包括自动挂机、宏脚本、加速或修改数据等），违规可能导致扣除收益、冻结或永久封禁账号。

**Using this software means you accept all associated risks. / 使用本软件即表示您已阅读并同意自愿承担一切潜在风险。**

### Upstream & Windows Version / 上游与 Windows 版

- **Upstream Repository:** [ok-oldking/ok-wuthering-waves](https://github.com/ok-oldking/ok-wuthering-waves) (built on [ok-script](https://ok-script.com))
- **This macOS Fork:** [imagineOvO/ok-ww-mac-test](https://github.com/imagineOvO/ok-ww-mac-test) — [Releases](https://github.com/imagineOvO/ok-ww-mac-test/releases) | [Actions](https://github.com/imagineOvO/ok-ww-mac-test/actions) | [Commits](https://github.com/imagineOvO/ok-ww-mac-test/commits/main)
- **Windows 版下载镜像（上游官方）：** [OK-Manager](https://github.com/ok-oldking/ok-manager) · [GitHub Releases](https://github.com/ok-oldking/ok-wuthering-waves/releases/latest) · [百度网盘](https://pan.baidu.com/s/1-Hi0nBcLW9dZvg3zSpENng?pwd=vjg2)（提取码 `vjg2`） · [夸克网盘](https://pan.quark.cn/s/1315d900b582)

### Community & Credits / 社区与致谢

- **Community:** [Discord](https://discord.gg/vVyCatEBgA) · [Official Docs (ok-script.com/ok-ww)](https://ok-script.com/ok-ww) · [QQ Community](https://ok-script.com/community/?project=ok-ww)
- **Credits:** [lazydog28/mc_auto_boss](https://github.com/lazydog28/mc_auto_boss) · [ok-oldking/OnnxOCR](https://github.com/ok-oldking/OnnxOCR) · [zhiyiYo/PyQt-Fluent-Widgets](https://github.com/zhiyiYo/PyQt-Fluent-Widgets) · [Toufool/AutoSplit](https://github.com/Toufool/AutoSplit)
