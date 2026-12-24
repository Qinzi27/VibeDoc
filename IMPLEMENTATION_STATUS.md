# Implementation Status

> 持续维护的实现状态与验证清单，记录当前版本基线、已完成里程碑、实际执行的验证结果及明确标注的未验证项。

---

## 1. Current Baseline & Environment

- **Version**: `0.9.0`（与 `VERSION`、`core/platform_utils.py`、`VibeDoc.app/Contents/Info.plist`、`windows/VibeDocLauncher/VibeDocLauncher.csproj` 保持一致）。
- **Runtime Policy**: 纯 Python 3.9+ 标准库，零第三方 Python 运行时依赖；原生桌面壳支持 macOS（SwiftUI + WKWebView / ObjC 回退）与 Windows（WebView2）。
- **Verified Environment**: macOS (`darwin`), Python `3.9.6`, Apple Swift `6.4.2`, Apple JavaScriptCore (`jsc`).

---

## 2. Delivered Milestones

### Core Governance & Unified Change Review (`v0.6.0` – `v0.8.0`)
- **Unified Change Review & Managed Apply**: [`core/review_store.py`](core/review_store.py)、[`core/content_adapters.py`](core/content_adapters.py)、[`core/review_service.py`](core/review_service.py)、[`core/qc_preview.py`](core/qc_preview.py) — 完整覆盖 A01–A28 验收矩阵（严格 UTF-8/BOM/CRLF 无损写回、Python `tokenize`+`ast` 标签自改防线、严格 JSON 重复键拒绝、原子替换与幂等重放、未保存人工草稿 `409 Conflict` 保护）。
- **Native macOS SwiftUI Shell**: [`macos/VibeDocSwiftUI/`](macos/VibeDocSwiftUI/)（`VibeDocApp.swift`, `AppState.swift`, `BackendManager.swift`, `WebViewContainer.swift`, `SettingsView.swift`）+ `packaging/build_macos.sh --shell swiftui|objc`，实现原生标题栏、菜单栏与双向 WebView 桥接（`window.VibeNativeShellBridge`）。
- **Multi-Agent `@AI:*` Protocol Importer**: [`core/protocol_import.py`](core/protocol_import.py)、[`ui/protocol-import.js`](ui/protocol-import.js) — 支持 7 类主流 Agent 规范文件一键幂等导入与预览。
- **Security & Error Hardening**: 全局 HTTP 异常捕获返回 JSON `500`、20 MB 请求体上限 (`413`)、`/api/document/save` 默认 `allow_create=False`、外部提案不信任客户端伪造来源（`verified_by_host=False`）、HTTPS-only 字体 URL 与主题导入确认弹窗。

### Project Map, Architecture Health & Pre-Apply Preflight (`v0.9.0-preview.20`)
- **Project Map & Git Change Heatmap**: [`core/project_map.py`](core/project_map.py)、[`core/git_snapshot.py`](core/git_snapshot.py)、[`core/git_impact.py`](core/git_impact.py)、[`core/git_changes.py`](core/git_changes.py) 及 `ui/map-*.{js,css}` — 第 6 视图「项目地图 / Project Map」（`⌘6`），支持模块依赖图、循环依赖检测、高耦合分析、Git 变更热力与历史架构趋势对比。
- **Project Import Rules & Pre-Apply Preflight**: [`core/map_rules.py`](core/map_rules.py)、[`core/review_architecture.py`](core/review_architecture.py)、[`ui/map-rules.js`](ui/map-rules.js)、[`ui/review-architecture.js`](ui/review-architecture.js) — 在三视图（Live / Proposed / Git）中保持一致的静态导入边界校验与应用前架构差异预览。

