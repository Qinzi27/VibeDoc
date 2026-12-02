# -*- coding: utf-8 -*-
"""
VibeDoc 跨文件多模块协作编排与语义文件浏览索引自动化测试套件。
"""

import io
import json
import tempfile
import unittest
from pathlib import Path

import app as vibedoc_app
from core.project import scan_workspace_files
from core.workspace_collab import (
    compile_multifile_bundle,
    scan_workspace_collab_index,
    suggest_multifile_working_set,
)


class MultiFileCollabTests(unittest.TestCase):
    """验收工作区语义索引、跨文件依赖发现、只读 API 折叠与多文件交接包编译。"""

    def _create_sample_workspace(self, root: Path):
        (root / "docs").mkdir(parents=True)
        (root / "services").mkdir(parents=True)

        (root / "docs" / "architecture.md").write_text(
            "---\n"
            "title: Payment Gateway Architecture Contract\n"
            "---\n\n"
            "# Payment Gateway Spec\n\n"
            "<!-- @AI:CONSTRAINT -->\n"
            "<!-- FORBID_IMPORT: requests, urllib3 -->\n"
            "<!-- @AI:END -->\n\n"
            "Core implementation lives in [router.py](../services/router.py) and `services/signer.py`.\n",
            encoding="utf-8",
        )

        (root / "services" / "signer.py").write_text(
            '"""HMAC request signing utilities."""\n\n'
            "import hashlib\n\n"
            "# @AI:LOCK sign_payload\n"
            "def sign_payload(secret: str, body: str) -> str:\n"
            '    """Compute deterministic SHA-256 signature."""\n'
            "    raw = f'{secret}::{body}'.encode('utf-8')\n"
            "    digest = hashlib.sha256(raw).hexdigest()\n"
            "    return digest[:16]\n"
            "# @AI:END\n",
            encoding="utf-8",
        )

        (root / "services" / "router.py").write_text(
            '"""Gateway request router module."""\n\n'
            "from services.signer import sign_payload\n\n"
            "# @AI:CONSTRAINT no_http\n"
            "# FORBID_IMPORT: httpx\n"
            "# @AI:END\n\n"
            "# @AI:EDIT dispatch_payment\n"
            "def dispatch_payment(amount: int, secret: str) -> dict:\n"
            '    """Route payment after signing."""\n'
            "    sig = sign_payload(secret, str(amount))\n"
            "    return {'amount': amount, 'sig': sig}\n"
            "# @AI:END\n\n"
            "# @AI:SKIP scratch\n"
            "# old debug note: ignore legacy_pay_hook()\n"
            "# @AI:END\n",
            encoding="utf-8",
        )

        (root / "services" / "worker.py").write_text(
            '"""Background job consumer."""\n\n'
            "from services.router import dispatch_payment\n\n"
            "def run_batch(items, secret):\n"
            "    return [dispatch_payment(x, secret) for x in items]\n",
            encoding="utf-8",
        )

    def test_workspace_index_extracts_governance_summaries_and_cross_file_edges(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            self._create_sample_workspace(ws)
            files = scan_workspace_files(ws, vibedoc_app.ROOT_DIR)
            idx = scan_workspace_collab_index(ws, files)

            self.assertTrue(idx["ok"])
            self.assertEqual(idx["summary"]["total_files"], 4)
            self.assertEqual(idx["summary"]["governed_files"], 3)
            self.assertEqual(idx["summary"]["edit_target_files"], 1)

            fm = idx["files_meta"]
            self.assertEqual(fm["docs/architecture.md"]["summary"], "Payment Gateway Architecture Contract")
            self.assertEqual(fm["services/router.py"]["governed_level"], "edit_target")
            self.assertEqual(fm["services/signer.py"]["governed_level"], "protected")
            self.assertEqual(fm["services/worker.py"]["governed_level"], "plain")

            edge_pairs = {(e["from"], e["to"]) for e in idx["edges"]}
            self.assertIn(("services/router.py", "services/signer.py"), edge_pairs)
            self.assertIn(("services/worker.py", "services/router.py"), edge_pairs)
            self.assertIn(("docs/architecture.md", "services/router.py"), edge_pairs)
            self.assertIn(("docs/architecture.md", "services/signer.py"), edge_pairs)

            # 自动关联发现：以 router.py 为中心应拉出上游 signer.py、下游 worker.py 与文档 architecture.md
            sug = suggest_multifile_working_set(idx, seed_path="services/router.py")
            sug_paths = [it["path"] for it in sug["items"]]
            self.assertEqual(sug_paths[0], "services/router.py")
            self.assertIn("services/signer.py", sug_paths)
            self.assertIn("services/worker.py", sug_paths)
            self.assertIn("docs/architecture.md", sug_paths)

    def test_multifile_bundle_compile_roles_missing_deps_and_token_savings(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            self._create_sample_workspace(ws)
            files = scan_workspace_files(ws, vibedoc_app.ROOT_DIR)

            # 刻意暂不纳入 worker.py 与 architecture.md，验证上下游缺失雷达提醒
            bundle = compile_multifile_bundle(
                ws,
                files,
                file_specs=[
                    {"path": "services/router.py", "role": "edit"},
                    {"path": "services/signer.py", "role": "reference"},
                ],
                mode="hard",
                task="为 dispatch_payment 添加负数金额校验，不修改 signer.py",
            )
            self.assertTrue(bundle["ok"])
            self.assertEqual(bundle["metrics"]["file_count"], 2)
            self.assertEqual(bundle["metrics"]["edit_file_count"], 1)
            self.assertEqual(bundle["metrics"]["readonly_file_count"], 1)
            self.assertEqual(bundle["metrics"]["edge_count"], 1)

            by_path = {f["path"]: f for f in bundle["files"]}
            # reference 角色应折叠实现体，仅暴露只读签名存根
            self.assertIn("READ-ONLY API SURFACE", by_path["services/signer.py"]["ai_text"])
            self.assertIn("def sign_payload", by_path["services/signer.py"]["ai_text"])
            self.assertNotIn("hashlib.sha256", by_path["services/signer.py"]["ai_text"])

            # edit 角色在 Hard 模式下应剥离 @AI:SKIP 噪音
            self.assertNotIn("legacy_pay_hook", by_path["services/router.py"]["ai_text"])

            # 依赖雷达应提醒未纳入的下游调用方 worker.py 与架构文档 architecture.md
            missing_paths = {m["path"] for m in bundle["missing_dependencies"]}
            self.assertIn("services/worker.py", missing_paths)
            self.assertIn("docs/architecture.md", missing_paths)

            # 跨文件交接 Prompt 与 JSON 契约完整
            self.assertIn("[CROSS-FILE DEPENDENCY TOPOLOGY]", bundle["system_prompt"])
            self.assertIn("services/router.py", bundle["handoff_prompt"])
            self.assertEqual(bundle["handoff_json"]["kind"], "vibedoc_multifile_handoff")
            self.assertEqual(bundle["handoff_json"]["global_contract"]["editable_files"], ["services/router.py"])

    def test_skill_package_multifile_orchestration(self):
        """回归测试多语言 Skill 子目录的跨文件模块识别、依赖推荐与联合编译编排。"""
        with tempfile.TemporaryDirectory(prefix="vibedoc-skill-mf-") as tmp:
            ws = Path(tmp).resolve()
            skill_root = ws / "examples" / "demo_skill"
            (skill_root / "scripts").mkdir(parents=True)
            (skill_root / "references").mkdir(parents=True)
            (skill_root / "SKILL.md").write_text(
                "---\nname: demo-skill\ndescription: Multi-file guardrail demo\n---\n\n"
                "See `scripts/policy_engine.py`, `scripts/edge_dispatcher.js`, and `references/policy_matrix.md`.\n",
                encoding="utf-8",
            )
            (skill_root / "README.md").write_text(
                "# Demo Skill\nCoordinates `scripts/policy_engine.py` and `scripts/verify_release.sh`.\n",
                encoding="utf-8",
            )
            (skill_root / "references" / "policy_matrix.md").write_text(
                "# Policy Matrix\n\n<!-- @AI:CONSTRAINT -->\nAll locked checks remain immutable.\n<!-- @AI:END -->\n",
                encoding="utf-8",
            )
            (skill_root / "scripts" / "policy_engine.py").write_text(
                "import hashlib\nimport hmac\n\n"
                "# @AI:LOCK\n"
                "def check_signature(secret: str, payload: str, sig: str) -> bool:\n"
                "    \"\"\"Verify gateway HMAC-SHA256 signature (security baseline).\"\"\"\n"
                "    if not secret or not payload or not sig:\n"
                "        return False\n"
                "    digest = hmac.new(\n"
                "        secret.encode('utf-8'),\n"
                "        payload.encode('utf-8'),\n"
                "        hashlib.sha256,\n"
                "    ).hexdigest()[:16]\n"
                "    return hmac.compare_digest(digest, sig.strip().lower())\n"
                "# @AI:END\n\n"
                "# @AI:SKIP\n"
                "# Historical benchmark notes that should be stripped during hard compilation:\n"
                "# - p50=11.4ms, p95=29.8ms, batch=16, drop_rate=0.0% across 50k replay events.\n"
                "# @AI:END\n\n"
                "# @AI:EDIT\n"
                "def evaluate_policy(text: str) -> str:\n"
                "    return 'allow' if len(text) < 200 else 'review'\n"
                "# @AI:END\n",
                encoding="utf-8",
            )
            (skill_root / "scripts" / "edge_dispatcher.js").write_text(
                "// @AI:EDIT\n"
                "export function dispatchEdge(payload) {\n"
                "  return { ok: true, payload };\n"
                "}\n"
                "// @AI:END\n",
                encoding="utf-8",
            )
            (skill_root / "scripts" / "verify_release.sh").write_text(
                "#!/usr/bin/env bash\n"
                "# @AI:LOCK\n"
                "python3 scripts/policy_engine.py\n"
                "# @AI:END\n",
                encoding="utf-8",
            )

            files = scan_workspace_files(ws, vibedoc_app.ROOT_DIR)
            idx = scan_workspace_collab_index(ws, files)
            skill_mod = next((m for m in idx["modules"] if "demo_skill" in m["id"]), None)
            self.assertIsNotNone(skill_mod)
            self.assertGreaterEqual(skill_mod["file_count"], 5)
            self.assertGreaterEqual(skill_mod["governed_count"], 3)

            sug = suggest_multifile_working_set(idx, module_id=skill_mod["id"], limit=8)
            self.assertGreaterEqual(len(sug["items"]), 4)
            bundle = compile_multifile_bundle(
                ws,
                files,
                file_specs=[{"path": it["path"], "role": it["role"]} for it in sug["items"]],
                mode="hard",
                task="Add elevated_length policy across gateway scripts",
            )
            self.assertTrue(bundle["ok"])
            self.assertGreater(bundle["metrics"]["saved_chars"], 0)
            self.assertGreaterEqual(bundle["metrics"]["edge_count"], 1)

    def test_http_endpoints_workspace_graph_and_multifile_api(self):
        orig_ws = vibedoc_app.WORKSPACE_STATE["dir"]
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            self._create_sample_workspace(ws)
            vibedoc_app.WORKSPACE_STATE["dir"] = ws

            def _call(method, route, body_obj=None):
                raw = json.dumps(body_obj).encode("utf-8") if body_obj is not None else b""
                handler = vibedoc_app.VibeDocRequestHandler.__new__(vibedoc_app.VibeDocRequestHandler)
                handler.path = route
                handler.command = method
                handler.request_version = "HTTP/1.1"
                handler.headers = {"Content-Length": str(len(raw))}
                handler.rfile = io.BytesIO(raw)
                handler.wfile = io.BytesIO()
                captured = {"status": None, "body": None}

                def _capture_json(data, status=200):
                    captured["status"] = status
                    captured["body"] = data

                handler._send_json = _capture_json
                if method == "GET":
                    handler.do_GET()
                else:
                    handler.do_POST()
                return captured["status"], captured["body"]

            try:
                st_files, ws_payload = _call("GET", "/api/files")
                self.assertEqual(st_files, 200)
                self.assertIn("file_meta", ws_payload)
                self.assertIn("modules", ws_payload)
                self.assertIn("services/router.py", ws_payload["file_meta"])

                st_graph, graph = _call("GET", "/api/workspace/graph")
                self.assertEqual(st_graph, 200)
                self.assertTrue(graph["ok"])
                self.assertGreaterEqual(graph["summary"]["edge_count"], 3)

                st_sug, sug = _call("POST", "/api/lab/multifile/suggest", {"seed_path": "services/router.py"})
                self.assertEqual(st_sug, 200)
                self.assertGreaterEqual(len(sug["items"]), 3)

                st_cmp, bundle = _call(
                    "POST",
                    "/api/lab/multifile/compile",
                    {
                        "files": [{"path": it["path"], "role": it["role"]} for it in sug["items"]],
                        "mode": "hard",
                        "task": "Verify multi-file compile endpoint",
                    },
                )
                self.assertEqual(st_cmp, 200)
                self.assertTrue(bundle["ok"])
                self.assertEqual(bundle["handoff_json"]["kind"], "vibedoc_multifile_handoff")
            finally:
                vibedoc_app.WORKSPACE_STATE["dir"] = orig_ws


if __name__ == "__main__":
    unittest.main()
