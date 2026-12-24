# 本机提案审查 CLI · Local proposal review

从 VibeDoc 源码根目录运行 `python3 -m vibedoc_cli`。指定与桌面版相同的工作区，即可在「变更审查」中看到导入的修订、检查结果和决定。`--data-dir` 可指定单独的审查数据目录。Windows 可使用 `py -3`。

From the directory containing `vibedoc_cli.py`, use the same Python 3 runtime and workspace as the desktop app. The CLI and desktop read the same review store by default. If using `--data-dir`, supply the same data directory on subsequent calls.

## 第一个提案 · First proposal

以下示例从仓库根目录读取随附的账单示例，按磁盘原始字节计算基线，将修改后的折扣函数作为候选稿，通过标准输入送审。工作区中的源文件仍保留原值。请从输出的 `proposal_id` 复制提案编号。

The example below submits a change to the editable discount function in the bundled billing fixture. Copy `proposal_id` from the JSON output to inspect the same revision later. Each successful import creates a new proposal.

```sh
python3 - <<'PY' | python3 -m vibedoc_cli --workspace examples/review_showcase import -
import hashlib
import json
from pathlib import Path

path = Path('examples/review_showcase/billing_service.py')
base = path.read_bytes()
print(json.dumps({
    'protocol_version': 1,
    'target_path': path.name,
    'base_digest': hashlib.sha256(base).hexdigest(),
    'candidate_text': base.decode('utf-8').replace('subtotal * 0.15', 'subtotal * 0.18'),
    'title': 'Adjust VIP discount',
}))
PY
```

```sh
python3 -m vibedoc_cli --workspace examples/review_showcase read PROPOSAL_ID
python3 -m vibedoc_cli --workspace examples/review_showcase check PROPOSAL_ID
python3 -m vibedoc_cli --workspace examples/review_showcase export PROPOSAL_ID > review-report.json
```

| 命令 / Command | 行为 / Behavior |
| --- | --- |
| `import FILE` 或 `import -` | 从 UTF-8 JSON 文件或标准输入导入，保存候选快照并执行桌面版静态检查。Creates a proposal and runs the desktop static checks. |
| `read ID` | 读取当前修订、基线摘要、候选摘要、各项检查及阻断理由。Reads the current revision, digests, check results and gate reasons. |
| `check ID` | 用已保存的修订检查、当前磁盘基线、证据与授权重新计算门禁。Evaluates the live gate using existing checks, preserving any project-test results. |
| `export ID` | 将含 `report_version: 1` 的完整 JSON 写到标准输出，包括原稿、候选全文、策略、检查、证据、决定、写入回执和近期历史。Prints the full review, including source, candidate, policy, checks, evidence, decisions, receipts and recent history. |

`check` 退出码为 `0`（ALLOWED）、`1`（BLOCKED）或 `3`（NEEDS_REVIEW）。三个状态都会向标准输出写入 JSON。其他命令成功退出 `0`，包括成功导入一份被阻断的候选稿。调用或输入错误退出 `2`，错误信息写到标准错误。

`check` exits with `0` for an allowed gate, `1` for a blocked gate or `3` when a reviewer is needed. Other commands return `0` on successful import or retrieval. Invalid input or an operational error exits `2` and goes to stderr. Import and check leave project files untouched. Approval and managed apply are available in the desktop review view.

## 输入格式 · Proposal envelope v1

| 字段 / Field | 要求 / Requirement |
| --- | --- |
| `protocol_version` | 整数 `1` / Integer `1` |
| `target_path` | 工作区内现有文件的相对路径 / Workspace-relative path to an existing file |
| `base_digest` | 生成候选稿时所读原文件字节的 SHA-256，64 位小写十六进制，包含原 BOM 和换行 / Lowercase SHA-256 of the original file bytes, including BOM and line endings |
| `candidate_text` | 修改后完整文件内容，JSON 字符串 / Full proposed file as a JSON string |
| `source`, `title`, `reason` | 可选字符串。`source` 记录提供者自述的来源 / Optional strings. `source` is an unverified label |

