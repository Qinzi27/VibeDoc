"""Offline proposal review using the same service and store as the VibeDoc desktop app."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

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
    args = parser.parse_args(argv)
    try:
        if not args.workspace.is_dir():
            raise ReviewError("invalid_workspace", "Workspace directory does not exist / 工作区目录不存在")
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
    except ReviewError as error:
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
