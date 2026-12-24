# VibeDoc

[English](README.en.md) · [免安装交互演示](https://qinzi27.github.io/VibeDoc/) · [下载正式版](https://github.com/Qinzi27/VibeDoc/releases/tag/v0.9.0) · [使用指南](docs/GUIDE.md) · [反馈问题](https://github.com/Qinzi27/VibeDoc/issues/new/choose)

**AI 改了一个函数，哪些地方会受影响？**

VibeDoc 是一款在本机运行的开源代码编辑器。打开项目，沿着架构图追踪模块和文件之间的依赖。审查改动时，可以从一行差异找到受影响的调用方，检查新增的循环依赖，再决定保留哪些改动。

[![架构预检示意图，订单与计价模块因一条新增导入形成循环。点击打开交互演示。](docs/showcase/project-map.png)](https://qinzi27.github.io/VibeDoc/)

*上图根据内置预检示例绘制。点击图片可在浏览器中切换版本，对照依赖与源码。*

## 一行导入为什么会形成循环？

订单模块 `checkout/order.py` 已经从计价模块导入了 `total`。假设 AI 为了复用订单里的默认数量，在 `billing/prices.py` 开头加上一行。

```python
from checkout.order import DEFAULT_QUANTITY
```

这条导入让计价模块反过来依赖订单模块，形成 **订单 → 计价 → 订单** 的循环，也违反了示例中「计价不能导入订单」的规则。

在桌面版按 `⌘4` / `Ctrl+4` 打开「变更审查」，选择 **预检示例 → 候选稿 L1**，就能从预警定位到这行代码。示例只读，无需连接模型或创建提案。[查看示例源码](core/review_architecture.py#L191-L206) · [了解预检](docs/CHANGE_REVIEW.md)

## 从长文档找到一行数据

**v0.9.0 新增**　按 `⌘1` / `Ctrl+1` 进入「架构渲染」，打开[耗时对比示例](examples/content_tour/README.md)。点击顶部的「表格」，就能在大纲里找到耗时对比。点表头摘要跳到表格，点行号查看原文。

选 **探索表格 → 条形图 → 变化 ms**。在这组模拟数据里，建立索引多用了 22 ms。点对应的条形会回到该行。试着在大纲筛选「未完成」，勾选一项，再按 `⌘S` / `Ctrl+S` 保存。

[打开示例 CSV](examples/content_tour/timing.csv) · [内容导航、任务与 CSV / TSV 图表](docs/GUIDE.md#内容导航与表格) · [命令行与 MCP 接入](docs/GUIDE.md#cli-与-mcp)

## 从 Git 提交追到具体改动

**v0.9.0 新增**　用 `⌘O` / `Ctrl+O` 打开本机仓库根目录，点侧栏 **Git**，或按 `⌘K` / `Ctrl+K` 搜索 `Git`。

- **分支图**里双圈标出合并提交。选一个父提交对比，或用**逐行追溯**查看 HEAD 中某行对应的提交和作者。
- 点 **改动对比 ↗ → 文档与表格**，按章节和段落读 Markdown，按行、列和单元格核对 CSV、TSV 与 Markdown 表格。
- **AI 修改记录**按任务对照审查提案、磁盘文件和 HEAD。匹配结果只说明文件内容是否相同。
- 在**版本控制**里暂存或取消暂存所选文件，检查全部暂存内容后提交。配置上游后可推送或快进拉取。

Git 写操作在面板中确认，macOS SwiftUI 版还会弹出原生确认窗口。若沿用旧版 macOS 开发启动器，请在源码根目录执行 `bash packaging/build_macos.sh --mode dev-launcher --shell swiftui`，然后重新打开 `VibeDoc.app`。

[查看 Git 工具的操作步骤与限制](docs/GUIDE.md#git-工具)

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
