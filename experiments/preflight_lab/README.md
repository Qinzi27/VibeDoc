# VibeDoc 可迁移约束校验试作

本试作把“准备约束 → 宿主分发上下文 → 校验单块候选 → 显式应用”连成一个不依赖 MCP 的闭环。只使用 Python 3.9 及以上版本的标准库，不需安装依赖。

当前只处理具有**显式区块 ID 和结束标记的 UTF-8 Python 文件**。它不会调用真实模型，除非你显式提供自己的接入命令。现有桌面编辑器的保存入口尚未接入本试作。

## 先运行离线演示

在仓库根目录运行：

```sh
# 在临时副本中演示，不修改仓库样本 / Demonstrate on temporary copies without modifying the repository fixture.
python3 -m experiments.preflight_lab demo
```

输出为 JSON，`mode=offline_demo`、`real_model_used=false`。五个独立场景分别验证：合法修改通过并写入、漏掉约束上下文被拒绝、文件版本过期被拒绝、LOCK 目标被拒绝、候选追加目标外顶层语句被拒绝。演示只写自动清理的临时目录；每个拒绝场景同时核对磁盘内容没有被校验器改变。

这些是确定性适配器测试，**尚未验证真实弱模型的成功率、上下文节省或推理质量收益**。

自动化测试还覆盖回执篡改、版本冲突、协议伪装、语法错误、文件字节保持与写入故障：

```sh
# 从仓库根目录运行隔离测试 / Run isolated tests from the repository root.
python3 -B -m unittest discover -s tests -v
```

## 显式区块与规则

样本位于 [`example.py`](example.py)。开始标记为 `# @AI:TAG id`，结束标记单独写为 `# @AI:END`。每个 `EDIT` / `LOCK` 区块包含一个完整的顶层函数，其他标签的区块只包含注释与空行。区块标识区分大小写。

```python
# 文件级规则与可编辑函数；两个区块都显式结束。
# A file-level rule and an editable function; both blocks end explicitly.
# @AI:CONSTRAINT deps
# FORBID_IMPORT: requests, torch
# @AI:END

# @AI:EDIT score
def score(values):
    """计算非空数值列表的得分；calculate a score for a nonempty numeric list."""
    return sum(values)
# @AI:END
```

试作根据 Python 注释 token 与 AST 校验实际源码位置、完整函数边界和导入语句。字符串中的伪标签不是权限声明。这套源码事实检查与桌面界面现有的启发式分块渲染分开，不能把渲染结果直接当作已验证权限。

第一条可机械检查的规则是 `FORBID_IMPORT`，覆盖绝对 `import` 与 `from ... import ...`，包括子模块和别名。存在这类规则时，无法解析的相对导入、可能包含禁用子模块的星号导入会被保守拒绝。自然语言约束及不支持的规则会被显式报告并阻止自动应用，**不会被静默判定为合规**。导入检查不构成 Python 沙盒，不能阻止任意动态加载或其他代码副作用。

## 预览、离线回放与应用

以下命令复制演示文件到临时工作区，生成一个修改“总和”为“平均值”的离线候选，再校验它：

