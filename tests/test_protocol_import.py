# -*- coding: utf-8 -*-
"""
VibeDoc 项目目录一键导入 @AI:* 多 Agent 协作规范测试套件 (tests/test_protocol_import.py)
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Optional
from unittest import mock

import app as vibedoc_app
import core.protocol_import as proto

ROOT_DIR = Path(__file__).resolve().parent.parent


class TestProtocolImportCore(unittest.TestCase):
    def test_detect_languages_adapts_comment_syntax_and_handles_empty_dir(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-proto-empty-") as tmp:
            langs = proto.detect_workspace_languages(Path(tmp))
            ids = [x["id"] for x in langs]
            self.assertIn("python", ids)
            self.assertIn("javascript", ids)
            self.assertTrue(all(x["count"] == 0 for x in langs))

        with tempfile.TemporaryDirectory(prefix="vibedoc-proto-lang-") as tmp:
            ws = Path(tmp)
            (ws / "app.ts").write_text("export const x = 1;\n", encoding="utf-8")
            (ws / "theme.css").write_text("body { color: #000; }\n", encoding="utf-8")
            (ws / "schema.sql").write_text("SELECT 1;\n", encoding="utf-8")

            langs = proto.detect_workspace_languages(ws)
            by_id = {x["id"]: x for x in langs}
            self.assertEqual(by_id["typescript"]["open_example"], "// @AI:LOCK")
            self.assertEqual(by_id["typescript"]["end_example"], "// @AI:END")
            self.assertEqual(by_id["css"]["open_example"], "/* @AI:LOCK */")
            self.assertEqual(by_id["css"]["end_example"], "/* @AI:END */")
            self.assertEqual(by_id["sql"]["open_example"], "-- @AI:LOCK")

    def test_smart_detection_only_recommends_present_workspace_and_local_agents(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-proto-detect-") as tmp:
            ws = Path(tmp)
            (ws / "main.py").write_text("print(1)\n", encoding="utf-8")
            (ws / ".cursor").mkdir()
            (ws / ".github").mkdir()

            fake_tools = {"bins": {"claude"}, "apps": set()}
            with mock.patch.object(proto, "_detect_local_tools", return_value=fake_tools):
                status = proto.inspect_workspace_protocol(ws, lang_mode="bilingual", sync_mode="pointer")
                by_id = {t["id"]: t for t in status["targets"]}
                self.assertEqual(len(by_id), 7)

                # Detected / recommended: AGENTS.md (canonical), CLAUDE.md (CLI), Cursor (.cursor/), Copilot (.github/)
                self.assertTrue(by_id["agents_md"]["recommended_selected"])
                self.assertTrue(by_id["claude_md"]["recommended_selected"])
                self.assertTrue(by_id["cursor_mdc"]["recommended_selected"])
                self.assertTrue(by_id["copilot_md"]["recommended_selected"])

                # Undetected: GEMINI.md, Windsurf, Cline should NOT be auto-checked
                self.assertFalse(by_id["gemini_md"]["recommended_selected"])
                self.assertFalse(by_id["windsurf_md"]["recommended_selected"])
                self.assertFalse(by_id["cline_md"]["recommended_selected"])

                # Default apply (target_ids=None) writes ONLY recommended targets — zero clutter
                res = proto.apply_workspace_protocol(ws, target_ids=None, lang_mode="bilingual", sync_mode="pointer")
                self.assertTrue(res["ok"])
                self.assertEqual(res["counts"]["created"], 4)
                self.assertTrue((ws / "AGENTS.md").is_file())
                self.assertTrue((ws / "CLAUDE.md").is_file())
                self.assertTrue((ws / ".cursor" / "rules" / "vibedoc.mdc").is_file())
                self.assertTrue((ws / ".github" / "copilot-instructions.md").is_file())
                self.assertFalse((ws / "GEMINI.md").exists())
                self.assertFalse((ws / ".windsurf").exists())
                self.assertFalse((ws / ".clinerules").exists())

    def test_pointer_mode_single_source_of_truth_all_seven_targets_and_inline_upgrade(self):
        all_ids = [t["id"] for t in proto.PROTOCOL_TARGETS]
        with tempfile.TemporaryDirectory(prefix="vibedoc-proto-seven-") as tmp:
            ws = Path(tmp)
            (ws / "service.py").write_text("def run():\n    return 1\n", encoding="utf-8")

            # 1. Pointer mode (default)
            res = proto.apply_workspace_protocol(ws, target_ids=all_ids, lang_mode="bilingual", sync_mode="pointer")
            self.assertTrue(res["ok"])
            self.assertEqual(res["counts"]["created"], 7)

            agents_text = (ws / "AGENTS.md").read_text(encoding="utf-8")
            claude_text = (ws / "CLAUDE.md").read_text(encoding="utf-8")
            gemini_text = (ws / "GEMINI.md").read_text(encoding="utf-8")
            cursor_text = (ws / ".cursor" / "rules" / "vibedoc.mdc").read_text(encoding="utf-8")
            windsurf_text = (ws / ".windsurf" / "rules" / "vibedoc.md").read_text(encoding="utf-8")
            copilot_text = (ws / ".github" / "copilot-instructions.md").read_text(encoding="utf-8")
            cline_text = (ws / ".clinerules" / "vibedoc.md").read_text(encoding="utf-8")

            # AGENTS.md has the full canonical spec + syntax table
            self.assertIn("mode: full", agents_text)
            self.assertIn("# @AI:LOCK", agents_text)

            # Secondary agents use lightweight pointer + 5-line core summary
            for text in (claude_text, gemini_text, cursor_text, windsurf_text, copilot_text, cline_text):
                self.assertIn("mode: pointer", text)
                self.assertIn("AGENTS.md", text)
                self.assertIn("@AI:LOCK", text)
                self.assertIn("@AI:EDIT", text)
                self.assertIn("@AI:CONSTRAINT", text)
                self.assertIn("@AI:END", text)

            self.assertIn("@AGENTS.md", claude_text)
            self.assertTrue(cursor_text.startswith("---\n"))
            self.assertIn("alwaysApply: true", cursor_text)
            self.assertTrue(windsurf_text.startswith("---\n"))
            self.assertIn("trigger: always_on", windsurf_text)

            # 2. Idempotent re-run in pointer mode
            second = proto.apply_workspace_protocol(ws, target_ids=all_ids, lang_mode="bilingual", sync_mode="pointer")
            self.assertTrue(second["ok"])
            self.assertEqual(second["counts"]["up_to_date"], 7)
            self.assertEqual(second["counts"]["updated"], 0)

            # 3. Switch to inline mode -> AGENTS.md stays up_to_date, 6 secondary adapters upgrade to full
            inlined = proto.apply_workspace_protocol(ws, target_ids=all_ids, lang_mode="bilingual", sync_mode="inline")
            self.assertTrue(inlined["ok"])
            self.assertEqual(inlined["counts"]["up_to_date"], 1)
            self.assertEqual(inlined["counts"]["updated"], 6)
            self.assertIn("mode: full", (ws / "CLAUDE.md").read_text(encoding="utf-8"))
            self.assertIn("mode: full", (ws / "GEMINI.md").read_text(encoding="utf-8"))

    def test_safe_append_update_and_remove_preserve_user_rules_and_crlf(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-proto-merge-") as tmp:
            ws = Path(tmp)
            (ws / "index.js").write_text("export function hi() {}\n", encoding="utf-8")
            existing_agents = "# Team Rules\r\n\r\n- Always run tests.\r\n- Never commit secrets.\r\n"
            (ws / "AGENTS.md").write_bytes(existing_agents.encode("utf-8"))

            preview = proto.inspect_workspace_protocol(
                ws, lang_mode="zh", sync_mode="pointer", target_ids=["agents_md"], include_diff=True
            )
            t0 = preview["targets"][0]
            self.assertEqual(t0["action"], "append")
            self.assertEqual(t0["removed_lines"], 0)
            self.assertIn(proto.START_MARKER, t0["diff"])

            applied = proto.apply_workspace_protocol(ws, target_ids=["agents_md"], lang_mode="zh", sync_mode="pointer")
            self.assertTrue(applied["ok"])
            self.assertEqual(applied["counts"]["appended"], 1)

            after_append = (ws / "AGENTS.md").read_bytes().decode("utf-8")
            self.assertTrue(after_append.startswith(existing_agents))
            self.assertIn("\r\n", after_append)
            self.assertNotIn("\n", after_append.replace("\r\n", ""))

            trailing = "\r\n## Local Deployment Notes\r\nKeep this section untouched.\r\n"
            (ws / "AGENTS.md").write_bytes((after_append + trailing).encode("utf-8"))

            updated = proto.apply_workspace_protocol(ws, target_ids=["agents_md"], lang_mode="en", sync_mode="pointer")
            self.assertTrue(updated["ok"])
            self.assertEqual(updated["counts"]["updated"], 1)
            after_update = (ws / "AGENTS.md").read_bytes().decode("utf-8")
            self.assertIn("- Always run tests.", after_update)
            self.assertIn("Keep this section untouched.", after_update)
            self.assertIn("Mandatory Agent Behavior", after_update)
            self.assertNotIn("五大核心语义标签", after_update)

            removed = proto.remove_workspace_protocol(ws, target_ids=["agents_md"])
            self.assertTrue(removed["ok"])
            self.assertEqual(removed["counts"]["removed"], 1)
            after_remove = (ws / "AGENTS.md").read_bytes().decode("utf-8")
            self.assertNotIn(proto.START_MARKER, after_remove)
            self.assertNotIn(proto.END_MARKER, after_remove)
            self.assertIn("- Always run tests.", after_remove)
            self.assertIn("Keep this section untouched.", after_remove)

    def test_remove_deletes_auto_created_empty_shell_files(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-proto-del-") as tmp:
            ws = Path(tmp)
            proto.apply_workspace_protocol(
                ws, target_ids=["cursor_mdc", "windsurf_md", "claude_md"], lang_mode="bilingual", sync_mode="pointer"
            )
            self.assertTrue((ws / ".cursor" / "rules" / "vibedoc.mdc").is_file())
            self.assertTrue((ws / ".windsurf" / "rules" / "vibedoc.md").is_file())
            self.assertTrue((ws / "CLAUDE.md").is_file())

            rem = proto.remove_workspace_protocol(ws, target_ids=["cursor_mdc", "windsurf_md", "claude_md"])
            self.assertTrue(rem["ok"])
            self.assertEqual(rem["counts"]["deleted"], 3)
            self.assertFalse((ws / ".cursor" / "rules" / "vibedoc.mdc").exists())
            self.assertFalse((ws / ".windsurf" / "rules" / "vibedoc.md").exists())
            self.assertFalse((ws / "CLAUDE.md").exists())

    def test_legacy_clinerules_regular_file_fails_closed_safely(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-proto-clinefile-") as tmp:
            ws = Path(tmp)
            (ws / ".clinerules").write_text("legacy flat cline rules\n", encoding="utf-8")

            preview = proto.inspect_workspace_protocol(ws, target_ids=["cline_md"], include_diff=True)
            t0 = preview["targets"][0]
            self.assertEqual(t0["action"], "blocked")
            self.assertFalse(t0["can_apply"])
            self.assertFalse(t0["recommended_selected"])
            self.assertIn(".clinerules", t0["error"])
            self.assertEqual((ws / ".clinerules").read_text(encoding="utf-8"), "legacy flat cline rules\n")

    def test_malformed_marker_fails_closed_without_corrupting_file(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-proto-conflict-") as tmp:
            ws = Path(tmp)
            broken = f"# Rules\n\n{proto.START_MARKER}\nunclosed custom content\n"
            (ws / "CLAUDE.md").write_text(broken, encoding="utf-8")

            preview = proto.inspect_workspace_protocol(ws, target_ids=["claude_md"], include_diff=True)
            self.assertEqual(preview["targets"][0]["action"], "marker_conflict")
            self.assertFalse(preview["targets"][0]["can_apply"])

            applied = proto.apply_workspace_protocol(ws, target_ids=["claude_md"])
            self.assertFalse(applied["ok"])
            self.assertEqual(applied["counts"]["failed"], 1)
            self.assertEqual((ws / "CLAUDE.md").read_text(encoding="utf-8"), broken)

    def test_symlink_outside_workspace_is_blocked(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-proto-sym-") as tmp:
            root = Path(tmp)
            ws = root / "repo"
            ws.mkdir()
            outside = root / "outside_secret.md"
            outside.write_text("DO NOT TOUCH\n", encoding="utf-8")
            try:
                (ws / "AGENTS.md").symlink_to(outside)
            except OSError as err:
                self.skipTest(f"Symlink unavailable: {err}")

            res = proto.apply_workspace_protocol(ws, target_ids=["agents_md"])
            self.assertFalse(res["ok"])
            self.assertEqual(res["counts"]["failed"], 1)
            self.assertEqual(outside.read_text(encoding="utf-8"), "DO NOT TOUCH\n")

    def test_packaging_manifest_includes_protocol_importer(self):
        manifest = (ROOT_DIR / "packaging" / "app-files.txt").read_text(encoding="utf-8").splitlines()
        self.assertIn("core/protocol_import.py", manifest)
        self.assertIn("ui/protocol-import.js", manifest)


class TestProtocolImportHttpApi(unittest.TestCase):
    def _invoke(self, method: str, path: str, body: Optional[dict] = None):
        handler = vibedoc_app.VibeDocRequestHandler.__new__(vibedoc_app.VibeDocRequestHandler)
        handler.path = path
        handler.command = method
        handler.request_version = "HTTP/1.1"
        raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
        handler.headers = {
            "Content-Length": str(len(raw_body)),
            "Content-Type": "application/json",
        }
        handler.rfile = io.BytesIO(raw_body)
        handler.wfile = io.BytesIO()
        status_holder = {"code": 200}
        handler.send_response = lambda code, message=None: status_holder.__setitem__("code", code)
        handler.send_header = lambda k, v: None
        handler.end_headers = lambda: None
        if method == "GET":
            handler.do_GET()
        else:
            handler.do_POST()
        return status_holder["code"], json.loads(handler.wfile.getvalue().decode("utf-8"))

    def test_http_status_preview_apply_and_remove_lifecycle(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-proto-http-") as tmp:
            ws = Path(tmp)
            (ws / "main.py").write_text("print('ok')\n", encoding="utf-8")

            with mock.patch.object(vibedoc_app, "get_active_workspace", return_value=ws):
                code, st = self._invoke("GET", "/api/workspace/protocol/status?lang=bilingual&sync_mode=pointer")
                self.assertEqual(code, 200)
                self.assertTrue(st["ok"])
                self.assertEqual(st["sync_mode"], "pointer")
                self.assertEqual(st["total_targets"], 7)
                self.assertFalse(st["initialized"])

                code, prev = self._invoke(
                    "POST",
                    "/api/workspace/protocol/preview",
                    {"targets": ["agents_md", "gemini_md", "windsurf_md"], "lang": "zh", "sync_mode": "pointer"},
                )
                self.assertEqual(code, 200)
                self.assertEqual(len(prev["targets"]), 3)
                by_id = {t["id"]: t for t in prev["targets"]}
                self.assertEqual(by_id["agents_md"]["block_kind"], "full")
                self.assertEqual(by_id["gemini_md"]["block_kind"], "pointer")
                self.assertEqual(by_id["windsurf_md"]["block_kind"], "pointer")

                code, app_res = self._invoke(
                    "POST",
                    "/api/workspace/protocol/apply",
                    {"targets": ["agents_md", "gemini_md", "windsurf_md"], "lang": "zh", "sync_mode": "pointer"},
                )
                self.assertEqual(code, 200)
                self.assertTrue(app_res["ok"])
                self.assertTrue(app_res["status"]["initialized"])
                self.assertEqual(app_res["counts"]["created"], 3)

                code, rem_res = self._invoke(
                    "POST",
                    "/api/workspace/protocol/remove",
                    {"targets": ["agents_md", "gemini_md", "windsurf_md"], "lang": "zh", "sync_mode": "pointer"},
                )
                self.assertEqual(code, 200)
                self.assertTrue(rem_res["ok"])
                self.assertFalse(rem_res["status"]["initialized"])


if __name__ == "__main__":
    unittest.main()
