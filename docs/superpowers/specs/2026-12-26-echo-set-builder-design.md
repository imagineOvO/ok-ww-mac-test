# Echo Set Auto-Farmer & Upgrader (5-Card Builder) — Design Spec

Date: 2026-12-26
Repository: `imagineOvO/ok-ww-mac-test` (`main`)

## 1. Intent & Why

Replace the legacy Chinese-only Batch Upgrade Echoes task (`EnhanceEchoTask` / 批次強化聲骸) with a restored, **Prydwen-free** Character Echo Auto-Farmer & Upgrader (`CharacterEchoTask`) driven directly by user-configured Echo cards.

Why:
- `EnhanceEchoTask` only upgrades already-filtered +0 Echoes in Chinese UI, requires manual bag sorting, and cannot farm missing Echoes or track a full 5-piece build.
- The previous Prydwen-backed Echo Builder relied on scraped external build tables and character presets that users did not want; instead, users want direct control over the exact 5 Echo pieces they are building (Sonata set with recognizable icons, specific 4C Echo, main stats, and substats), with settings saved across restarts and progress remembered as a persistent checkpoint.

## 2. Goals, Non-Goals & Anti-Goals

### Goals
1. **Remove `EnhanceEchoTask` (`批次強化聲骸`) completely**: unregister from `config.py`, delete `src/task/EnhanceEchoTask.py` and its dedicated unit tests, and update `tests/TestMacOSSupport.py` so `ChangeEchoTask` stays tested without importing `EnhanceEchoTask`.
2. **Prydwen-free Echo Auto-Farmer & Upgrader**: restore the core farming, staged Bag enhancement (`zh_TW` / `zh_CN` / `en_US`, `16:10` / `16:9`), 4-way backup stamina policy (never Astrite), 5-slot planner, and smart hybrid recycler from git history (`0af74c4..5ae39be`), refactored to remove all Prydwen code, snapshots, and character build dependencies.
3. **5-Card Inline Settings Editor (`EchoCardsEditor`)**: render 5 cards directly inside the task's `Settings` tab in OK-WW's macOS Qt UI:
   - **Left side of each card**: Sonata Echo Set picker **with bundled in-game Sonata PNG icons** (`icons/sonata/` from `555me/Wuthering-Waves-GameAssets` `IconElementAttri`, plus SVG fallback for newer sets) and a **specific 4C Echo picker** shown whenever that card's cost is `4C`.
   - **Right side of each card**: **Main Stat** picker (filtered by the card's cost `4C` / `3C` / `1C`) and **Useful Substats** multi-select checklist (plus a one-click `Apply substats to all 5 cards` helper).
   - **Card header**: Card index (`Card 1`..`Card 5`), Cost selector (`4C` / `3C` / `1C`, defaulting to `4-3-3-1-1`), live **Checkpoint badge** (`Pending` / `In Progress +N` / `Completed` / `Skipped`), per-card `Skip` toggle, and single-slot clear button when completed.
4. **Option 1 — Direct Substat Checklist Evaluation**: judge Echoes transparently using each card's selected `Useful Substats` and shared checklist rules below the 5 cards (`Min Useful Substats`, `Require Double Crit`, `First Substat Must Be Useful`, `Early Cut Before Double Crit`, optional `Min Crit Value`), with exact branch-and-bound pruning at every +5 checkpoint (`+5 / +10 / +15 / +20 / +25`).
5. **Settings Persistence & Checkpoint Resume Across Restarts**:
   - All 5 cards and shared rules are persisted in OK-WW's standard `task.config` (`~/Library/Application Support/OK-WW/configs/`) so they survive app restarts and honor `Reset Config`.
   - Build progress (per-slot `PENDING / COMPLETED / SKIPPED` status, locked Echo details, `in_progress_echo` mid-upgrade level & substats, and pending salvage levels) is persisted atomically in `configs/echo_builder/checkpoint.json` so restarting the app resumes from the exact checkpoint.

### Non-Goals
- No Prydwen fetching, HTML parsing, bundled character snapshot (`assets/prydwen_ww_snapshot.json`), or external web requests at runtime.
- No multi-profile preset manager in v1 (one active 5-card build saved in task settings + its checkpoint; users can edit any card at any time).
- No modification to `ok-script` site-packages; all Qt UI integration lives inside `src/macos_support/`.
- No release tag creation or DMG build inside this task unless explicitly requested later.

### Anti-Goals
- **Never spend Astrite** on Waveplate refills (`StaminaManager` hard guard preserved).
- **Never recycle/feed locked, equipped, or non-discarded Echoes** (`is_safe_to_recycle` hard invariant preserved).
- **Never break existing user configs** in `~/Library/Application Support/OK-WW/configs/` or non-Echo tasks (`ChangeEchoTask`, `MergeEchoTask`, `TacetTask`, `FarmEchoTask`, `NightmareNestTask`).
- **Never lose checkpoint progress on partial card edits**: editing Card 3 must not wipe completed checkpoints on Cards 1, 2, 4, or 5.

## 3. Constraints

- **Platform & Runtime**: macOS Apple Silicon (`ok-script==3.0.34`, PySide6 Qt Fusion + macOS HIG Liquid Glass patches in `src/macos_support/qt_ui.py`), running in `zh_TW`, `zh_CN`, and `en_US` locales across `16:10` and `16:9` aspect ratios.
- **Asset Bundling**: `.github/scripts/build_macos_dmg.py` already copies `("src", "assets", "i18n", "icons")` verbatim into the `.app` bundle; placing Sonata icons in `icons/sonata/` requires zero changes to `build_macos_dmg.py` (preserving its `100755` executable mode).
- **Config Compatibility**: `ok-script`'s `Config` serializes `default_config` values as JSON. Storing `'Echo Cards'` as a `list[dict]` in `default_config` guarantees native persistence, `Reset Config`, and headless testability without Qt.
- **Data Directory Resolution**: The macOS launcher sets `OK_WW_DATA_DIR` and `chdir`s to `~/Library/Application Support/OK-WW`. Checkpoint files resolve via `_default_data_dir()` (`Path(os.environ.get('OK_WW_DATA_DIR') or '.') / 'configs' / 'echo_builder'`).

## 4. Approaches Considered

1. **Inline 5-Card Editor inside the task's `Settings` tab (Chosen):**
   - Register a custom `echo_cards` editor in `src/macos_support/qt_ui.py` (wrapping `ok.ui.qt.tasks.config_editors.config_editor` and `ok.ui.qt.tasks.config_form.config_editor`) that renders 5 full-width Apple-styled cards directly inside `CharacterEchoTask`'s Settings scroll area, followed by standard OK-WW rows for shared keep/stamina/farming settings.
   - *Tradeoffs:* Slightly narrower horizontal space on minimum-width windows (~520px detail pane), handled by compact short labels + `FlowLayout` substat chips wrapping cleanly across 2–3 rows. Wins on immediacy: one click shows all 5 cards, icons, and live checkpoints without modal dialogs, and integrates natively with `Reset Config` and config persistence.
2. **Modal Dialog (`Edit 5 Echo Cards…` button in Settings):**
   - Keeps Settings as a summary row and opens an ~880px modal dialog for the 5 cards.
   - *Tradeoffs:* Extra click every time the user inspects or tweaks any card or checks slot checkpoints. Rejected in favor of Approach 1.
3. **Flat Standard OK-WW Config Rows (25+ dropdowns/checkboxes):**
   - *Dropped:* Cannot display 5 visual cards, Sonata images, or left/right layout cleanly.

## 5. Detailed Design

### 5.1 Removing `EnhanceEchoTask` (`批次強化聲骸`)
- Remove `["src.task.EnhanceEchoTask", "EnhanceEchoTask"]` from `config.py` (`onetime_tasks`).
- Delete:
  - `src/task/EnhanceEchoTask.py`
  - `tests/TestEnchaneEcho.py`
  - `tests/TestEnhanceEchoStatusBox.py`
  - `tests/TestEchoStatGroups.py`
- Update `tests/TestMacOSSupport.py::test_echo_tasks_open_screenshots_via_macos_open_not_startfile` to keep testing `ChangeEchoTask`'s `/usr/bin/open` behavior without importing `EnhanceEchoTask`.
- Leave `i18n/*/LC_MESSAGES/ok.po` cleanup optional/additive (add new `CharacterEchoTask` translations without breaking existing catalog entries).

### 5.2 Offline Sonata Catalog & Bundled Icons (`src/echo_builder/catalog.py` + `icons/sonata/`)
- Bundle real transparent Sonata PNGs from `555me/Wuthering-Waves-GameAssets` (`UI/UIResources/Common/Image/IconElementAttri/`, pinned to its git commit SHA with a `icons/sonata/sources.json` attribution file matching `icons/tasks/sources.json`).
- For any newer Sonata set in `SONATA_LOCALIZATION` whose icon is not yet present in `IconElementAttri`, bundle a crisp, color-coded vector SVG fallback in `icons/sonata/` so **every** set in the dropdown displays a distinct image.
- `src/echo_builder/catalog.py` provides:
  - `SonataInfo(canonical_en, zh_tw, zh_cn, icon_file, is_3pc, nightmare_only, bosses_4c: tuple[str, ...])` for every supported Sonata set.
  - `list_sonata_sets() -> list[SonataInfo]` (ordered cleanly from core 1.0 sets through 2.x/3.x sets).
  - `sonata_display_name(canonical_en: str, locale: str) -> str` (returns `zh_TW`, `zh_CN`, or `en_US` label).
  - `sonata_icon_path(canonical_en: str) -> str` (absolute path resolved via `Path(__file__).resolve().parents[2] / 'icons' / 'sonata'`, preferring `.png` then `.svg`).
  - `bosses_for_sonata(canonical_en: str) -> list[str]` (returns matching 4C Bosses for that set first, plus `'Any'` and all remaining known 4C bosses from `ECHO_LOCALIZATION` so newly released sets or cross-set bosses remain selectable).
  - `valid_main_stats_for_cost(cost: int) -> tuple[MainStatId, ...]`:
    - `4`: `CRIT Rate`, `CRIT DMG`, `Healing Bonus`, `ATK%`, `HP%`, `DEF%`
    - `3`: `Aero DMG`, `Glacio DMG`, `Fusion DMG`, `Electro DMG`, `Havoc DMG`, `Spectro DMG`, `ATK%`, `HP%`, `DEF%`, `Energy Regen`
    - `1`: `ATK%`, `HP%`, `DEF%`
  - `default_main_stat_for_cost(cost: int) -> MainStatId`: `CRIT Rate` (4C), `ATK%` (3C), `ATK%` (1C).
- Preserve `src/echo_builder/glossary.py` OCR normalization & multi-language matching (`SONATA_LOCALIZATION`, `ECHO_LOCALIZATION`, `NIGHTMARE_ONLY_SONATAS`, `normalize_main_stat`, `normalize_substat`, `match_sonata_name`, `match_echo_name`, `boss_f2_category`, `sonata_tacet_aliases`, `sonata_nightmare_aliases`), dropping `CHARACTER_LOCALIZATION` if unused.

### 5.3 Data Models & Direct Checklist Evaluator (`src/echo_builder/models.py` & `src/echo_builder/evaluator.py`)
- **Card Config (`EchoCardSpec`)**:
  ```python
  @dataclass(frozen=True)
  class EchoCardSpec:
      slot_index: int              # 0..4
      cost: int                    # 4, 3, or 1
      sonata_set: str              # canonical English Sonata name
      boss_4c: str = 'Any'         # canonical English 4C Boss name or 'Any' (used when cost == 4)
      main_stat: MainStatId = MainStatId.CRIT_RATE
      useful_substats: tuple[SubstatId, ...] = (
          SubstatId.CRIT_RATE,
          SubstatId.CRIT_DMG,
          SubstatId.ATK_PCT,
          SubstatId.ENERGY_REGEN,
      )
      skipped: bool = False
  ```
  Serialized to/from plain JSON dicts in `task.config['Echo Cards']` with schema validation and backward-safe defaults via `normalize_echo_cards(raw) -> list[dict]`.
  Default 5 cards:
  - Card 1: `4C`, `Celestial Light`, `Jué`, `CRIT Rate`, `[CRIT Rate, CRIT DMG, ATK%, Energy Regen]`
  - Card 2: `3C`, `Celestial Light`, `Any`, `Spectro DMG`, `[CRIT Rate, CRIT DMG, ATK%, Energy Regen]`
  - Card 3: `3C`, `Celestial Light`, `Any`, `Spectro DMG`, `[CRIT Rate, CRIT DMG, ATK%, Energy Regen]`
  - Card 4: `1C`, `Celestial Light`, `Any`, `ATK%`, `[CRIT Rate, CRIT DMG, ATK%, Energy Regen]`
  - Card 5: `1C`, `Celestial Light`, `Any`, `ATK%`, `[CRIT Rate, CRIT DMG, ATK%, Energy Regen]`

- **Direct Checklist Rules (`ChecklistRuleConfig`) & Evaluator (`EchoChecklistEvaluator`)**:
  - Replaces Prydwen-weighted `EchoScorer` with transparent Option 1 checklist logic:
    - `min_useful_substats: int = 3` (clamped `1..5`). For any card whose checked `useful_substats` has fewer items than `min_useful_substats`, the card's effective threshold automatically clamps to `effective_min = min(min_useful_substats, len(card.useful_substats))` (builder call: prevents impossible targets and infinite EXP loops on e.g. 2-substat Support cards; `0` checked substats means "match Cost + Set + Main Stat only" and keeps at `+25`).
    - `require_double_crit: bool = True` — enforced for a card when `require_double_crit` is `True` **and** that card's `useful_substats` includes both `CRIT Rate` and `CRIT DMG` (so a Support/Healer card that omits Crit substats is not falsely discarded).
    - `first_substat_must_be_useful: bool = True` — fail immediately at `+5` (1 substat) if `effective_min > 0` and the first line is not in `card.useful_substats`.
    - `early_cut_before_double_crit: bool = True` — before any Crit line (`CRIT Rate` or `CRIT DMG`) has appeared on a double-crit card, fail immediately if a dead (non-useful) substat rolls.
    - `min_crit_value: float = 0.0` — optional `CRIT Rate + CRIT DMG / 2 >= min_crit_value` check at `+25` (and pruned early if already impossible given max possible remaining Crit rolls `10.5%` per missing Crit line; `0.0` disables this check).
  - Exact branch-and-bound at every +5 step (`k = len(revealed_substats)` in `0..5`, `rem = 5 - k`):
    1. If `effective_min == 0`: return `CONTINUE` when `k < 5`, else `KEEP`.
    2. Count `useful = sum(1 for s, _ in substats if s in card_useful)`.
    3. If `k == 1` and `first_substat_must_be_useful` and `useful == 0` → `FAIL`.
    4. If `double_crit_applies`:
       - `missing_crit = int(CRIT_RATE not present) + int(CRIT_DMG not present)`.
       - If `missing_crit > rem` → `FAIL`.
       - If `early_cut_before_double_crit` and `missing_crit == 2` and `useful < k` → `FAIL`.
    5. If `useful + rem < effective_min` → `FAIL`.
    6. If `min_crit_value > 0` and `double_crit_applies`:
       - Compute `max_possible_cv = current_cv + (10.5 if CRIT_RATE missing else 0.0) + (21.0 / 2 if CRIT_DMG missing else 0.0)`.
       - If `max_possible_cv + 1e-6 < min_crit_value` → `FAIL`.
    7. If `k < 5` → `CONTINUE`.
    8. At `k == 5`: `KEEP` if `useful >= effective_min`, double-crit satisfied (when applicable), and `current_cv >= min_crit_value` (when enabled); otherwise `FAIL`.

### 5.4 Per-Card 5-Slot Planner & Atomic Checkpoint (`src/echo_builder/planner.py`)
- Driven directly by the 5 `EchoCardSpec` objects (no `CharacterBuild` or Prydwen `SonataBuildOption`):
  - **Slot matching (`matching_pending_slots`)**:
    - An unlocked, unequipped `+0` candidate matches pending Card `i` if:
      - `candidate.cost == card.cost`
      - `candidate.sonata_set == card.sonata_set` (matched via `match_sonata_name`)
      - `candidate.main_stat == card.main_stat`
      - If `card.cost == 4` and `card.boss_4c != 'Any'`: `candidate.name` matches `card.boss_4c` (via `match_echo_name`)
      - **Distinct Echo name rule**: within the same Sonata set, avoid duplicating an already-completed slot's Echo name (Wuthering Waves Sonata set bonus requires distinct Echoes!).
    - **Multi-card mid-upgrade re-evaluation (builder call)**: if multiple pending cards match the same `(cost, sonata_set, main_stat)` with different `useful_substats`, `_upgrade_active_echo` tracks all compatible pending slots and only discards when **all** of them evaluate `FAIL`. If the initially selected slot fails at `+5`/`+10` while another compatible slot still evaluates `CONTINUE`, `in_progress_echo.slot_index` seamlessly rebinds to that viable slot; at `+25`, the first compatible slot evaluating `KEEP` is marked `COMPLETED`.
  - **Safe Recycle Policy (builder call)**:
    - All failed discarded leveled Echoes (`+5`, `+10`, `+15`, `+20`, `+25`) are recorded in `pending_salvage_levels` and recycled exclusively through the verified Bag **Salvage to Tubes (`SALVAGE_TO_TUBES`)** path (never unverified Enhance-screen material-slot clicks), upholding `is_safe_to_recycle` (`discarded and not locked and not equipped and level > 0`).
    - Salvage triggers immediately when a failed Echo reaches `level >= 15`, when `pending_salvage_levels` accumulates `>= 3` failed leveled Echoes, or whenever the task runs `out_of_materials` with pending failed leveled Echoes.
  - **Farming target selection (`next_action`)**:
    - Priority order:
      1. `COMPLETE` if all 5 cards are `COMPLETED` or `SKIPPED`.
      2. `SALVAGE_FAILED` if `needs_immediate_salvage` or out-of-materials with pending discarded leveled Echoes.
      3. `RESUME_IN_PROGRESS` if an `in_progress_echo` exists in checkpoint and materials are available.
      4. `UPGRADE_BAG` if Bag has not been exhausted this cycle and materials are available.
      5. If `out_of_materials`: if `enable_tacet` and allowed stamina remain, `FARM_TACET` targeting the first pending non-nightmare-only card's Sonata set (or any configured non-nightmare-only card's set; if all 5 cards are Nightmare-only, fall back to `target_sonata=None` so `_run_tacet_batch` uses `Manual F2 Tacet Index` or `TacetTask`'s configured `'Which Tacet Suppression to Farm'` to refuel EXP Tubes & Tuners — builder call); else `STOP_EXHAUSTED`.
      6. Bag exhausted:
         - `FARM_NIGHTMARE` for the first pending `3C`/`1C` card whose Sonata set is nightmare-only (if enabled and not done today).
         - `FARM_4C_BOSS` for the first pending `4C` card (using that card's `boss_4c`, or its Sonata's first default 4C boss if `'Any'`, if enabled).
         - `FARM_TACET` for the first pending `3C`/`1C` card whose Sonata set has a Tacet Suppression (if enabled and allowed stamina remain).
         - Otherwise `STOP_EXHAUSTED`.
  - **Atomic & Thread-Safe Checkpoint Persistence (`configs/echo_builder/checkpoint.json`)**:
    - Guarded by a module-level `threading.RLock()` so UI reads/resets and worker writes never race (builder call).
    - Stores `version: 2`, per-slot records `{slot_index, card_signature, status, echo_name, cost, sonata_set, main_stat, substats, completed_at}`, `in_progress_echo`, `pending_salvage_levels`, `needs_immediate_salvage`, and counters.
    - **Card signature** = `(cost, sonata_set, boss_4c, main_stat)` (changing `useful_substats` does NOT invalidate an already-completed slot; changing `cost`/`sonata_set`/`boss_4c`/`main_stat` resets only that slot to `PENDING` and clears `in_progress_echo` only if it belonged to that slot).
    - **Skip sync**: `card.skipped == True` marks the slot `SKIPPED`; un-skipping restores `PENDING` (or keeps `COMPLETED` if valid completion metadata still matches the card signature).
    - Writes via `checkpoint.json.tmp` + `os.replace()` so restarts or crashes never leave half-written JSON.

### 5.5 Inline 5-Card Qt UI (`src/macos_support/echo_cards_editor.py` + `src/macos_support/qt_ui.py`)
- **Registration in `src/macos_support/qt_ui.py`**:
  - Inside `_patch_flow_layout_and_editors()`, wrap `ok.ui.qt.tasks.config_editors.config_editor` and `ok.ui.qt.tasks.config_form.config_editor`:
    - When `isinstance(the_type, dict) and the_type.get('type') == 'echo_cards'`, return `EchoCardsEditor(config_desc, config, key, task)`.
  - Ensure `EchoCardsEditor` exposes the exact `ConfigForm` contract (`value_changed = Signal(object)`, `update_value()`, `set_first(bool)`, `set_indent(bool)`, `isHidden()`).
- **Layout of `EchoCardsEditor`**:
  - Top bar: compact progress summary (`Checkpoint: X / 5 completed`) + `Reset All Checkpoints` subtle button (replaces the old sticky `'Reset Saved Progress'` boolean toggle so checkpoint resets are explicit one-shot actions — builder call).
  - Vertical stack of 5 `_EchoSlotCard` frames (`8pt` spacing, rounded corners, light/dark theme-aware styling matching `SettingRow` / `Card`):
    - **Header row**: `Card {i+1}` bold label | Cost `QComboBox` (`4C`, `3C`, `1C`) | stretch | Checkpoint status pill (`Pending` / `In Progress +N` / `Completed · <Name>` / `Skipped`) | `Clear` mini-button (shown only when `Completed` or `In Progress`) | `Skip` checkbox.
    - **Body row (2 columns, `QHBoxLayout`, stretch 44 : 56)**:
      - **Left column**:
        - `Echo Set` caption + `QComboBox` with `QIcon(sonata_icon_path(s))` (`22x22`) + localized Sonata name.
        - `4C Echo` caption + `QComboBox` (shown when `cost == 4`, hidden for `3C`/`1C`), dynamically repopulated when `Echo Set` changes so matching 4C bosses appear first (`Any` + set bosses + divider + other bosses).
      - **Right column**:
        - `Main Stat` caption + `QComboBox` dynamically filtered to `valid_main_stats_for_cost(cost)`.
        - `Useful Substats` caption + compact `Apply to all 5` link button + subtle effective-target note when `len(useful_substats) < min_useful_substats` + `FlowLayout` of checkable pill `QCheckBox` / toggle buttons for all 13 substats with localized compact names.
  - Every UI change updates `self.config['Echo Cards']` immediately (persisted by `ok-script`), runs signature reconciliation on `checkpoint.json` (resetting only the modified card if its core target changed), and emits `value_changed`.
  - **Running lock (builder call)**: while `getattr(task, 'running', False)` is `True`, card controls and reset buttons are disabled (read-only view) to prevent mid-run UI/worker conflicts.
  - When OK-WW's `Reset Config` is clicked in `TaskDetail`, `update_value()` reloads the 5 default cards without firing spurious signals (`QSignalBlocker`) and reconciles `checkpoint.json` by card signature (preserving any slot that still matches, resetting modified ones).
  - Reopening Settings refreshes checkpoint badges from `checkpoint.json` so live progress after a run or restart is immediately visible.

### 5.6 Task Orchestrator, Bag Automation, and Stamina Integration
- Restore and adapt:
  - `src/task/StaminaManager.py` (4-way backup stamina policy with Astrite hard guard) + minimal `stamina_policy` / `max_claims` hooks in `src/task/BaseWWTask.py` and `src/task/TacetTask.py` (exact proven diff from `0b8788e`/`5ae39be`).
  - `src/task/EchoBagAutomation.py` (multi-language `zh_TW`/`zh_CN`/`en_US`, `16:10`/`16:9` Bag scanner, staged `+5` enhancer, safe recycle/salvage):
    - Align Echo tab click with `MergeEchoTask`'s verified `(0.034, 0.293)` left-sidebar Echo icon.
    - **Bag scanning strategy (builder call)**: use the verified detail-panel OCR grid scan without fragile uncalibrated in-game Filter-popup clicks, improved with duplicate-page stop detection, configurable `Max Bag Scan Pages` (default `12`, up to 300 Echoes, scanning sorted ascending from `+0` first after verifying level progression), and clear description noting users with very large bags may optionally pre-filter in-game for faster scans.
  - `src/task/CharacterEchoTask.py`:
    - Name: `'✨ Echo Auto-Farmer & Upgrader'` (localized in `zh_TW` / `zh_CN` / `en_US`), icon `task_icon('echo-upgrade')`, group `'Echo Management'`.
    - `default_config`:
      - `'Echo Cards'`: list of 5 default card dicts (`config_type['Echo Cards'] = {'type': 'echo_cards'}`).
      - Checklist rules: `'Min Useful Substats'`, `'Require Double Crit'`, `'First Substat Must Be Useful'`, `'Early Cut Before Double Crit'`, `'Min Crit Value'`.
      - Stamina & Farming: `'Backup Stamina Mode'`, `'Enable 4C Boss Farm'`, `'4C Boss Kills per Batch'`, `'Enable Nightmare Nest Farm'`, `'Clear All Daily Nests'`, `'Enable Tacet Farm'`, `'Tacet Claims per Batch'`, `'Max Bag Scan Pages'`, plus optional manual F2 index overrides (`0`/`Auto`).
    - Registered in `config.py` `onetime_tasks` in place of `EnhanceEchoTask`.

## 6. Left to the Builder

- Exact QSS color tokens / spacing tweaks in `EchoCardsEditor` so light and dark modes match OK-WW's existing macOS Liquid Glass palette.
- Exact mapping of the 38 `IconElementAttri` PNG filenames from `555me/Wuthering-Waves-GameAssets` to canonical Sonata names (and clean SVG fallbacks for any remaining newer sets), plus downloading and recording SHA-256 hashes in `icons/sonata/sources.json`.
- Unit tests covering:
  - `EnhanceEchoTask` removal & `TestMacOSSupport` update.
  - `catalog.py` (Sonata icon paths exist on disk, 4C boss lookup, cost-to-main-stat validation).
  - `evaluator.py` (Option 1 direct checklist + double crit + early-cut + Healer/non-crit exemption + optional Min Crit Value).
  - `planner.py` (per-card matching, distinct Echo name constraint, smart hybrid recycle, selective checkpoint invalidation on single-card edit, atomic persistence across restarts).
  - `StaminaManager.py`, `EchoBagAutomation.py`, `CharacterEchoTask.py`, and `EchoCardsEditor` config normalization/sync logic.
- Updating `i18n/zh_TW/LC_MESSAGES/ok.po` and `i18n/zh_CN/LC_MESSAGES/ok.po` (and compiling `.mo` if gettext `msgfmt` is available) for the new task name, descriptions, and settings labels.