```sh
# 准备临时工作区；所有演示写入都在这里。
# Prepare a temporary workspace; all demonstration writes stay here.
demo_dir="$(mktemp -d)"
cp experiments/preflight_lab/example.py "$demo_dir/example.py"

# 预览约束包与宿主消息，不授予写权限。
# Preview the context package and host messages without granting write permission.
python3 -m experiments.preflight_lab prepare \
  --workspace "$demo_dir" --file example.py --block score \
  --task '将非空列表的得分改为平均值 / Change the score of a nonempty list to its average.' \
  > "$demo_dir/context.json"

# 从快照构造离线候选；这不是一次模型调用。
# Build an offline proposal from the snapshot; this is not a model call.
python3 - "$demo_dir" <<'PY'
import json
import sys
from pathlib import Path

# 仅使用预览文件中的目标正文和精确版本。
# Use only the target source and exact revision from the preview file.
root = Path(sys.argv[1])
package = json.loads((root / "context.json").read_text(encoding="utf-8"))["package"]
proposal = {
    "block_id": package["target"]["id"],
    "revision": package["document"]["revision"],
    "replacement": package["target"]["source"].replace(
        "return sum(values)", "return sum(values) / len(values)"
    ),
}
(root / "proposal.json").write_text(json.dumps(proposal, ensure_ascii=False), encoding="utf-8")
PY

# 默认只检查并输出差异，不写文件。
# By default, validate and print the diff without writing the file.
python3 -m experiments.preflight_lab run \
  --workspace "$demo_dir" --file example.py --block score \
  --response-file "$demo_dir/proposal.json"

# 显式请求应用；仍需重新通过版本和规则检查。
# Explicitly request application; revision and rule checks must still pass again.
python3 -m experiments.preflight_lab run \
  --workspace "$demo_dir" --file example.py --block score \
  --apply --response-file "$demo_dir/proposal.json"
```

候选 JSON 只能包含 `block_id`、`revision` 和 `replacement`。`replacement` 是整个目标函数区块的替换正文，不包含 `@AI` 边界标记。不能通过候选添加 `read=true`、“已阅读”等字段来取得授权。

`prepare` 输出只是预览，不能作为跨进程写入凭证。每次 `run` 都在本进程重新准备任务并分发消息；`--response-file` 明确标记为 `offline_response_replay`，它只证明宿主适配器收到消息，不能证明离线候选曾根据消息生成。校验成功的退出码为 `0`，拒绝或运行错误为 `1`，命令行参数错误为 `2`。

## 接入自己的 Agent

也可用 `--agent-command` 指定接入程序。它必须放在命令末尾；所有后续参数都属于该程序：

```sh
# 仅为接入格式；请把路径替换为你自己的适配器程序。
# Integration format only; replace the path with your own adapter program.
python3 -m experiments.preflight_lab run \
  --workspace "$demo_dir" --file example.py --block score \
  --timeout 60 \
  --agent-command python3 /absolute/path/to/your_adapter.py
```

宿主把 `{"messages": [...]}` JSON 写入接入程序的标准输入，要求其标准输出只返回上述三个字段组成的 JSON 候选；运行日志应发到标准错误。默认超时 60 秒；默认不应用结果，应用必须显式加 `--apply`，并放在 `--agent-command` 前。接入程序失败时，CLI 只报告退出码，不转发可能包含凭据的日志。

程序通过参数数组启动，不使用 shell，不会查找或读取 API 密钥。**外部程序仍继承当前用户的执行权限和环境**，可以自行访问文件；本试作并未隔离它。标准输入送达只证明接入程序收到了输入，不能证明它把内容发给模型，更不能证明模型理解了规则。

## 当前保证与边界

- 任务记录和分发证据只存在于当前可信宿主进程中；外部候选不能自行生成有效任务记录。证据等级仅为 `adapter_received`。
- 文件版本与目标绑定；文件变化后旧候选不能继续应用。合法候选也需再次通过约束与目标边界检查。
- 写入结果与清理结果分别报告：`applied=true` 表示已经落盘，即使同时有 `cleanup_warnings`。清理失败可能留下临时文件或合作锁；需检查后清理，不能据此认为修改被撤销。
- 只保护经过本试作 `apply()` 的写入入口。普通文件工具、桌面保存、外部命令、同权限进程仍可绕过；它不是强制执行沙盒。
- Python 语法和目标结构检查不证明程序业务语义正确，测试、运行审查和更复杂的规则仍需另外提供。
- MCP 可作为后续适配插件调用同一核心；不需要为了使用校验器先部署 MCP 服务。

迁移到其他 Agent 时，主要工作是让其宿主在模型调用前接受准备好的消息，并把候选交给校验器。在所有实际写入通道都受到约束之前，应保持上述入口范围的表述。
