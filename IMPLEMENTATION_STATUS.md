# Implementation Status

> 本文件按《VibeDoc 开发计划书》（v1.0，2026-12-02）第 16.2 节与第 17.2 节维护，用于记录基线核对、阶段 A–E 完成内容、实际验证命令与结果、完整验收矩阵 A01–A28、设计取舍及已知限制，方便后续评审。

---

## 1. Current Baseline & Environment
- **Branch & Commits**: `feat/ui-ux-upgrade`（任务启动时基线为 `65188cf` + 17 个既有未提交 UI/UX 升级改动；后续分支演进包含 `1df97c5`、`8459767`、`c135168`，本轮阶段 E 增量补齐了 CSS 窄屏与草稿冲突修复、HTTP 端到端测试、文档及清单同步）。
- **`AGENTS.md`**: 仓库根目录及子目录均不存在 `AGENTS.md`。
- **Verified Environment**: macOS (`darwin`), Python `3.9.6`（零第三方 Python 运行时依赖，纯标准库）, macOS JavaScriptCore (`jsc`), Chromium 实时浏览器验证。
- **Version Policy**: 保持 `VERSION == "0.6.0"`（遵循 `tests/test_cross_platform.py` 一致性断言）。

---

## 2. Stage A–E Completion Log

### Stage A — Baseline Audit & Plan-vs-Code Diff (Done)
- 核对了工作区、分支、17 个既有未提交改动、`AGENTS.md`（不存在）、原有写回路径与基线测试（80 tests OK, 2.900s）。
- 识别了计划书与实际代码的 3 类关键差异：
  1. 现有分支已升级三栏桌面布局（`ui/layout.js` / `ui/layout.css` / `ui/tokens.css` / `ui/icons.js`），顶栏为 4 个标签，默认主题为 `vibedoc-light`。
  2. 原有写入入口（`/api/document/save`、`/api/segment/update`、`/api/lab/apply`、`/api/lab/sandbox/apply`、`/api/lab/add_constraint`、`core/watcher.py`）均无持久化提案/回执，部分缺少冲突守卫，`/api/lab/apply` 曾放行 `WARN`（含 Scope Drift），`core/watcher.py` 曾把未知外部改写标为 `external_ai`。
  3. `tests/test_languages.py` 强制 `core/languages.py` 与 `ui/renderers.js` 扩展名 1:1 一致；`macos/VibeDocLauncher.m` 与 `packaging/app-files.txt` 显式列出捆绑文件清单。

### Stage B — Source Change Review & Managed Apply Loop (Done)
- 新增 [`core/review_store.py`](core/review_store.py)：SQLite schema v1、按 SHA-256 寻址的只读历史快照、托管证据完整性检查、重启未完成操作对账（`applying` → `needs_verification`）。默认存放在 `<user_data_dir>/review_data/<ws_key>/`（支持 `VIBEDOC_DATA_DIR` 覆盖，沙盒不可写时自动回退至 `<workspace>/.vibedoc/review_data/` 或临时目录）。
- 新增 [`core/content_adapters.py`](core/content_adapters.py)（源码部分）：严格 UTF-8 / BOM / LF / CRLF 无损检视与写回、Python `tokenize` + `ast` 协议完整性防御（拦截删改 `@AI:LOCK`/`@AI:CONSTRAINT` 与字符串伪造标签）、修改组提取与部分接受（`compose_source_from_selected_groups`）、`FORBID_IMPORT` + `compile()`、非 Python 源码诚实返回 `UNSUPPORTED` 语法检查状态，以及内置覆盖范围表 `SOURCE_CHECKER_COVERAGE`。
- 新增 [`core/review_service.py`](core/review_service.py)：五类独立状态（提案状态、基线核验、机器检查、结果证据、策略结论）、动态 `can_apply` 计算、独立 `TaskAuthorization` 与绑定 `binding_digest` 的逐修订 `DecisionRecord`、按资源路径互斥锁 + 临时文件原子替换 + `idempotency_key` 幂等重放 + `_failure_hook` 故障测试、人工保存托管（`save_human_edit`）、冲突安全回退提案（`create_revert_proposal`）、三类结构化观察（`rule`/`human`/`model`）与事后外部修改接入。
- 更新 [`core/watcher.py`](core/watcher.py)、[`core/collab.py`](core/collab.py)、[`core/agent_runner.py`](core/agent_runner.py) 与 [`app.py`](app.py)：
  - 新增完整 `/api/review/*` HTTP 接口；
  - 迁移 `/api/document/save`、`/api/segment/update`、`/api/lab/sandbox/apply`、`/api/lab/add_constraint`、`/api/lab/apply`（强制基线版本、路由至 `ReviewService`、拦截 Scope Drift 与客户端伪造布尔值）；
  - 在 `/api/lab/agent/start` 拦截 `observe_only`/`propose_only` 授权下的 `mode="workspace"`；
  - Watcher 事后观察诚实标为 `external_unknown`（`actor_confirmed=False`, `write_prevented=False`）并同步至统一历史。

