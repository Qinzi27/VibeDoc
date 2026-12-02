# VibeDoc · 面向中间态 Vibe Coding 的极简 TXT/MD 架构渲染编辑器

## 作者与许可 · Author and license

Created and maintained by **Zhenyu He (@Qinzi27)**. Copyright © 2026 Zhenyu He.

VibeDoc（含 v0.5.0）按 GNU 通用公共许可证第 3 版发布。商业使用可按 GPL 条款进行。如需其他许可条款，请联系作者。

VibeDoc, including v0.5.0, is licensed under the GNU General Public License, version 3 only (`GPL-3.0-only`). For alternative commercial licensing of code controlled by the author, contact the maintainer. [License](LICENSE) · [Licensing inquiries](https://github.com/Qinzi27/VibeDoc/issues/new)

[下载 macOS 通用版 · Download for macOS](https://github.com/Qinzi27/VibeDoc/releases/latest)

打开就是文字，不丢失任何信息。以 `.txt` 与 `.md` 为第一阶段核心载体，提供**流程图目录（Flowchart Directory）**与**`@AI:*` 语义方块渲染器（Block Renderer）**，并在底层内置软/硬双层协议验证。

---

## 一、 快速启动

无需安装任何重型框架或第三方依赖（基于 Python 3 标准库即可运行）：

```bash
# 1. 启动极简桌面客户端窗口（面向发布的纯净版：仅含渲染器、流程图目录与纯文本编辑）
python3 app.py

# 2. 独立运行外部实验：@AI:* 五类标签遵守度与可迁移性测试实验室
python3 experiments/protocol_lab/run_lab.py
```

---

## 二、 核心标签协议 (`@AI:*`)

| 标签 | 含义 | AI 行为 | 编辑器渲染方式 |
| :--- | :--- | :--- | :--- |
| `@AI:LOCK` | 保护区域 | 不允许修改 | **折叠内部实现**：仅渲染函数名（如 `def load_model():`）与作用注释，点击方块可弹窗查看或临时解锁修改 |
| `@AI:EDIT` | 修改目标 | 优先检查并修改 | **焦点展开**：高亮显示待修改区域，点击方块进入窗口化修改 |
| `@AI:SKIP` | 无关注释 | 可以忽略其内容 | **弱化收起**：发往 AI 上下文时自动物理剥离，零 Token 消耗与干扰 |
| `@AI:CONSTRAINT` | 关键约束 | 必须阅读并遵守 | **规则卡片**：置顶注入 System 约束，并在后置校验中拦截违禁依赖 |
| `@AI:CONTEXT` | 背景说明 | 需要时阅读 | **背景卡片**：展示模块上下文说明 |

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
