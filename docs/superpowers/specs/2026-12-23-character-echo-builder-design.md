# Design Document: Character Echo Auto-Farmer & Upgrader (`OK-WW` macOS)

Date: 2026-12-23
Repository: `imagineOvO/ok-ww-mac-test` (`main`)

## 1. Intent & Why
Build an automated **Character Echo Farmer & Upgrader** inside `OK-WW` (macOS) that builds a complete 5-piece Echo set for one chosen Wuthering Waves character using Prydwen (`https://www.prydwen.gg/wuthering-waves`) build recommendations. Unifies build lookup, Bag-first scanning, staged +5/+10/+15/+20 enhancement with branch-and-bound early pruning, smart hybrid recycling of failed/incomplete leveled echoes, on-demand 4C Boss / Nightmare Nest / Tacet Suppression farming, and 4-way backup stamina control into one safe, resumable, data-driven task.

## 2. Goals, Non-Goals, & Anti-Goals
### Goals
1. **Cloudflare-safe Prydwen build data**: Provide a bundled offline snapshot (`assets/prydwen_ww_snapshot.json`), optional live HTTPS sync from the repository's raw GitHub JSON mirror (`OK_WW_PRYDWEN_SNAPSHOT_URL` / `DEFAULT_GITHUB_SNAPSHOT_URL`), local disk caching (`configs/echo_builder/prydwen_cache.json`), user overrides (`configs/echo_builder/custom_builds.json`), and pure Python Next.js SSR/RSC HTML parser + CLI importer (`scripts/import_prydwen_html.py`) for browser-saved Prydwen pages — zero Cloudflare challenge bypass and zero runtime headless browser.
2. **Best-fitting Echo scoring & early stopping**: Compile Prydwen's substat priority chain (`>`, `=`, `≥`, and threshold annotations like `Energy Regen (Until 230%)`) and exact Rank 5 substat min/max roll ranges from `/guides/echo-stats` into a 0–100 Echo Fit Score with exact branch-and-bound early pruning at +5/+10/+15/+20 across presets (`Usable`, `Good` [default], `Endgame`) plus `Custom` overrides via native `ok-script` `sub_configs`.
3. **Full 5-piece set assembly**: Assemble a complete 5-slot set (`4-3-3-1-1` default or `4-4-1-1-1`, supporting both 5pc and flexible 3pc+2pc Sonata combos) with a persistent per-character 5-slot checklist (`configs/echo_builder/<slug>_progress.json`), skippable slots, distinct-species enforcement, optional `4C`/`3C` main-stat overrides, automatic `CRIT Rate + CRIT DMG` complementary pairing in `4-4-1-1-1`, and cross-run resume.
4. **Interleaved Farm + Upgrade loop**: Scan and upgrade matching +0 echoes in the Bag first; save and resume any viable mid-upgrade echo (`in_progress_echo`) across EXP/Tuner refills; farm targeted Nightmare Nests (with optional clear-all toggle), 4C Bosses (`FarmEchoTask`), and Tacet Suppressions (`TacetTask`) on demand; auto-refuel EXP Tubes + Tuners via matching Tacet Suppression (with secondary 2pc / manual index fallback for Nightmare-Nest-only sets).
5. **Smart hybrid recycling**: Eligible pool is strictly unlocked, unequipped, **Discarded (`棄置` / `echo_dropped`)** leveled echoes. Direct-feed when 75% refunded EXP fits the next +5 checkpoint within ≤15% overflow; salvage oversized failed echoes (`+15`/`+20`, or `+10` with no active `+5`+ target) immediately into Sealed Tubes + Tuners so in-game `階段放入` (`Auto-Add`) cannot accidentally swallow them.
6. **4-way backup stamina control**: `None`, `Waveplate Crystal Only` (`結晶單質`), `Crystal Solvent Only` (`結晶溶劑`), or `Both` — stopping cleanly with a macOS notification when exhausted.
7. **Multi-language & macOS aspect ratio**: Support `zh_TW`, `zh_CN`, and `en_US` OCR, plus both `16:10` and `16:9` resolutions.

### Non-Goals
- Auto-equipping or unequipping gear on characters (lock-only + slot checklist).
- Auto-spending Main Stat Modifiers (`數據重構`).
- Adding a separate sidebar navigation page.
- Modifying `ok-script` site-packages or altering existing `EnhanceEchoTask`, `TacetTask`, `FarmEchoTask`, `NightmareNestTask`, or `DailyTask` behavior.

### Anti-Goals (Hard Invariants)
- **Never** feed, salvage, discard, or unlock any **locked**, **equipped**, or **non-discarded** leveled echo.
- **Never** spend **Astrite (`星聲`/`星声`/`Astrite`)** for stamina replenishment.
- **Never** bypass Cloudflare challenges or bot checks.
- **Never** upgrade an echo with the wrong Sonata set, Cost, Main Stat, or duplicate species name already used in another completed slot.
- **Never** require Playwright/Chromium at runtime, and never crash when offline.

## 3. Architecture
Deep pure-Python domain package (`src/echo_builder/`) with zero Qt/game-capture dependencies, paired with thin automation adapters (`src/task/`):
- `src/echo_builder/models.py` — Enums, Rank 5 EXP tables, Prydwen roll ranges, frozen dataclasses.
- `src/echo_builder/glossary.py` — Bidirectional `en_US` ↔ `zh_TW` ↔ `zh_CN` glossary, OCR typo tolerance, Boss F2 categories, Sonata Tacet/Nightmare-Nest aliases.
- `src/echo_builder/prydwen.py` — `PrydwenRepository` (custom overrides → fresh cache → GitHub raw snapshot mirror → stale cache → bundled `assets/prydwen_ww_snapshot.json`), macOS `/etc/ssl/cert.pem` SSL helper, and pure Next.js SSR/RSC HTML parser + browser-saved HTML importer.
- `src/echo_builder/scoring.py` — `EchoScorer` weight compiler, roll quality, preset/custom thresholds, support vs DPS double-crit auto-detection, exact branch-and-bound pruning.
- `src/echo_builder/planner.py` — `EchoBuildPlanner`, persistent 5-slot `BuildProgress`, distinct-species & flexible 3pc+2pc quota, `4-4-1-1-1` CR+CD pairing, `in_progress_echo` resume, smart hybrid recycling, and next-action state machine.
- `src/task/StaminaManager.py` — `StaminaPolicy` (`allow_astrite=False` enforced), 4-way replenishment policy, multi-language tab selection + Astrite exclusion guard.
- `src/task/EchoBagAutomation.py` — Multi-language (`zh_TW`/`zh_CN`/`en_US`) & `16:10`/`16:9` Bag scan, staged enhance+tune, direct-feed, lock/discard, and safe salvage adapter.
- `src/task/CharacterEchoTask.py` — Task registered in `config.py` under `Echo Management` with full config panel, multi-language F2 OCR target resolution (with manual index fallback), orchestration loop, live status, and macOS notifications.
