# VibeDoc 使用指南

[中文首页](../README.md) · [English](../README.en.md) · [免安装交互演示](https://qinzi27.github.io/VibeDoc/) · [版本说明](releases/0.9.0.md)

桌面操作以 **v0.9.0** 为准。CLI 与 MCP 的命令示例从源码目录运行。旧版界面单独收在文末。

[快速启动](#快速启动) · [内容导航与表格](#内容导航与表格) · [Contents and tables](#contents-and-tables) · [Git 工具](#git-工具) · [Git tools](#git-tools) · [项目架构](#项目架构) · [Project Map in English](#project-map) · [CLI 与 MCP](#cli-与-mcp) · [变更审查](#变更审查) · [标签协议](#标签协议) · [源码与扩展](#源码目录与扩展) · [经典演示](#经典演示)

把带注释的源码读成架构卡片，沿函数调用找到实现，再检查 AI 的候选改动是否碰到了受保护区域。VibeDoc 在本机运行，编辑结果写回原来的文本文件。

Read annotated source as blocks, follow function calls, and review proposed edits against protected code.

[下载 Windows / macOS 正式版 · Desktop downloads](https://github.com/Qinzi27/VibeDoc/releases/latest) · [查看 v0.5.0 交互演示 · Product tour](https://qinzi27.github.io/VibeDoc/classic.html)

[下载 v0.9.0 · Desktop release](https://github.com/Qinzi27/VibeDoc/releases/tag/v0.9.0) · [版本更新 · What's new](releases/0.9.0.md)

**先试试变更审查**　桌面版支持候选代码测试、Remote-SSH 和网页实时预览。在默认示例项目按 `⌘4` / `Ctrl+4`，选择「新建提案 → 公开数据与内置示例 → PBMC3K → 审查 QC 阈值」，查看两项阈值调整让哪些细胞改变了去留。

**Try Review**　In the default workspace, press `⌘4` / `Ctrl+4` and choose **New Proposal → Public data & examples → PBMC3K → Review QC thresholds** to inspect which cells pass or fail under the new filters.

## 支持的内容

VibeDoc 可直接打开 `.txt`、`.md` 和源文件。分块与语法高亮覆盖 Python、JavaScript、TypeScript / TSX / JSX、HTML、CSS / SCSS / Less、Shell、Go、Rust、C / C++、Java、C#、Swift、Kotlin、R、SQL、Julia、Lua、Ruby 等语言。各语言的解析深度不同。可在流程图目录（Flowchart Directory）和 `@AI:*` 方块渲染器（Block Renderer）中阅读源码。区块支持原位和弹窗编辑，切换时保留草稿。

## 快速启动

**macOS 13+**　Apple Silicon（M 系列）选择 `macOS-arm64.dmg`，Intel Mac 选择 `macOS-x64.dmg`。打开磁盘映像，把 VibeDoc 拖到「应用程序」。两个版本均内置 Python，采用 ad-hoc 签名，未经 Apple 公证。

**Windows 10 / 11 x64**　v0.9.0 使用 WinForms 和 WebView2。选择 `Windows-x64-setup.exe` 安装，或将 `Windows-x64-portable.zip` 完整解压后双击 `VibeDoc.exe`。两种方式均内置 Python。[WinUI 3 预览版](https://github.com/Qinzi27/VibeDoc/releases/tag/windows-winui3-0.7.0-preview.1)基于 v0.7.0，单独发布。

**English**　For macOS 13+, choose the DMG for your processor. For Windows 10/11 x64, choose the WinForms/WebView2 installer or portable ZIP. The WinUI 3 preview is a separate v0.7.0 build. All desktop packages include Python.

**桌面确认 · Desktop confirmations**　写入 Git 前，先在面板中确认操作。macOS SwiftUI 版还会要求原生确认。若沿用旧的 macOS 开发启动器，在源码根目录运行 `bash packaging/build_macos.sh --mode dev-launcher --shell swiftui` 后重开应用。

Confirm Git writes in the panel. The macOS SwiftUI app also requests native confirmation. If reusing an older macOS development launcher, rebuild it from the source root with the command above and reopen the app.

### 从源码运行

在仓库根目录运行。推荐使用与持续集成一致的 Python 3.12。基础编辑器使用 Python 标准库，使用 Git 工具需另装 Git。

```bash
# 启动本地编辑器 / Start the local editor.
python3 app.py
```

如需指定目录并从浏览器访问，可改用 `python3 app.py --no-window --workspace /path/to/project`，把路径换成已有目录。打开终端中显示的本机地址，默认是 `http://127.0.0.1:8765`。端口被占用时可加 `--port 8766`。按 `Ctrl+C` 结束服务。

桌面版可按 `⌘O` / `Ctrl+O` 打开项目文件夹，或选择「恢复默认示例项目」试用内置示例。

## 内容导航与表格

在默认示例项目中按 `⌘K` / `Ctrl+K` 搜索 `content_tour`，打开[耗时对比报告](../examples/content_tour/README.md)。以下操作使用模拟数据。

### 阅读与定位

按 `⌘1` / `Ctrl+1` 打开「架构渲染」。顶部色条按源码顺序排列，宽度反映相邻标题或代码节点之间的行数。颜色帮助区分相邻区段。悬停可看范围，点击直接定位。条目多时会合并成最多 24 组，点击进入组内第一项。

| 目标 | 操作 |
| --- | --- |
| 只看表格或代码块 | 点击顶部「表格」或「代码块」，左侧大纲会筛选出对应内容。 |
| 追踪同名章节 | 在「大纲 → 内容」输入部分标题，或输入起始行号，如 `L19`。按 Enter 跳到第一项。点击章节旁的箭头可折叠子项。 |
| 从图跳回源码 | 点条目标题看正文，点行号选中对应的源码行。源码文件沿用已有的符号和 `@AI:*` 解析结果。 |
| 沿调用关系阅读 | 在「大纲」中切回「流程节点」，也可以按 `⌘2` / `Ctrl+2` 打开流程图。 |

Markdown 和 TXT 读取前 100,000 行，导航最多列出 5,000 项，超限会提示。搜索只匹配已索引的标题、标签、任务文本或起始行号。无结构条目时保留原有大纲。

### 用勾选框更新任务

在 Markdown 正文或大纲中勾选任务，顶部进度会同步更新。选择「未完成」可逐项核对。切到「源码」能看到对应的 `[ ]` 或 `[x]`。按 `⌘S` / `Ctrl+S` 才会保存，重复点击可在保存前撤回。任务草稿可以在渲染和源码视图间保留。

代码围栏、注释和已识别的 `@AI:*` 区块中的示例任务不参与勾选。正在编辑区块或手动改写源码时，先处理当前草稿再勾选，以免行号错位。如果磁盘版本已变化，应用会保留草稿并提示对比。

### 按列比较数据

打开 [timing.csv](../examples/content_tour/timing.csv) 或 TSV 文件，首行作为列名。阅读 Markdown 时，点表格上方的「探索表格」。在示例报告里，选「条形图」，标签选「步骤 Step」，数值选「变化 ms」。

| 观察到的现象 | 如何核对 |
| --- | --- |
| 建立索引向右延伸 | 点条形查看原行。新版 62 ms 减去原版 40 ms，增加了 22 ms。 |
| 绘制页面显示 0 | 75 − 75 = 0 ms，数值有效。 |
| 导出缺少条形 | 新版未测量，缺失项会单独计数，不参与长度计算。 |

搜索覆盖所有列和所有页。排序先作用于全部匹配行，再按每页 20 行展示。条形长度使用整个筛选结果的同一零点与刻度。只识别普通十进制数及科学计数法。点「重置」恢复原始顺序，Markdown 还可点「返回原表」。搜索、排序和绘图不会改写源文件，需改值时点「编辑原文」。

CSV 和 TSV 支持引号中的分隔符、换行和成对双引号。达到任一上限后再增加数据，或出现无法解析的引号时，将退回文字预览。上限为 100,000 个数据行、512 列、500,000 个字段和 8,000,000 个 UTF-16 代码单元。

### Contents and tables

Open the default examples and search for `content_tour` with `⌘K` / `Ctrl+K`. In **Blocks**, open the [timing report](../examples/content_tour/README.md). Select a band to jump to its first heading or symbol. Width reflects the number of lines, with up to 24 groups. Choose **Tables** to filter the outline, or **Contents** to see everything. Search by title or starting line such as `L19`. Press Enter for the first result. Choose a title to read the block, its line number for source, or **Flow nodes** for the original outline.

Check tasks in the document or sidebar and filter by **Open** or **Done**. Changes remain in your draft until you press `⌘S` / `Ctrl+S`. Finish manual edits first. Fenced samples, comments and recognized `@AI:*` blocks are excluded from task editing. The navigator indexes up to 5,000 items, scanning up to 100,000 Markdown or TXT lines.

Open a CSV or TSV, or choose **Explore table** in Markdown. Search and sorting apply across pages of 20 rows. In **Bar chart**, choose **变化 ms** as the value column. Bars use the same zero baseline and scale across all matches. Zero is a measurement. Missing and non-numeric values have no bar. Select a bar to reveal its row. **Reset** restores source order and **Original table** returns to the Markdown layout. View controls never reorder the file.

Delimited files use the first record as column names. Quoted separators, embedded newlines and doubled quotes are supported. A text preview replaces the grid for invalid quoting or files exceeding 100,000 data rows, 512 columns, 500,000 fields or 8,000,000 UTF-16 code units.

## Git 工具

安装 Git，用 `⌘O` / `Ctrl+O` 打开本机仓库根目录，点击侧栏 **Git** 或「项目架构 → Git 工具」。也可以按 `⌘K` / `Ctrl+K` 搜索 `Git`，直接进入对应视图。Remote-SSH 工作区不提供这些操作。

| 想核对什么 | 操作 |
| --- | --- |
| 这次合并带来了哪些变化？ | 在「分支图」切换所有分支、HEAD 历史或单个分支。搜索已加载的提交说明、作者或哈希。双圈标出合并提交，选中后点「对比父提交」查看相对某个父版本的变化。 |
| 这行上次由谁修改？ | 在「逐行追溯」选择 HEAD 中的 UTF-8 文本文件，输入行号，点该行查看 Git 记录的提交和作者。仅当磁盘文件与 HEAD 一致时才能跳转到编辑器对应行。 |
| 哪段说明改了？ | 点「改动对比 ↗」进入「项目架构 → Git 改动」，筛选「文档与表格」，选择 Markdown 文件。在「章节与段落」展开更多改动，点行号跳到双栏对照，点「返回内容对比」回到原处。 |
| 哪个数值改了？ | 在同一筛选下选 CSV、TSV 或含表格的 Markdown。「表格对比」标出增删、移位和单元格的前后值。切换「行匹配」可选其他唯一列或按行序核对。 |
| AI 任务的候选稿与磁盘或 HEAD 一致吗？ | 在「AI 修改记录」按任务查看协作 Lab、MCP 和受管任务的审查提案。分别对照当前磁盘文件和 HEAD 与提案原稿、候选稿的匹配情况。 |

分支图读取本地分支与远程跟踪记录，最多展示 600 次提交。只有能确认属于 HEAD 历史的提交可进入父版本对比。逐行追溯不包含本地未提交的修改。AI 记录从最近 80 份提案中筛选，使用每份提案的当前修订，不包含演示。来源声明可能未经验证，文件内容相同也无法证明由谁写入。外部工具直接改写的内容可能只出现在「Git 改动」中。

**核对文档和表格**　工作区对比、历史提交对比和还原预览都使用各自的两个版本。章节按标题路径和同名出现次序匹配，改名可能显示为删除和新增。Markdown 表格按所在章节和顺序配对。表头唯一且非空时按列名匹配，否则按列序。若原表首列在两侧都唯一且非空，默认用它匹配行，否则按行序。修改行中的变化单元格单独计数，新增和删除的整行另计。每份文档最多预览 16 张改动表格，每侧每张表最多 128 列、180,000 个单元格。列数不齐、引号异常或超限时请查看逐行对照。

**提交与同步**　「版本控制」覆盖整个仓库，不受项目架构筛选范围限制。刷新仅读取本地记录，领先和落后数量可能与服务器不同。

1. 保存编辑器草稿，在「工作区」勾选文件，点「暂存所选」并确认。暂存使用磁盘上的完整文件，会替换该文件已暂存的部分修改。
2. 检查「暂存区」。勾选后可以「取消暂存所选」，磁盘内容保留。输入说明后点「提交暂存内容」，确认时会提交**整个暂存区**。
3. 配置单一可用的上游分支后，可确认推送或拉取。推送不会强制覆盖上游。拉取要求工作区和暂存区干净，仅允许快进。分叉、冲突、自定义钩子或签名策略可能需要在终端处理，完成后刷新。

### Git tools

Install Git and open a local repository root. Select **Git** in the sidebar, use **Project Map → Git tools**, or press `⌘K` / `Ctrl+K` and search for `Git`. These tools are unavailable in Remote-SSH workspaces.

| Question | Where to look |
| --- | --- |
| What did a merge introduce? | In **Branches**, filter by branch or search loaded commits by message, author or hash. Double rings mark merges. Select one and choose **Compare parent** for either side. |
| Who last touched a line at HEAD? | In **Blame**, choose a tracked UTF-8 file, go to a line and select it to see the commit and author recorded by Git. You can open that line in the editor when the saved file matches HEAD. |
| Which paragraphs changed? | Open **Git diff ↗ → Docs & tables**, choose a Markdown file and expand **Sections & paragraphs**. Select a line number for the side-by-side view and **Back to content** to return. |
| Which cells changed? | In the same filter, select CSV, TSV or a Markdown file containing a table. Inspect added, removed and moved rows and before/after values. Use **Match rows** to switch to another unique column or row position. |
| Does a task’s proposal match the saved file or HEAD? | **AI changes** groups Lab, MCP and managed review proposals by task. Compare saved files and HEAD separately with the proposal baseline and candidate. |

The graph reads local and remote-tracking branches and displays up to 600 commits. Parent comparison requires verified HEAD history. Blame excludes uncommitted changes. AI changes filters the latest 80 proposals, skips demos and shows the current revision of each match. Source claims can be unverified. Matching file content cannot prove authorship. Direct edits outside review may appear only in **Git diff**.

**Reading content changes.** The same controls work for saved files, commit pairs and restore previews. Sections match by heading path and occurrence, so a rename may appear as a removal and addition. Markdown tables pair by position within a section. Columns match by name when headers are unique and nonblank. Rows default to the original first column if it is unique and nonblank on both sides. Otherwise matching falls back to position. Cell totals cover edited rows, with whole-row additions and removals counted separately. Previews cover up to 16 changed tables per document, with 128 columns and 180,000 cells per table on each side. Use the line comparison for inconsistent row widths, malformed quotes or larger inputs.

**Committing and syncing.** **Source control** covers the entire repository, regardless of the Project Map filter. **Refresh** reads local tracking data only. Ahead and behind counts may be stale.

1. Save drafts, check files in **Working tree**, then confirm **Stage selected**. This stages complete saved files and replaces any partially staged edits for those files.
2. Review **Staged**. Checkboxes here select files to unstage without changing the saved files. Enter a message and confirm **Commit staged** to commit **the entire index**.
3. With one supported upstream, confirm **Push** or **Pull**. Push never forces updates. Pull requires a clean working tree and index and only fast-forwards. Divergence, conflicts, custom hooks or signing policies may require the terminal. Refresh afterward.

## 项目架构

按 `⌘6` / `Ctrl+6` 打开「项目架构」。选择模块后，展开「跨模块关系」可以查看具体由哪些文件相连。实线表示导入，虚线表示文档、路径或脚本引用。连线会绕开模块卡片，双向依赖尽量分开走线。悬停或用 Tab 聚焦一张卡片，可以单独看清它的进出连线。总览最多展示 12 个模块和 18 条连线，其余已索引的模块可通过列表或搜索进入。

选中模块后，点「仅相关」只保留与它相连的线。「指向它」显示哪些模块导入或引用它，「从它出发」显示它导入或引用了哪些模块。下方的文件关系会跟着筛选，展开后也能查看画布外的匹配项。筛选不会移动卡片或写入布局。进入「追踪依赖」时暂时显示完整路径，退出后恢复筛选。

点击一条连线，在图下方查看源模块指向目标模块的文件对。每行标明导入、文档链接或其他引用类型。有多条关系时，可输入两端路径中的关键词，用空格分隔。点击任一文件进入文件视图，点「返回连线」回到原来的筛选结果。也可以按 Tab 聚焦连线，用方向键切换、回车查看、Esc 关闭。

拖动空白处平移画布，拖动模块可调整位置，拖到另一张卡片中央可交换位置。用触控板捏合或按住 `⌘` / `Ctrl` 滚动可缩放到 50%–300%。松开鼠标后，VibeDoc 会把模块位置、缩放和平移保存到本机。看到「布局已保存」后，即可关闭应用。

下次打开同一路径的项目，进入「项目架构」会自动恢复布局。「含应用源码」开关的两种范围分开保存。布局不写入项目目录，移动或重命名项目后按新路径识别。双击空白处或点「复位」只清除当前范围，可点「撤销复位」找回刚才的布局。

点「追踪依赖」选择起点和终点。编号与高亮箭头标出整个索引中最短的有向导入路径。展开「路径上的文件」可核对每一步的文件对。勾选「含其他引用」才会把文档或路径引用纳入搜索。路径表示模块间的连接，无法据此推断程序的实际执行顺序。

在示例项目里搜索 `calculate_discount`，查看直接调用方 `invoice_total` 和 `order_summary`，再沿 `invoice_total` 找到间接调用方 `receipt_line`。点「定位定义」可跳到源码。打开 VibeDoc 自身仓库时，点「含应用源码」可将应用代码一并纳入索引。

### Git 改动与热力图

在本机 Git 仓库中，点「Git 改动」对比最近一次提交（HEAD）与当前已保存的文件。范围跟随「含应用源码」。这里合并展示已暂存和未暂存的最终文本差异，也包含未被 Git 忽略的新文件。重命名按删除和新增分别展示，原文件中的 `@AI:LOCK` 和 `@AI:CONSTRAINT` 区域被改动时可用「保护区」筛选。

在「模块」页打开「变更热力图」。暖色按每个模块的改动文件数分为 1、2–4、5 个及以上三档。蓝色标出可能受影响的 Python 调用方及其路径，最多追踪两层。红色感叹号提示保护区有改动，或已移除的定义在其他未改动文件中仍有调用。点击模块查看文件，在「全部改动」里也能找到已删除模块下的文件。点击文件或调用示例进入被改文件的 Git 对照，点「返回热力图」恢复筛选。热力图只读，布局沿用当前项目的设置。

### 架构健康与版本对比

打开「架构健康」查看当前已保存文件的静态导入。文件循环和模块互依按相互可达的成员分组，每组显示一条闭合路径和逐步文件证据。不同文件可能分别承担两个方向的导入，模块互依不一定构成文件循环。Python 局部和条件导入也会计入。JS / TS 解析可定位的相对导入，动态路径、外部包和有歧义的路径可能缺失。文档、脚本路径引用不计入。

VibeDoc 还会读取工作区根目录的 `tsconfig.json`，缺少时读取 `jsconfig.json`。例如 `compilerOptions` 中设置 `"baseUrl": "."` 和 `"paths": {"@/*": ["src/*"]}` 后，项目图、提案预检和 Git 历史可将 `@/math` 定位到唯一匹配的 `src/math.ts`。解析器不展开 `extends`，也不逐层查找子目录配置。

「高耦合模块」按直接导入或被导入的其他模块数排序，双向只计一次。默认阈值为 4，可在当前视图调整到 2–10。「优先复核」对照本机 Git HEAD 与已保存文件，列出移除定义后仍有调用、保护区改动，以及直接参与循环或高耦合跨模块导入的改动文件。点击文件、模块或「查看 Git 改动」可查看依据，再点「返回架构健康」。这些提示用于安排检查顺序，不能证明运行时发生错误。

打开「架构对比」，在同一张图上对照 HEAD 和已保存文件。绿色加号表示新增，红色减号表示移除，蓝色 Δ 表示变化。卡片显示前后文件数，模块内的文件或关联依赖变化都会触发标记。即使文件关系数量相同，端点或引用类型改变也会标出。关闭「仅看变化」可查看未变化的上下文。下方列表支持按模块名或前后文件路径筛选，点一条依赖查看两端的文件，点有改动的路径进入 Git 对照。点「返回架构对比」恢复筛选和选择。

对比仅覆盖当前范围内 Git 可见的文件，不含未保存草稿和未跟踪且被忽略的文件。扫描不完整时会隐藏无法确认的关系，避免误报移除。对比画布中的位置调整仅在本次会话内保留，不覆盖日常布局。

点「架构对比 → 演化时间轴」回看本地 Git 提交。默认比较最近两次提交，点时间轴上的提交可对照相邻版本。用 A 起点、B 终点菜单跨版本选择，点 ⇄ 可交换方向。左右箭头让两端各移动一步。时间轴从左到右由旧到新，按 Git 拓扑顺序展示 HEAD 可达的提交，每次加载 30 条。合并历史中相邻的两次提交可能来自不同分支。

在「架构对比」或「架构健康」点「健康趋势」，对照 HEAD 与已保存的 Git 可见文件。打开「演化时间轴」可改为任意两次提交。四项指标分别显示文件循环组、模块互依组、高耦合模块和静态导入。选择指标后按新增、消失、变化或持续筛选。点击有改动的路径可查看对应区间的 Git 差异，再点「返回健康趋势」。

### 回归预警与依赖规则

**架构回归预警**会标出新增或扩大的文件循环、模块互依，以及相邻模块数增加且达到阈值的模块（默认 ≥ 4）。合并时与最大的原有循环组比较。点「查看预警」检查受影响模块和新增导入，点击有改动的文件查看 Git 差异，或在健康趋势中查看闭合路径。没有预警时可点「查看回归规则」调整阈值。

**项目依赖规则**　在「项目架构 → 依赖规则」选择起点模块，勾选禁止导入或仅允许导入的目标。先试算，再点「保存规则」。模块图会标出违规连线。架构对比、历史时间轴和提案预检会区分新增、原有及已解除的违规。规则仅保存在本机，支持 JSON 导入导出。

**应用前架构预检**　在「变更审查」打开本地 Python 或 JavaScript / TypeScript 提案，即可对比已保存的项目和当前修订，查看循环依赖与耦合变化。点行号跳到原稿或候选稿。按 `⌘4` / `Ctrl+4` 选择「预检示例」可只读体验，无需创建提案。详见[变更审查说明](CHANGE_REVIEW.md)。

「变更审查」和「协作 Lab」会根据项目架构当前范围对照 HEAD 与已保存的工作区。应用提案、保存文件、切回窗口或已开启的实时监听发现外部编辑后，检查会自动更新。预警汇总整个范围的改动，不判断修改者，不包含未写入的候选稿，也不拦截保存或应用。需要本地 Git 提交和完整的导入数据。

### 历史区间与走势

循环按两端共有的成员匹配。循环合并、拆分、内部导入改变均归为「变化」，同一条记录可关联多组。耦合按两端相同的阈值比较，降到阈值以下的模块也会归入「消失」。文件以路径标识，重命名可能显示为旧路径消失、新路径出现。静态分析可能遗漏动态导入，不能据此判断运行时故障。

当区间含至少三次提交时，点「查看区间走势」按 Git 拓扑顺序取样，最多显示 10 个点，包含起点与终点。区间较长时可能跳过中途的变化。空缺点可重试，点击数据点可查看相邻提交。曲线展示当前指标的数量，下面的清单始终比较所选两端。读取这些版本不会切换分支或写入暂存区。

点模块或连线下的改动路径，检查对应提交的文件和函数变化，点「返回时间轴」恢复版本选择。历史对照只读，不切换分支或改写工作区。需要审查已保存但尚未提交的修改时，点「返回工作区对比」。

### 选择保留的改动

在「Git 改动」中输入路径或变更的 Python 函数名定位文件。点击 HEAD 或工作区行号跳到双栏对照，点「返回函数列表」继续查看。静态分析会沿调用关系向上追踪两层，列出可能受影响的直接和间接调用方，包括其他文件中的函数。对比需要本机安装 Git，排除未保存的草稿，无法判定修改来源。

点「选择保留的改动」，默认保留全部改动。取消勾选想还原到 HEAD 的修改组，再点「预览还原」对比已保存文件与拟写回的内容。确认后点「创建审查提案」，经检查和人工批准后才能应用。预览和创建提案都不会改写项目文件，整个流程不会暂存或提交。仅支持符合条件的已修改文本文件，每个文件最多 512 个差异片段，有依赖的改动需一起选择。快照过期时操作会停止，点「刷新」后重新选择。

预览 Python 还原时，「本次还原的影响」只对比当前已保存的文件与本次选择生成的结果。若其他文件仍调用将被移除的函数，展开「需核对的跨文件调用」检查。点击调用链中的函数名可就地查看对应版本的定义，点击行号则跳到双栏对照。

### 提案对比

「提案」列出最近 80 份提案中尚未结束的改动。点 Python 提案旁的「架构对比」，查看基线与候选之间的函数、工作区导入和直接调用差异。没有提案时可以点「查看架构对比示例」，用内置账单示例试读，不创建提案。点提案查看差异，点文件可沿导入关系向上追踪两层。索引读取磁盘文件，静态解析 Python，不运行项目代码。动态调用可能缺失，解析失败或达到扫描上限时会提示关系不完整。

### Project Map

Open **Project Map** with `⌘6` / `Ctrl+6`. Select a module to inspect file links, or search for `calculate_discount` and choose **Go to definition**. Solid lines show imports and dashed lines show references. Links reroute around cards as you move them. Hover over a card or focus it with Tab to highlight its incoming and outgoing links. Drag nodes or the background to arrange the view. Pinch or use `⌘` / `Ctrl` + wheel to zoom. The canvas restores saved positions, zoom and pan for each project path and scope on this device. **Reset** clears the current scope. **Undo reset** restores the previous arrangement. **Trace path** finds a shortest directed path across the index. **Proposals** lets you compare a Python proposal’s functions, imports and calls before applying it. A read-only example is available when the queue is empty. Python calls are inferred from saved source without executing it.

In a local repository, **Git diff** compares HEAD to saved files in the current scope. It combines staged and unstaged edits, includes non-ignored new files, and lists renames as removal and addition. Filter by path, changed Python function, or edits to protected regions. Choose a line number to inspect either side and **Back to functions** to return. Static analysis traces potential impact up to two calls away, including callers in other files. The comparison requires local Git and excludes unsaved drafts.

Under **Modules**, turn on **Change heatmap**. Warm colors indicate 1, 2–4 or 5+ changed files per module. Blue highlights potential Python callers up to two hops away. A red exclamation mark flags protected edits or a removed definition still referenced by an unchanged file. Select a module to inspect its files. **All changes** includes files from deleted modules. Select a file or call example to see the target diff, then **Back to heatmap** to return to your filter. The overlay preserves your layout.

#### Health and comparisons

Open **Health** to inspect static imports in the saved project. File cycles and module cycles group mutually reachable members. Each group shows a closed path with file evidence for each hop. Module cycles can arise from different files without a file cycle. Python includes local and conditional imports. JS and TS analysis focuses on resolvable relative imports and can miss dynamic, package or ambiguous references. Documentation and script path references are excluded.

VibeDoc also resolves JS/TS aliases in the live map, proposal checks and Git snapshots. It reads `compilerOptions.baseUrl` and `paths` from the workspace root’s `tsconfig.json` or, if absent, `jsconfig.json`. It skips inherited and nested configurations.

**High coupling** ranks modules by distinct neighbors across incoming and outgoing imports. Two-way links count once. The threshold defaults to 4 and can be adjusted from 2 to 10. **Review first** compares local HEAD with saved files and flags remaining callers of removed definitions, protected edits and changed files directly involved in a cycle or cross-module imports of a highly coupled module. Inspect files, modules or **View Git diff**, then use **Back to health**. Findings suggest review priorities and do not establish runtime failures.

**Compare architecture** overlays HEAD and saved files on one graph. Green + means added, red − means removed, and blue Δ means changed. Cards show file counts before and after. A module changes when its files or links change. A link can change endpoints or reference type even when counts match. Turn off **Changes only** to see unchanged context. Filter the module or link list by name or file path on either side. Select a changed path to open its Git diff, then **Back to comparison** to restore the selection and filters. Comparison uses Git-visible files in the current scope, hides unreliable links when indexing is incomplete, and keeps its temporary layout separate from the saved project map.

Open **Compare architecture → Timeline** to compare two commits from the local history reachable from HEAD. Start with the latest two, click a point for an adjacent pair, or use **A From** and **B To** to choose a wider range. Swap the endpoints with ⇄ or shift the pair one step using the arrows. Commits load in pages of 30, from older to newer on the rail. Git topological neighbors can come from different branches. Open a changed path for a read-only diff. **Back to timeline** retains your selection. **Back to working tree** returns to saved changes. Viewing history never checks out a revision or updates the index.

Open **Health trends** from **Compare architecture** or **Health** to compare HEAD and Git-visible saved files. Open **Timeline** to select two commits instead. Compare file cycles, module cycles, highly coupled modules and static imports. Filter by status, inspect a changed path in the bound Git diff, then choose **Back to health trends**.

#### Alerts, import rules and proposal checks

**Regression alerts** flag new or larger file and module cycles, and increases in distinct neighbors that reach or exceed the coupling threshold (default ≥ 4). Merges are compared with the largest predecessor. Open **View alerts** to inspect affected modules, new imports and changed files in the Git diff. Jump to **Health trends** for the corresponding cycle or coupling details. With no alerts, open **View rules** to adjust the threshold.

**Project import rules**　In **Project Map → Rules**, select a source, choose **Deny** or **Allow only** and check destination modules. Preview the effect before saving. The graph marks violating links. Git comparisons, history and proposal checks distinguish new, existing and resolved violations. Project settings stay local and can be transferred as JSON.

**Pre-apply architecture check** compares a local Python or JavaScript/TypeScript proposal with the saved project. Inspect new or larger cycles and coupling changes, then jump to the affected import in the baseline or candidate. Try **Review → Preflight demo** without creating a proposal. See the [review guide](CHANGE_REVIEW.md).

**Review** and **Lab** compare HEAD with saved files in the current Project Map scope. Saving, applying proposals, refocusing the window or receiving external edits through an active Live Watch refreshes the check. Alerts cover all saved changes in scope. They exclude unapplied drafts, make no attribution and never block writes. A local Git commit and complete import data are required.

Shared members match cycle groups across the two sides. Merges, splits and changes to internal imports count as changes. A single row can cover several groups. Both sides use the same coupling threshold. A module that falls below it leaves the high-coupling list. Renames can appear as separate paths. Static findings can miss dynamic imports.

For three or more commits, **Show commit trend** samples up to 10 points in Git topological order, including both endpoints. Sampling can miss intervening changes. Retry gaps or select a point for its adjacent comparison. The plot tracks the selected metric. The list always compares the selected endpoints.

#### Restore and navigation

Open **Choose changes to keep**. All changes start checked. Uncheck groups to restore them to HEAD, then select **Preview restore** to compare the saved file with the proposed result. **Create proposal** sends it to review. Applying it requires checks and explicit human approval. Previewing and creating a proposal leave project files untouched. VibeDoc never stages or commits changes. Selective restore supports eligible modified text files with up to 512 hunks per file. Keep dependent changes together. If the snapshot expires, refresh and select again.

For Python files, **Restore impact** compares the saved workspace with the proposed result for your selection. **Cross-file calls to check** flags callers in other files if a definition would disappear. Select a function in a call path to inspect its definition in that snapshot, or choose a line number to jump to the comparison.

Select **Related** to isolate links touching the selected module, **Incoming** to see which modules import or reference it, or **Outgoing** to see which modules it imports or references. Expand the file links below the diagram to inspect matching files even for off-screen modules. Filtering keeps cards in place and leaves saved layouts unchanged. **Trace path** temporarily suspends the filter.

Click an arrow to see the file pairs behind that direction. Each row identifies the kind of import or reference. For multiple pairs, use space-separated search terms from either path. Open either file and choose **Back to link** to return to your filtered results. With the keyboard, Tab to the links, use the arrow keys to move between them, press Enter to inspect a link and Esc to close its details.

## CLI 与 MCP

**命令行示例 · Source checkout**　从 VibeDoc 仓库根目录运行下面的命令。选择整个 `examples` 作为工作区，保留示例中跨文件相对导入所需的目录层级。

Run these commands from the VibeDoc source root. Use `examples` as the workspace so the relative import in [checkout/summary.py](../examples/review_showcase/checkout/summary.py) resolves to [billing_service.py](../examples/review_showcase/billing_service.py).

```sh
python3 -m vibedoc_cli --workspace examples arch check --no-local-rules --fail-on-cycle --format markdown
python3 -m vibedoc_cli --workspace examples impact review_showcase/billing_service.py --symbol calculate_discount
```

`arch check` 检查已保存的依赖图。`impact` 列出折扣函数的直接调用方 `invoice_total`、`order_summary`，以及经 `invoice_total` 间接调用的 `receipt_line`。试着在候选稿里反向导入订单摘要，看看会发生什么。

The first command checks the saved dependency graph. The second finds two direct callers and one indirect caller. In Bash or Zsh, try adding a reverse import to an in-memory candidate.

```sh
(printf 'from .checkout.summary import order_summary\n' && cat examples/review_showcase/billing_service.py) |
  python3 -m vibedoc_cli --workspace examples preflight review_showcase/billing_service.py - \
    --no-local-rules --fail-on-new-cycle --format markdown
```

预期看到 **FAIL**（退出码 `1`）。`summary.py` 已经依赖 `billing_service.py`，候选稿让两个文件互相导入。`-` 表示从标准输入读取完整候选稿，原文件保持不变。

Expect **FAIL** (exit code `1`). The new import closes a file cycle. The dash reads the complete candidate from stdin and leaves both source files unchanged.

### 共享依赖规则与接入助手

桌面「依赖规则」保存在本机。要为团队导出一份副本，运行 `python3 -m vibedoc_cli --workspace . arch init-rules --from-local`，将 `.` 换成项目目录。它会创建 `.vibedoc/arch-rules.json`，默认拒绝覆盖。若 Git 忽略了 `.vibedoc/`，共享前只纳入这一个规则文件。CLI 和 MCP 默认依次选用显式 `--rules`、工作区规则文件、本机规则。示例中的 `--no-local-rules` 关闭最后一项。[命令与规则格式](REVIEW_CLI.md)

Desktop rules stay local. The export command above creates a separate copy for your team. For CLI and MCP, an explicit `--rules` file takes priority over the workspace file, followed by local rules. In CI, `--no-local-rules` disables desktop fallback for `arch check` and `preflight`.

在支持标准输入输出的 MCP 客户端中，用 `python3 /path/to/VibeDoc/vibedoc_mcp.py --workspace /path/to/project` 启动服务，替换两个绝对路径。让助手先查询项目图、代码边界和影响范围，再预检候选稿。调用 `vibedoc_propose_change` 后，打开同一工作区的「变更审查」核对提案。[MCP 配置与工具列表](MCP_SERVER.md)

Configure your MCP client to launch the command above over stdio. Four tools inspect the project, boundaries, impact and candidate. The fifth queues a proposal for human review in the same workspace. It cannot approve or apply the edit.

## 变更审查

**人工 QC 工作台**　按 `⌘4` / `Ctrl+4` 打开审查队列，按状态筛选提案，查看阻塞原因和检查结果。选择「新建提案 → 公开数据与内置示例 → Python 合规源码提案 → 创建并检查」。在「变化」页沿 `receipt_line → invoice_total → calculate_discount` 追踪折扣规则如何影响收据。点击任一函数即可定位源码，选择「返回调用图」回到刚才的节点。点击「分析跨文件调用」后，图中还会出现另一个模块里的 `order_summary`。

**Manual review**　Follow direct and two-hop Python callers in the reviewed file. Click a function to inspect its definition in the side-by-side comparison, then choose **Back to graph**. **Find cross-file calls** adds direct callers and callees from other Python modules to the same graph.

在顶栏切换到 **变更审查**（`⌘4` / `Ctrl+4`），可离线审阅 Python 源码或 JSON 参数的候选修改，查看逐项检查、决定和写回记录。PBMC3K 示例支持导出新保留和新排除的细胞清单，逐项列出 barcode、指标值和原因。[审查说明](CHANGE_REVIEW.md)

The PBMC3K example compares QC decisions on 2,700 barcodes with an independent R reference. The six-row synthetic example also demonstrates how two filters can keep equal numbers of cells while selecting different cells. [Example guide](../examples/review_showcase/README.md)

## 标签协议

| 标签 | 含义 | AI 行为 | 编辑器渲染方式 |
| :--- | :--- | :--- | :--- |
| `@AI:LOCK` | 保护区域 | 不允许修改 | **折叠内部实现**　渲染函数名与作用注释，支持原位或弹窗查看、人工临时解锁编辑 |
| `@AI:EDIT` | 修改目标 | 优先检查并修改 | **焦点展开**　高亮目标，点击方块原位编辑源码，也可选择弹窗方式 |
| `@AI:SKIP` | 无关注释 | 可以忽略其内容 | **弱化收起**　编辑器仍保留原文。独立实验可在构造上下文时省略 |
| `@AI:CONSTRAINT` | 关键约束 | 必须阅读并遵守 | **规则卡片**　展示约束原文。独立校验试作负责投递与受支持规则的检查 |
| `@AI:CONTEXT` | 背景说明 | 需要时阅读 | **背景卡片**　展示模块上下文说明 |

上述 AI 行为是协议约定。界面标签本身不会阻止外部文件工具修改源码。

### 可迁移约束校验试作

[`experiments/preflight_lab`](../experiments/preflight_lab/README.md) 实现了不依赖 MCP 的“准备约束 → 宿主分发 → 校验候选 → 显式写入”。第一版处理带显式 ID 与 `@AI:END` 的 Python 函数块，核对完整上下文、精确文件版本、单块修改范围、函数签名和静态导入规则。

演示使用临时副本与确定性适配器，没有调用真实模型，也没有证明弱模型效果提升。送达证据只到受信接入程序。普通文件写入仍可绕过该试作。完整接入步骤与边界见实验说明。

在源码仓库根目录运行以下两个独立演示。

```bash
# 运行标签演示 / Run the tag demonstration.
python3 experiments/protocol_lab/run_lab.py

# 运行独立的约束前检与写入验证演示（Python 3.9+）。
# Run the independent preflight and write-validation demo (Python 3.9+).
python3 -m experiments.preflight_lab demo
```

## 源码目录与扩展

| 路径 | 功能 |
| --- | --- |
| [app.py](../app.py) | 本地 HTTP 服务与桌面窗口启动入口 |
| [vibedoc_cli.py](../vibedoc_cli.py) · [vibedoc_mcp.py](../vibedoc_mcp.py) · [core/arch_engine.py](../core/arch_engine.py) | 命令行和 MCP 服务入口，共用架构分析与依赖规则检查 |
| [core/parser.py](../core/parser.py) | 解析文本段落、函数和作用注释，构建流程图目录 |
| [core/project_map.py](../core/project_map.py) · [core/review_architecture.py](../core/review_architecture.py) | 索引项目关系，对照已保存文件与提案中的静态导入 |
| [ui/index.html](../ui/index.html) · [ui/main.js](../ui/main.js) | 工作区布局、视图切换、编辑与写回 |
| [ui/style.css](../ui/style.css) · [ui/themes.js](../ui/themes.js) · [ui/theme-studio.js](../ui/theme-studio.js) | CSS 变量、明暗主题、主题继承、自定义字体、样式编辑与导入导出 |
| [ui/renderers.js](../ui/renderers.js) | 文本格式、标签方块和流程图目录渲染接口 |
| [ui/content-index.js](../ui/content-index.js) · [ui/content-nav.js](../ui/content-nav.js) | 内容索引、章节定位与任务勾选 |
| [ui/table-explorer.js](../ui/table-explorer.js) · [示例](../examples/content_tour/README.md) | Markdown、CSV 与 TSV 的筛选、排序和条形图 |
| [examples/vibe_template.txt](../examples/vibe_template.txt) · [examples/architecture_spec.md](../examples/architecture_spec.md) | TXT 模板和 Markdown 架构说明示例 |
| [experiments/preflight_lab](../experiments/preflight_lab/README.md) | 约束前检与写入验证，可单独运行 |
| [compiler.py](../experiments/protocol_lab/compiler.py) · [validator.py](../experiments/protocol_lab/validator.py) · [run_lab.py](../experiments/protocol_lab/run_lab.py) | 编译约束上下文、比较保护区哈希、检查禁用项和运行标签验证。协作 Lab 也使用这些实验模块 |

### 自定义主题

默认主题为 **VibeDoc 晴空浅色**。点「主题工作室」可调色、换字体、修改圆角和字号。使用代码时，调用 `register` 注册临时主题，或调用 `saveCustom` 保存到本机。以下示例使用与内置主题不同的标识。

```javascript
const id = "my-theme";
const cfg = {
  name: "自定义主题",
  extends: "vibedoc-dark",
  mode: "dark",
  variables: {
    "--accent-primary": "#0d9488",
    "--font-reading": "var(--font-sans)",
    "--radius-md": "4px",
    "--sidebar-width": "300px"
  },
  fonts: [],
  css: ".md-h1 { font-size: 32px; }"
};
VibeThemeRegistry.saveCustom(id, cfg);
VibeThemeRegistry.apply(id);
const json = VibeThemeRegistry.exportTheme(id);
```

在另一工作区导入主题时，将导出的 JSON 文本传给 `VibeThemeRegistry.importTheme(json)`。可用变量见 `ui/style.css` 的 `:root` 和 `ui/themes.js`。字体列表可填入 HTTPS 样式表地址，加载外部字体需要网络。

### 注册渲染器

前端开发时可用以下三个接口。回调返回 HTML，拼入文件内容前应转义。注册相同后缀或标签会覆盖原来的渲染函数。下面分别展示文件格式、标签和流程图的最简渲染，实际集成时还需保留编辑、定位等交互。

```javascript
const registry = window.VibeRendererRegistry;
const escapeHtml = registry.escapeHtml;
registry.registerFormat([".csv"], (rawText, seg) =>
  `<pre>${escapeHtml(rawText)}</pre>`);
registry.registerTagCard("LOCK", (seg, filename) =>
  `<details><summary>LOCK</summary><pre>${escapeHtml(seg.raw_text)}</pre></details>`);
registry.registerFlowchart((flowchartData, mode) =>
  `<ol>${flowchartData.nodes.map(node => `<li>${escapeHtml(node.title)}</li>`).join("")}</ol>`);
```

## 经典演示

[![VibeDoc v0.5.0 架构渲染器。签名和计费函数显示为 LOCK，dispatch_inference 显示为 EDIT。](showcase/blocks.jpg)](https://qinzi27.github.io/VibeDoc/classic.html#blocks)

### 看同一份代码如何通过或触发审查

图中使用 v0.5.0 自带的 [inference_gateway.py](https://github.com/Qinzi27/VibeDoc/blob/v0.5.0/examples/collab_showcase/inference_gateway.py)。在演示中，选择场景即可对照实际界面、源码行和提案差异。完整编辑和写回可在桌面版体验。

| 场景 | 可以观察什么 |
| --- | --- |
| [架构渲染 · Blocks](https://qinzi27.github.io/VibeDoc/classic.html#blocks) | 同时看见签名校验函数的保护标记和调度函数的可编辑区域。 |
| [流程图目录 · Flowchart](https://qinzi27.github.io/VibeDoc/classic.html#flow) | 从 `dispatch_inference` 的调用标签定位到 `compute_billing_units`。 |
| [纯文本 · Source](https://qinzi27.github.io/VibeDoc/classic.html#source) | 对照原始 Python 文件和定义区块边界的 `@AI:*` 注释。 |
| [合规提案 · PASS](https://qinzi27.github.io/VibeDoc/classic.html#pass) | 内置模拟器只在 `EDIT` 区增加一行注释，两个 `LOCK` 区的指纹均保持一致。 |
| [越权提案 · BLOCK](https://qinzi27.github.io/VibeDoc/classic.html#review) | 同一文件的另一份候选稿改动了 `LOCK` 区，还在字典内插入禁用的导入语句。界面逐项列出三处违规。 |

[![协作 Lab 实际拦截结果。LOCK、依赖约束与 Python 语法检查失败，界面给出变化的指纹和出错行。](showcase/review.jpg)](https://qinzi27.github.io/VibeDoc/classic.html#review)

**在桌面版复现**　打开示例中的 `inference_gateway.py`，切到「协作 Lab」，依次点击「模拟越权 AI」和「运行合规门禁审查」。改选「模拟合规 AI」并再次审查，即可比较两次结果。

## 作者与许可 · Author and license

Created and maintained by **Zhenyu He (@Qinzi27)**. Copyright © 2026 Zhenyu He.

VibeDoc 软件代码（含 v0.5.0）按 GNU 通用公共许可证第 3 版发布。商业使用可按 GPL 条款进行。如需其他许可条款，请联系作者。

VibeDoc source code, including v0.5.0, is licensed under the GNU General Public License, version 3 only (`GPL-3.0-only`). For alternative commercial licensing of code controlled by the author, contact the maintainer. [License](../LICENSE) · [Licensing inquiries](https://github.com/Qinzi27/VibeDoc/issues/new)

PBMC3K 示例中的两份 CSV 派生自 10x Genomics 的公开数据，采用 CC BY 4.0。The two derived PBMC3K data tables carry the original dataset’s CC BY 4.0 attribution. [数据来源与复算方法 / Dataset credits](../examples/review_showcase/pbmc3k/README.md)
