# -*- coding: utf-8 -*-
"""Tests for repo-shareable .vibedoc/arch-rules.json and vibedoc_cli arch/impact/preflight gates."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import arch_engine, map_layout, map_rules

ROOT = Path(__file__).resolve().parents[1]


class TestArchRulesAndCli(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="vibedoc-arch-cli-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.ws = self.root / "workspace"
        self.ws.mkdir()
        self.user_data = self.root / "user_data"
        self.user_data.mkdir()

        self._write("billing/prices.py", "def total(p):\n    return p * 2\n")
        self._write("checkout/order.py", "from billing.prices import total\n\ndef run(p):\n    return total(p)\n")
        self._write("ui/page.ts", "import { fmt } from '../checkout/fmt';\nexport const x = fmt(1);\n")
        self._write("checkout/fmt.ts", "export function fmt(n: number) { return String(n); }\n")

    def _write(self, rel: str, content: str) -> Path:
        p = self.ws / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return p

    def _cli(self, *args: str, stdin_text: str | None = None, expected: int = 0, env_extra: dict | None = None):
        env = dict(os.environ)
        env["VIBEDOC_DATA_DIR"] = str(self.user_data)
        if env_extra:
            env.update(env_extra)
        proc = subprocess.run(
            [sys.executable, "-m", "vibedoc_cli", "--workspace", str(self.ws), *args],
            cwd=ROOT,
            input=stdin_text,
            capture_output=True,
            encoding="utf-8",
            timeout=20,
            env=env,
        )
        self.assertEqual(proc.returncode, expected, proc.stderr + proc.stdout)
        return proc.stdout, proc.stderr

    def test_repo_rules_blocking_vs_warn_and_markdown_output(self):
        # 1. Warn rule -> passes by default (exit 0), fails with --fail-on-violation (exit 1)
        self._write(
            ".vibedoc/arch-rules.json",
            json.dumps({
                "version": 1,
                "rules": [
                    {"kind": "deny", "from": "checkout", "to": "billing", "severity": "warn", "reason": "Prefer event bus"}
                ],
            }),
        )
        out, _ = self._cli("arch", "check", expected=0)
        data = json.loads(out)
        self.assertTrue(data["passed"])
        self.assertEqual(data["rules_source"], "repo")
        self.assertEqual(len(data["violations"]), 1)
        self.assertEqual(data["blocking_violations"], [])

        out_strict, _ = self._cli("arch", "check", "--fail-on-violation", expected=1)
        self.assertFalse(json.loads(out_strict)["passed"])

        # 2. Block rule -> fails even without --fail-on-violation (exit 1)
        self._write(
            ".vibedoc/arch-rules.json",
            json.dumps({
                "version": 1,
                "rules": [
                    {"kind": "deny", "from": "checkout", "to": "billing", "severity": "block", "reason": "Forbidden coupling"}
                ],
            }),
        )
        out_block, _ = self._cli("arch", "check", expected=1)
        data_block = json.loads(out_block)
        self.assertFalse(data_block["passed"])
        self.assertEqual(len(data_block["blocking_violations"]), 1)

        # 3. Markdown output works cleanly for PR comments
        md_out, _ = self._cli("arch", "check", "--format", "markdown", expected=1)
        self.assertIn("## VibeDoc Architecture Check — FAIL", md_out)
        self.assertIn("checkout/order.py", md_out)
        self.assertIn("Forbidden coupling", md_out)

    def test_init_rules_exports_local_desktop_rules_and_respects_force(self):
        with mock.patch.dict(os.environ, {"VIBEDOC_DATA_DIR": str(self.user_data)}):
            pid = map_layout.layout_id(str(self.ws))
            loaded = map_rules.load_rules(pid)
            map_rules.save_rules(pid, loaded["revision"], [{"kind": "deny", "from": "billing", "to": "checkout"}])

        out, _ = self._cli("arch", "init-rules", "--from-local", "--severity", "block", "--fail-on-cycles", expected=0)
        res = json.loads(out)
        self.assertEqual(res["rules_count"], 1)
        repo_rules = self.ws / ".vibedoc" / "arch-rules.json"
        self.assertTrue(repo_rules.is_file())
        saved_doc = json.loads(repo_rules.read_text(encoding="utf-8"))
        self.assertTrue(saved_doc["fail_on_cycles"])
        self.assertEqual(saved_doc["rules"][0]["severity"], "block")

        # Without --force, refuses to overwrite existing file
        _, err = self._cli("arch", "init-rules", expected=2)
        self.assertEqual(json.loads(err)["error_code"], "file_exists")

        # With --force, overwrites cleanly
        self._cli("arch", "init-rules", "--force", expected=0)

    def test_cycle_detection_and_preflight_cli_gate(self):
        self._write(
            ".vibedoc/arch-rules.json",
            json.dumps({
                "version": 1,
                "rules": [
                    {"kind": "deny", "from": "billing", "to": "checkout", "severity": "block"}
                ],
            }),
        )
        # Baseline clean
        self._cli("arch", "check", "--fail-on-cycle", expected=0)

        # Preflight via stdin with reverse import -> exit 1, workspace untouched!
        orig = (self.ws / "billing/prices.py").read_bytes()
        candidate = "from checkout.order import run\n\ndef total(p):\n    return run(p)\n"
        out, _ = self._cli(
            "preflight",
            "billing/prices.py",
            "-",
            "--base-digest",
            hashlib.sha256(orig).hexdigest(),
            "--fail-on-new-cycle",
            stdin_text=candidate,
            expected=1,
        )
        pf = json.loads(out)
        self.assertFalse(pf["passed"])
        self.assertEqual(len(pf["new_module_cycles"]), 1)
        self.assertEqual(len(pf["rule_violations"]["blocking_added"]), 1)
        self.assertEqual((self.ws / "billing/prices.py").read_bytes(), orig)

        # Markdown preflight output
        md, _ = self._cli("preflight", "billing/prices.py", "-", "--format", "markdown", stdin_text=candidate, expected=1)
        self.assertIn("## VibeDoc Architecture Preflight — FAIL", md)
        self.assertIn("billing/prices.py", md)

        # Stale base_digest returns exit 1 with status=stale
        stale_out, _ = self._cli(
            "preflight", "billing/prices.py", "-", "--base-digest", "0" * 64, stdin_text=candidate, expected=1
        )
        self.assertEqual(json.loads(stale_out)["status"], "stale")

    def test_impact_cli_and_invalid_repo_rules_fail_closed(self):
        out, _ = self._cli("impact", "billing/prices.py", "--symbol", "total", expected=0)
        imp = json.loads(out)
        self.assertEqual(imp["direct_importers"], ["checkout/order.py"])
        self.assertEqual(imp["python"]["direct_callers"][0]["caller"], "run")

        # Duplicate JSON key or unknown field in .vibedoc/arch-rules.json fails closed (exit 2)
        self._write(".vibedoc/arch-rules.json", '{"version": 1, "rules": [], "rules": []}')
        _, err = self._cli("arch", "check", expected=2)
        self.assertEqual(json.loads(err)["error_code"], "invalid_rules")

        # Desktop Rule Editor raw JSON array export format is also accepted
        self._write(".vibedoc/arch-rules.json", json.dumps([{"kind": "allow", "from": "ui", "to": "checkout"}]))
        ok_out, _ = self._cli("arch", "check", expected=0)
        ok_data = json.loads(ok_out)
        self.assertTrue(ok_data["passed"])
        self.assertEqual(ok_data["rules_count"], 1)


if __name__ == "__main__":
    unittest.main()