版本化提案只接受表内字段。桌面导入接口 `POST /api/review/proposals/import` 也接受此对象。宿主从同一份磁盘快照核验摘要并建立修订。摘要不符时返回 `base_digest_mismatch`。导入后若磁盘文件再有变化，`check` 会给出当前冲突。上游应在读取原文件时记录哈希。

The versioned desktop import endpoint and CLI enforce the same envelope. Capture the base hash when you read the original file. The host rejects a stale hash before persisting a proposal. A valid import has an unverified source and goes through the current host policy. Project-test commands and approval claims are outside the input format.

## Codex 离线回放 · Offline Codex replay

让 Codex 在最终回复中输出上述 JSON 对象。保存其纯 JSON 回复即可用 `import FILE`。若保存的是本地 `codex exec --json` 单回合事件流，使用以下命令。

Ask Codex for the proposal envelope as plain JSON in its final response. Import that saved response with `import FILE`. For a saved, single-turn Codex JSONL event stream, run the following command.

```sh
python3 -m vibedoc_cli --workspace /path/to/project import --format codex-jsonl response.jsonl
```

回放从 `turn.started` 至 `turn.completed` 的最后一条已完成 `agent_message` 读取候选。失败回合和截断日志会被拒绝。工具调用和命令事件只作为记录，回放过程中不会调用模型、执行这些命令或写回目标文件。

Replay reads the last completed assistant message in a successful turn. Tool events stay inert. Recorded model output establishes candidate contents only. A replay does not establish that the model respected constraints while producing the response.

## 架构检查、影响分析与 CI 门禁 · Architecture Check, Impact & CI Gate

同一 CLI 还内置了无头架构分析命令，支持团队把规则提交到 Git 仓库的 `.vibedoc/arch-rules.json` 并在本地或 CI 中执行门禁（默认规则优先级：显式 `--rules` > `<workspace>/.vibedoc/arch-rules.json` > 本机桌面规则）。

The same CLI exposes headless architecture commands backed by the exact same static Python AST and JS/TS import (including `tsconfig.json` / `jsconfig.json` path alias) resolvers as the desktop Project Map.

```sh
# 1. 从本机桌面规则初始化团队可提交的 .vibedoc/arch-rules.json（或生成空白模板）
python3 -m vibedoc_cli --workspace . arch init-rules --from-local --severity block --fail-on-cycles

# 2. 检查静态依赖、循环与架构规则（支持 JSON 与 PR 友好 Markdown 输出）
python3 -m vibedoc_cli --workspace . arch check --fail-on-cycle --format markdown

# 3. 追踪指定文件或 Python 符号的 1 跳 / 2 跳上下游影响
python3 -m vibedoc_cli --workspace . impact core/project_map.py --symbol build_project_map

# 4. 对候选稿执行内存态应用前架构前检（零磁盘写入）
python3 -m vibedoc_cli --workspace . preflight billing/prices.py candidate.py --fail-on-new-cycle
```

### `.vibedoc/arch-rules.json` 格式

兼容桌面端 Rule Editor 导出的纯规则数组 `[...]`，也支持带 CI 策略选项的对象格式：

```json
{
  "version": 1,
  "fail_on_cycles": true,
  "fail_on_module_cycles": false,
  "coupling_threshold": 4,
  "rules": [
    {
      "kind": "deny",
      "from": "billing",
      "to": "checkout",
      "severity": "block",
      "reason": "Billing must stay independent of checkout"
    }
  ]
}
```

- `severity` 可选 `"warn"`（默认）或 `"block"`；存在任意 `"block"` 违例（或传入 `--fail-on-violation` / `--fail-on-cycle`）时，`arch check` 与 `preflight` 返回退出码 `1`，通过返回 `0`，规则文件损坏或输入非法返回 `2`。
- 若需接入 AI 编码 Agent（Claude Code / Cursor / Codex / Antigravity），请参见 [`docs/MCP_SERVER.md`](MCP_SERVER.md)。
