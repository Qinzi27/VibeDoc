# VibeDoc 统一变更审查说明（Change Review & Deterministic QC Preview）

本文档说明 VibeDoc 首轮交付的统一变更审查子系统：在保留原有五种 `@AI:*` 标签、架构渲染、流程图、无损纯文本与草稿编辑体验的前提下，为 **Python 源码修改** 与 **结构化 JSON 参数修改（含确定性 QC 集合变化预览）** 提供统一的提案、内容感知差异、机器检查、证据绑定、授权/批准门禁、原子应用与持久化历史能力。

---

## 1. 核心架构与信任边界

统一审查后端位于 `core/review_service.py`、`core/review_store.py`、`core/content_adapters.py` 与 `core/qc_preview.py`，前端统一工作台位于 `ui/review.js` / `ui/review.css`（顶栏 **变更审查** 标签，`⌘4` / `Ctrl+4`）。

### 1.1 四件事严格分离

1. **机器检查结果（CheckRun）**：逐项记录 `PASS / FAIL / NOT_RUN / UNSUPPORTED / ERROR`；绝不把未运行、不支持或报错降级为通过。
2. **任务级授权（TaskAuthorization）**：控制允许路径、允许对象与操作级别（`observe_only` / `propose_only` / `apply_in_scope`），支持过期时间、次数上限与随时撤销；只读观察任务禁止通过 `apply` 或 `mode="workspace"` 写盘。
3. **逐修订人工决定（DecisionRecord）**：`approved / changes_requested / rejected / waiver` 均绑定到当前修订的 `binding_digest`（涵盖基线摘要、候选摘要、策略摘要、必需证据摘要）。候选变更、策略变更或基线变化都会使旧检查与旧决定失效。
4. **实际应用与回执（ApplyOperation）**：写盘前在同资源互斥锁内重新核验基线、策略、检查、证据与授权，通过临时文件原子替换落盘，支持 `idempotency_key` 幂等重放，并记录持久化前/后快照与回执。

### 1.2 诚实的边界声明

- **外部工具直写**：VibeDoc 无法事前拦截用户在外部 IDE / CLI 中直接改写工作区文件；`core/watcher.py` 仅提供**事后文件观察**，无法确认写入者身份的修改统一标为 `external_unknown`（`actor_confirmed=False`、`write_prevented=False`）。
- **演示与真实分离**：内置示例与模拟器候选显式标记为 `演示 / 合成夹具` 或 `demo_simulator`，无真实模型调用，核心功能完全离线可用。
- **不夸大科学或外部分析结论**：JSON 配置文件应用成功后，系统明确记录 `config_applied=True`、`preview_computed=True`、`external_analysis_run=False`，不宣称“已重新跑完下游生物信息分析”或“阈值在科学上最优”。
- **不采信不可信输入字段**：外部导入提案（`/api/review/proposals/import`）与旧入口（`/api/lab/apply`）会忽略客户端伪造的 `passed` / `approved` / `can_apply` / `verified_by_host` 字段，所有放行判断均由服务端动态计算。

---

## 2. 内置检查覆盖范围

| 内容类型 | 差异视图 | 语法 / 结构检查 | 保护区与约束检查 | 说明 |
| :--- | :--- | :--- | :--- | :--- |
| **Python (`.py`)** | 行级统一差异 + 修改组（支持部分接受） | `compile()` + `ast` / `tokenize` 完整检查 | `@AI:LOCK` / `@AI:CONSTRAINT` 协议完整性（防注释伪造/删改）、`@AI:EDIT` 范围、`FORBID_IMPORT` 静态导入 | 首轮主支持的源码语言 |
| **JSON 参数 (`.json`)** | 嵌套字段级差异（数组整体对比） | 严格解析：拒绝任意层级重复键（给 JSON 路径）与 `NaN`/`Infinity` | 内置 `qc_filter_v1` Schema（`bool` 不得冒充数字、范围、枚举、禁未知字段）+ 可选确定性 QC 预览 | 未改动字段值与缩进格式保持一致 |
| **其他源码（如 `.R` / `.js` / `.ts`）** | 行级统一差异 + 块边界映射 | 明确标记 `UNSUPPORTED`（绝不伪装成 `PASS`） | 基于现有通用解析器的 `@AI:LOCK` / `@AI:EDIT` 边界检查 | 需人工确认不支持的语法检查项 |

