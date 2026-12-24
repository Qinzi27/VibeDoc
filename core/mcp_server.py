# -*- coding: utf-8 -*-
"""
Zero-dependency MCP (Model Context Protocol) JSON-RPC 2.0 stdio server for VibeDoc.

Exposes VibeDoc's workspace-scoped architecture graph, 2-hop impact engine,
in-memory pre-apply architecture preflight, @AI:* boundary reader, and
untrusted proposal submission to external AI coding agents (Claude Code,
Codex, Cursor, Windsurf, Antigravity, etc.).

Security invariants:
- Strictly pinned to one --workspace root; never switches workspaces or reads outside it.
- Pure Python 3.9+ stdlib only; never executes project code.
- Never writes directly to workspace source files; vibedoc_propose_change only submits
  an untrusted proposal (verified_by_host=False) into ReviewService for human approval.
- Never writes non-JSON-RPC output to stdout (all diagnostics go to stderr).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Tuple

from core import arch_engine
from core.platform_utils import get_app_version
from core.review_service import ReviewError, ReviewService

SUPPORTED_PROTOCOL_VERSIONS = (
    "2025-06-18",
    "2025-03-26",
    "2024-11-05",
)
DEFAULT_PROTOCOL_VERSION = "2024-11-05"

SERVER_INSTRUCTIONS = (
    "VibeDoc guards workspace architecture boundaries and @AI:* semantic contracts. "
    "Before editing unfamiliar or critical files, call vibedoc_read_boundaries and vibedoc_impact. "
    "Before proposing changes that add or alter imports, call vibedoc_preflight_arch. "
    "Use vibedoc_propose_change to queue an auditable candidate revision for human approval in VibeDoc."
)

TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "vibedoc_project_map",
        "description": (
            "Inspect the workspace static module import graph, circular dependencies, "
            "high-coupling modules, and active architecture rules (read-only)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "coupling_threshold": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 100,
                    "description": "Optional degree threshold for flagging high-coupling modules (default 4).",
                },
                "include_local_rules": {
                    "type": "boolean",
                    "description": "Fall back to local VibeDoc desktop rules if .vibedoc/arch-rules.json is absent (default true).",
                },
            },
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
        },
    },
    {
        "name": "vibedoc_impact",
        "description": (
            "Trace 1-hop and 2-hop static importers, affected modules, and (for Python files) "
            "direct and 2-hop function callers before modifying a file or symbol (read-only)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Workspace-relative POSIX file path, e.g. 'core/project_map.py'.",
                },
                "symbol": {
                    "type": "string",
                    "description": "Optional Python function or Class.method name to filter caller impact.",
                },
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
        },
    },
    {
        "name": "vibedoc_preflight_arch",
        "description": (
            "Run an in-memory pre-apply architecture preflight on a proposed file edit without "
            "modifying disk. Reports added/removed static imports, new or expanded dependency cycles, "
            "architecture rule violations, coupling deltas, and Python call/function diffs (read-only)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_path": {
                    "type": "string",
                    "description": "Workspace-relative POSIX path of the existing source file.",
                },
                "candidate_text": {
                    "type": "string",
                    "description": "Complete proposed file contents to preflight in memory.",
                },
                "base_digest": {
                    "type": "string",
                    "description": "Optional lowercase SHA-256 hex digest of the file bytes you read.",
                },
            },
            "required": ["target_path", "candidate_text"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
        },
    },
    {
        "name": "vibedoc_read_boundaries",
        "description": (
            "Read a file's @AI:LOCK, @AI:EDIT, @AI:CONSTRAINT, @AI:CONTEXT, and @AI:SKIP boundaries, "
            "active FORBID/FORBID_IMPORT constraints, and exact on-disk base_digest (read-only)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Workspace-relative POSIX file path to inspect.",
                },
            },
            "required": ["path"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
        },
    },
    {
        "name": "vibedoc_propose_change",
        "description": (
            "Submit a candidate file edit as an untrusted VibeDoc Change Review proposal "
            "(never modifies workspace files directly and never auto-approves). Runs host static "
            "checks and architecture preflight and returns the proposal_id and gate status."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_path": {
                    "type": "string",
                    "description": "Workspace-relative POSIX path of the existing file.",
                },
                "base_digest": {
                    "type": "string",
                    "description": "Lowercase 64-hex SHA-256 of the exact file bytes read (from vibedoc_read_boundaries).",
                },
                "candidate_text": {
                    "type": "string",
                    "description": "Complete proposed replacement content for target_path.",
                },
                "title": {
                    "type": "string",
                    "description": "Short human-readable summary of the proposed change.",
                },
                "reason": {
                    "type": "string",
                    "description": "Rationale for the proposed change.",
                },
                "source": {
                    "type": "string",
                    "description": "Unverified self-reported agent label (e.g. 'claude-code', 'codex', 'cursor').",
                },
            },
            "required": ["target_path", "base_digest", "candidate_text"],
            "additionalProperties": False,
        },
        "annotations": {
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
        },
    },
]


def _jsonrpc_result(req_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(req_id: Any, code: int, message: str, data: Optional[Any] = None) -> Dict[str, Any]:
    err: Dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _tool_result(payload: Dict[str, Any], *, is_error: bool = False) -> Dict[str, Any]:
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(payload, ensure_ascii=False, indent=2),
            }
        ],
        "isError": bool(is_error),
    }


def _reject_extra_args(arguments: Dict[str, Any], allowed: set[str]) -> Optional[str]:
    extra = sorted(set(arguments.keys()) - allowed)
    if extra:
        return f"Unknown argument(s): {', '.join(extra)}"
    return None


class VibeDocMCPServer:
    """Stateful-per-session stdio MCP server pinned to one VibeDoc workspace."""

    def __init__(
        self,
        workspace_dir: Path,
        *,
        data_dir: Optional[Path] = None,
        rules_path: Optional[Path] = None,
        version: Optional[str] = None,
    ) -> None:
        self.workspace_dir = arch_engine._resolve_workspace(workspace_dir)
        self.data_dir = Path(data_dir) if data_dir is not None else None
        self.rules_path = Path(rules_path) if rules_path is not None else None
        self.version = version or get_app_version(Path(__file__).resolve().parents[1])
        self.initialized = False

    def _call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        if name == "vibedoc_project_map":
            bad = _reject_extra_args(arguments, {"coupling_threshold", "include_local_rules"})
            if bad:
                return _tool_result({"ok": False, "error_code": "invalid_arguments", "error": bad}, is_error=True)
            threshold = arguments.get("coupling_threshold")
            if threshold is not None and (type(threshold) is not int or not 1 <= threshold <= 100):
                return _tool_result(
                    {"ok": False, "error_code": "invalid_arguments", "error": "coupling_threshold must be an int in 1..100"},
                    is_error=True,
                )
            include_local = arguments.get("include_local_rules", True)
            if type(include_local) is not bool:
                return _tool_result(
                    {"ok": False, "error_code": "invalid_arguments", "error": "include_local_rules must be a boolean"},
                    is_error=True,
                )
            report = arch_engine.analyze_workspace_architecture(
                self.workspace_dir,
                rules_path=self.rules_path,
                include_local_rules=include_local,
                coupling_threshold=threshold,
            )
            return _tool_result(report, is_error=False)

        if name == "vibedoc_impact":
            bad = _reject_extra_args(arguments, {"path", "symbol"})
            if bad:
                return _tool_result({"ok": False, "error_code": "invalid_arguments", "error": bad}, is_error=True)
            path = arguments.get("path")
            symbol = arguments.get("symbol")
            if not isinstance(path, str) or not path.strip():
                return _tool_result(
                    {"ok": False, "error_code": "invalid_arguments", "error": "path must be a non-empty string"},
                    is_error=True,
                )
            if symbol is not None and (not isinstance(symbol, str) or not symbol.strip()):
                return _tool_result(
                    {"ok": False, "error_code": "invalid_arguments", "error": "symbol must be a non-empty string"},
                    is_error=True,
                )
            report = arch_engine.analyze_file_impact(self.workspace_dir, path, symbol=symbol.strip() if symbol else None)
            return _tool_result(report, is_error=False)

        if name == "vibedoc_preflight_arch":
            bad = _reject_extra_args(arguments, {"target_path", "candidate_text", "base_digest"})
            if bad:
                return _tool_result({"ok": False, "error_code": "invalid_arguments", "error": bad}, is_error=True)
            target_path = arguments.get("target_path")
            candidate_text = arguments.get("candidate_text")
            base_digest = arguments.get("base_digest")
            if not isinstance(target_path, str) or not isinstance(candidate_text, str):
                return _tool_result(
                    {"ok": False, "error_code": "invalid_arguments", "error": "target_path and candidate_text must be strings"},
                    is_error=True,
                )
            if base_digest is not None and not isinstance(base_digest, str):
                return _tool_result(
                    {"ok": False, "error_code": "invalid_arguments", "error": "base_digest must be a string"},
                    is_error=True,
                )
            report = arch_engine.preflight_candidate_architecture(
                self.workspace_dir,
                target_path,
                candidate_text,
                base_digest=base_digest,
                rules_path=self.rules_path,
            )
            return _tool_result(report, is_error=report.get("status") == "stale")

        if name == "vibedoc_read_boundaries":
            bad = _reject_extra_args(arguments, {"path"})
            if bad:
                return _tool_result({"ok": False, "error_code": "invalid_arguments", "error": bad}, is_error=True)
            path = arguments.get("path")
            if not isinstance(path, str) or not path.strip():
                return _tool_result(
                    {"ok": False, "error_code": "invalid_arguments", "error": "path must be a non-empty string"},
                    is_error=True,
                )
            report = arch_engine.read_file_boundaries(self.workspace_dir, path)
            return _tool_result(report, is_error=False)

        if name == "vibedoc_propose_change":
            allowed = {"target_path", "base_digest", "candidate_text", "title", "reason", "source"}
            bad = _reject_extra_args(arguments, allowed)
            if bad:
                return _tool_result({"ok": False, "error_code": "invalid_arguments", "error": bad}, is_error=True)
            envelope: Dict[str, Any] = {
                "protocol_version": 1,
                "target_path": arguments.get("target_path"),
                "base_digest": arguments.get("base_digest"),
                "candidate_text": arguments.get("candidate_text"),
                "source": arguments.get("source") if "source" in arguments else "mcp_agent",
            }
            if "title" in arguments:
                envelope["title"] = arguments["title"]
            if "reason" in arguments:
                envelope["reason"] = arguments["reason"]

            service = ReviewService(self.workspace_dir, data_dir=self.data_dir, reconcile_on_init=False)
            detail = service.import_untrusted_proposal(envelope, require_versioned=True, via_mcp=True)

            arch_preview: Optional[Dict[str, Any]] = None
            try:
                arch_preview = arch_engine.preflight_candidate_architecture(
                    self.workspace_dir,
                    detail["proposal"]["target_path"],
                    envelope["candidate_text"],
                    base_digest=detail["revision"]["base_digest"],
                    rules_path=self.rules_path,
                )
            except arch_engine.ArchEngineError as exc:
                arch_preview = exc.to_payload()

            proposal = detail["proposal"]
            revision = detail["revision"]
            gate = detail["gate"]
            payload = {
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
                    {
                        "checker_id": c["checker_id"],
                        "status": c["status"],
                        "handling": c["handling"],
                        "summary": c.get("summary_en") or c.get("summary_zh") or "",
                    }
                    for c in detail["checks"]
                ],
                "gate": {
                    "baseline_status": gate["baseline_status"],
                    "policy_outcome": gate["policy_outcome"],
                    "can_apply": gate["can_apply"],
                    "blocking_reasons": gate["blocking_reasons"],
                    "review_items": gate["review_items"],
                },
                "architecture_preflight": arch_preview,
                "next_step": "Open Change Review in VibeDoc desktop app to review, approve, and apply this proposal.",
            }
            return _tool_result(payload, is_error=False)

        raise KeyError(name)

    def handle_message(self, message: Any) -> Optional[Dict[str, Any]]:
        """Process one decoded JSON-RPC 2.0 request or notification."""
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _jsonrpc_error(None, -32600, "Invalid JSON-RPC 2.0 request")

        method = message.get("method")
        has_id = "id" in message
        req_id = message.get("id")
        if not isinstance(method, str) or not method:
            return _jsonrpc_error(req_id if has_id else None, -32600, "Missing or invalid method")

        params = message.get("params")
        if params is None:
            params = {}
        elif not isinstance(params, dict):
            return _jsonrpc_error(req_id if has_id else None, -32602, "params must be an object")

        # Notifications (no id) never return a JSON-RPC response.
        if not has_id:
            if method == "notifications/initialized":
                self.initialized = True
            return None

        if method == "initialize":
            client_version = params.get("protocolVersion")
            negotiated = (
                client_version
                if isinstance(client_version, str) and client_version in SUPPORTED_PROTOCOL_VERSIONS
                else DEFAULT_PROTOCOL_VERSION
            )
            return _jsonrpc_result(req_id, {
                "protocolVersion": negotiated,
                "capabilities": {
                    "tools": {"listChanged": False},
                },
                "serverInfo": {
                    "name": "vibedoc",
                    "version": self.version,
                },
                "instructions": SERVER_INSTRUCTIONS,
            })

        if method == "ping":
            return _jsonrpc_result(req_id, {})

        if method == "tools/list":
            return _jsonrpc_result(req_id, {"tools": TOOL_DEFINITIONS})

        if method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments")
            if not isinstance(tool_name, str) or not tool_name:
                return _jsonrpc_error(req_id, -32602, "tools/call requires a string 'name'")
            if arguments is None:
                arguments = {}
            if not isinstance(arguments, dict):
                return _jsonrpc_error(req_id, -32602, "tools/call 'arguments' must be an object")
            try:
                result = self._call_tool(tool_name, arguments)
            except KeyError:
                return _jsonrpc_error(req_id, -32602, f"Unknown tool: {tool_name}")
            except (arch_engine.ArchEngineError, ReviewError) as exc:
                return _jsonrpc_result(req_id, _tool_result(exc.to_payload(), is_error=True))
            except Exception as exc:
                return _jsonrpc_result(
                    req_id,
                    _tool_result({"ok": False, "error_code": "internal_error", "error": str(exc)}, is_error=True),
                )
            return _jsonrpc_result(req_id, result)

        if method in ("resources/list", "prompts/list"):
            key = "resources" if method.startswith("resources") else "prompts"
            return _jsonrpc_result(req_id, {key: []})

        return _jsonrpc_error(req_id, -32601, f"Method not found: {method}")

    @staticmethod
    def _read_next_frame(in_stream: BinaryIO) -> Tuple[Optional[bytes], str]:
        """Read either a newline-delimited JSON line (MCP spec) or Content-Length framed payload."""
        while True:
            raw_line = in_stream.readline()
            if not raw_line:
                return None, "jsonl"
            stripped = raw_line.strip()
            if not stripped:
                continue
            if stripped.lower().startswith(b"content-length:"):
                try:
                    length = int(stripped.split(b":", 1)[1].strip())
                except ValueError:
                    return b"{invalid", "lsp"
                # Consume remaining headers until blank line.
                while True:
                    hdr = in_stream.readline()
                    if not hdr or hdr in (b"\r\n", b"\n"):
                        break
                if length < 0 or length > 20 * 1024 * 1024:
                    return b"{invalid", "lsp"
                return in_stream.read(length), "lsp"
            return stripped, "jsonl"

    @staticmethod
    def _write_frame(out_stream: BinaryIO, payload: Dict[str, Any], mode: str) -> None:
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if mode == "lsp":
            header = f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii")
            out_stream.write(header + encoded)
        else:
            out_stream.write(encoded + b"\n")
        out_stream.flush()

    def serve(self, in_stream: Optional[BinaryIO] = None, out_stream: Optional[BinaryIO] = None) -> int:
        reader = in_stream if in_stream is not None else sys.stdin.buffer
        writer = out_stream if out_stream is not None else sys.stdout.buffer
        while True:
            raw, mode = self._read_next_frame(reader)
            if raw is None:
                return 0
            try:
                message = json.loads(raw.decode("utf-8"))
            except (UnicodeError, ValueError) as exc:
                self._write_frame(writer, _jsonrpc_error(None, -32700, f"Parse error: {exc}"), mode)
                continue
            response = self.handle_message(message)
            if response is not None:
                self._write_frame(writer, response, mode)
