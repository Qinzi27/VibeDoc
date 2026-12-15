# VibeDoc

把带注释的源码读成架构卡片，沿函数调用找到实现，再检查 AI 的候选改动是否碰到了受保护区域。VibeDoc 在本机运行，编辑结果写回原来的文本文件。

Read annotated source as blocks, follow function calls, and review proposed edits against protected code.

[下载 Windows / macOS 正式版 · Desktop downloads](https://github.com/Qinzi27/VibeDoc/releases/latest) · [查看 v0.5.0 交互演示 · Product tour](https://qinzi27.github.io/VibeDoc/)

[试用 v0.9.0-preview.20 · Download preview](https://github.com/Qinzi27/VibeDoc/releases/tag/v0.9.0-preview.20) · [项目架构与变更预检 · What's new](docs/releases/0.9.0-preview.20.md)

**先试试变更审查**　桌面版支持候选代码测试、Remote-SSH 和网页实时预览。在默认示例项目按 `⌘4` / `Ctrl+4`，选择「新建提案 → 公开数据与内置示例 → PBMC3K → 审查 QC 阈值」，查看两项阈值调整让哪些细胞改变了去留。

**Try Review**　In the default workspace, press `⌘4` / `Ctrl+4` and choose **New Proposal → Public data & examples → PBMC3K → Review QC thresholds** to inspect which cells pass or fail under the new filters.

[![VibeDoc v0.5.0 架构渲染器。签名和计费函数显示为 LOCK，dispatch_inference 显示为 EDIT。](docs/showcase/blocks.jpg)](https://qinzi27.github.io/VibeDoc/#blocks)

## 看同一份代码如何通过或触发审查

图中使用 v0.5.0 自带的 [inference_gateway.py](https://github.com/Qinzi27/VibeDoc/blob/v0.5.0/examples/collab_showcase/inference_gateway.py)。在演示中，选择场景即可对照实际界面、源码行和提案差异。完整编辑和写回可在桌面版体验。

| 场景 | 可以观察什么 |
| --- | --- |
| [架构渲染 · Blocks](https://qinzi27.github.io/VibeDoc/#blocks) | 同时看见签名校验函数的保护标记和调度函数的可编辑区域。 |
| [流程图目录 · Flowchart](https://qinzi27.github.io/VibeDoc/#flow) | 从 `dispatch_inference` 的调用标签定位到 `compute_billing_units`。 |
| [纯文本 · Source](https://qinzi27.github.io/VibeDoc/#source) | 对照原始 Python 文件和定义区块边界的 `@AI:*` 注释。 |
| [合规提案 · PASS](https://qinzi27.github.io/VibeDoc/#pass) | 内置模拟器只在 `EDIT` 区增加一行注释，两个 `LOCK` 区的指纹均保持一致。 |
| [越权提案 · BLOCK](https://qinzi27.github.io/VibeDoc/#review) | 同一文件的另一份候选稿改动了 `LOCK` 区，还在字典内插入禁用的导入语句。界面逐项列出三处违规。 |

[![协作 Lab 实际拦截结果。LOCK、依赖约束与 Python 语法检查失败，界面给出变化的指纹和出错行。](docs/showcase/review.jpg)](https://qinzi27.github.io/VibeDoc/#review)

**在桌面版复现**　打开示例中的 `inference_gateway.py`，切到「协作 Lab」，依次点击「模拟越权 AI」和「运行合规门禁审查」。改选「模拟合规 AI」并再次审查，即可比较两次结果。


## 作者与许可 · Author and license

Created and maintained by **Zhenyu He (@Qinzi27)**. Copyright © 2026 Zhenyu He.

VibeDoc 软件代码（含 v0.5.0）按 GNU 通用公共许可证第 3 版发布。商业使用可按 GPL 条款进行。如需其他许可条款，请联系作者。

VibeDoc source code, including v0.5.0, is licensed under the GNU General Public License, version 3 only (`GPL-3.0-only`). For alternative commercial licensing of code controlled by the author, contact the maintainer. [License](LICENSE) · [Licensing inquiries](https://github.com/Qinzi27/VibeDoc/issues/new)

PBMC3K 示例中的两份 CSV 派生自 10x Genomics 的公开数据，采用 CC BY 4.0。The two derived PBMC3K data tables carry the original dataset’s CC BY 4.0 attribution. [数据来源与复算方法 / Dataset credits](examples/review_showcase/pbmc3k/README.md)

[下载 Windows / macOS · Desktop downloads](https://github.com/Qinzi27/VibeDoc/releases/latest)

打开就是文字，不丢失任何信息。以 `.txt` 与 `.md` 为核心载体，同时完整支持 **Python、JavaScript、TypeScript / TSX / JSX、HTML、CSS / SCSS / Less、Shell、Go、Rust、C / C++、Java、C#、Swift、Kotlin、R、SQL、Julia、Lua、Ruby** 等多语言自动分块与语法高亮，提供**流程图目录（Flowchart Directory）**与**`@AI:*` 语义方块渲染器（Block Renderer）**。区块支持原位源码编辑与弹窗编辑两种方式，可在保留草稿的情况下切换。约束编译与验证目前作为独立实验运行，尚未接入桌面保存入口。

---

## 一、 快速启动

**macOS 13+**　Apple Silicon（M 系列）选择 `macOS-arm64.dmg`，Intel Mac 选择 `macOS-x64.dmg`。打开磁盘映像，把 VibeDoc 拖到「应用程序」。两个版本均内置 Python，采用 ad-hoc 签名，未经 Apple 公证。

**Windows 10 / 11 x64**　正式版使用 WinForms 和 WebView2。选择 `Windows-x64-setup.exe` 安装，或将 `Windows-x64-portable.zip` 完整解压后双击 `VibeDoc.exe`。两种方式均内置 Python。[WinUI 3 预览版](https://github.com/Qinzi27/VibeDoc/releases/tag/windows-winui3-0.7.0-preview.1)基于 v0.7.0，单独发布。

**English**　For macOS 13+, choose the DMG for your processor. For Windows 10/11 x64, choose the stable WinForms/WebView2 installer or portable ZIP. The WinUI 3 preview is a separate v0.7.0 build. All desktop packages include Python.

无需安装任何重型框架或第三方依赖（基于 Python 3 标准库即可运行）：

```bash
# 1. 启动本地编辑器 / Start the local editor.
python3 app.py

# 2. 运行原有标签演示 / Run the original tag demonstration.
python3 experiments/protocol_lab/run_lab.py

# 3. 运行独立的约束前检与写入验证演示（Python 3.9+）。
# Run the independent preflight and write-validation demo (Python 3.9+).
python3 -m experiments.preflight_lab demo
```

---

## 二、 核心标签协议 (`@AI:*`)

| 标签 | 含义 | AI 行为 | 编辑器渲染方式 |
| :--- | :--- | :--- | :--- |
| `@AI:LOCK` | 保护区域 | 不允许修改 | **折叠内部实现**：渲染函数名与作用注释，支持原位或弹窗查看、人工临时解锁编辑 |
| `@AI:EDIT` | 修改目标 | 优先检查并修改 | **焦点展开**：高亮目标，点击方块原位编辑源码，也可选择弹窗方式 |
| `@AI:SKIP` | 无关注释 | 可以忽略其内容 | **弱化收起**：编辑器仍保留原文；独立实验可在构造上下文时省略 |
| `@AI:CONSTRAINT` | 关键约束 | 必须阅读并遵守 | **规则卡片**：展示约束原文；独立校验试作负责投递与受支持规则的检查 |
| `@AI:CONTEXT` | 背景说明 | 需要时阅读 | **背景卡片**：展示模块上下文说明 |

上述 AI 行为是协议约定。界面标签本身不会阻止外部文件工具修改源码。

### 项目架构（Project Map）

按 `⌘6` / `Ctrl+6` 打开「项目架构」。选择模块后，展开「跨模块关系」可以查看具体由哪些文件相连。实线表示导入，虚线表示文档、路径或脚本引用。连线会绕开模块卡片，双向依赖尽量分开走线。悬停或用 Tab 聚焦一张卡片，可以单独看清它的进出连线。总览最多展示 12 个模块和 18 条连线，其余已索引的模块可通过列表或搜索进入。

选中模块后，点「仅相关」只保留与它相连的线。「指向它」显示哪些模块导入或引用它，「从它出发」显示它导入或引用了哪些模块。下方的文件关系会跟着筛选，展开后也能查看画布外的匹配项。筛选不会移动卡片或写入布局。进入「追踪依赖」时暂时显示完整路径，退出后恢复筛选。

点击一条连线，在图下方查看源模块指向目标模块的文件对。每行标明导入、文档链接或其他引用类型。有多条关系时，可输入两端路径中的关键词，用空格分隔。点击任一文件进入文件视图，点「返回连线」回到原来的筛选结果。也可以按 Tab 聚焦连线，用方向键切换、回车查看、Esc 关闭。

拖动空白处平移画布，拖动模块可调整位置，拖到另一张卡片中央可交换位置。用触控板捏合或按住 `⌘` / `Ctrl` 滚动可缩放到 50%–300%。松开鼠标后，VibeDoc 会把模块位置、缩放和平移保存到本机。看到「布局已保存」后，即可关闭应用。

下次打开同一路径的项目，进入「项目架构」会自动恢复布局。「含应用源码」开关的两种范围分开保存。布局不写入项目目录，移动或重命名项目后按新路径识别。双击空白处或点「复位」只清除当前范围，可点「撤销复位」找回刚才的布局。

点「追踪依赖」选择起点和终点。编号与高亮箭头标出整个索引中最短的有向导入路径。展开「路径上的文件」可核对每一步的文件对。勾选「含其他引用」才会把文档或路径引用纳入搜索。路径表示模块间的连接，无法据此推断程序的实际执行顺序。

在示例项目里搜索 `calculate_discount`，查看直接调用方 `invoice_total` 和 `order_summary`，再沿 `invoice_total` 找到间接调用方 `receipt_line`。点「定位定义」可跳到源码。打开 VibeDoc 自身仓库时，点「含应用源码」可将应用代码一并纳入索引。

在本机 Git 仓库中，点「Git 改动」对比最近一次提交（HEAD）与当前已保存的文件。范围跟随「含应用源码」。这里合并展示已暂存和未暂存的最终文本差异，也包含未被 Git 忽略的新文件。重命名按删除和新增分别展示，原文件中的 `@AI:LOCK` 和 `@AI:CONSTRAINT` 区域被改动时可用「保护区」筛选。

在「模块」页打开「变更热力图」。暖色按每个模块的改动文件数分为 1、2–4、5 个及以上三档。蓝色标出可能受影响的 Python 调用方及其路径，最多追踪两层。红色感叹号提示保护区有改动，或已移除的定义在其他未改动文件中仍有调用。点击模块查看文件，在「全部改动」里也能找到已删除模块下的文件。点击文件或调用示例进入被改文件的 Git 对照，点「返回热力图」恢复筛选。热力图只读，布局沿用当前项目的设置。

打开「架构健康」查看当前已保存文件的静态导入。文件循环和模块互依按相互可达的成员分组，每组显示一条闭合路径和逐步文件证据。不同文件可能分别承担两个方向的导入，模块互依不一定构成文件循环。Python 局部和条件导入也会计入。JS / TS 只解析可定位的相对导入，动态路径、裸包名和有歧义的路径可能缺失。文档、脚本路径引用不计入。

「高耦合模块」按直接导入或被导入的其他模块数排序，双向只计一次。默认阈值为 4，可在当前视图调整到 2–10。「优先复核」对照本机 Git HEAD 与已保存文件，列出移除定义后仍有调用、保护区改动，以及直接参与循环或高耦合跨模块导入的改动文件。点击文件、模块或「查看 Git 改动」可查看依据，再点「返回架构健康」。这些提示用于安排检查顺序，不能证明运行时发生错误。

打开「架构对比」，在同一张图上对照 HEAD 和已保存文件。绿色加号表示新增，红色减号表示移除，蓝色 Δ 表示变化。卡片显示前后文件数，模块内的文件或关联依赖变化都会触发标记。即使文件关系数量相同，端点或引用类型改变也会标出。关闭「仅看变化」可查看未变化的上下文。下方列表支持按模块名或前后文件路径筛选，点一条依赖查看两端的文件，点有改动的路径进入 Git 对照。点「返回架构对比」恢复筛选和选择。

对比仅覆盖当前范围内 Git 可见的文件，不含未保存草稿和未跟踪且被忽略的文件。扫描不完整时会隐藏无法确认的关系，避免误报移除。对比画布中的位置调整仅在本次会话内保留，不覆盖日常布局。

点「架构对比 → 演化时间轴」回看本地 Git 提交。默认比较最近两次提交，点时间轴上的提交可对照相邻版本。用 A 起点、B 终点菜单跨版本选择，点 ⇄ 可交换方向。左右箭头让两端各移动一步。时间轴从左到右由旧到新，按 Git 拓扑顺序展示 HEAD 可达的提交，每次加载 30 条。合并历史中相邻的两次提交可能来自不同分支。

在「架构对比」或「架构健康」点「健康趋势」，对照 HEAD 与已保存的 Git 可见文件。打开「演化时间轴」可改为任意两次提交。四项指标分别显示文件循环组、模块互依组、高耦合模块和静态导入。选择指标后按新增、消失、变化或持续筛选。点击有改动的路径可查看对应区间的 Git 差异，再点「返回健康趋势」。

**架构回归预警**会标出新增或扩大的文件循环、模块互依，以及相邻模块数增加且达到阈值的模块（默认 ≥ 4）。合并时与最大的原有循环组比较。点「查看预警」检查受影响模块和新增导入，点击有改动的文件查看 Git 差异，或在健康趋势中查看闭合路径。没有预警时可点「查看回归规则」调整阈值。

**项目依赖规则**　在「项目架构 → 依赖规则」选择起点模块，勾选禁止导入或仅允许导入的目标。先试算，再点「保存规则」。模块图会标出违规连线。架构对比、历史时间轴和提案预检会区分新增、原有及已解除的违规。规则仅保存在本机，支持 JSON 导入导出。

**应用前架构预检**　在「变更审查」打开本地 Python 或 JavaScript / TypeScript 提案，即可对比已保存的项目和当前修订，查看循环依赖与耦合变化。点行号跳到原稿或候选稿。按 `⌘4` / `Ctrl+4` 选择「预检示例」可只读体验，无需创建提案。详见[变更审查说明](docs/CHANGE_REVIEW.md)。

「变更审查」和「协作 Lab」会根据项目架构当前范围对照 HEAD 与已保存的工作区。应用提案、保存文件、切回窗口或已开启的实时监听发现外部编辑后，检查会自动更新。预警汇总整个范围的改动，不判断修改者，不包含未写入的候选稿，也不拦截保存或应用。需要本地 Git 提交和完整的导入数据。

循环按两端共有的成员匹配。循环合并、拆分、内部导入改变均归为「变化」，同一条记录可关联多组。耦合按两端相同的阈值比较，降到阈值以下的模块也会归入「消失」。文件以路径标识，重命名可能显示为旧路径消失、新路径出现。静态分析可能遗漏动态导入，不能据此判断运行时故障。

当区间含至少三次提交时，点「查看区间走势」按 Git 拓扑顺序取样，最多显示 10 个点，包含起点与终点。区间较长时可能跳过中途的变化。空缺点可重试，点击数据点可查看相邻提交。曲线展示当前指标的数量，下面的清单始终比较所选两端。读取这些版本不会切换分支或写入暂存区。

点模块或连线下的改动路径，检查对应提交的文件和函数变化，点「返回时间轴」恢复版本选择。历史对照只读，不切换分支或改写工作区。需要审查已保存但尚未提交的修改时，点「返回工作区对比」。

输入路径或变更的 Python 函数名定位文件。点击 HEAD 或工作区行号跳到双栏对照，点「返回函数列表」继续查看。静态分析会沿调用关系向上追踪两层，列出可能受影响的直接和间接调用方，包括其他文件中的函数。对比需要本机安装 Git，排除未保存的草稿，无法判定修改来源。

点「选择保留的改动」，默认保留全部改动。取消勾选想还原到 HEAD 的修改组，再点「预览还原」对比已保存文件与拟写回的内容。确认后点「创建审查提案」，经检查和人工批准后才能应用。预览和创建提案都不会改写项目文件，整个流程不会暂存或提交。仅支持符合条件的已修改文本文件，每个文件最多 512 个差异片段，有依赖的改动需一起选择。快照过期时操作会停止，点「刷新」后重新选择。

预览 Python 还原时，「本次还原的影响」只对比当前已保存的文件与本次选择生成的结果。若其他文件仍调用将被移除的函数，展开「需核对的跨文件调用」检查。点击调用链中的函数名可就地查看对应版本的定义，点击行号则跳到双栏对照。

「提案」列出最近 80 份提案中尚未结束的改动。点 Python 提案旁的「架构对比」，查看基线与候选之间的函数、工作区导入和直接调用差异。没有提案时可以点「查看架构对比示例」，用内置账单示例试读，不创建提案。点提案查看差异，点文件可沿导入关系向上追踪两层。索引读取磁盘文件，静态解析 Python，不运行项目代码。动态调用可能缺失，解析失败或达到扫描上限时会提示关系不完整。

Open **Project Map** with `⌘6` / `Ctrl+6`. Select a module to inspect file links, or search for `calculate_discount` and choose **Go to definition**. Solid lines show imports and dashed lines show references. Links reroute around cards as you move them. Hover over a card or focus it with Tab to highlight its incoming and outgoing links. Drag nodes or the background to arrange the view. Pinch or use `⌘` / `Ctrl` + wheel to zoom. The canvas restores saved positions, zoom and pan for each project path and scope on this device. **Reset** clears the current scope. **Undo reset** restores the previous arrangement. **Trace path** finds a shortest directed path across the index. **Proposals** lets you compare a Python proposal’s functions, imports and calls before applying it. A read-only example is available when the queue is empty. Python calls are inferred from saved source without executing it.

In a local repository, **Git diff** compares HEAD to saved files in the current scope. It combines staged and unstaged edits, includes non-ignored new files, and lists renames as removal and addition. Filter by path, changed Python function, or edits to protected regions. Choose a line number to inspect either side and **Back to functions** to return. Static analysis traces potential impact up to two calls away, including callers in other files. The comparison requires local Git and excludes unsaved drafts.

Under **Modules**, turn on **Change heatmap**. Warm colors indicate 1, 2–4 or 5+ changed files per module. Blue highlights potential Python callers up to two hops away. A red exclamation mark flags protected edits or a removed definition still referenced by an unchanged file. Select a module to inspect its files. **All changes** includes files from deleted modules. Select a file or call example to see the target diff, then **Back to heatmap** to return to your filter. The overlay preserves your layout.

Open **Health** to inspect static imports in the saved project. File cycles and module cycles group mutually reachable members. Each group shows a closed path with file evidence for each hop. Module cycles can arise from different files without a file cycle. Python includes local and conditional imports. JS and TS analysis focuses on resolvable relative imports and can miss dynamic, package or ambiguous references. Documentation and script path references are excluded.

**High coupling** ranks modules by distinct neighbors across incoming and outgoing imports. Two-way links count once. The threshold defaults to 4 and can be adjusted from 2 to 10. **Review first** compares local HEAD with saved files and flags remaining callers of removed definitions, protected edits and changed files directly involved in a cycle or cross-module imports of a highly coupled module. Inspect files, modules or **View Git diff**, then use **Back to health**. Findings suggest review priorities and do not establish runtime failures.

**Compare architecture** overlays HEAD and saved files on one graph. Green + means added, red − means removed, and blue Δ means changed. Cards show file counts before and after. A module changes when its files or links change. A link can change endpoints or reference type even when counts match. Turn off **Changes only** to see unchanged context. Filter the module or link list by name or file path on either side. Select a changed path to open its Git diff, then **Back to comparison** to restore the selection and filters. Comparison uses Git-visible files in the current scope, hides unreliable links when indexing is incomplete, and keeps its temporary layout separate from the saved project map.

Open **Compare architecture → Timeline** to compare two commits from the local history reachable from HEAD. Start with the latest two, click a point for an adjacent pair, or use **A From** and **B To** to choose a wider range. Swap the endpoints with ⇄ or shift the pair one step using the arrows. Commits load in pages of 30, from older to newer on the rail. Git topological neighbors can come from different branches. Open a changed path for a read-only diff. **Back to timeline** retains your selection. **Back to working tree** returns to saved changes. Viewing history never checks out a revision or updates the index.

Open **Health trends** from **Compare architecture** or **Health** to compare HEAD and Git-visible saved files. Open **Timeline** to select two commits instead. Compare file cycles, module cycles, highly coupled modules and static imports. Filter by status, inspect a changed path in the bound Git diff, then choose **Back to health trends**.

**Regression alerts** flag new or larger file and module cycles, and increases in distinct neighbors that reach or exceed the coupling threshold (default ≥ 4). Merges are compared with the largest predecessor. Open **View alerts** to inspect affected modules, new imports and changed files in the Git diff. Jump to **Health trends** for the corresponding cycle or coupling details. With no alerts, open **View rules** to adjust the threshold.

**Project import rules**　In **Project Map → Rules**, select a source, choose **Deny** or **Allow only** and check destination modules. Preview the effect before saving. The graph marks violating links. Git comparisons, history and proposal checks distinguish new, existing and resolved violations. Project settings stay local and can be transferred as JSON.

**Pre-apply architecture check** compares a local Python or JavaScript/TypeScript proposal with the saved project. Inspect new or larger cycles and coupling changes, then jump to the affected import in the baseline or candidate. Try **Review → Preflight demo** without creating a proposal. See the [review guide](docs/CHANGE_REVIEW.md).

**Review** and **Lab** compare HEAD with saved files in the current Project Map scope. Saving, applying proposals, refocusing the window or receiving external edits through an active Live Watch refreshes the check. Alerts cover all saved changes in scope. They exclude unapplied drafts, make no attribution and never block writes. A local Git commit and complete import data are required.

Shared members match cycle groups across the two sides. Merges, splits and changes to internal imports count as changes. A single row can cover several groups. Both sides use the same coupling threshold. A module that falls below it leaves the high-coupling list. Renames can appear as separate paths. Static findings can miss dynamic imports.

For three or more commits, **Show commit trend** samples up to 10 points in Git topological order, including both endpoints. Sampling can miss intervening changes. Retry gaps or select a point for its adjacent comparison. The plot tracks the selected metric. The list always compares the selected endpoints.

Open **Choose changes to keep**. All changes start checked. Uncheck groups to restore them to HEAD, then select **Preview restore** to compare the saved file with the proposed result. **Create proposal** sends it to review. Applying it requires checks and explicit human approval. Previewing and creating a proposal leave project files untouched. VibeDoc never stages or commits changes. Selective restore supports eligible modified text files with up to 512 hunks per file. Keep dependent changes together. If the snapshot expires, refresh and select again.

For Python files, **Restore impact** compares the saved workspace with the proposed result for your selection. **Cross-file calls to check** flags callers in other files if a definition would disappear. Select a function in a call path to inspect its definition in that snapshot, or choose a line number to jump to the comparison.

Select **Related** to isolate links touching the selected module, **Incoming** to see which modules import or reference it, or **Outgoing** to see which modules it imports or references. Expand the file links below the diagram to inspect matching files even for off-screen modules. Filtering keeps cards in place and leaves saved layouts unchanged. **Trace path** temporarily suspends the filter.

Click an arrow to see the file pairs behind that direction. Each row identifies the kind of import or reference. For multiple pairs, use space-separated search terms from either path. Open either file and choose **Back to link** to return to your filtered results. With the keyboard, Tab to the links, use the arrow keys to move between them, press Enter to inspect a link and Esc to close its details.

### 统一变更审查与确定性 QC 参数预览（Unified Change Review）

**0.9.0 预览版 · 人工 QC 工作台**　按 `⌘4` / `Ctrl+4` 打开审查队列，按状态筛选提案，查看阻塞原因和检查结果。选择「新建提案 → 公开数据与内置示例 → Python 合规源码提案 → 创建并检查」。在「变化」页沿 `receipt_line → invoice_total → calculate_discount` 追踪折扣规则如何影响收据。点击任一函数即可定位源码，选择「返回调用图」回到刚才的节点。点击「分析跨文件调用」后，图中还会出现另一个模块里的 `order_summary`。

**Development build**　Follow direct and two-hop Python callers in the reviewed file. Click a function to inspect its definition in the side-by-side comparison, then choose **Back to graph**. **Find cross-file calls** adds direct callers and callees from other Python modules to the same graph.

在顶栏切换到 **变更审查**（`⌘4` / `Ctrl+4`），可离线审阅 Python 源码或 JSON 参数的候选修改，查看逐项检查、决定和写回记录。PBMC3K 示例支持导出新保留和新排除的细胞清单，逐项列出 barcode、指标值和原因。[审查说明](docs/CHANGE_REVIEW.md)

The PBMC3K example compares QC decisions on 2,700 barcodes with an independent R reference. The six-row synthetic example also demonstrates how two filters can keep equal numbers of cells while selecting different cells. [Example guide](examples/review_showcase/README.md)

### 可迁移约束校验试作

[`experiments/preflight_lab`](experiments/preflight_lab/README.md) 实现了不依赖 MCP 的“准备约束 → 宿主分发 → 校验候选 → 显式写入”。第一版处理带显式 ID 与 `@AI:END` 的 Python 函数块，核对完整上下文、精确文件版本、单块修改范围、函数签名和静态导入规则。MCP 后续可作为接入插件。

演示使用临时副本与确定性适配器，没有调用真实模型，也没有证明弱模型效果提升。送达证据只到受信接入程序；普通文件写入仍可绕过该试作。完整接入步骤与边界见实验说明。

---

## 三、 极简目录结构与开放扩展接口

```text
VibeDoc/
├── app.py                     # 零依赖本地服务与独立桌面窗口启动器（纯净发布核心）
├── core/
│   └── parser.py              # .txt/.md 段落解析、函数名+作用注释提取、流程图目录构建
├── ui/
│   ├── index.html             # 基础工作区布局（架构渲染器 + 流程图目录 + 纯文本无损）
│   ├── style.css              # 全 CSS 变量驱动的基础样式表（共享单一外框，无多余空隙）
│   ├── themes.js              # 主题扩展接口 v2（继承 / 明暗 / 字体 / 附加 CSS / 持久化；默认 Claude 暖白）
│   ├── theme-studio.js        # 主题工作室：可视化实时编辑与导入导出
│   ├── renderers.js           # 格式/方块/流程图渲染扩展接口 (VibeRendererRegistry)
│   └── main.js                # 视图切换与窗口化写回交互逻辑
├── examples/
│   ├── vibe_template.txt      # TXT 核心架构模板示例
│   └── architecture_spec.md   # Markdown 架构说明示例
└── experiments/               # 【外部独立实验应用】不随编辑器主界面发布
    ├── preflight_lab/         # 独立约束前检与写入验证 / Independent preflight and write validation
    └── protocol_lab/
        ├── compiler.py        # 软/硬约束上下文编译器
        ├── validator.py       # @AI:LOCK 哈希校验、回滚与 @AI:CONSTRAINT 违禁词拦截
        └── run_lab.py         # 5 大标签合规性与可迁移性自动化验证脚本
```

### 预留的四大前端与解析扩展接口
1. **安装或自定义主题 (`ui/themes.js`)**：默认主题为 **Claude 暖白**（另有 Claude 夜读），点击顶栏「🎨 主题工作室」可实时调色、换字体、调圆角/字号并保存。代码方式：
   ```javascript
   VibeThemeRegistry.register("my-theme", {
     name: "自定义主题",
     extends: "claude",            // 继承父主题，只写差异
     mode: "dark",                 // light | dark
     variables: {                  // 任意 CSS 变量：颜色 / 字体 / 圆角 / 阴影 / 布局
       "--accent-primary": "#0d9488",
       "--font-reading": "var(--font-sans)",
       "--radius-md": "4px",
       "--sidebar-width": "300px"
     },
     fonts: ["https://fonts.googleapis.com/css2?family=Inter&display=swap"], // 可选，离线自动回退
     css: ".md-h1 { font-size: 32px; }"                                       // 可选，仅该主题激活时注入
   });
   VibeThemeRegistry.apply("my-theme");
   VibeThemeRegistry.saveCustom(id, cfg);      // 持久化到本地，刷新后仍在
   VibeThemeRegistry.exportTheme(id);          // 导出 JSON
   VibeThemeRegistry.importTheme(json);        // 导入 JSON
   ```
   可用变量清单见 `ui/style.css` 顶部 `:root`。
2. **扩展新文件格式渲染器 (`ui/renderers.js`)**：
   ```javascript
   // 第一阶段内置 .txt 与 .md，后续可直接注册 .json / .csv / .tex / .html
   VibeRendererRegistry.registerFormat([".csv"], (rawText, seg) => { /* 返回表格 HTML */ });
   ```
3. **自定义 `@AI:*` 语义方块样式 (`ui/renderers.js`)**：
   ```javascript
   VibeRendererRegistry.registerTagCard("LOCK", (seg) => { /* 自定义 LOCK 方块 HTML */ });
   ```
4. **自定义流程图目录渲染器 (`ui/renderers.js`)**：
   ```javascript
   VibeRendererRegistry.registerFlowchart((flowchartData, mode) => { /* 自定义目录流程图 */ });
   ```
