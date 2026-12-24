---
title: AI Agent 协作研发手册与迭代路线图 (Multi-Type Markdown)
owner: VibeDoc Architecture Team
status: Active
tags: [vibe-coding, markdown-spec, roadmap, ai-protocol]
---

# AI Agent 协作研发手册 (.md 全要素渲染示例)

本示例展示 **VibeDoc** 对不同类型 Markdown 文档（YAML 元数据头、GitHub 语义提示框、任务清单、多维对齐表格、目录树及 `@AI:*` 协议块）的原生美化能力。支持 ==行内重点高亮==、*斜体强调*、~~废弃方案删除线~~ 以及 [VibeDoc 本地服务](http://127.0.0.1:8765) 链接。

> [!IMPORTANT] 核心设计原则
> 打开文档即是 100% 纯文本，不引入任何私有二进制格式；所有可视化卡片与流程图均由渲染器实时无损生成。

---

## 1. 阶段演进任务清单 (Task Checklist)

- [x] 完成 `.txt` 纯文本抬头横幅与 `@AI:*` 五类语义块解析
- [x] 完成 `.md` 多类型文档美化（Frontmatter、提示框、任务列表、分割线）
  - [x] 支持 `---` 渐变细分割线与目录树高亮
  - [x] 过滤代码块内部的 `#` 注释，避免误判为章节目录
- [x] 接入 `.py` 与 `.js` 模块头文件卡片及函数依赖流程图
- [x] 接入 `.json` / `.ts` / `.csv` 专属渲染器
- [ ] [体验内容导航与条形图](content_tour/README.md)，核对增加耗时的步骤

> [!TIP] 交互小贴士
> 点击「大纲 → 内容」中的章节或 `@AI:*` 节点定位正文。点击行号查看源码。切到「流程节点」可沿原有关系阅读。

---

## 2. 多语言渲染矩阵对照表

| 文档类型 | 后缀名 | 顶部头文件卡片 | 核心增强特性 | 状态 |
| :--- | :---: | :---: | :--- | ---: |
| 纯文本蓝图 | `.txt` | `📄 HEADER` | `====` 横幅卡片、键值胶囊与段落无损保留 | **已上线** |
| 架构与规范文档 | `.md` / `.mdc` | `🗂️ META` | YAML 属性卡、`[!NOTE]` 提示框、任务清单、目录树 | **已上线** |
| Python 模块 | `.py` | `🐍 HEADER` | Docstring 提取、`import` 依赖胶囊、语法高亮 | **已上线** |
| JavaScript 模块 | `.js` / `.mjs` | `⚡ HEADER` | JSDoc 提取、ESM `import` 依赖胶囊、箭头函数识别 | **已上线** |

---

## 3. 内嵌架构边界声明

# @AI:CONSTRAINT
# 所有新增 Markdown 渲染规则必须保持纯文本 100% 可逆，严禁在保存时向原文档写入 HTML 标签。

> [!WARNING] 修改安全提醒
> 遇到 `@AI:LOCK` 保护的代码块时，请先查看函数名与作用注释，确认修改范围。