### Agent Ecosystem Integration, Team CI Gate & Static Index Upgrades (Current Iteration)
- **Zero-Dependency Stdio MCP Server**: [`core/arch_engine.py`](core/arch_engine.py)、[`core/mcp_server.py`](core/mcp_server.py)、[`vibedoc_mcp.py`](vibedoc_mcp.py)、[`docs/MCP_SERVER.md`](docs/MCP_SERVER.md) — 面向 Claude Code / Cursor / Codex / Antigravity 暴露 5 个工作区严格隔离工具：`vibedoc_project_map`、`vibedoc_impact`、`vibedoc_preflight_arch`、`vibedoc_read_boundaries`、`vibedoc_propose_change`（仅入审查队列，绝不直接写盘或自动批准）。
- **Repo-Shareable `.vibedoc/arch-rules.json` & CLI Gates**: 扩展 [`vibedoc_cli.py`](vibedoc_cli.py) 与 [`docs/REVIEW_CLI.md`](docs/REVIEW_CLI.md)，新增 `arch check`（支持 JSON/Markdown 输出、`"warn"|"block"` 严重级与退出码门禁）、`arch init-rules`、`impact` 与 `preflight` 子命令；保持本机桌面规则存储 [`core/map_rules.py`](core/map_rules.py) v1 契约 100% 向后兼容。
- **JS/TS `tsconfig.json` / `jsconfig.json` Path Aliases**: 升级 [`core/workspace_collab.py`](core/workspace_collab.py) 与 [`core/review_architecture.py`](core/review_architecture.py)，支持 JSONC 注释/尾逗号、`compilerOptions.baseUrl` 与 `compilerOptions.paths`（如 `@/*`），在 Live / Proposed / Git 三视图严格一致且防路径逃逸。
- **Incremental Live Project Map Parse Cache**: 在 [`core/project_map.py`](core/project_map.py) 新增线程安全有界 LRU 解析缓存（按 `(path, sha256(bytes), modules_sig)` 索引），单文件编辑仅重解析变更文件，不破坏 Git 快照与提案对比的确定性计数契约。
- **Desktop-Shell Stdin-Secret Human Confirmation Channel (Item 4 Option 3)**: 在 [`app.py`](app.py) 新增 `--confirm-secret-stdin` 密钥守卫（覆盖 `decision`、`apply`、`authorizations`、`revoke` 与 `/api/lab/apply` `confirmed=true`，缺密钥返回 `403 human_confirmation_required` 且零历史写入，验签通过记为 `human_ui`）；在 [`macos/VibeDocSwiftUI/BackendManager.swift`](macos/VibeDocSwiftUI/BackendManager.swift) + [`WebViewContainer.swift`](macos/VibeDocSwiftUI/WebViewContainer.swift) 实现 256-bit 随机密钥 stdin 下发、防伪原生 `NSAlert` 弹窗与 `URLSession` 签名直连；在 [`ui/desktop-ux.js`](ui/desktop-ux.js)、[`ui/review.js`](ui/review.js)、[`ui/lab.js`](ui/lab.js) 接入跨端 `VibeNativeShellBridge.confirmedPost`，并同步更新 [`windows/WINUI3_HANDOFF.md`](windows/WINUI3_HANDOFF.md) 至 `v0.9.0-preview.20`（含 6 视图与 5.5 节原生确认契约）。

---

## 3. Verification Status

### Git 工具 · Git tools

