# VibeDoc MCP Server（零依赖 stdio）· Zero-Dependency MCP Server

VibeDoc 提供纯 Python 3.9+ 标准库实现的 **Model Context Protocol (MCP)** stdio 服务（`vibedoc_mcp.py`），无需安装任何第三方依赖。连接后，Claude Code、Cursor、Codex、Windsurf、Antigravity 等外部 AI 编码 Agent 可以在改代码前直接查询项目架构边界、追踪上下游调用影响、执行内存态应用前架构前检，并把候选修改送入 VibeDoc「变更审查」等待人类批准。

VibeDoc ships a pure Python 3.9+ stdlib stdio **MCP** server (`vibedoc_mcp.py`) with zero third-party dependencies. External coding agents can query your project's static import graph, trace 2-hop impact, run in-memory architecture preflight, read `@AI:*` boundaries, and queue untrusted change proposals for human review in VibeDoc.

## 快速启动 · Quick Start

```sh
python3 /path/to/VibeDoc/vibedoc_mcp.py --workspace /path/to/your-project
# 或在 VibeDoc 仓库根目录 / Or from the VibeDoc repo root:
python3 -m vibedoc_mcp --workspace /path/to/your-project
```

可选参数 / Optional flags:
- `--workspace DIR`：本次会话锁定的工作区根目录（必填/默认当前目录）。Pins the workspace root; tools cannot read or propose outside this directory.
- `--rules FILE`：显式指定架构规则 JSON 文件，优先级高于 `<workspace>/.vibedoc/arch-rules.json` 与本机桌面规则。
- `--data-dir DIR`：覆盖审查数据存储目录（默认与 VibeDoc 桌面版共享同一套 Review Store）。

## 客户端配置示例 · Client Configuration

### Claude Code / Cursor / Antigravity (`mcpServers` JSON)

```json
{
  "mcpServers": {
    "vibedoc": {
      "command": "python3",
      "args": [
        "/ABSOLUTE/PATH/TO/VibeDoc/vibedoc_mcp.py",
        "--workspace",
        "/ABSOLUTE/PATH/TO/YOUR_PROJECT"
      ]
    }
  }
}
```

Windows 可将 `"command"` 设为 `"py"` 并在 `"args"` 最前增加 `"-3"`。

### Claude Code CLI

```sh
claude mcp add vibedoc -- python3 /ABSOLUTE/PATH/TO/VibeDoc/vibedoc_mcp.py --workspace "$(pwd)"
```

## 暴露的工具 · Available Tools

| 工具名 / Tool | 只读 / Read-Only | 用途 / Purpose |
| --- | :---: | --- |
| `vibedoc_project_map` | Yes | 返回模块依赖图、文件/模块循环依赖、高耦合模块及有效架构规则违例。 |
| `vibedoc_impact` | Yes | 追踪目标文件的 1 跳 / 2 跳导入方、受影响模块及 Python 1 跳 / 2 跳函数调用方（支持 `symbol` 过滤）。 |
| `vibedoc_preflight_arch` | Yes | 对候选文本执行内存态应用前架构前检（零磁盘写入），返回新增导入、新增/扩大循环、规则违例增量与耦合度变化。 |
| `vibedoc_read_boundaries` | Yes | 读取文件的 `@AI:LOCK` / `@AI:EDIT` / `@AI:CONSTRAINT` / `@AI:CONTEXT` / `@AI:SKIP` 行区间、`FORBID`/`FORBID_IMPORT` 规则及精确磁盘 `base_digest`。 |
| `vibedoc_propose_change` | Proposal Only | 以未验证外部提案（`verified_by_host=false`）提交候选稿至 `ReviewService` 并附带架构前检结果；**绝不直接改写工作区文件，绝不自动批准或应用**。 |

## 安全边界 · Security Guarantees

- **单工作区硬隔离**：所有路径均经过相对路径校验与符号链接逃逸拦截，无法访问 `--workspace` 之外的文件。
- **纯静态分析**：不导入、不执行目标项目代码；只读工具不向磁盘写入任何文件。
- **人类最终确认**：`vibedoc_propose_change` 始终走版本化未信任提案通道（校验精确 `base_digest`），所有写入与审批仍需在 VibeDoc 桌面端「变更审查」中由人工完成。