### Stage C — JSON Parameter Adapter & Deterministic QC Evidence (Done)
- 完善 [`core/content_adapters.py`](core/content_adapters.py)（JSON 部分）：严格 JSON 解析（任意嵌套层级拒绝重复键并报告精确 JSON 路径 `$.key`，拒绝 `NaN`/`Infinity`）、内置 `qc_filter_v1` Schema（`bool` 绝不冒充数字、必填项、范围、枚举、禁未知字段）、嵌套字段差异（数组整体对比）、保留未改动字段值与缩进格式的结构化更新与部分接受。
- 新增 [`core/qc_preview.py`](core/qc_preview.py)：只读 CSV 导入与 SHA-256 绑定、`(dataset_id, sample_id, cell_id)` 稳定三元组标识（保留前导零、行顺序无关、拒绝重复标识）、严格数值与缺失值分离（`error`/`exclude`/`keep` 策略；非法值绝不转 0 或放行）、`Decimal` 精确闭区间判断（`n_features >= min_features` 且 `mito_pct <= max_mito_pct`）、精确集合代数（`A∩B`, `A\B`, `B\A`, `U\(A∪B)`）、按样本统计、非互斥排除原因计数、支持输入集合差异与诚实结果事实（`downstream_analysis_run: False`）。
- 新增 [`examples/review_showcase/`](examples/review_showcase/README.md)（`billing_service.py`、`qc_config.json`、`qc_metrics_synthetic.csv`、`analysis_script.R`），并在 [`core/languages.py`](core/languages.py) 与 [`ui/renderers.js`](ui/renderers.js) 同步 `.csv` 只读表格渲染支持。

### Stage D — Unified Change Review UI & Draft Protection (Done)
- 新增 [`ui/review.js`](ui/review.js) 与 [`ui/review.css`](ui/review.css)，并集成至 [`ui/index.html`](ui/index.html)、[`ui/layout.js`](ui/layout.js)、[`ui/themes.js`](ui/themes.js)、[`ui/main.js`](ui/main.js)、[`ui/lab.js`](ui/lab.js)：
  - 顶栏新增「变更审查 / Change Review」（`⌘4` / `Ctrl+4`；「协作 Lab」顺移至 `⌘5`），围绕同一提案修订提供「概览」「变化」「证据」「决定与历史」四个视图；
  - 保留原有 5 种 `@AI:*` 标签渲染、原位/弹窗人工编辑、明暗主题与现有视图；
  - 新增 `#draft-conflict-banner` 与 `#draft-compare-panel` 非破坏性未保存草稿保护（A13）：后台应用或外部更新绝不静默覆盖草稿，支持对比、保留草稿、`HTTP 409` 保存冲突拦截与显式重载磁盘；
  - 实时浏览器 E2E 发现并修复了 3 项布局与交互细节：`.workspace` 在窄屏被折叠浮层触发隐式 `scrollLeft` 裁剪（改用 `overflow: clip` + `visibility: hidden`）、`.draft-conflict-banner` 垂直压缩文字重叠（补齐 `flex-shrink: 0`）、`定位块` 按钮换行（补齐 `white-space: nowrap; flex-shrink: 0`）以及已应用提案不再误报基线冲突。