### 2.1 在候选稿上运行项目测试（Project tests）

在源码提案的「概览」展开 **配置项目测试命令 / Configure project test command**，填入命令与参数的 JSON 数组，例如 `["python3","-m","unittest","discover","-s","tests"]`，然后点击「保存命令」。留空后保存可清除配置。通过 API 设置同一项时，发送 `POST /api/review/proposals/policy`，请求体为 `{"proposal_id":"你的提案 ID","policy_patch":{"test_command":["python3","-m","unittest","discover","-s","tests"]}}`。测试命令中的项目路径应相对项目根目录，使同包导入、测试夹具与被测模块都来自同一份副本。

在「变更审查」中点击 **运行项目测试 / Run project tests**。也可发送 `POST /api/review/proposals/check`，请求体为 `{"proposal_id":"你的提案 ID","run_tests":true}`。VibeDoc 将工作区文件复制到临时目录，在目标路径写入候选快照的原始字节，然后从副本根目录执行命令。回执中的 `details.tested_candidate_digest` 可与修订的 `candidate_digest` 核对，`details.input_tree_digest` 标识本次使用的项目输入。测试退出码为零表示通过，非零表示失败。超时、无法启动、复制失败或检测到原始输入在运行期间改变，均记为 `ERROR`。未执行项目测试的修订显示 `NOT_RUN`。

测试输入使用普通文件和目录，会跳过 `.git`、`.venv`、Python 字节码、常见缓存和当前审查存储目录。遇到纳入复制范围的符号链接时，检查会报错。临时目录隔开测试产生的相对路径写入，测试进程仍拥有当前用户的系统权限。请仅在信任项目测试代码、候选稿及配置命令时运行，并为需要系统级隔离的代码另行准备运行环境。

同一修订与策略下，**运行静态检查 / Run static checks** 会保留已有的候选测试回执。批准和应用前，VibeDoc 会重新核对项目输入摘要。若依赖、测试脚本或其他纳入快照的文件发生变化，原回执显示 `STALE`。v0.7.0 已执行的项目测试记录也会显示 `STALE`。要继续批准或应用这类提案，需要在当前候选稿上重新运行项目测试，并根据新证据作出决定。

---

## 3. 旧写回入口迁移与人工编辑保护

| 入口 | 迁移后行为 |
| :--- | :--- |
| `POST /api/document/save` | 经 `ReviewService.save_human_edit` 写入，记录 `human_direct_edit` 持久化历史；携带 `expected_content` / `expected_base_digest` 冲突守卫，基线变化时返回 `HTTP 409` 且不丢草稿 |
| `POST /api/segment/update` | 经 `ReviewService.save_human_edit` 写入并保留原位块编辑体验与冲突守卫 |
| `POST /api/lab/sandbox/apply`、`POST /api/lab/add_constraint` | 保留人工确认与冲突守卫，经 `ReviewService.save_human_edit` 写入并留痕 |
| `POST /api/lab/apply` | 必须提供基线版本（否则 `HTTP 409`），统一路由至 `ReviewService` 严格检查，越界 `Scope Drift` 与伪造布尔字段一律拦截（`HTTP 422`） |
| `POST /api/lab/agent/start` | 绑定 `observe_only` / `propose_only` 任务授权时禁止启动 `mode="workspace"`（`HTTP 403`）；内置模拟器显式标注 `is_demo_simulator` 与 `not_os_sandbox` |
| `POST /api/lab/watch/*` | 事后文件观察自动同步 `external_unknown` 事件至统一历史；恢复/回退支持可选 `expected_current_hash` 冲突核验 |