- [分支图与逐行追溯](ui/git-history-view.js)从本机读取提交关系和 HEAD 行归属。对比父版本时，时间轴会跨页查找所选提交并核对 HEAD。
- [文档和表格对比](ui/git-content-diff.js)以同一份 Git 差异为依据，按 Markdown 章节、段落或表格行列定位内容变化。
- [版本控制](core/git_operations.py)支持按文件暂存、取消暂存、提交整个暂存区、快进拉取及非强制推送。写入前复核工作区和快照，启用桌面确认密钥的后端还要验证原生确认。
- [AI 修改记录](core/git_tasks.py)对照提案当前修订、磁盘和 HEAD，保留未经验证的来源标记。详见[使用说明](docs/GUIDE.md#git-工具)。

### 内容导航与表格 · Contents and tables

2026-12-24 工作树验证。正式版 `0.9.0` 包含以下功能。

- [内容索引](ui/content-index.js)与[大纲](ui/content-nav.js)按源码行号关联章节、任务、表格、代码示例、符号和 AI 区块。Markdown 勾选与源码编辑共用草稿和保存冲突检查。
- [表格探索](ui/table-explorer.js)为 Markdown、CSV、TSV 提供跨页搜索、排序和正负值条形图。演示见[耗时对比](examples/content_tour/README.md)，使用步骤见[中英文指南](docs/GUIDE.md#内容导航与表格)。

| 检查项 | 命令 / 方式 | 状态 | 环境 |
| :--- | :--- | :--- | :--- |
| 全量测试（76 个测试文件） | `python3 -m unittest discover -s tests`，本机监听受限时由测试工具使用 socketpair | **657 / 657 通过** | macOS, Python 3.9.6 |
| 公开文件集（75 个测试文件） | 排除个人实验和本地状态，在独立目录运行相同的测试套件 | **642 通过，1 跳过**。缺少仅本机存在的待办记录 | macOS |
| Git 工具交互 | 临时仓库、临时上游、本地 HTTP 请求、DOM 交互和桌面确认通道测试 | **通过**。在 Mac 窗口实测分支图、逐行追溯、版本控制和 AI 记录，写操作使用临时仓库。未点击真实系统确认弹窗 | macOS |
| 前端语法检查 | Apple `jsc` 与 `node --check` | **47 / 47 个脚本通过** | JavaScriptCore、Node |
| 打包与热重载清单 | 核对 `packaging/app-files.txt`、`BackendManager.swift`、`VibeDocLauncher.m` | **149 个文件均存在，前端资源已登记** | macOS |
| 编辑器与表格 | 原生窗口操作和独立测试 | Mac 窗口已验证大纲筛选、定位、探索与返回原表、源码跳转。勾选、条形图和 TSV 由自动测试覆盖 | macOS |
| 桌面启动器源码 | `swiftc -typecheck`、`clang -fsyntax-only` | **通过**，独立安装包由 GitHub Actions 构建 | macOS |
| macOS SwiftUI 开发启动器的通用二进制与临时签名校验 | `./packaging/build_macos.sh --mode dev-launcher --shell swiftui` + `lipo` + `codesign --verify --deep --strict` | **已通过**（`arm64` + `x86_64`，ad-hoc 签名有效，v0.9.0）。未在 Intel Mac 运行 | macOS, Swift 6.4.2 |
| Windows WinForms / WebView2 运行时与打包 | GitHub Actions 的 Windows 构建任务 | [查看构建与测试记录](https://github.com/Qinzi27/VibeDoc/actions/workflows/build-release.yml)，WinUI 3 预览版另行发布 | Windows x64 |
| Apple 公证（Notarization）与原生确认弹窗实测 | **未运行** | 需正式 Developer ID 证书与交互式桌面点击验证原生 `NSAlert` 弹窗 | 未验证 |

---

## 4. Known Boundaries & Next Steps

1. **Windows WinUI 3 预览壳实现与实测**：在 Windows 机器上依据 [`windows/WINUI3_HANDOFF.md`](windows/WINUI3_HANDOFF.md) 构建 `windows/VibeDocWinUI3/`（6 视图 + 5.5 节原生 `ContentDialog` 确认通道），并实测 `packaging/build_windows.ps1`。
2. **macOS 桌面端手工冒烟与正式签名公证**：打开重编后的 `VibeDoc.app` 走查变更审查「批准 / 写入」原生 `NSAlert` 弹窗与 `human_ui` 审计记录，发布前配置 Apple Developer ID 签名公证。
3. **跨平台同步验证**　在 Windows 端验证 Git 工具的凭据交互、文件路径和快进拉取。
