"""Offline proposal review using the same service and store as the VibeDoc desktop app."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from core import arch_engine, map_layout, map_rules
from core.content_adapters import parse_json_strict
from core.platform_utils import configure_stdio_utf8
from core.review_service import ReviewError, ReviewService


def _json_object(raw: str) -> Dict[str, Any]:
    parsed = parse_json_strict(raw)
    if not parsed["ok"]:
        raise ReviewError(parsed["error_code"], parsed["error"])
    if not isinstance(parsed["data"], dict):
        raise ReviewError("invalid_import", "Expected a JSON object / 需要 JSON 对象")
    return parsed["data"]


def _codex_final_message(raw: str) -> str:
    """Extract only the final assistant message from a saved single-turn Codex JSONL stream."""
    started = False
    completed = False
    message = None
    for line in raw.split("\n"):
        if not line.strip():
            continue
        event = _json_object(line)
        kind = event.get("type")
        if completed or kind in ("turn.failed", "error"):
            raise ReviewError("invalid_replay", "Expected one successful turn / 需要单次成功的回合")
        if kind == "turn.started":
            if started:
                raise ReviewError("invalid_replay", "Multiple turns / 包含多个回合")
            started = True
        elif started and kind == "item.completed":
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") == "agent_message":
                message = item.get("text")
        elif kind == "turn.completed":
            completed = started
            if not completed:
                raise ReviewError("invalid_replay", "Missing turn start / 缺少回合起点")
    if not completed or not isinstance(message, str):
        raise ReviewError("invalid_replay", "Missing completed turn or final message / 缺少完整回合或最终回复")
    return message


def _load_proposal(filename: str, input_format: str) -> Dict[str, Any]:
    raw = sys.stdin.buffer.read() if filename == "-" else Path(filename).read_bytes()
    message = raw.decode("utf-8-sig")
    if input_format == "codex-jsonl":
        message = _codex_final_message(message)
    envelope = _json_object(message)
    if input_format == "codex-jsonl":
        envelope.setdefault("source", "codex")
    return envelope


def _summary(detail: Dict[str, Any]) -> Dict[str, Any]:
    proposal = detail["proposal"]
    revision = detail["revision"]
    gate = detail["gate"]
    return {
        "ok": True,
        "proposal_id": proposal["proposal_id"],
        "target_path": proposal["target_path"],
        "source_kind": proposal["source_kind"],
        "verified_by_host": proposal["verified_by_host"],
        "revision": revision["revision"],
        "base_digest": revision["base_digest"],
        "candidate_digest": revision["candidate_digest"],
        "binding_digest": revision["binding_digest"],
        "checks": [
            {k: check[k] for k in ("checker_id", "status", "handling", "checked_digest")}
            for check in detail["checks"]
        ],
        "gate": {
            k: gate[k]
            for k in ("baseline_status", "policy_outcome", "can_apply", "blocking_reasons", "review_items")
        },
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="VibeDoc local review / 本机提案审查")
    parser.add_argument("--workspace", type=Path, default=Path.cwd(), help="Workspace root / 工作区根目录")
    parser.add_argument("--data-dir", type=Path, help="Review data root / 审查数据根目录")
    commands = parser.add_subparsers(dest="command", required=True)
    intake = commands.add_parser("import", help="Import a candidate and run static checks / 导入候选稿并检查")
    intake.add_argument("file", help="UTF-8 file or - for stdin / UTF-8 文件或标准输入 -")
    intake.add_argument("--format", choices=("json", "codex-jsonl"), default="json")
    for name, help_text in (
        ("read", "Read the current revision summary / 读取当前修订摘要"),
        ("check", "Evaluate the current gate and return its exit code / 核对当前审查结论并返回退出码"),
        ("export", "Print a full JSON review report / 导出完整 JSON 审查报告"),
    ):
        commands.add_parser(name, help=help_text).add_argument("proposal_id")

    arch_cmd = commands.add_parser("arch", help="Architecture rules & static graph gate / 架构规则与静态依赖门禁")
    arch_sub = arch_cmd.add_subparsers(dest="arch_action", required=True)
    arch_check = arch_sub.add_parser("check", help="Check workspace import graph, cycles, and architecture rules / 检查静态依赖、循环与架构规则")
    arch_check.add_argument("--rules", type=Path, default=None, help="Explicit rules JSON path / 显式指定规则 JSON 路径")
    arch_check.add_argument("--no-local-rules", action="store_true", help="Do not fall back to local desktop rules / 不回退本机桌面规则")
    arch_check.add_argument("--fail-on-cycle", action="store_true", help="Exit 1 if any file or module cycle exists / 存在文件或模块循环依赖时返回 1")
    arch_check.add_argument("--fail-on-module-cycle", action="store_true", help="Exit 1 if any module cycle exists / 存在模块循环依赖时返回 1")
    arch_check.add_argument("--fail-on-violation", action="store_true", help="Exit 1 on any rule violation (including warn) / 存在任意规则违例即返回 1")
    arch_check.add_argument("--coupling-threshold", type=int, default=None, help="High-coupling degree threshold (1..100) / 高耦合模块度阈值")
    arch_check.add_argument("--format", choices=("json", "markdown"), default="json", help="Output format / 输出格式")

    arch_init = arch_sub.add_parser("init-rules", help="Create or export repo-shareable .vibedoc/arch-rules.json / 生成团队可提交的架构规则文件")
    arch_init.add_argument("--from-local", action="store_true", help="Seed rules from local VibeDoc desktop rule store / 从本机桌面规则导出")
    arch_init.add_argument("--output", type=Path, default=None, help="Output file path (default .vibedoc/arch-rules.json) / 输出路径")
    arch_init.add_argument("--severity", choices=("warn", "block"), default="warn", help="Default severity for exported rules / 导出规则默认严重级别")
    arch_init.add_argument("--fail-on-cycles", action="store_true", help="Set fail_on_cycles=true in generated file / 启用循环依赖阻断")
    arch_init.add_argument("--fail-on-module-cycles", action="store_true", help="Set fail_on_module_cycles=true in generated file / 启用模块循环阻断")
    arch_init.add_argument("--force", action="store_true", help="Overwrite existing output file / 覆盖已有文件")

    impact_cmd = commands.add_parser("impact", help="Trace 1-hop and 2-hop importers and Python callers / 追踪文件与符号上下游影响")
    impact_cmd.add_argument("path", help="Workspace-relative file path / 工作区相对文件路径")
    impact_cmd.add_argument("--symbol", default=None, help="Optional Python function or Class.method filter / 可选 Python 函数过滤")

    preflight_cmd = commands.add_parser("preflight", help="In-memory pre-apply architecture preflight / 候选稿应用前内存架构前检")
    preflight_cmd.add_argument("target_path", help="Workspace-relative target file path / 工作区相对目标文件路径")
    preflight_cmd.add_argument("candidate_file", help="UTF-8 candidate file or - for stdin / 候选稿文件或 - (stdin)")
    preflight_cmd.add_argument("--rules", type=Path, default=None, help="Explicit rules JSON path / 显式指定规则 JSON 路径")
    preflight_cmd.add_argument("--no-local-rules", action="store_true", help="Do not fall back to local desktop rules / 不回退本机桌面规则")
    preflight_cmd.add_argument("--base-digest", default=None, help="Optional expected SHA-256 base digest / 可选基线 SHA-256 摘要")
    preflight_cmd.add_argument("--fail-on-new-cycle", action="store_true", help="Exit 1 if candidate introduces/expands any cycle / 引入或扩大循环依赖时返回 1")
    preflight_cmd.add_argument("--fail-on-new-violation", action="store_true", help="Exit 1 if candidate introduces any rule violation / 引入任意新违例即返回 1")
    preflight_cmd.add_argument("--format", choices=("json", "markdown"), default="json", help="Output format / 输出格式")

    args = parser.parse_args(argv)
    try:
        if not args.workspace.is_dir():
            raise ReviewError("invalid_workspace", "Workspace directory does not exist / 工作区目录不存在")

        if args.command == "arch":
            if args.arch_action == "check":
                if args.coupling_threshold is not None and not 1 <= args.coupling_threshold <= 100:
                    raise arch_engine.ArchEngineError("invalid_input", "coupling-threshold must be between 1 and 100")
                report = arch_engine.analyze_workspace_architecture(
                    args.workspace,
                    rules_path=args.rules,
                    include_local_rules=not args.no_local_rules,
                    coupling_threshold=args.coupling_threshold,
                    fail_on_cycles=True if args.fail_on_cycle else None,
                    fail_on_module_cycles=True if (args.fail_on_module_cycle or args.fail_on_cycle) else None,
                    fail_on_any_violation=args.fail_on_violation,
                )
                if args.format == "markdown":
                    sys.stdout.write(arch_engine.format_arch_report_markdown(report))
                else:
                    print(json.dumps(report, ensure_ascii=False, indent=2))
                return 0 if report["passed"] else 1

            if args.arch_action == "init-rules":
                ws = args.workspace.resolve(strict=True)
                seed_rules = []
                if args.from_local:
                    pid = map_layout.layout_id(str(ws))
                    local = map_rules.load_rules(pid)
                    seed_rules = [
                        {
                            "kind": r["kind"],
                            "from": r["from"],
                            "to": r["to"],
                            "severity": args.severity,
                        }
                        for r in local.get("rules", [])
                    ]
                saved = arch_engine.save_repo_rules(
                    ws,
                    seed_rules,
                    output_path=args.output,
                    fail_on_cycles=args.fail_on_cycles,
                    fail_on_module_cycles=args.fail_on_module_cycles,
                    overwrite=args.force,
                )
                print(json.dumps(saved, ensure_ascii=False, indent=2))
                return 0

        if args.command == "impact":
            report = arch_engine.analyze_file_impact(args.workspace, args.path, symbol=args.symbol)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0

        if args.command == "preflight":
            raw_cand = sys.stdin.buffer.read() if args.candidate_file == "-" else Path(args.candidate_file).read_bytes()
            cand_text = raw_cand.decode("utf-8-sig")
            report = arch_engine.preflight_candidate_architecture(
                args.workspace,
                args.target_path,
                cand_text,
                base_digest=args.base_digest,
                rules_path=args.rules,
                include_local_rules=not args.no_local_rules,
                fail_on_new_cycle=args.fail_on_new_cycle,
                fail_on_new_violation=args.fail_on_new_violation,
            )
            if args.format == "markdown":
                sys.stdout.write(arch_engine.format_arch_report_markdown(report))
            else:
                print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if report["passed"] else 1

        envelope = _load_proposal(args.file, args.format) if args.command == "import" else None
        service = ReviewService(args.workspace, data_dir=args.data_dir, reconcile_on_init=False)
        if envelope is not None:
            detail = service.import_untrusted_proposal(envelope, require_versioned=True)
        else:
            detail = service.get_proposal_detail(args.proposal_id, include_evidence_artifacts=args.command == "export")
        result = {"report_version": 1, **detail} if args.command == "export" else _summary(detail)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if args.command == "check":
            return {"ALLOWED": 0, "BLOCKED": 1, "NEEDS_REVIEW": 3}[detail["gate"]["policy_outcome"]]
        return 0
    except (ReviewError, arch_engine.ArchEngineError) as error:
        problem = error.to_payload()
    except (UnicodeError, RecursionError) as error:
        problem = ReviewError("invalid_input", str(error)).to_payload()
    except (OSError, sqlite3.Error, RuntimeError) as error:
        problem = ReviewError("io_error", str(error)).to_payload()
    print(json.dumps(problem, ensure_ascii=True), file=sys.stderr)
    return 2


if __name__ == "__main__":
    configure_stdio_utf8()
    sys.exit(main())
