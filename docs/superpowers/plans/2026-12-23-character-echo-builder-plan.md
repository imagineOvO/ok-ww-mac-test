# Character Echo Auto-Farmer & Upgrader Implementation Plan

**Goal:** Build a native macOS `OK-WW` task (`CharacterEchoTask`) backed by a pure-Python domain engine (`src/echo_builder/`) using Prydwen Wuthering Waves build data to farm, staged-upgrade, score, early-prune, smart-recycle, and assemble a complete 5-piece Echo set for a chosen character with 4-way backup stamina control.

**Architecture:** Deep pure-Python domain package (`src/echo_builder/{models,glossary,prydwen,scoring,planner}.py`) paired with thin adapters (`src/task/{StaminaManager,EchoBagAutomation,CharacterEchoTask}.py`). Uses a Cloudflare-safe data pipeline (local overrides → fresh cache → GitHub raw snapshot mirror → stale cache → bundled `assets/prydwen_ww_snapshot.json`, plus pure Next.js HTML parser & CLI importer for browser-saved Prydwen pages).

**Spec:** `docs/superpowers/specs/2026-12-23-character-echo-builder-design.md`

## Tasks
- [x] Task 0: Shallow clone & commit design spec + plan.
- [ ] Task 1: Core data models & multi-language glossary (`src/echo_builder/{models,glossary}.py`, `tests/TestEchoGlossary.py`).
- [ ] Task 2: Prydwen repository, offline snapshot, & HTML importer (`src/echo_builder/prydwen.py`, `scripts/import_prydwen_html.py`, `assets/prydwen_ww_snapshot.json`, `tests/TestPrydwenParser.py`).
- [ ] Task 3: Prydwen echo fit scorer & branch-and-bound pruning (`src/echo_builder/scoring.py`, `tests/TestEchoScoring.py`).
- [ ] Task 4: Persistent 5-slot planner, 3pc+2pc quota, mid-upgrade resume & smart hybrid recycling (`src/echo_builder/planner.py`, `tests/TestEchoPlanner.py`).
- [ ] Task 5: 4-way backup stamina policy & Astrite guard (`src/task/StaminaManager.py`, opt-in hooks in `BaseWWTask.py` & `TacetTask.py`, `tests/TestStaminaManager.py`).
- [ ] Task 6: Multi-language Echo Bag, staged enhance, direct-feed & safe salvage adapter (`src/task/EchoBagAutomation.py`, `tests/TestEchoBagAutomation.py`).
- [ ] Task 7: `CharacterEchoTask`, F2 multi-language resolver & registration in `config.py` (`src/task/CharacterEchoTask.py`, `tests/TestCharacterEchoTask.py`).
- [ ] Task 8: Full verification, offscreen Qt GUI smoke check, push to `origin/main`, inspect CI, and clean up `/tmp/okww-*`.
