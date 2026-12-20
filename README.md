# ok-ww-mac (macOS Apple Silicon 版)

[English Guide](MACOS.md) | 中文

### 简介

在保留 [原版 ok-ww](https://github.com/ok-oldking/ok-wuthering-waves) 核心自动化功能的基础上，**为 macOS (Apple Silicon) 提供原生适配**：替换屏幕捕获与键鼠控制后端、适配 MacBook `16:10` 与外接 `16:9` 显示比例、接入原生 macOS 通知中心与菜单栏任务控制、精简 Windows 专属功能，并增加 Apple Silicon CI 与 `.dmg` 自动打包发布。

单个 `.dmg` 构建同时支持国际服（`/Applications/WutheringWaves.app`）与国服（`/Applications/鸣潮.app`）Mac App Store 客户端，并内置全部语言包（`zh_CN`、`zh_TW`、`en_US`、`ja_JP`、`ko_KR`、`es_ES`）。

代码变更：https://github.com/imagineOvO/ok-ww-mac/compare/b382a7f5...master

详细英文说明与权限配置：[MACOS.md](MACOS.md)

### 新功能与 macOS 适配

#### 原生 macOS 屏幕捕获与前台键鼠控制

- 使用 `ScreenCaptureKit`（`SCK`，隐藏光标、sRGB BGR）作为默认截图后端，并提供 `CGWindow`（`CGWindowListCreateImage`）作为回退方案。
- 使用 `Quartz` HID（`CGEvent`）前台键鼠注入，支持修饰键状态保持（如 `Alt+Click`）与 `AXUIElement` 窗口管理。
- 自动剥离 macOS 窗口标题栏并将 2× Retina 截图缩放回逻辑坐标；针对超过 2560px 宽的降采样 Retina 窗口使用实际像素/点比例计算标题栏高度。
- 支持通过 Cocoa 全局监听响应启停热键（`F9`–`F12`）。

#### MacBook 16:10 与外接 16:9 双比例 & 识别增强

- 新增 `Settings → macOS Config → Screen Aspect Ratio`（`Auto` / `16:10` / `16:9`），保留 `16:9` 坐标缩放基准的同时兼容 MacBook `16:10`（窗口/全屏）和外接 `16:9` 显示器。
- 修复领取奖励弹窗与双倍领取按钮识别（支持 `雙倍領取` / `双倍领取` OCR 回退与波片余额判断），将弹窗/模态框模板加入 `vcenter_features` 与 `hcenter_features`。
- 修复繁体中文（`zh_TW`）OpenCC `jp2t+t2s` 转换后的启动页识别（`点击联线` / `点击联接`）以及淡出启动画面特征检测，安全点击屏幕中央进入游戏。
- 修复索拉指南 Boss 列表识别，准确点击 `無音清剿` 而非下方 `殘象套件`。

#### 原生通知中心与菜单栏任务控制

- 通过 `osascript` 接入 macOS 原生通知中心，**将正常完成通知与中断警告分开推送**：
  - 正常完成通知：仅显示任务完成状态与耗时（`Glass` 提示音）。
  - 中断警告通知：仅在出现警告、错误或中途停止时单独弹出（`Basso` 提示音）。
- 通过 `TaskRunTracker` 归档刚结束的未消费任务状态，避免异步崩溃或 `TaskDisabledException` 时丢失中断警告详情。
- 升级 macOS 菜单栏（托盘）菜单：实时显示当前运行中 / 暂停 / 排队任务与耗时，支持暂停、继续、停止/取消，并提供 `Start On-Demand Task`（开始手动任务）子菜单。

#### macOS 界面优化与精简

- 使用 Qt `Fusion` 样式及 macOS 系统字体（`PingFang TC` / `PingFang SC` / `Menlo`），修复侧边栏按钮重叠、多选框文字裁剪和弹窗文本换行问题。
- 移除 macOS 不适用或冲突的 Windows 专属功能与脚本（Win32 捕获/输入、ADB/模拟器、云游戏/浏览器模式、OpenVINO、Windows 计划任务、QQ/微信桌面通知等），并将 `ChangeEchoTask` / `EnhanceEchoTask` 中的 `os.startfile()` 替换为 `/usr/bin/open`。
- 新增 `tests/conftest.py` 并在 `run_test.py` 启动时安装 macOS `windll` 垫片，支持独立运行任意测试文件。

#### macOS CI 与 `.dmg` 自动化打包

- 将 `.github/workflows/test.yml` 改造为 `macOS CI & DMG Release`（`runs-on: macos-latest`）：
  - `1 · Test`：语法检查、47 个单元/集成测试批量 `pytest`、19 个 `TaskTestCase` 独立进程 `run_test.py` 测试、无界面 GUI 冒烟检查。
  - `2 · Build macOS DMG`：通过 `.github/scripts/build_macos_dmg.py` 构建自包含 arm64 `OK-WW.app`（独立 CPython 3.12 + 原生 Mach-O 启动器 + `AppIcon.icns` + ad-hoc 签名），打包压缩 `ok-ww-macos-arm64-<version>.dmg` 与 `.sha256` 并只读挂载验证。
  - `3 · Publish GitHub Release`：推送 `v*` 标签时校验 `.dmg` SHA-256 并自动发布 GitHub Release。

### 提交记录 (Commits)

以下为本仓库相对于上游基线 `512112b7` 的全部提交（最新在前）：

| Commit | 说明 |
| --- | --- |
| [`fa10c003`](https://github.com/imagineOvO/ok-ww-mac/commit/fa10c003) | Add macOS arm64 DMG packager and release workflow（`.github/scripts/build_macos_dmg.py`、`test.yml`、`OK_WW_APP_VERSION` 覆盖、`tests/test_build_macos_dmg.py`） |
| [`cb4df354`](https://github.com/imagineOvO/ok-ww-mac/commit/cb4df354) | Update GitHub Actions to macOS Apple Silicon CI（移除 11 个 Windows/上游工作流，替换为 macOS CI，`run_test.py` 添加 macOS shim，修复 `TestChar.py` 时钟精度平局） |
| [`8a5eb6eb`](https://github.com/imagineOvO/ok-ww-mac/commit/8a5eb6eb) | Merge upstream `ok-oldking/ok-wuthering-waves` (up to `b382a7f5`) and update `ok-script` to `3.0.29`（同步上游复活/梦魇巢穴/培养目标/声骸强化重构/战令修复并保留 macOS 改动） |
| [`f0969d17`](https://github.com/imagineOvO/ok-ww-mac/commit/f0969d17) | Streamline macOS support: UI polish, 16:10/16:9 & reward fixes, notifications, tray launcher, and audit fixes（新增 `qt_ui.py`、`aspect_ratio.py`、`notifications.py`、`tray_menu.py`、`conftest.py`，清理 Windows/ADB 功能，修复双倍领取与启动页识别及 `/usr/bin/open`） |
| [`01786e5d`](https://github.com/imagineOvO/ok-ww-mac/commit/01786e5d) | Add native macOS support（新增 `ScreenCaptureKit`/`CGWindow` 捕获、`Quartz` HID 输入、`MacHwndWindow`、权限检查、`16:10` 与 `zh_TW` 适配、`MACOS.md`、`TestMacOSSupport.py`） |

### 运行方法

#### DMG 安装运行（推荐）

1. 从 [Releases](https://github.com/imagineOvO/ok-ww-mac/releases)（或最新 [Actions](https://github.com/imagineOvO/ok-ww-mac/actions) 构建产物 `ok-ww-macos-arm64-dmg`）下载 `ok-ww-macos-arm64-*.dmg`。
2. 打开 `.dmg`，将 `OK-WW.app` 拖入 `/Applications`。
3. 首次启动由于是 ad-hoc 签名，若被 Gatekeeper 拦截，可右键点击应用选择「打开」，或在终端执行：
   ```bash
   xattr -cr /Applications/OK-WW.app
   ```
4. 在 **系统设置 → 隐私与安全性** 中为 `OK-WW` 开启 **录屏与系统录音** 与 **辅助功能** 权限（用户配置、日志与缓存保存在 `~/Library/Application Support/OK-WW`）。

#### CLI 运行

```bash
# 使用打包后的 .app：启动后自动执行日常任务并在完成后退出
/Applications/OK-WW.app/Contents/MacOS/OK-WW -t DailyTask -e

# 或从源码虚拟环境运行：
.venv/bin/python main.py -t DailyTask -e
```

*   `-t` 或 `--task`：启动后自动执行指定任务，可填写任务类名（如 `DailyTask`）或任务名称。
*   `-e` 或 `--exit`：任务执行完毕后自动退出程序。

#### 源码运行

推荐使用 [`uv`](https://docs.astral.sh/uv/) 与 **Python 3.12**：

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e .
.venv/bin/python main.py
```

#### 本地构建 DMG

```bash
.venv/bin/python .github/scripts/build_macos_dmg.py --output-dir dist --verify-dmg
```

### 小贴士

- **前台运行模式**：由于 macOS 不支持向未聚焦的 Metal/Unreal 3D 窗口发送后台输入，运行时需保持《鸣潮》在前台；可随时通过热键（`F9`–`F12`）或菜单栏图标暂停/停止任务。
- **单构建支持双服**：国服与国际服共用同一个 `.dmg`，无需区分 China/Global 版本；若游戏界面为简体/繁体中文，请在 **Settings → macOS Config → Game Language** 中手动指定。
- **显示比例与色彩**：支持 MacBook `16:10` 与外接 `16:9` 显示器（**Settings → macOS Config → Screen Aspect Ratio**）；若识别异常，请尝试关闭 HDR、夜览（Night Shift）或原彩显示（True Tone）。

### 免责声明

本软件是一个外部工具，旨在自动化《鸣潮》的部分游戏流程。它完全通过模拟常规用户界面与游戏交互，无内存读取、无文件修改，仅供个人学习交流使用，不得用于任何商业或营利性目的。开发者团队拥有本项目的最终解释权，因使用本软件产生的任何问题均与本项目及开发者无关。

请注意，根据库洛官方的《鸣潮》公平运营声明：

```
严禁利用任何第三方工具破坏游戏体验。
我们将严厉打击使用外挂、加速器、作弊软件、宏脚本等违规工具的行为，这些行为包括但不限于自动挂机、技能加速、无敌模式、瞬移、修改游戏数据等操作。
一经查证，我们将视违规情况和次数，采取包括但不限于扣除违规收益、冻结或永久封禁游戏账号等措施。
```

**使用本软件即表示您已阅读、理解并同意以上声明，并自愿承担一切潜在风险。**

------

# 原版 ok-ww 的 README

------

<div align="center">
  <h1 align="center">
    <img src="icons/icon.png" width="200" alt="ok-ww logo"/>
    <br/>
    ok-ww
  </h1>

  <p>
    一个基于图像识别的鸣潮自动化程序，支持后台运行，基于 <a href="https://ok-script.com">ok-script</a> 开发。
    <br />
    An image-recognition-based automation tool for Wuthering Waves, with background mode support, developed with <a href="https://ok-script.com">ok-script</a>.
  </p>

  <p><i>通过 Windows 接口模拟用户进行操作，无内存读取、无文件修改</i></p>
</div>

<!-- Badges -->
<div align="center">

![平台](https://img.shields.io/badge/platform-Windows-blue)
[![Discord](https://img.shields.io/discord/296598043787132928?color=5865f2&label=%20Discord)](https://discord.gg/vVyCatEBgA)

</div>

<p align="center"><strong>官方网站：</strong> <a href="https://ok-script.com/ok-ww">https://ok-script.com/ok-ww</a></p>

### [English](docs/en/index.md) | 中文说明 | [繁體中文](docs/zh-TW/index.md) | [日本語](docs/ja/index.md)

**演示与教程:** [![YouTube](https://img.shields.io/badge/YouTube-%23FF0000.svg?style=for-the-badge&logo=YouTube&logoColor=white)](https://youtu.be/h6P1KWjdnB4)

---

## ⚠️ 免责声明

本软件为外部辅助工具，旨在自动化《鸣潮》的部分游戏流程。它完全通过模拟常规用户界面与游戏交互，遵循相关法律法规。本项目旨在简化用户的重复性操作，不会破坏游戏平衡或提供不公平优势，也绝不会修改任何游戏文件或数据。

本软件开源、免费，仅供个人学习与交流使用，请勿用于任何商业或营利性目的。开发者团队拥有本项目的最终解释权。因使用本软件而产生的任何问题，均与本项目及开发者无关。

请注意，根据库洛官方的《鸣潮》公平运营声明：
> 严禁利用任何第三方工具破坏游戏体验。
> 我们将严厉打击使用外挂、加速器、作弊软件、宏脚本等违规工具的行为，这些行为包括但不限于自动挂机、技能加速、无敌模式、瞬移、修改游戏数据等操作。
> 一经查证，我们将视违规情况和次数，采取包括但不限于扣除违规收益、冻结或永久封禁游戏账号等措施。

**使用本软件即表示您已阅读、理解并同意以上声明，并自愿承担一切潜在风险。**

## 📥 下载与安装

**推荐使用 [OK脚本管家（OK-Manager）](https://github.com/ok-oldking/ok-manager) 下载和管理 ok-ww。** 它可以一键安装、自动更新 ok-ww，并把鸣潮和其他游戏的日常脚本（如原神的 BetterGI、崩坏：星穹铁道的三月七小助手、绝区零的绝区零一条龙、明日方舟的 MAA）排进队列依次执行。

1. 从 [GitHub](https://github.com/ok-oldking/ok-manager/releases/latest) 或 [Mirror酱](https://mirrorchyan.com/zh/projects?rid=ok-manager) 下载 OK-Manager 安装包（文件名以 `-setup.exe` 结尾）并安装。
2. 在「项目管理」页点击「添加项目」→「内置项目…」，选择 OK-WW（鸣潮）。
3. 选择 GitHub 或 Mirror酱 自动下载并安装 ok-ww。

也可以在 [Releases](https://github.com/ok-oldking/ok-wuthering-waves/releases/latest) 页面直接下载 ok-ww 的安装包或免安装包，每个文件的用途见发布页的“下载哪个文件”。

如果 GitHub 下载较慢，可以从 [百度网盘](https://pan.baidu.com/s/1-Hi0nBcLW9dZvg3zSpENng?pwd=vjg2)（提取码 `vjg2`）或 [夸克网盘](https://pan.quark.cn/s/1315d900b582) 免费下载 ok-ww。

## ✨ 主要功能
<img width="1217" height="945" alt="ok-ww 界面演示" src="readme/demo.webp" />

*   **高分辨率支持**: 流畅运行于 4K 及以下所有 16:9 分辨率（最低 1280x720）。部分功能兼容 21:9 等超宽屏。
*   **后台模式**: 支持游戏窗口最小化或被遮挡时在后台运行，不影响您使用电脑。
*   **智能识别**: 全角色自动识别，无需手动配置技能序列，一键启动。
*   **自动静音**: 在后台运行时，可自动将游戏静音。

### 刷共鸣者材料

1. 在游戏中打开索拉指南的“素材获取”。
2. 选择“培养目标”，并设置所需的培养数量。
3. 返回大世界，在 ok-ww 的“手动任务”中运行“刷共鸣者材料”。

任务先清理培养目标“声骸培养”中的梦魇聚落（不消耗体力），再依次刷取“共鸣者突破材料”和“技能升级材料”两行，已满足的行跳过。材料行都已满足或本周次数用尽后，剩余结晶波片用于刷“声骸培养”中的无音区。“声骸套装无音区”“声骸套装梦魇聚落”两个开关默认开启。日常任务的“刷什么”可选“培养目标”，按本任务的设置刷取。“共鸣者突破材料”和“技能升级材料”两个开关默认开启，可关闭不需要的行。技能升级材料每周只能领取 3 次奖励；本周次数为 0 时跳过该行，刷取中用尽则结束该行。领取后读取物品详情的实际库存，逐项显示缺口。需求满足或当前结晶波片不足 60 点时，任务退出副本。任务不补充体力，也不使用双倍领取。支持简体中文游戏界面和 16:9 分辨率。

识别或跳转失败时，任务停止并保存错误截图。确认领取后若无法核实结果，任务停止，避免重复领取。声骸收取不影响材料奖励领取。

## 🔧 疑难解答 (Troubleshooting)

如果遇到问题，请在提问前按以下步骤逐一排查：

1.  **杀毒软件**：将软件的安装目录添加到您的杀毒软件（包括 Windows Defender）的**信任区或白名单**中，以防文件被误删或拦截。
2.  **显示设置**：
    *   一般可以开启游戏内滤镜。
    *   可以开启 Windows HDR，但必须关闭 Auto HDR（自动 HDR）。
    *   建议关闭显卡滤镜，例如 RTX HDR、RTX 动态亮丽（RTX Dynamic Vibrance）、AMD 锐化等。
    *   使用游戏默认的亮度设置。
    *   关闭任何在游戏画面上显示信息的叠加层（如 MSI Afterburner、Fraps 等显示的帧率）。
3.  **自定义按键**：如果您修改了游戏内的默认按键，请务必在 `ok-ww` 的设置中进行同步配置。仅支持设置中列出的按键。
4.  **软件版本**：检查并确保您使用的是最新版本的 `ok-ww`。
5.  **游戏性能**：请确保游戏能稳定在 **60 FPS** 运行。如果帧率不稳定，请尝试降低游戏画质或分辨率。
6.  **游戏断线**：在 `ok-ww` 设置中开启“启动后关闭启动器”，确保启动器进程未在运行；或者使用源码运行。
7.  **OpenVINO 报错**：如果遇到 `0x000005` 报错，并且使用的是带 NPU 的 Intel CPU，请更新至 Intel 最新的 NPU 驱动。
8.  **寻求帮助**：如果以上步骤都无法解决您的问题，请通过 Discord 提交详细的错误报告。
9.  **关闭自动奔跑**：游戏设置里关闭自动奔跑。
10. **为所有角色装备主声骸**：队伍中的每个角色都必须装备主声骸（画面右下角应显示声骸技能图标）。任何一个角色未装备主声骸时，自动战斗将无法正常运行，并可能反复锁定敌人而不攻击。

---

## 💻 开发者专区

### 从源码运行

开发环境、源码运行和贡献说明请参阅[贡献指南](docs/development/contributing.md)。

### AI 技能

在支持项目技能的编码代理中打开本仓库，即可通过技能名称或自然语言提出相关请求。有关具体用法、准备工作和执行流程，请询问编码代理；技能的详细说明也可通过下面的链接查看。

使用队伍评估或改进技能前，请先选好队伍，并进入游戏中的「深境再临」或「终焉矩阵」。

| 技能 | 简介 |
| --- | --- |
| [evaluate-team](.agents/skills/evaluate-team/SKILL.md) | 通过多次战斗评估当前队伍的自动战斗循环并提出建议。 |
| [improve-team](.agents/skills/improve-team/SKILL.md) | 根据队伍评估结果提出并验证角色自动战斗改进。 |
| [ok-script-develop](.agents/skills/ok-script-develop/SKILL.md) | 使用 ok-script 开发和验证游戏自动化功能。 |
| [ok-script-tasks](.agents/skills/ok-script-tasks/SKILL.md) | 创建、修改或审查自动化任务。 |
| [ok-ww-characters](.agents/skills/ok-ww-characters/SKILL.md) | 开发、审查和测试角色自动战斗逻辑。 |
| [ok-script-i18n](.agents/skills/ok-script-i18n/SKILL.md) | 添加、同步和编译任务界面翻译。 |
| [pr-review](.agents/skills/pr-review/SKILL.md) | 审查或合并本项目的 GitHub PR。 |
| [deploy](.agents/skills/deploy/SKILL.md) | 提交已完成的修改，创建版本标签并发布。 |
| [use-local-venv](.agents/skills/use-local-venv/SKILL.md) | 运行 Python 命令时优先使用仓库的本地虚拟环境。 |

### 命令行参数

您可以通过命令行参数实现自动化启动。

```powershell
# 示例：启动后自动执行日常任务（一条龙），并在任务完成后退出程序
.\.venv\Scripts\python.exe main.py -t DailyTask -e
```

*   `-t` 或 `--task`: 启动后自动执行指定任务，可填写任务的类名（如 `DailyTask`）或任务名称。
*   `-e` 或 `--exit`: 任务执行完毕后自动退出程序。

常用任务（`-t` 可填写类名）：

| 类名 | 任务 |
| --- | --- |
| `DailyTask` | 日常一条龙 |
| `FarmEchoTask` | 刷4C(大世界/副本) |
| `NightmareNestTask` | 梦魇巢穴 |
| `TacetTask` | 无音区 |
| `ForgeryTask` | 凝素领域 |
| `SimulationTask` | 模拟领域 |
| `CultivationTask` | 刷共鸣者材料 |
| `MultiAccountDailyTask` | 多账号一条龙 |
| `MultiAccountConfigTask` | 多账号配置执行 |
| `MergeEchoTask` | 融合已弃置声骸 |
| `EnhanceEchoTask` | 批量强化声骸 |
| `ChangeEchoTask` | 批量修改声骸主属性 |
| `GardenTask` | 自动周常乐园 |

## 💬 加入我们

*   **社区 (QQ 群 / QQ 频道)**: [点击查看](https://ok-script.com/community/?project=ok-ww)
*   **开发者群**: `926858895` ( **注意**: 此群仅面向有开发能力、希望参与贡献的开发者，入群前请确保您已能够从源码成功运行项目。)
*   **Discord**: [点击加入](https://discord.gg/vVyCatEBgA)

本项目基于 [ok-script](https://ok-script.com) 框架开发，简单易维护。欢迎有兴趣的开发者使用 [ok-script](https://ok-script.com) 开发您自己的自动化项目。

## ❤️ 赞助与致谢

### 赞助商 (Sponsors)
*   **EXE 签名**: Free code signing provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).

### 致谢
*   [lazydog28/mc_auto_boss](https://github.com/lazydog28/mc_auto_boss)
*   [ok-oldking/OnnxOCR](https://github.com/ok-oldking/OnnxOCR)
*   [zhiyiYo/PyQt-Fluent-Widgets](https://github.com/zhiyiYo/PyQt-Fluent-Widgets)
*   [Toufool/AutoSplit](https://github.com/Toufool/AutoSplit)
