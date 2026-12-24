# VibeDoc

[English](README.en.md) · [浏览 11 张运行截图](https://qinzi27.github.io/VibeDoc/) · [交互演示](https://qinzi27.github.io/VibeDoc/#demo) · [下载 v0.9.0](https://github.com/Qinzi27/VibeDoc/releases/tag/v0.9.0) · [使用指南](docs/GUIDE.md) · [反馈问题](https://github.com/Qinzi27/VibeDoc/issues/new/choose)

VibeDoc 是一款开源的 macOS 和 Windows 桌面编辑器。在本机审查 AI 改动，沿项目架构图追踪函数调用，也可以从 Git 提交查到文档里改过的段落和表格里的数字。

## 同一份报告，为什么写了 +7 ms 和 +22 ms？

在 **Git → 改动对比 → 文档与表格** 打开 `timing.csv`。看「建立索引」这一行，基准一直是 40 ms。上次提交记录的是 47 ms，工作区复测结果是 62 ms。两次测量相差 **62 − 47 = 15 ms**。

[![Git 对比 timing.csv。按步骤匹配行后，建立索引的新版耗时从 47 改为 62，变化量从 7 改为 22。](docs/showcase/v090/git-table.jpg)](docs/showcase/v090/git-table.jpg)

*这组 11 张截图来自运行中的 VibeDoc v0.9.0 中文界面。Atlas 是临时 Git 仓库，作者和测试数据均为示例。点击图片可查看原图。*

## 从提交追到一行，再核对暂存区

按 `⌘O` / `Ctrl+O` 打开仓库根目录，点击侧栏 **Git**，或按 `⌘K` / `Ctrl+K` 搜索 `Git`。

| **分支图 · Branches** | **逐行追溯 · Blame** |
| --- | --- |
| [![Atlas 的分支图中，合并提交 067c5a30 连接两个父提交。](docs/showcase/v090/git-graph.jpg)](docs/showcase/v090/git-graph.jpg) | [![README.md 第 13 行由乔安在 99cce0b0 中修改。](docs/showcase/v090/git-blame.jpg)](docs/showcase/v090/git-blame.jpg) |
| 点双圈标记的合并提交，可分别与两个父版本比较。 | HEAD 的第 13 行仍是 47 − 40 = **+7 ms**。点这一行可查作者和提交。 |

| **版本控制 · Source Control** | **AI 修改记录 · AI Changes** |
| --- | --- |
| [![工作区勾选 README.md，暂存区只含 timing.csv。](docs/showcase/v090/git-control.jpg)](docs/showcase/v090/git-control.jpg) | [![两个审查提案分别与磁盘和 HEAD 内容比对，并列出修改的函数和行号。](docs/showcase/v090/git-tasks.jpg)](docs/showcase/v090/git-tasks.jpg) |
| 勾选了 `README.md`，只有 `timing.csv` 已暂存。提交会包含整个暂存区。 | 磁盘上的 `metrics.py` 与候选稿相同，HEAD 与原稿相同。内容匹配无法证明作者身份。 |

配置上游后可推送或快进拉取。写操作需在面板确认，macOS SwiftUI 版还需原生确认。[Git 操作与限制](docs/GUIDE.md#git-工具) · [逐张浏览](https://qinzi27.github.io/VibeDoc/#git-graph)

## 对照 Markdown 的段落与单元格

| **章节与段落** | **文内表格** |
| --- | --- |
| [![报告前后对照，右侧新增三次测量取中位数的说明。](docs/showcase/v090/git-docs.jpg)](docs/showcase/v090/git-docs.jpg) | [![按步骤匹配 Markdown 表格，索引耗时从 47 变为 62 ms。](docs/showcase/v090/git-mdtable.jpg)](docs/showcase/v090/git-mdtable.jpg) |
| 新报告补充了测量方法。每一步运行三次，取耗时中位数。 | 按「步骤」对齐，3 行共改了 6 个单元格。CSV 多了一列说明，因此有 9 处变化。 |

## 从大纲定位任务，把表格画成图

按 `⌘1` / `Ctrl+1` 进入「架构渲染」，打开[内置耗时报告](examples/content_tour/README.md)试一试。

| **内容导航 · Outline** | **任务筛选 · Tasks** |
| --- | --- |
| [![彩色导航条和左侧大纲列出章节、表格、任务与代码块。](docs/showcase/v090/doc-outline.jpg)](docs/showcase/v090/doc-outline.jpg) | [![左侧筛选出两个未完成任务，正文显示完整核对清单。](docs/showcase/v090/doc-tasks.jpg)](docs/showcase/v090/doc-tasks.jpg) |
| 点击大纲标题跳转到正文，点击行号查看 Markdown 原文。 | 筛选「未完成」，在正文或大纲中勾选任务，按 `⌘S` / `Ctrl+S` 保存。 |

| **表格探索 · CSV / TSV** | **正负条形图 · Bar Chart** |
| --- | --- |
| [![CSV 按变化毫秒数降序排序，建立索引排在首位。](docs/showcase/v090/doc-explore.jpg)](docs/showcase/v090/doc-explore.jpg) | [![解析文档向左 30 ms，建立索引向右 22 ms，绘制为 0，导出缺失。](docs/showcase/v090/doc-chart.jpg)](docs/showcase/v090/doc-chart.jpg) |
| 可跨页搜索并按数值排序。这里按「变化 ms」降序排列。 | 选「探索表格 → 条形图 → 变化 ms」。索引多用 **62 − 40 = 22 ms**，解析节省 **120 − 90 = 30 ms**。 |

[打开示例 CSV](examples/content_tour/timing.csv) · [内容与表格指南](docs/GUIDE.md#内容导航与表格) · [查看图表](https://qinzi27.github.io/VibeDoc/#doc-chart) · [CLI 与 MCP](docs/GUIDE.md#cli-与-mcp)

## 一行导入为什么会形成循环？

[![架构预检示意图，订单与计价模块因一条新增导入形成循环。点击打开交互演示。](docs/showcase/project-map.png)](https://qinzi27.github.io/VibeDoc/#demo)

*上图根据内置预检示例绘制。点击图片可在浏览器中切换版本，对照依赖与源码。*

订单模块 `checkout/order.py` 已经从计价模块导入了 `total`。假设 AI 为了复用订单里的默认数量，在 `billing/prices.py` 开头加上一行。

```python
from checkout.order import DEFAULT_QUANTITY
```

这条导入让计价模块反过来依赖订单模块，形成 **订单 → 计价 → 订单** 的循环，也违反了示例中「计价不能导入订单」的规则。

在桌面版按 `⌘4` / `Ctrl+4` 打开「变更审查」，选择 **预检示例 → 候选稿 L1**，就能从预警定位到这行代码。示例只读，无需连接模型或创建提案。[查看示例源码](core/review_architecture.py#L191-L206) · [了解预检](docs/CHANGE_REVIEW.md)

## 在自己的项目中使用

按 `⌘O` / `Ctrl+O` 打开项目文件夹。查看项目架构无需提前给代码加标签。

| 想确认什么 | 从哪里开始 |
| --- | --- |
| 两个模块为什么相连？ | 按 `⌘6` / `Ctrl+6` 打开「项目架构」，点击连线查看文件对。拖动模块后，布局按项目路径保存在本机。 |
| AI 已经改了本地文件，影响到哪里？ | 在本地 Git 仓库打开「变更热力图」，对照 HEAD 与已保存文件，追踪最多两层 Python 调用方。 |
| 这次修改引入了哪些依赖？ | 在「架构对比」查看新增和移除的连线。切换到「演化时间轴」还可以对比两次提交。 |
| 只想撤回一部分改动？ | 在「Git 改动」选择要保留的修改组，预览还原结果。对支持的文件，可创建提案，经检查和人工批准后再应用。 |
| AI 动了标记为受保护的代码吗？ | 用 `@AI:LOCK` 标记保护区，在「变更审查」对照原稿和候选稿。[查看标签与审查演示](https://qinzi27.github.io/VibeDoc/classic.html) |

架构预检依据本地 Python、JavaScript 和 TypeScript 中可解析的静态导入，可能遗漏动态依赖。预警帮助你决定先看哪里，本身不会阻止写入。外部工具仍可直接修改文件。Git 对比不含未保存的草稿，也不能判定改动来自谁。

## 下载与启动

下载 [**v0.9.0**](https://github.com/Qinzi27/VibeDoc/releases/tag/v0.9.0)。桌面安装包内置 Python，Git 功能需另装 Git。[版本说明](docs/releases/0.9.0.md) · [SHA-256 校验文件](https://github.com/Qinzi27/VibeDoc/releases/download/v0.9.0/SHA256SUMS.txt)

| 平台 | 下载正式版 | 启动方式 |
| --- | --- | --- |
| macOS 13+ · Apple Silicon（M 系列） | [DMG](https://github.com/Qinzi27/VibeDoc/releases/download/v0.9.0/VibeDoc-0.9.0-macOS-arm64.dmg) · [ZIP](https://github.com/Qinzi27/VibeDoc/releases/download/v0.9.0/VibeDoc-0.9.0-macOS-arm64.zip) | 将 VibeDoc 拖入「应用程序」。当前版本未经 Apple 公证。 |
| macOS 13+ · Intel | [DMG](https://github.com/Qinzi27/VibeDoc/releases/download/v0.9.0/VibeDoc-0.9.0-macOS-x64.dmg) · [ZIP](https://github.com/Qinzi27/VibeDoc/releases/download/v0.9.0/VibeDoc-0.9.0-macOS-x64.zip) | 选择 Intel 版本，解压 ZIP 或打开 DMG。 |
| Windows 10 / 11 x64 | [安装版](https://github.com/Qinzi27/VibeDoc/releases/download/v0.9.0/VibeDoc-0.9.0-Windows-x64-setup.exe) · [便携版](https://github.com/Qinzi27/VibeDoc/releases/download/v0.9.0/VibeDoc-0.9.0-Windows-x64-portable.zip) | 运行安装程序，或完整解压便携包后打开 `VibeDoc.exe`。 |

从源码启动可在仓库根目录运行 `python3 app.py`。推荐 Python 3.12，CLI 与 MCP 示例从源码目录运行。[启动参数与更多示例](docs/GUIDE.md#快速启动) · [命令行审查](docs/REVIEW_CLI.md)

## 其他示例与贡献

- [Python 调用图](examples/review_showcase/README.md) 展示了折扣规则如何通过账单金额影响收据。
- [单细胞质控示例](examples/review_showcase/pbmc3k/README.md) 用 2,700 个细胞的公开指标，逐项核对两套筛选阈值让哪些细胞改变了去留。
- [提交反馈](https://github.com/Qinzi27/VibeDoc/issues/new/choose) 时，欢迎附上预期的依赖关系、实际结果和可公开的最小示例。请移除私有代码、密钥和个人路径。[贡献指南](CONTRIBUTING.md)

[项目简介与分享配图](docs/share/README.md)


由 [Zhenyu He (@Qinzi27)](https://github.com/Qinzi27) 创建与维护。软件采用 [GPL-3.0-only](LICENSE)。PBMC3K 示例的两份衍生数据表按 CC BY 4.0 提供，详见[数据来源与署名](examples/review_showcase/pbmc3k/README.md)。
