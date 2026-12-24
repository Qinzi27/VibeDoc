# -*- coding: utf-8 -*-
"""Unit and stdio subprocess tests for VibeDoc's zero-dependency MCP server."""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from core.mcp_server import VibeDocMCPServer
from core.review_service import ReviewService

ROOT = Path(__file__).resolve().parents[1]


def _encode_lsp(msg: dict) -> bytes:
    body = json.dumps(msg).encode("utf-8")
    return f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body


class TestMcpServer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="vibedoc-mcp-test-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.ws = self.root / "workspace"
        self.ws.mkdir()
        self.data_dir = self.root / "data"

        # Mini multi-module Python workspace with @AI:* boundaries & repo rules.
        self._write(
            "billing/prices.py",
            (
                "# @AI:CONSTRAINT billing_rules\n"
                "# FORBID_IMPORT: subprocess\n"
                "# @AI:END\n\n"
                "# @AI:LOCK tax_rate\n"
                "def tax_rate():\n"
                "    return 0.08\n"
                "# @AI:END\n\n"
                "# @AI:EDIT total\n"
                "def total(price, quantity=1):\n"
                "    return round(price * quantity * (1 + tax_rate()), 2)\n"
                "# @AI:END\n"
            ),
        )
        self._write(
            "checkout/order.py",
            (
                "from billing.prices import total\n\n"
                "DEFAULT_QUANTITY = 1\n\n"
                "def order_total(price):\n"
                "    return total(price, DEFAULT_QUANTITY)\n"
            ),
        )
        self._write(
            "api/handler.py",
            (
                "from checkout.order import order_total\n\n"
                "def handle_checkout(price):\n"
                "    return {'total': order_total(price)}\n"
            ),
        )
        self._write(
            ".vibedoc/arch-rules.json",
            json.dumps({
                "version": 1,
                "fail_on_cycles": True,
                "rules": [
                    {
                        "kind": "deny",
                        "from": "billing",
                        "to": "checkout",
                        "severity": "block",
                        "reason": "Billing must stay independent of checkout",
                    }
                ],
            }),
        )

    def _write(self, rel_path: str, content: str) -> Path:
        path = self.ws / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def _parse_tool_payload(self, resp: dict) -> tuple[dict, bool]:
        self.assertIn("result", resp, resp)
        res = resp["result"]
        self.assertIn("content", res)
        self.assertEqual(len(res["content"]), 1)
        self.assertEqual(res["content"][0]["type"], "text")
        return json.loads(res["content"][0]["text"]), bool(res.get("isError"))

    def test_lifecycle_initialize_ping_and_tools_list(self):
        srv = VibeDocMCPServer(self.ws, data_dir=self.data_dir)
        init = srv.handle_message({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-03-26", "capabilities": {}},
        })
        self.assertEqual(init["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(init["result"]["serverInfo"]["name"], "vibedoc")
        self.assertIn("tools", init["result"]["capabilities"])

        # Notification returns None
        self.assertIsNone(srv.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertTrue(srv.initialized)

        ping = srv.handle_message({"jsonrpc": "2.0", "id": 2, "method": "ping"})
        self.assertEqual(ping["result"], {})

        tools = srv.handle_message({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        names = [t["name"] for t in tools["result"]["tools"]]
        self.assertEqual(names, [
            "vibedoc_project_map",
            "vibedoc_impact",
            "vibedoc_preflight_arch",
            "vibedoc_read_boundaries",
            "vibedoc_propose_change",
        ])

        unknown = srv.handle_message({"jsonrpc": "2.0", "id": 4, "method": "nonexistent/method"})
        self.assertEqual(unknown["error"]["code"], -32601)

    def test_project_map_impact_boundaries_and_preflight_cycle_detection(self):
        srv = VibeDocMCPServer(self.ws, data_dir=self.data_dir)

        # 1. vibedoc_project_map (clean baseline, repo rules loaded)
        resp = srv.handle_message({
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {"name": "vibedoc_project_map", "arguments": {}},
        })
        pm, is_err = self._parse_tool_payload(resp)
        self.assertFalse(is_err)
        self.assertTrue(pm["passed"])
        self.assertEqual(pm["rules_source"], "repo")
        self.assertEqual(pm["rules_count"], 1)
        self.assertEqual(pm["violations"], [])
        self.assertEqual(pm["module_cycles"], [])
        self.assertEqual(pm["import_edges_count"], 2)

        # 2. vibedoc_impact (2-hop callers + importers for billing/prices.py)
        resp = srv.handle_message({
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {"name": "vibedoc_impact", "arguments": {"path": "billing/prices.py", "symbol": "total"}},
        })
        imp, is_err = self._parse_tool_payload(resp)
        self.assertFalse(is_err)
        self.assertEqual(imp["direct_importers"], ["checkout/order.py"])
        self.assertEqual(imp["transitive_importers"], [{"path": "api/handler.py", "via": "checkout/order.py"}])
        self.assertEqual(imp["affected_modules"], ["api", "checkout"])
        self.assertEqual(len(imp["python"]["direct_callers"]), 1)
        self.assertEqual(imp["python"]["direct_callers"][0]["caller"], "order_total")
        self.assertEqual(len(imp["python"]["indirect_callers"]), 1)
        self.assertEqual(imp["python"]["indirect_callers"][0]["caller"], "handle_checkout")

        # 3. vibedoc_read_boundaries
        resp = srv.handle_message({
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {"name": "vibedoc_read_boundaries", "arguments": {"path": "billing/prices.py"}},
        })
        bnd, is_err = self._parse_tool_payload(resp)
        self.assertFalse(is_err)
        self.assertTrue(bnd["has_boundaries"])
        self.assertEqual(len(bnd["locked_blocks"]), 1)
        self.assertEqual(len(bnd["edit_blocks"]), 1)
        self.assertEqual(len(bnd["constraints"]), 1)
        self.assertIn("subprocess", bnd["forbid_imports"])
        expected_digest = hashlib.sha256((self.ws / "billing/prices.py").read_bytes()).hexdigest()
        self.assertEqual(bnd["base_digest"], expected_digest)

        # 4. vibedoc_preflight_arch introduces a reverse import (cycle + blocking rule violation)
        original_bytes = (self.ws / "billing/prices.py").read_bytes()
        bad_candidate = "from checkout.order import DEFAULT_QUANTITY\n" + original_bytes.decode("utf-8")
        resp = srv.handle_message({
            "jsonrpc": "2.0",
            "id": 13,
            "method": "tools/call",
            "params": {
                "name": "vibedoc_preflight_arch",
                "arguments": {
                    "target_path": "billing/prices.py",
                    "candidate_text": bad_candidate,
                    "base_digest": expected_digest,
                },
            },
        })
        pf, is_err = self._parse_tool_payload(resp)
        self.assertFalse(is_err)
        self.assertEqual(pf["status"], "ok")
        self.assertFalse(pf["passed"])
        self.assertEqual(len(pf["new_file_cycles"]), 1)
        self.assertEqual(len(pf["new_module_cycles"]), 1)
        self.assertEqual(len(pf["rule_violations"]["blocking_added"]), 1)
        self.assertEqual(pf["rule_violations"]["blocking_added"][0]["source"], "billing")
        self.assertEqual(pf["rule_violations"]["blocking_added"][0]["target"], "checkout")
        # Disk file must remain untouched!
        self.assertEqual((self.ws / "billing/prices.py").read_bytes(), original_bytes)

    def test_propose_change_creates_untrusted_proposal_without_touching_disk(self):
        srv = VibeDocMCPServer(self.ws, data_dir=self.data_dir)
        target = self.ws / "billing/prices.py"
        orig_bytes = target.read_bytes()
        orig_text = orig_bytes.decode("utf-8")
        base_digest = hashlib.sha256(orig_bytes).hexdigest()

        # Compliant edit inside @AI:EDIT block
        candidate = orig_text.replace("return round(price * quantity * (1 + tax_rate()), 2)", "return round(price * quantity * (1 + tax_rate()), 4)")
        resp = srv.handle_message({
            "jsonrpc": "2.0",
            "id": 20,
            "method": "tools/call",
            "params": {
                "name": "vibedoc_propose_change",
                "arguments": {
                    "target_path": "billing/prices.py",
                    "base_digest": base_digest,
                    "candidate_text": candidate,
                    "title": "Increase decimal precision",
                    "reason": "Avoid rounding drift",
                    "source": "claude-code",
                },
            },
        })
        prop, is_err = self._parse_tool_payload(resp)
        self.assertFalse(is_err)
        self.assertTrue(prop["ok"])
        self.assertFalse(prop["verified_by_host"])
        self.assertEqual(prop["source_kind"], "imported")
        self.assertFalse(prop["gate"]["can_apply"])  # Never auto-approved!
        self.assertTrue(prop["architecture_preflight"]["passed"])
        # Disk untouched
        self.assertEqual(target.read_bytes(), orig_bytes)
        # Persisted in ReviewService
        detail = ReviewService(self.ws, data_dir=self.data_dir).get_proposal_detail(prop["proposal_id"])
        self.assertEqual(detail["proposal"]["target_path"], "billing/prices.py")
        from core.git_tasks import report
        audit = report(ReviewService(self.ws, data_dir=self.data_dir))
        item = next(row for row in audit["items"] if row["proposal_id"] == prop["proposal_id"])
        self.assertEqual(item["source"], "mcp")
        self.assertFalse(item["verified_channel"])
        self.assertEqual(item["disk"], "base")
        self.assertNotIn("claude-code", json.dumps(audit))

        # Editing @AI:LOCK block must be flagged BLOCKED by host checks
        lock_edit = orig_text.replace("return 0.08", "return 0.25")
        resp2 = srv.handle_message({
            "jsonrpc": "2.0",
            "id": 21,
            "method": "tools/call",
            "params": {
                "name": "vibedoc_propose_change",
                "arguments": {
                    "target_path": "billing/prices.py",
                    "base_digest": base_digest,
                    "candidate_text": lock_edit,
                },
            },
        })
        prop2, is_err2 = self._parse_tool_payload(resp2)
        self.assertFalse(is_err2)
        self.assertEqual(prop2["gate"]["policy_outcome"], "BLOCKED")
        self.assertFalse(prop2["gate"]["can_apply"])

    def test_path_traversal_and_symlink_escape_rejected(self):
        outside = self.root / "secret.py"
        outside.write_text("SECRET = 'top-secret'\n", encoding="utf-8")
        link = self.ws / "billing" / "escape.py"
        try:
            link.symlink_to(outside)
        except OSError:
            link = None

        srv = VibeDocMCPServer(self.ws, data_dir=self.data_dir)
        bad_paths = ["../secret.py", "/etc/passwd", "billing\\prices.py", "billing/../secret.py"]
        if link is not None:
            bad_paths.append("billing/escape.py")

        for idx, bad_path in enumerate(bad_paths, start=1):
            with self.subTest(bad_path=bad_path):
                resp = srv.handle_message({
                    "jsonrpc": "2.0",
                    "id": 30 + idx,
                    "method": "tools/call",
                    "params": {"name": "vibedoc_read_boundaries", "arguments": {"path": bad_path}},
                })
                payload, is_err = self._parse_tool_payload(resp)
                self.assertTrue(is_err)
                self.assertFalse(payload["ok"])
                self.assertEqual(payload["error_code"], "invalid_path")

    def test_stdio_subprocess_jsonl_and_lsp_framing(self):
        # 1. Subprocess end-to-end with standard MCP newline-delimited JSON
        requests = "\n".join([
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
            json.dumps({
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "vibedoc_project_map", "arguments": {}},
            }),
        ]) + "\n"

        proc = subprocess.run(
            [sys.executable, "-m", "vibedoc_mcp", "--workspace", str(self.ws), "--data-dir", str(self.data_dir)],
            cwd=ROOT,
            input=requests,
            capture_output=True,
            encoding="utf-8",
            timeout=20,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        lines = [json.loads(line) for line in proc.stdout.strip().splitlines()]
        self.assertEqual([m["id"] for m in lines], [1, 2, 3])
        self.assertEqual(lines[0]["result"]["serverInfo"]["name"], "vibedoc")
        self.assertEqual(len(lines[1]["result"]["tools"]), 5)
        pm = json.loads(lines[2]["result"]["content"][0]["text"])
        self.assertTrue(pm["passed"])

        # 2. Content-Length framing compatibility in serve()
        srv = VibeDocMCPServer(self.ws, data_dir=self.data_dir)
        in_buf = io.BytesIO(_encode_lsp({"jsonrpc": "2.0", "id": 99, "method": "ping"}))
        out_buf = io.BytesIO()
        self.assertEqual(srv.serve(in_buf, out_buf), 0)
        raw_out = out_buf.getvalue()
        self.assertTrue(raw_out.startswith(b"Content-Length:"))
        _, body = raw_out.split(b"\r\n\r\n", 1)
        self.assertEqual(json.loads(body.decode("utf-8")), {"jsonrpc": "2.0", "id": 99, "result": {}})


if __name__ == "__main__":
    unittest.main()
