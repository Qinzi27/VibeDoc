# VibeDoc 统一变更审查说明（Change Review & Deterministic QC Preview）

本文档说明 VibeDoc 首轮交付的统一变更审查子系统：在保留原有五种 `@AI:*` 标签、架构渲染、流程图、无损纯文本与草稿编辑体验的前提下，为 **Python 源码修改** 与 **结构化 JSON 参数修改（含确定性 QC 集合变化预览）** 提供统一的提案、内容感知差异、机器检查、证据绑定、授权/批准门禁、原子应用与持久化历史能力。

---

## 先试人工 QC 工作台（Review queue）

在桌面版按 `⌘4` 或 `Ctrl+4` 打开「变更审查」。工作台列出当前项目最近更新的 80 个提案。可以按文件路径、标题、修改理由或来源搜索，再按下表筛选。

| 队列 | 处理方式 |
| --- | --- |
| 需处理 · Needs attention | 优先查看阻塞原因或审查人要求的修改。磁盘冲突进入三方对照，检查失败进入证据页。 |
| 待审查 · For review | 对照原始基线与提案候选稿，再决定批准、要求修改或拒绝。 |
| 可应用 · Ready | 已满足当前写入条件。点击提案只打开详情，只有选择「应用变更」才会尝试写入。 |
| 已结束 · Closed | 查看已应用或已拒绝的提案、决定与回执。 |

检查通过的数量只用于浏览。写入还取决于磁盘基线、策略、证据和授权。提交人工决定时，桌面端会附上看到的修订摘要。若提案或绑定的检查结果已经更新，需刷新后重新审阅。

在默认示例项目中，选择「新建提案 → 公开数据与内置示例 → Python 合规源码提案 → 创建并检查」。在「变化」页查看 `calculate_discount` 的 VIP 折扣从 15% 调整为 18%。点击调用方 `invoice_total`，再点被调用方 `is_vip`，分别定位到并排对照中的函数定义。也可切换全文、跳到上一处或下一处改动，或展开统一差异。JSON 提案保留字段表单，并提供原文并排对照。

**间接调用**　示例中的 `receipt_line` 调用 `invoice_total`，后者调用 `calculate_discount`。随新版提供的示例显示这条两层路径。若已安装的示例文件保留了旧内容，图中只会显示当前文件实际包含的关系。点击路径中的任一函数跳到定义，再点「返回调用图」回到原处。

同文件的两层路径按原稿和候选稿分别计算，最多展示 120 条。若某个函数已直接调用目标函数，该版本只展示直接关系。「原稿」定位到旧版，「候选新增」和「两稿均有」定位到候选版。若定义被删而原调用方未改，图上会提示人工复查。此提示不会修改审查结论或阻止应用。

**分析跨文件调用**　在函数影响图下方点击「分析跨文件调用」，选择图中新出现的 `order_summary` 节点即可预览 `checkout/summary.py` 中的调用方。切换变更函数会筛选已扫描的结果。其他文件以扫描时的磁盘内容为准。展开时若文件已变化，点「重新扫描」取得最新位置。这个操作只读取代码，不导入、执行或写回项目文件。

**适用范围**　调用图使用 Python AST。跨文件扫描只跟踪可识别的显式导入和直接调用，包括部分相对导入和别名。动态分派、通配符、重名模块和部分嵌套函数可能缺失。单次扫描最多读取 192 份其他 Python 文件、合计 4 MiB，最多列出 120 条关联。达到分析限制时界面会标记结果不完整。图中未出现某函数不代表它不受影响。单个版本超过 256 Ki 个字符或 40,000 个语法节点时，跳过图分析。并排对照每页最多 64 行，单个版本超过 50,000 行或 2,000,000 个字符时可使用统一差异。

**English**　Open Review with `⌘4` / `Ctrl+4`. Filter the queue, inspect a proposal and click a Python function to locate it in the side-by-side diff. The graph shows direct calls and two-hop callers in each snapshot separately. **Back to graph** returns to the selected node. Choose **Find cross-file calls** to add explicit direct calls from the workspace. Select a cross-file node to preview its source without leaving the review. Opening a proposal never applies it.

## 项目依赖规则（Project import rules）

在本地项目按 `⌘6` / `Ctrl+6`，选择「依赖规则」。也可以点模块图中的导入连线，选择「设置依赖规则」，直接定位到两个端点。

1. 选择发起导入的模块。假设计价模块 `billing` 不应依赖订单模块 `checkout`，选择 `billing`，在「禁止导入」下勾选 `checkout`。这条规则对反向导入没有影响。
2. 选择「仅允许导入」可限定一个模块能依赖的目标集合。「仅允许当前已有依赖」会用当前扫描范围中识别出的直接依赖替换该起点的目标。每个起点只能有一种模式，两种模式下取消全部勾选都表示该起点不设限制。
3. 在「草稿试算」中查看受影响的文件，同一方向的导入会合并显示。可输入多个关键词筛选两端的路径。点「定位连线」直接查看导入，在混合了路径或文档引用的连线上可关闭「仅看导入」查看全部关系。已经保存的规则会在模块图上标出违规连线。勾选、试算或导入 JSON 都不会自动保存。
4. 点「保存规则」后，架构对比、时间轴和提案预检会用同一组规则检查两侧快照。按文件间的直接导入关系计数，重复导入只算一次。旧违规不会计入新增。历史对比使用当前规则，交换两端会对调新增与解除。规则只提醒，不执行代码，也不改变审批。
5. 要撤回本次保存，在编辑器点「恢复上次保存前的规则」，核对后再次保存。未保存的草稿和撤销记录只在当前会话保留，切换项目或退出前请保存或导出。若另一处已更新规则，请导出草稿后刷新，核对最新内容再决定是否替换。

