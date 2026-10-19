"""预览、校验或显式应用单块建议；preview, validate, or explicitly apply one-block proposals."""

import argparse
import json
import math
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from .gate import ConstraintGate, GateError


def _print_json(value: Any) -> None:
    """输出可读的 Unicode JSON；print readable Unicode JSON."""
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _add_target_arguments(parser: argparse.ArgumentParser) -> None:
    """为预览与运行添加相同目标参数；add shared target arguments for preview and run."""
    parser.add_argument("--workspace", required=True, help="工作区根目录 / workspace root")
    parser.add_argument("--file", required=True, help="工作区内的 .py 路径 / .py path inside workspace")
    parser.add_argument("--block", required=True, help="显式区块 ID / explicit block ID")
    parser.add_argument("--task", default="", help="本次修改要求 / requested change")


def _build_parser() -> argparse.ArgumentParser:
    """构造无需安装的命令行入口；build a command-line entry point requiring no installation."""
    parser = argparse.ArgumentParser(
        description="VibeDoc 约束校验试作 / VibeDoc constraint-gate prototype"
    )
    commands = parser.add_subparsers(dest="operation", required=True)
    preview = commands.add_parser("prepare", help="仅预览约束包 / preview the context package only")
    _add_target_arguments(preview)
    run = commands.add_parser("run", help="运行适配器并校验建议 / run an adapter and validate its proposal")
    _add_target_arguments(run)
    run.add_argument("--apply", action="store_true", help="校验通过后写入 / write only after successful validation")
    run.add_argument("--timeout", type=float, default=60.0, help="外部命令超时秒数 / external-command timeout in seconds")
    adapters = run.add_mutually_exclusive_group(required=True)
    adapters.add_argument("--response-file", help="离线候选 JSON 路径 / offline proposal JSON path")
    adapters.add_argument(
        "--agent-command",
        nargs=argparse.REMAINDER,
        help="显式指定接入命令；必须放最后 / explicit adapter command; place this option last",
    )
    commands.add_parser("demo", help="在临时目录运行离线演示 / run the offline demo in a temporary directory")
    return parser


def _make_adapter(args: argparse.Namespace) -> Callable[[List[Dict[str, str]]], Any]:
    """读取离线候选或通过标准输入调用命令；read an offline proposal or invoke a command through stdin."""
    if args.response_file:
        # 离线候选仅用于回放，不代表模型使用过上下文。
        # An offline proposal is a replay and does not establish model use of context.
        proposal = json.loads(Path(args.response_file).read_text(encoding="utf-8"))

        def replay(messages: List[Dict[str, str]]) -> Any:
            """返回预先提供的候选；return the previously supplied proposal."""
            return proposal

        return replay

    if not args.agent_command:
        raise ValueError("--agent-command 需要实际命令 / --agent-command requires a command")
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        raise ValueError("超时必须是有限正数 / timeout must be a finite positive number")

    def external(messages: List[Dict[str, str]]) -> Any:
        """将消息交给显式接入程序并读取 JSON；send messages to the explicit adapter and read JSON."""
        # 不启用 shell，也不扫描或读取凭据；外部程序仍拥有当前用户的权限。
        # Do not enable a shell or scan/read credentials; the external program retains the user's permissions.
        try:
            completed = subprocess.run(
                args.agent_command,
                input=json.dumps({"messages": messages}, ensure_ascii=False),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=args.timeout,
                cwd=str(Path(args.workspace).resolve()),
                check=True,
            )
        except subprocess.TimeoutExpired as error:
            raise GateError("adapter_timeout", "接入命令超时 / Adapter command timed out") from error
        except subprocess.CalledProcessError as error:
            # 不转发外部程序输出，避免错误日志泄露凭据。
            # Do not forward external output, preventing credentials in error logs from being disclosed.
            raise GateError(
                "adapter_process_failed",
                "接入命令失败，退出码 {} / Adapter command failed with exit code {}".format(error.returncode, error.returncode),
            ) from error
        try:
            return json.loads(completed.stdout)
        except json.JSONDecodeError as error:
            raise GateError("invalid_adapter_json", "接入程序未返回有效 JSON / Adapter did not return valid JSON") from error

    return external


def main(argv: Optional[Sequence[str]] = None) -> int:
    """执行命令并为拒绝结果返回非零状态；execute a command and return a nonzero status on rejection."""
    args = _build_parser().parse_args(argv)
    try:
        if args.operation == "demo":
            from .demo import run_demo

            report = run_demo()
            _print_json(report)
            return 0 if report["all_passed"] else 1

        gate = ConstraintGate(Path(args.workspace))
        package = gate.prepare(args.file, args.block, args.task)
        if args.operation == "prepare":
            _print_json({
                "mode": "preview",
                "write_authorized": False,
                "package": package,
                "messages": gate.messages(package["task_id"]),
            })
            return 0

        envelope = gate.dispatch(package["task_id"], _make_adapter(args))
        report = gate.apply(envelope) if args.apply else gate.validate(envelope)
        report = dict(report)
        report["mode"] = "offline_response_replay" if args.response_file else "external_adapter"
        report["apply_requested"] = args.apply
        _print_json(report)
        return 0 if report["ok"] else 1
    except GateError as error:
        _print_json({"ok": False, "violations": [{"code": error.code, "message": str(error)}]})
    except (OSError, ValueError) as error:
        _print_json({"ok": False, "error": str(error)})
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
