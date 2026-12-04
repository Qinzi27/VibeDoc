# VibeDoc

把带注释的源码读成架构卡片，沿函数调用找到实现，再检查 AI 的候选改动是否碰到了受保护区域。VibeDoc 在本机运行，编辑结果写回原来的文本文件。

Read annotated source as blocks, follow function calls, and review proposed edits against protected code.

[打开交互演示 · Product tour](https://qinzi27.github.io/VibeDoc/) · [下载 Windows / macOS 桌面版 · Downloads](https://github.com/Qinzi27/VibeDoc/releases/latest)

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

**macOS 12+**　Apple Silicon（M 系列）选择 `macOS-arm64.dmg`，Intel Mac 选择 `macOS-x64.dmg`。打开磁盘映像，把 VibeDoc 拖到「应用程序」。两个版本均内置 Python，采用 ad-hoc 签名，未经 Apple 公证。

**Windows 10 / 11 x64**　选择 `Windows-x64-setup.exe` 安装。也可以下载 `Windows-x64-portable.zip`，完整解压后双击 `VibeDoc.exe`。两种方式均内置 Python。

**English**　Download the DMG for your Mac processor, or the x64 installer or portable ZIP for Windows. All desktop packages include Python.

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

### 统一变更审查与确定性 QC 参数预览（Unified Change Review）

在顶栏切换到 **变更审查**（`⌘4` / `Ctrl+4`），可离线审阅 Python 源码或 JSON 参数的候选修改，查看逐项检查、决定和写回记录。选择「新建提案 → 公开数据与内置示例 → PBMC3K → 审查 QC 阈值」，可查看哪些细胞因阈值变化而新保留或新排除，并导出带 barcode、指标值和原因的清单。[审查说明](docs/CHANGE_REVIEW.md)

The PBMC3K example compares QC decisions on 2,700 barcodes with an independent R reference. The six-row synthetic example also demonstrates how two filters can keep equal numbers of cells while selecting different cells. [Example guide](examples/review_showcase/README.md)

### 可迁移约束校验试作

[`experiments/preflight_lab`](experiments/preflight_lab/README.md) 实现了不依赖 MCP 的“准备约束 → 宿主分发 → 校验候选 → 显式写入”。第一版处理带显式 ID 与 `@AI:END` 的 Python 函数块，核对完整上下文、精确文件版本、单块修改范围、函数签名和静态导入规则。MCP 后续可作为接入插件。

演示使用临时副本与确定性适配器，没有调用真实模型，也没有证明弱模型效果提升。送达证据只到受信接入程序；普通文件写入仍可绕过该试作。完整接入步骤与边界见实验说明。

---

## 三、 极简目录结构与开放扩展接口

```text
agitated-tesla/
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