### Stage E — Integration Tests, Docs & Packaging Hygiene (Done)
- 在 [`tests/test_change_review.py`](tests/test_change_review.py) 补齐 `TestReviewHttpEndpoints`（HTTP 端到端 JSON+QC 提案/预览/批准/应用/回退、`POST /api/document/save` `409 Conflict`、`observe_only` 阻止 `/api/lab/agent/start(mode="workspace")` `403`、`/api/lab/apply` 缺基线 `409` 与越界拦截 `422`、`/api/review/proposals/import` 剥离伪造布尔字段）。
- 新增 [`docs/CHANGE_REVIEW.md`](docs/CHANGE_REVIEW.md)，并在 [`README.md`](README.md)、[`packaging/app-files.txt`](packaging/app-files.txt) 与 [`macos/VibeDocLauncher.m`](macos/VibeDocLauncher.m) 同步新文件与说明。

---

## 3. Actual Verification Executed

| 检查项 | 实际运行命令 / 方式 | 实际结果 | 环境 |
| :--- | :--- | :--- | :--- |
| 全量 Python 单元测试（含既有回归与 A01–A27 + HTTP 集成） | `python3 -m unittest discover -s tests -v` | **118 / 118 通过（0 失败，0 错误，4.367s）** | macOS, Python 3.9.6 |
| 前端 JS 语法检查（6 个核心脚本） | `jsc -e 'new Function(read(f))'` (`ui/review.js`, `main.js`, `lab.js`, `layout.js`, `renderers.js`, `themes.js`) | **6 / 6 `SYNTAX_OK`** | macOS JavaScriptCore |
| HTML 标签嵌套检查 | `HTMLParser` 校验 `ui/index.html` | **0 未闭合 / 错配标签** | macOS, Python 3.9.6 |
| 真实浏览器端到端 E2E（第 1 轮：完整业务主流程） | 隔离工作区启动 `app.py --no-window --port 18765`，真实 Chromium 操作 Flow 1–3 与 Flow 4 前半段 | **0 控制台错误**；验证 5 标签页、Python 混合违规拦截与部分接受、合成 QC 候选 1 (`4→2`) 与候选 2 (`4→4` 同数异集)、改参数后旧预览标 `STALE` 并重算应用 | macOS + Chromium |
| 真实浏览器端到端 E2E（第 2 轮：A13 409 冲突与 A28 窄屏深色布局修复回归） | 隔离工作区启动 `app.py --no-window --port 18765`，真实 Chromium 完整执行 Flow 4 + `768×900` 深色模式 + `Control+4` | **0 控制台错误，6/6 步骤通过**；实测 `POST /api/document/save` 返回 `HTTP 409 Conflict` 且草稿不丢失；实测 `定位块` 高度 `26px` 单行无换行；实测 `768×900` 下 `.workspace` `x=0`、`.rev-header-bar` `[17, 752]` 零左裁切、草稿横幅文字与按钮零重叠（截图人工核验通过） | macOS + Chromium |
| Windows 运行时与桌面壳构建 | **未运行** | 本机为 macOS 沙盒环境，未在 Windows 10/11 上运行 `VibeDocLauncher` 或执行 Windows 打包 | 未测 |
| macOS `.app` 原生启动器重编 | **未运行** | 已更新 `macos/VibeDocLauncher.m` 与 `packaging/app-files.txt`，未重新编译 `VibeDoc.app/Contents/MacOS/VibeDoc` 二进制 | 未测 |
| 真实外部 LLM API / 外部生信脚本执行 | **未运行** | 本轮设计为离线可用、零第三方依赖；演示使用合成数据与确定性规则，未调用真实模型或下游生信分析管线 | 刻意不测（计划书非目标） |

---

## 4. Acceptance Matrix (A01–A28)

