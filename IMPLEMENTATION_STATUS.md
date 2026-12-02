# Implementation Status

> 本文件按《VibeDoc 开发计划书》第 16.2 节维护，用于记录当前开发基线、阶段进展、实际验证结果、设计取舍与已知限制，方便后续协作者或 ChatGPT 直接评审。

## Current baseline
- Branch and commit: `feat/ui-ux-upgrade` @ `65188cf` (same base commit as `master` / `v0.6.0`; kept on this existing feature branch rather than mutating `.git/refs` so all user uncommitted changes are strictly preserved).
- Preserved pre-existing uncommitted working tree changes (from user's UI/UX upgrade before this task):
  - Modified (13): `VibeDoc.app/Contents/MacOS/VibeDoc`, `macos/VibeDocLauncher.m`, `packaging/app-files.txt`, `ui/backlog.js`, `ui/guide.js`, `ui/index.html`, `ui/lab.js`, `ui/main.js`, `ui/renderers.js`, `ui/style.css`, `ui/theme-studio.js`, `ui/themes.js`, `windows/VibeDocLauncher/MainForm.cs`
  - Untracked (4): `ui/icons.js`, `ui/layout.css`, `ui/layout.js`, `ui/tokens.css`
- `AGENTS.md`: Not present in repository root or subdirectories.
- Runtime environment observed: macOS (`darwin`), Python `3.9.6` (zero third-party runtime dependencies).
- Application start command:
  - Local web/API server only: `python3 app.py --no-window --host 127.0.0.1 --port 8765`
  - Desktop app/window launch: `python3 app.py`
- Baseline test command & result:
  - `python3 -m unittest discover -s tests -v` -> **80 tests, 0 failures, OK (2.900s)** before any edits.

## Stage A Audit: Plan vs. Actual Code & Managed Write-Path Inventory

### Key Differences Found vs. Plan Assumptions
1. **UI Architecture (`feat/ui-ux-upgrade` uncommitted changes)**:
   - The local UI already has a 3-pane desktop layout (`ui/layout.js`, `ui/layout.css`, `ui/tokens.css`, `ui/icons.js`), with 4 topbar tabs (`blocks`, `flowchart`, `raw`, `lab`) and a docked/floating right inspector (`backlog`, `guide`, `theme`).
   - Default theme is `vibedoc-light` (while `claude` and `claude-dark` remain registered).
   - `macos/VibeDocLauncher.m` and `packaging/app-files.txt` maintain explicit lists of bundled `core/` and `ui/` files that must be updated when adding modules.
   - `tests/test_languages.py` enforces strict backend/frontend extension parity between `core/languages.py` and `ui/renderers.js`.
   - `tests/test_cross_platform.py` asserts `VERSION == "0.6.0"` across `VERSION`, `Info.plist`, and `.csproj`.
2. **Existing Write Entry Points Audited**:
   - `POST /api/segment/update` (`app.py`): Optional `expected_content`/`expected_workspace`; direct non-atomic `write_text`; no persistent history; no BOM/CRLF roundtrip preservation.
   - `POST /api/document/save` (`app.py`): Used by Raw editor save and New File creation; previously had **no baseline/conflict check**, direct `write_text`, no history.
   - `POST /api/lab/sandbox/apply` (`app.py`): Optional `expected_content`, client `confirmed: true`, direct `write_text`, ephemeral receipt only.
   - `POST /api/lab/apply` (`app.py`): Calls `core.collab.review_ai_proposal()`, gated on legacy `review["passed"]` (meaning `WARN` such as Scope Drift still passed and wrote!); optional `expected_content`; non-atomic `write_text`; no persistent proposal/decision/receipt.
   - `POST /api/lab/add_constraint` (`app.py`): Optional `expected_content`, direct `write_text`, no history.
   - `POST /api/lab/watch/restore_locks` & `/api/lab/watch/revert` (`core/watcher.py`): No conflict check against concurrent disk edits; direct `write_text`; in-memory watch history lost on restart.
   - `POST /api/lab/agent/start` (`core/agent_runner.py`): `mode="sandbox"` uses a temporary single-file copy (not an OS sandbox); `mode="workspace"` writes directly to workspace and starts watcher (post-hoc observation, not pre-write gating).
3. **Existing Check & Watcher Gaps**:
   - `core/collab.py`: `syntax_ok` defaults to `True` for non-Python languages (e.g., `.r`), and `WARN` sets `passed=True`.
   - `core/watcher.py`: Labels all observed external disk edits as `source="external_ai"` even when actor identity is unknown; all watch state is volatile in-memory.
   - `core/workspace_collab.py`: Builds heuristic static reference edges (`import`/`doc_ref`/`path_ref`), not a computation lineage graph.
   - `experiments/preflight_lab/`: Standalone strict Python AST preflight prototype; production `core/` must not couple tightly to `experiments/`.

### Target Module Plan (Stages B–E)
- `core/review_store.py`: SQLite + managed snapshot/evidence file store under `get_user_data_dir()/review_data/<workspace_key>/`, schema v1, crash/interruption reconciliation (`preparing` -> `needs_verification`).
- `core/content_adapters.py`: Encoding/BOM/newline-safe IO, Python source adapter (AST + tokenize protocol defense, change groups, partial acceptance, strict top-level function boundary coverage, non-Python `UNSUPPORTED` syntax check), JSON config adapter (duplicate-key rejection, strict bool-vs-number schema validation, structured field diff, format-preserving structured apply).
- `core/qc_preview.py`: Deterministic read-only CSV QC evaluator (`(dataset_id, sample_id, cell_id)` tuple identity, exact `Decimal` comparisons `n_features >= min_features` & `mito_pct <= max_mito_pct`, `error`/`exclude`/`keep` missing policy, exact set algebra & per-sample stats, non-mutually-exclusive reason counts).
- `core/review_service.py`: Unified proposal lifecycle, 5-axis status & dynamic `can_apply` gate, separate `TaskAuthorization` vs per-revision `DecisionRecord`, per-resource lock + idempotent atomic single-file apply, managed human save & conflict-safe revert proposals, observations (`rule`/`human`/`model`), and watcher/legacy API integration.
- `ui/review.js` + `ui/review.css`: Unified "变更审查 / Change Review" mode tab (`Overview`, `Changes`, `Evidence`, `Decisions & History`), plus draft-conflict protection in `ui/main.js`.
- `examples/review_showcase/`: Python source fixture, JSON QC baseline config, synthetic QC CSV fixture (6 rows from Section 9.4), and R script fixture for A10.

## Completed
- **Stage A (Baseline Audit)**: Completed repo inspection, git/working-tree verification, 80-test baseline run, complete write-path inventory, and module design.
- **Stage B (Source Change Review & Managed Apply Loop)**:
  - Implemented `core/review_store.py` (SQLite schema v1 + content-addressed snapshots + evidence artifact integrity + crash recovery `reconcile_pending_operations` -> `needs_verification`).
  - Implemented source portion of `core/content_adapters.py` (UTF-8/BOM/LF/CRLF roundtrip protection, Python `tokenize`+`ast` protocol self-modification defense, top-level function boundary reporting, change groups & partial acceptance, `FORBID_IMPORT` + `compile()`, non-Python honest `UNSUPPORTED` syntax check).
  - Implemented `core/review_service.py` (5-axis status model, dynamic `can_apply`, separate `TaskAuthorization` vs per-revision `DecisionRecord`, per-resource lock + atomic temp-file replace + idempotency + failure recovery, managed human edits, conflict-safe revert proposals, honest external observations).
  - Migrated `app.py` write routes (`/api/document/save`, `/api/segment/update`, `/api/lab/sandbox/apply`, `/api/lab/apply`, `/api/lab/add_constraint`, `/api/lab/agent/start`) and added full `/api/review/*` API.
  - Updated `core/watcher.py` and `core/agent_runner.py` with honest post-hoc/non-OS-sandbox metadata and `external_unknown` attribution.
- **Stage C (JSON Parameter Adapter & Deterministic QC Evidence)**:
  - Implemented strict JSON parsing in `core/content_adapters.py` (duplicate-key path detection, `NaN`/`Infinity` rejection, `qc_filter_v1` schema with strict `bool != number`, nested field diff, format-preserving structured updates).
  - Implemented `core/qc_preview.py` (read-only CSV import, `(dataset_id, sample_id, cell_id)` tuple identity preserving leading zeros, `Decimal` inclusive checks `n_features >= min_features` & `mito_pct <= max_mito_pct`, `error`/`exclude`/`keep` missing policy, invalid value rejection, exact set algebra, per-sample stats, non-mutually-exclusive reason counts).
  - Added fixtures under `examples/review_showcase/` (`billing_service.py`, `qc_config.json`, `qc_metrics_synthetic.csv`, `analysis_script.R`, `README.md`) and `.csv` language parity in `core/languages.py` + `ui/renderers.js`.

## Verification
- Command: `python3 -m unittest discover -s tests -v` -> 80 existing tests passed (0 regressions).
- Command: `python3 -m unittest tests/test_change_review.py -v` -> **23/23 tests passed (1.673s)** covering A01–A12 and A14–A27 (macOS, Python 3.9.6).
- Not tested yet: Stage D unified Change Review UI, A13 draft conflict UI, A28 end-to-end browser UI clicks.

## Decisions
- Stayed on existing feature branch `feat/ui-ux-upgrade` to avoid touching `.git/refs` in sandbox and to preserve all 17 pre-existing uncommitted UI upgrade files untouched.
- Kept `core.collab.review_ai_proposal()` legacy return fields backward-compatible for existing `tests/test_collab_lab.py`, while routing all managed change-review gating and `/api/lab/apply` through the new `ReviewService` policy/gate model.
- Persisted review records in `<user_data_dir>/review_data/<workspace_key>/review.db` (respecting `VIBEDOC_DATA_DIR`) so user project repos stay clean and packaged builds never ship runtime snapshots.

## Remaining work
- Next concrete task: **Stage B** — Implement `core/review_store.py`, source portion of `core/content_adapters.py`, `core/review_service.py`, wire `app.py` routes & watcher integration, and verify Python source review/apply/conflict/recovery tests.
- Subsequent tasks: Stage C (JSON adapter + QC preview), Stage D (Unified Review UI + draft protection), Stage E (Full acceptance matrix A01–A28, real UI E2E check, docs & packaging sync).
- Blocking information, if any: None.