当后台应用或外部修改更新磁盘而当前前端有未保存人工草稿时，编辑器绝不静默覆盖，而是弹出非破坏性提示横幅，支持「对比草稿与磁盘」「保留我的草稿」「放弃草稿并加载磁盘」。

---

## 4. 持久化存储位置

- 默认存储在用户应用数据目录 `<user_data_dir>/review_data/<workspace_key>/`（可通过环境变量 `VIBEDOC_DATA_DIR` 覆盖；若系统应用数据目录不可写，自动回退至 `<workspace>/.vibedoc/review_data/` 或临时目录），不把运行期数据库写进源码仓库。
- 包含：
  - `review.db`（SQLite schema v1：提案、修订、策略、检查、证据索引、授权、决定、应用回执、观察意见与事件时间线）
  - `snapshots/`（按 SHA-256 寻址的只读历史快照）
  - `evidence/`（托管证据产物，读取时校验完整性，丢失或损坏自动标为 `MISSING`）
- 进程重启时自动对未完成的 `applying` 操作执行对账，标记为 `needs_verification` 供人工核查。

---

## 5. 公开 PBMC3K 案例与合成 QC 夹具

位于 `examples/review_showcase/`（可直接在「变更审查」→「+ 新建提案」→「公开数据与内置示例」一键载入）：

- **PBMC3K** 使用 10x 健康供体单细胞指标。点击「审查 QC 阈值」，可按变化方向查看完整 barcode、指标值和原因，并在「导出完整变化清单」下载或复制 CSV。对随附的两套规则，`VERIFIED` 表示 VibeDoc 已把每个细胞的去留与独立 R 参考表核对。修改阈值后，VibeDoc 继续计算当前条件下的结果，并显示参考表的适用范围。百分比列声明为 `fraction` 时会阻止预览。旧五列 CSV 的百分比假设列在导入摘要中。[数据来源、算法和 R 复算步骤](../examples/review_showcase/pbmc3k/README.md)
- `examples/review_showcase/billing_service.py`：含 `@AI:LOCK`、`@AI:EDIT`、`@AI:CONSTRAINT`、`@AI:CONTEXT`、`@AI:SKIP` 与未授权辅助函数，演示合规提案与越界+LOCK 混合拦截/部分接受。
- `examples/review_showcase/qc_config.json` & `qc_metrics_synthetic.csv`：6 行合成 QC 指标（固定三元组 `(dataset_id, sample_id, cell_id)` 标识与闭区间 `n_features >= min_features` 且 `mito_pct <= max_mito_pct`）：
  - **合成候选 1**（`max_mito_pct: 15 → 10`）：基线 4 → 候选 2，新排除 `DEMO/S1/c3`、`DEMO/S2/c2`，原始 CSV 只读不改。
  - **合成候选 2**（`min_features: 200 → 0`, `max_mito_pct: 15 → 12`）：**同数异集**（基线 4 → 候选 4，S1 与 S2 计数均为 2 → 2，但集合发生置换：新保留 `DEMO/S1/c1`，新排除 `DEMO/S1/c3`）。
- `examples/review_showcase/analysis_script.R`：演示非 Python 源码的诚实 `UNSUPPORTED` 语法检查状态。

---

## 6. 启动与验证命令

```bash
# 启动本地服务（浏览器模式）
python3 app.py --no-window --host 127.0.0.1 --port 8765

# 运行全部单元测试（含 A01–A27 专项与 HTTP 集成测试）
python3 -m unittest discover -s tests -v

# 仅运行统一变更审查测试集
python3 -m unittest tests/test_change_review.py -v
```

命令行也可以导入候选稿、读取审查详情、查看门禁结果和导出证据。用法见 [Review CLI](REVIEW_CLI.md)。