| ID | 验收场景 | 状态 | 实际验证证据 |
| :--- | :--- | :--- | :--- |
| **A01** | 正常源码修改、任务授权多轮应用与边界重验 | **已验证** | `test_a01_normal_source_apply_and_task_authorization_iterations`；浏览器 E2E Flow 2 |
| **A02** | `@AI:LOCK` 保护区与未授权越界修改被拦截 | **已验证** | `test_a02_protected_lock_and_out_of_scope_blocked`；`test_http_observe_only_blocks_workspace_agent_and_lab_apply_blocks_drift`；浏览器 E2E Flow 2 |
| **A03** | 标签自修改（删除/降级 `@AI:LOCK`、伪造 `@AI:EDIT`、字符串假标签）不可扩大权限 | **已验证** | `test_a03_label_self_modification_cannot_expand_scope` |
| **A04** | 只读观察/仅提案授权不可写入（含阻止 `mode="workspace"`），客户端伪造布尔字段无效 | **已验证** | `test_a04_observe_only_task_and_forged_fields_cannot_write`；`test_http_observe_only_blocks_workspace_agent_and_lab_apply_blocks_drift` |
| **A05** | 混合改动按修改组部分接受与一键恢复保护区，生成新修订并使旧检查/批准失效 | **已验证** | `test_a05_partial_acceptance_and_restore_protected_invalidates_old_review`；浏览器 E2E Flow 2 & Round 2 Step 4 |
| **A06** | 磁盘文件在基线之后变化时标为冲突并阻止静默覆盖 | **已验证** | `test_a06_baseline_conflict_blocks_stale_proposal` |
| **A07** | 审查策略变更立即使旧检查与旧批准失效 | **已验证** | `test_a07_policy_change_invalidates_prior_review` |
| **A08** | 参数变更、输入 CSV 变更或规则变更使旧 QC 预览标为 `STALE` 并阻止借用 | **已验证** | `test_a08_a22_a23_evidence_staleness_immutability_and_honest_facts`；浏览器 E2E Flow 3 |
| **A09** | 告警区分可放行、需人工确认/豁免、禁止，未运行/不支持不降级为通过 | **已验证** | `test_a09_warning_classification_distinct` |
| **A10** | 非 Python 源码（`analysis_script.R`）语法检查诚实显示 `UNSUPPORTED` | **已验证** | `test_a10_unsupported_language_r_honest_syntax_status` |
| **A11** | 旧写入入口全部收拢至统一托管路径，缺基线版本拒绝覆写 | **已验证** | `test_a11_and_a12_legacy_entrypoints_and_human_editing_freedom`；`test_http_observe_only_blocks_workspace_agent_and_lab_apply_blocks_drift` |
| **A12** | 人工直接编辑保留自由度、原位/弹窗保存畅通且历史留痕 | **已验证** | `test_a11_and_a12_legacy_entrypoints_and_human_editing_freedom`；既有 `test_collab_lab.py` 全部通过 |
| **A13** | 未保存人工草稿遇后台应用/外部变化绝不静默覆盖，支持对比/保留/409冲突拦截/重载 | **已验证** | `test_http_json_qc_apply_revert_and_save_409_guard`；浏览器 E2E Round 2 Step 5（实测 `HTTP 409 Conflict` 与 UI 横幅/对比面板） |
| **A14** | 同文件并发应用只成功一次，同幂等键重试不重复写入 | **已验证** | `test_a14_concurrent_apply_and_idempotent_retry` |
| **A15** | 写入失败不静默损坏原文件，中断操作重启后标为 `needs_verification` | **已验证** | `test_a15_write_failure_stages_and_restart_needs_verification` |
| **A16** | JSON 重复键（含路径）、`bool` 冒充数字、未知字段/越界范围/非法枚举均被拒，合法更新保真 | **已验证** | `test_a16_json_integrity_and_schema_rejection` |
| **A17** | 合成 QC 候选 1（`max_mito_pct: 15→10`）精确集合 `4→2`、`S1/c3` & `S2/c2` 新排除，原始 CSV 不改 | **已验证** | `test_a17_qc_candidate_1_exact_sets_and_sample_stats`；`test_http_json_qc_apply_revert_and_save_409_guard`；浏览器 E2E Flow 3 |
| **A18** | 合成 QC 候选 2（`min_features: 0, max_mito_pct: 12`）同数异集 `4→4`（新留 `S1/c1`，新排 `S1/c3`） | **已验证** | `test_a18_qc_candidate_2_same_counts_different_objects`；浏览器 E2E Flow 3 |
| **A19** | 闭区间边界值精确判定（`>=` / `<=`，`c2` 边界通过，`c3` 15→10 排除） | **已验证** | `test_a19_qc_inclusive_boundaries` |
| **A20** | 三元组 `(dataset_id, sample_id, cell_id)` 保留前导零、行重排结果一致、重复三元组报错 | **已验证** | `test_a20_stable_identity_leading_zeros_duplicates_and_row_shuffle` |
| **A21** | 缺失值 `error`/`exclude`/`keep`（`keep` 不绕过另一规则）及非法数值严格拦截 | **已验证** | `test_a21_missing_policies_and_invalid_values` |
| **A22** | 历史旧预览不可变且可查，应用配置文件后原始 CSV 零修改，历史区分预览与应用事件 | **已验证** | `test_a08_a22_a23_evidence_staleness_immutability_and_honest_facts` |
| **A23** | 结构化观察 `rule`/`human`/`model` 分开展示，模型结论不可覆写机器检查，明确标明外部分析未运行 | **已验证** | `test_a08_a22_a23_evidence_staleness_immutability_and_honest_facts`；浏览器 E2E Flow 3 |
| **A24** | 回退走受控提案与冲突核验，文件被外部改写后回退需经审查，绝不静默覆盖 | **已验证** | `test_a24_revert_conflict_creates_reviewable_proposal`；`test_http_json_qc_apply_revert_and_save_409_guard` |
| **A25** | 持久化状态在服务重启后完整恢复；证据文件丢失或损坏自动标为 `MISSING` | **已验证** | `test_a25_restart_recovery_and_missing_evidence_marked` |
| **A26** | 外部直写仅做事后观察并诚实标为 `external_unknown`（`actor_confirmed=False`, `write_prevented=False`） | **已验证** | `test_a26_watcher_external_observation_honest` |
| **A27** | UTF-8 BOM、CRLF 行尾、中文路径无损往返，非法 UTF-8 字节安全拦截不静默损坏 | **已验证** | `test_a27_bom_crlf_chinese_path_and_invalid_utf8` |
| **A28** | 统一界面四视图共享修订、空/禁用态清晰、明暗主题与 `768px` 窄屏无重叠/裁切、快捷键 `Ctrl+4` 可用、控制台 0 错误 | **已验证** | 浏览器 E2E Round 1 + Round 2（含 `768×900` 深色模式实测坐标与截图复核） |