规则保存在本机应用数据目录，按项目路径区分，项目内的两种扫描范围共用。范围外的目标会保留，允许列表仍然生效。每个项目最多 128 条。远程 SSH 不启用此功能。分析限于可识别的跨模块静态导入，文档链接、动态加载和同模块导入不参与规则判断。

**导入 / 导出**　全选并复制 JSON，或在另一个项目中粘贴后点「替换草稿并试算」。模块 ID 与项目索引一致，根目录为 `__root__`。以下两条规则分别限制计价模块和界面模块。

```json
[
  {"kind": "deny", "from": "billing", "to": "checkout"},
  {"kind": "allow", "from": "ui", "to": "api"}
]
```

**English**　Choose **Project Map → Rules** or select an import link. Pick a source and check destinations to deny or allow exclusively. An empty selection removes the source policy. Review the file pairs, then save. Rules are local to a project and never block approval. Importing a JSON array replaces the draft only. Historical comparisons use the current saved policy on both snapshots.

## 应用前架构预检（Pre-apply architecture check）

按 `⌘4` / `Ctrl+4` 打开「变更审查」，点「预检示例」。订单模块原本就依赖计价模块。点「候选稿 L1」可看到计价模块新增的反向导入。同一条导入同时触发文件循环和模块互依两项预警，并违反示例中禁止计价模块导入订单模块的规则。点「返回架构预检」回到该导入。示例只使用内存中的两份示例文件，不创建提案。

打开本地 Python 或 JavaScript / TypeScript 提案时，预检自动对比磁盘上的已保存项目和仅替换目标文件后的模拟项目。两侧共用其他文件的同一份快照，无需 Git 历史。未提交的编辑和局部勾选只有生成新修订后才会参与对比。

- 查看新增或扩大的文件循环、模块互依，以及相邻模块数增加并达到阈值的模块。高耦合阈值默认是 4，可在详情中临时调整。
- 点新增导入旁的「候选稿」或移除导入旁的「原稿」可定位到对应行。只有能定位到目标文件的导入才显示行号。
- 磁盘基线已变化时先核对原稿。扫描不完整或解析失败时不会给出通过结论。静态分析可能遗漏动态导入和无法解析的别名，不能替代项目测试。

预检不执行候选代码，也不写入源码或改变审批状态。只读接口为 `GET /api/review/architecture?id=…&binding=…&scope=workspace`，其中 `binding` 绑定当前修订。示例使用 `GET /api/review/architecture/example`。

**English**　Open **Review → Preflight demo** and select **Candidate L1** to see how one added import closes both a file cycle and a module cycle. For local Python and JavaScript/TypeScript proposals, the check compares the saved project with the current stored revision in memory. It can miss dynamic imports. It never executes the candidate, writes source files or changes approval.

## 从 Git 改动预览还原（Restore impact）

按 `⌘6` / `Ctrl+6` 打开「项目架构 → Git 改动」，选择一个已修改的 Python 文件。在「选择保留的改动」中取消勾选要还原的组，点「预览还原」。可以用同一段调用关系核对三个版本。

| 视图 | 点新增或保留的调用 | 点移除的调用 |
| --- | --- | --- |
| Git 改动 | 已保存的工作区 | 最近提交（HEAD） |
| 本次还原的影响 | 当前文件使用待审查结果，其他文件使用已保存版本 | 已保存的工作区 |

点击调用链里的函数名，原地查看定义和行号，最多显示 40 行，每行最多 500 个字符。点「收起定义」返回。点击函数表中的行号可在双栏对照里核对整段改动。修改选择会清除旧预览。若已保存的文件或提交发生变化，先刷新再重新选择。

「需核对的跨文件调用」最多列出 120 条其他文件中仍指向待移除定义的直接调用。此提示来自静态分析，无法确认运行时行为，也不替代审查或改变审批条件。分析不完整时会提示缺项，仍可查看文本差异。只有点击「创建审查提案」才会进入审查队列，预览不会写入项目或暂存区。

**English**　Open **Project Map → Git diff → Choose changes to keep**. Uncheck a group and select **Preview restore**. Python impact now compares saved files with this proposed result. Removed calls open the earlier definition. Other calls open the later definition. Files outside the selection stay at their saved versions during preview. Cross-file warnings flag potential stale calls for human review. They do not determine whether the code will run.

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

### 3.1 保存与处理冲突（Save & resolve conflicts）

- **人工保存**　文件标签栏右侧的「保存」、文件菜单和 `⌘S` / `Ctrl+S` 都会保存正在编辑的区块或全文。编辑区统一显示 LF，写入前按磁盘原始字节核对版本。检测到其他程序改动时，先对比草稿与磁盘文件，再决定保留哪份内容。
- **重建提案**　在「变更审查」中选择「基于当前磁盘重建提案」。程序比较原始版本、当前磁盘和候选稿。不同位置的源码改动或不同 JSON 字段会自动合并。两边改动重叠且结果不同，需逐项选择保留磁盘版或候选版。数组按整体比较。选择期间如果磁盘或提案发生变化，需要重新合并。
- **复核与写回**　重建只生成新修订，磁盘文件保持原样。查看差异和检查结果后，再批准并应用。协作 Lab 的审查结果也与工作区、文件版本和候选内容绑定。
- **JSON 字段编辑**　表单只提交改过的字段，并保留原有类型。例如 `"0012"` 仍是字符串。`$["display.name"]` 表示一个名称含点的键，`$.display.name` 表示嵌套字段。如需更改类型，请使用原始 JSON 编辑。

**Rebase on Disk** compares the original, the current file and the proposal. Choose a side for each overlapping edit. The new revision requires fresh review before it can be applied.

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
