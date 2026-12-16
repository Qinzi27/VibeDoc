# VibeDoc · 项目介绍与配图

[中文在线演示](https://qinzi27.github.io/VibeDoc/) · [Interactive demo](https://qinzi27.github.io/VibeDoc/en/) · [桌面预览版 / Desktop preview](https://github.com/Qinzi27/VibeDoc/releases/tag/v0.9.0-preview.20) · [试用反馈 / Feedback](https://github.com/Qinzi27/VibeDoc/issues/new?template=feedback.yml)

## 一句话介绍

VibeDoc 是一款开源桌面代码编辑器。沿着项目架构图追踪依赖，从 Git 改动找到调用方，在应用 AI 候选代码前检查新增的循环依赖。

VibeDoc is an open-source desktop editor that maps project dependencies, traces Git changes to Python callers, and checks proposed edits for new import cycles.

## 一个适合现场演示的例子

订单需要计价函数，计价又想复用订单中的默认数量。**第二个模块从第一个模块取值时，依赖箭头指向了哪里？**

1. 打开[原稿](https://qinzi27.github.io/VibeDoc/#before)。点 `checkout` 看它从哪里导入 `total`。
2. 切到[候选稿](https://qinzi27.github.io/VibeDoc/#candidate)。点击红色反向连线，检查 `billing/prices.py` 的第 1 行。
3. 试试[一种改写思路](https://qinzi27.github.io/VibeDoc/#alternative)。如果默认数量由计价模块负责，常量和函数可以由同一模块提供。此处改写仅为解释依赖方向。
4. 在桌面预览版按 `⌘4` 或 `Ctrl+4`，选择「预检示例 → 候选稿 L1」，对照[实际示例](../../core/review_architecture.py#L177-L192)。按 `⌘6` 或 `Ctrl+6` 进入项目架构，查看自己项目的模块关系。

The [original](https://qinzi27.github.io/VibeDoc/en/#before) imports a pricing function into checkout. The [candidate](https://qinzi27.github.io/VibeDoc/en/#candidate) reaches back into checkout for a default quantity, creating an import cycle. Select either module or arrow to inspect the source. The [alternative](https://qinzi27.github.io/VibeDoc/en/#alternative) illustrates one possible ownership decision. In the desktop preview, open Review → Preflight demo → Candidate L1 to inspect the candidate.

## 配图 · Visuals

[中文横图](../showcase/project-map.png) · [English landscape](../showcase/project-map-en.png) · [旧版真实界面 / Earlier screenshots](https://qinzi27.github.io/VibeDoc/classic.html)

| 01 · 原始依赖 | 02 · 反向导入 | 03 · 改写思路 |
| --- | --- | --- |
| [![订单依赖计价](vibedoc-01.png)](vibedoc-01.png) | [![反向导入形成循环](vibedoc-02.png)](vibedoc-02.png) | [![把默认数量移入计价模块](vibedoc-03.png)](vibedoc-03.png) |

横图为 1600 × 840，竖图为 1080 × 1440。配图根据内置示例绘制，代码为节选。网页演示使用固定数据，桌面预检只给出静态分析提示，不能证明运行时一定报错。

The illustrations use excerpts from the built-in example. The web demo uses fixed data. Desktop preflight findings are advisory and do not establish that a program will fail at runtime.

**项目 / Project** · [Qinzi27/VibeDoc](https://github.com/Qinzi27/VibeDoc) · Zhenyu He · [GPL-3.0-only](../../LICENSE)