---

## 5. Key Engineering Decisions
1. **保持 `feat/ui-ux-upgrade` 分支与既有 17 项未提交改动**：不执行任何 git reset/checkout，完整继承三栏桌面布局、主题变量与图标体系。
2. **向后兼容 `core.collab.review_ai_proposal()`**：保留原有返回字段以维持既有 `tests/test_collab_lab.py` 80 个回归用例零破坏，同时将所有受管理写入路径（含 `/api/lab/apply`）路由至 `ReviewService` 严格门禁。
3. **运行期数据与应用源码解耦**：SQLite 数据库、快照与证据默认存入 `<user_data_dir>/review_data/<ws_key>/`（或 `VIBEDOC_DATA_DIR`），不污染工作区仓库；提供沙盒只读环境下的安全回退路径。
4. **严格零第三方依赖**：全部后端解析、SQLite 存储、精确 `Decimal` 计算与前端工作台均使用 Python 3.9+ 标准库与原生浏览器能力。

---

## 6. Known Limitations & Next Steps
- **未覆盖平台 / 构建**：Windows 10/11 运行时与打包、macOS `.app` 原生二进制（`VibeDoc.app/Contents/MacOS/VibeDoc`）重新编译尚未执行（建议在真实目标桌面环境分别编译并复测 `packaging/app-files.txt` 打包产物）。
- **外部工具直写边界**：非 OS 沙盒，外部编辑器或终端对工作区文件的直接改写无法事前阻断，仅提供事后观察与冲突保护。
- **首轮范围边界（按计划书第 4 节有意不做）**：仅支持单文件原子应用（暂不做跨文件事务）、非 Python 源码不内建语法检查器（诚实显示 `UNSUPPORTED`）、不自动执行外部生信/分析脚本、不接入真实 LLM API 或云端多人协作。
- **后续演进建议**：
  1. 在 macOS/Windows 打包机上重编桌面启动器并验证离线安装包；
  2. 为 JS/TS/R 等语言按需接入可选本地语法检查器插件；
  3. 扩展更多内置 JSON 参数 Schema 与领域预览适配器。
