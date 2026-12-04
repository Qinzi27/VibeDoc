# -*- coding: utf-8 -*-
"""
VibeDoc 多视角流程图蓝图与双向骨架 DSL 测试套件 (Unit + HTTP Integration)
"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path

import app as vibedoc_app
import core.flowchart_blueprint as fb


SAMPLE_PY = '''# -*- coding: utf-8 -*-
"""Sample gateway service."""

# @AI:CONSTRAINT
# FORBID_IMPORT: subprocess
# @AI:END

# @AI:LOCK
def verify_signature(token: str) -> bool:
    """Validate HMAC request signature."""
    return bool(token)
# @AI:END

# @AI:EDIT
def dispatch_inference(token: str, payload: dict) -> dict:
    """Route verified inference payloads."""
    if not verify_signature(token):
        return {"ok": False}
    return {"ok": True, "payload": payload}
# @AI:END
'''

SAMPLE_HELPER_PY = '''# -*- coding: utf-8 -*-
"""Caller module importing gateway."""

from services.gateway import dispatch_inference


def run_job(token: str) -> dict:
    return dispatch_inference(token, {"job": 1})
'''


class FlowchartBlueprintCoreTests(unittest.TestCase):
    def test_dsl_roundtrip_is_lossless_across_all_fields(self):
        plan = fb.normalize_plan(
            {
                "id": "plan_arch",
                "title": "核心模块化架构",
                "perspective": "architecture",
                "description": "分层规划与契约边界",
                "default_view": "flow",
                "lanes": [
                    {"id": "ui_layer", "title": "交互入口层", "color": "accent"},
                    {"id": "core_layer", "title": "核心业务层", "color": "edit"},
                    {"id": "store_layer", "title": "持久化层", "color": "lock"},
                ],
                "nodes": [
                    {
                        "id": "shell",
                        "title": "前端工作台",
                        "lane_id": "ui_layer",
                        "status": "active",
                        "tag": "EDIT",
                        "summary": "承载多视角画布\n同步骨架文本",
                        "io": "Event -> API",
                        "linked_file": "ui/flowchart-studio.js",
                        "linked_block": "renderCanvas",
                    },
                    {
                        "id": "engine",
                        "title": "蓝图编排引擎",
                        "lane_id": "core_layer",
                        "status": "locked",
                        "tag": "LOCK",
                        "summary": "解析与序列化 DSL",
                        "io": "DSL <-> Plan",
                        "linked_file": "core/flowchart_blueprint.py",
                        "linked_block": "parse_dsl_to_plan",
                    },
                    {
                        "id": "disk_store",
                        "title": "本地原子存储",
                        "lane_id": "store_layer",
                        "status": "done",
                        "tag": "CONSTRAINT",
                        "summary": "",
                        "io": "JSON -> .vibedoc",
                        "linked_file": "",
                        "linked_block": "",
                    },
                ],
                "edges": [
                    {"from": "shell", "to": "engine", "kind": "flow", "label": "提交编辑"},
                    {"from": "engine", "to": "disk_store", "kind": "data", "label": "原子落盘"},
                    {"from": "shell", "to": "disk_store", "kind": "async", "label": "状态监听"},
                    {"from": "disk_store", "to": "engine", "kind": "contract", "label": "版本约束"},
                ],
            }
        )

        dsl = fb.serialize_plan_to_dsl(plan)
        parsed = fb.parse_dsl_to_plan(dsl, base_plan=plan)
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["warnings"], [])

        rt = parsed["plan"]
        self.assertEqual(rt["title"], plan["title"])
        self.assertEqual(rt["perspective"], plan["perspective"])
        self.assertEqual(rt["default_view"], plan["default_view"])
        self.assertEqual(rt["description"], plan["description"])
        self.assertEqual(rt["lanes"], plan["lanes"])
        self.assertEqual(rt["nodes"], plan["nodes"])
        self.assertEqual(
            [(e["from"], e["to"], e["kind"], e["label"]) for e in rt["edges"]],
            [(e["from"], e["to"], e["kind"], e["label"]) for e in plan["edges"]],
        )

    def test_dsl_forgiving_shorthand_and_warnings(self):
        dsl = """
        @title 快速规划草案
        @unknown_dir foo

        ## 输入层
        - API 网关 | 状态:开发中 | file:services/gateway.py
          接收外部请求并鉴权

        ## 处理层
        - billing | 计费核心 | tag:LOCK | status:已锁定

        API 网关 ==> billing : 已校验载荷
        billing -> ghost_node : 缺失目标
        billing -> billing : 自环应忽略
        """
        parsed = fb.parse_dsl_to_plan(dsl)
        self.assertTrue(parsed["ok"])
        plan = parsed["plan"]
        self.assertEqual(plan["title"], "快速规划草案")
        self.assertEqual(len(plan["lanes"]), 2)
        self.assertEqual(len(plan["nodes"]), 2)
        self.assertEqual(plan["nodes"][0]["status"], "active")
        self.assertEqual(plan["nodes"][0]["summary"], "接收外部请求并鉴权")
        self.assertEqual(plan["nodes"][1]["status"], "locked")
        self.assertEqual(plan["nodes"][1]["tag"], "LOCK")
        self.assertEqual(len(plan["edges"]), 1)
        self.assertEqual(plan["edges"][0]["kind"], "data")
        self.assertEqual(plan["edges"][0]["to"], "billing")
        self.assertEqual(len(parsed["warnings"]), 3)

    def test_topology_tiers_and_cycle_detection(self):
        dag_plan = fb.normalize_plan(
            {
                "lanes": [{"id": "l1", "title": "All"}],
                "nodes": [
                    {"id": "a", "title": "A", "lane_id": "l1"},
                    {"id": "b", "title": "B", "lane_id": "l1"},
                    {"id": "c", "title": "C", "lane_id": "l1"},
                ],
                "edges": [
                    {"from": "a", "to": "b", "kind": "flow"},
                    {"from": "b", "to": "c", "kind": "flow"},
                    {"from": "a", "to": "c", "kind": "flow"},
                ],
            }
        )
        topo = fb.compute_plan_topology(dag_plan)
        self.assertFalse(topo["has_cycle"])
        self.assertEqual(topo["node_tiers"], {"a": 0, "b": 1, "c": 2})

        cyc_plan = fb.normalize_plan(
            {
                "lanes": [{"id": "l1", "title": "All"}],
                "nodes": [
                    {"id": "x", "title": "X", "lane_id": "l1"},
                    {"id": "y", "title": "Y", "lane_id": "l1"},
                ],
                "edges": [
                    {"from": "x", "to": "y", "kind": "flow"},
                    {"from": "y", "to": "x", "kind": "flow"},
                ],
            }
        )
        cyc_topo = fb.compute_plan_topology(cyc_plan)
        self.assertTrue(cyc_topo["has_cycle"])
        self.assertEqual(set(cyc_topo["cycle_nodes"]), {"x", "y"})

    def test_live_file_and_block_bindings_and_workspace_seed(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-bp-") as tmp:
            ws = Path(tmp).resolve()
            (ws / "services").mkdir()
            (ws / "services" / "gateway.py").write_text(SAMPLE_PY, encoding="utf-8")
            (ws / "runner.py").write_text(SAMPLE_HELPER_PY, encoding="utf-8")

            # 1. File symbols listing & path traversal defense
            sym_info = fb.list_file_bindable_blocks(ws, "services/gateway.py")
            self.assertTrue(sym_info["ok"])
            self.assertTrue(sym_info["exists"])
            self.assertEqual(sym_info["tag_counts"].get("LOCK"), 1)
            self.assertEqual(sym_info["tag_counts"].get("EDIT"), 1)
            self.assertEqual(sym_info["tag_counts"].get("CONSTRAINT"), 1)
            sym_names = {b["symbol"] for b in sym_info["blocks"] if b["symbol"]}
            self.assertIn("verify_signature", sym_names)
            self.assertIn("dispatch_inference", sym_names)

            bad_sym = fb.list_file_bindable_blocks(ws, "../outside.py")
            self.assertFalse(bad_sym["ok"])

            # 2. Live bindings resolution across all 5 states
            plan = fb.normalize_plan(
                {
                    "lanes": [{"id": "core", "title": "Core"}],
                    "nodes": [
                        {"id": "n_block", "title": "Sig", "lane_id": "core", "linked_file": "services/gateway.py", "linked_block": "verify_signature"},
                        {"id": "n_file", "title": "Gateway", "lane_id": "core", "linked_file": "services/gateway.py"},
                        {"id": "n_missing", "title": "Gone", "lane_id": "core", "linked_file": "services/gateway.py", "linked_block": "nonexistent_fn"},
                        {"id": "n_uncreated", "title": "Future", "lane_id": "core", "linked_file": "services/future_mod.py"},
                        {"id": "n_unbound", "title": "Idea", "lane_id": "core"},
                    ],
                }
            )
            bindings = fb.resolve_blueprint_bindings(ws, plan)
            self.assertEqual(bindings["n_block"]["state"], "bound_block")
            self.assertEqual(bindings["n_block"]["matched_block"]["tag"], "LOCK")
            self.assertEqual(bindings["n_file"]["state"], "bound_file")
            self.assertEqual(bindings["n_file"]["tag_counts"]["EDIT"], 1)
            self.assertEqual(bindings["n_missing"]["state"], "block_missing")
            self.assertEqual(bindings["n_uncreated"]["state"], "uncreated")
            self.assertEqual(bindings["n_unbound"]["state"], "unbound")

            # 3. Auto-seed from workspace extracts real files & cross-file import edge
            seeded = fb.seed_plan_from_workspace(ws)
            linked_files = {n["linked_file"] for n in seeded["nodes"]}
            self.assertIn("services/gateway.py", linked_files)
            self.assertIn("runner.py", linked_files)
            self.assertGreaterEqual(len(seeded["edges"]), 1)

            # 4. Persistence lifecycle: create, switch, edit via DSL, export, delete
            res1 = fb.create_blueprint(ws, template="workspace")
            self.assertTrue(res1["ok"])
            self.assertTrue((ws / ".vibedoc" / "flowcharts.json").is_file())
            pid1 = res1["active_plan_id"]

            res2 = fb.create_blueprint(ws, template="roadmap", title="迭代视角")
            self.assertEqual(len(res2["plans"]), 2)
            pid2 = res2["active_plan_id"]
            self.assertNotEqual(pid1, pid2)

            switched = fb.set_active_blueprint(ws, pid1)
            self.assertEqual(switched["active_plan_id"], pid1)

            dsl_saved = fb.save_blueprint(
                ws,
                plan_id=pid2,
                dsl="@title 迭代视角 v2\n## 阶段一\n- gw | 网关 | file:services/gateway.py | block:dispatch_inference\n",
            )
            self.assertEqual(dsl_saved["active"]["plan"]["title"], "迭代视角 v2")
            self.assertEqual(dsl_saved["active"]["bindings"]["gw"]["state"], "bound_block")
            self.assertEqual(dsl_saved["active"]["bindings"]["gw"]["matched_block"]["tag"], "EDIT")

            exported = fb.export_blueprint_markdown(ws, plan_id=pid2)
            self.assertTrue(exported["ok"])
            self.assertIn("迭代视角 v2", exported["markdown"])
            self.assertIn("services/gateway.py", exported["markdown"])
            self.assertIn("dispatch_inference", exported["markdown"])

            deleted = fb.delete_blueprint(ws, pid2)
            self.assertEqual(len(deleted["plans"]), 1)
            self.assertEqual(deleted["active_plan_id"], pid1)


class FlowchartBlueprintHttpTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="vibedoc-bp-http-")
        self.ws = Path(self._tmp.name).resolve()
        (self.ws / "services").mkdir()
        (self.ws / "services" / "gateway.py").write_text(SAMPLE_PY, encoding="utf-8")
        (self.ws / "runner.py").write_text(SAMPLE_HELPER_PY, encoding="utf-8")

        self._orig_ws = vibedoc_app.WORKSPACE_STATE["dir"]
        vibedoc_app.WORKSPACE_STATE["dir"] = self.ws

    def tearDown(self):
        vibedoc_app.WORKSPACE_STATE["dir"] = self._orig_ws
        self._tmp.cleanup()

    def _req(self, method: str, path: str, body=None):
        raw = json.dumps(body).encode("utf-8") if body is not None else b""
        handler = vibedoc_app.VibeDocRequestHandler.__new__(vibedoc_app.VibeDocRequestHandler)
        handler.path = path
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

    def test_end_to_end_http_blueprint_flow(self):
        # 1. Empty initial state
        status, data = self._req("GET", "/api/flowchart/blueprints")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["plans"], [])
        self.assertIsNone(data["active"])

        # 2. Seed from workspace
        status, created = self._req("POST", "/api/flowchart/blueprints/create", {"template": "workspace", "lang": "zh"})
        self.assertEqual(status, 200)
        self.assertTrue(created["ok"])
        pid = created["active_plan_id"]
        self.assertGreaterEqual(len(created["active"]["plan"]["nodes"]), 2)

        # 3. Query file bindable symbols
        status, syms = self._req("GET", "/api/flowchart/file_symbols?path=services/gateway.py")
        self.assertEqual(status, 200)
        self.assertTrue(syms["exists"])
        self.assertTrue(any(b["symbol"] == "verify_signature" for b in syms["blocks"]))

        # 4. Dry-run DSL parse
        dsl_text = (
            "@title 双视角验证\n"
            "## 接入层 [color:accent]\n"
            "- runner | 任务入口 | status:active | file:runner.py | block:run_job\n"
            "## 网关层 [color:lock]\n"
            "- gw | 推理网关 | status:locked | tag:LOCK | file:services/gateway.py | block:verify_signature\n"
            "## 依赖连线\n"
            "runner ==> gw : 校验请求\n"
        )
        status, preview = self._req("POST", "/api/flowchart/dsl/parse", {"dsl": dsl_text})
        self.assertEqual(status, 200)
        self.assertEqual(preview["warnings"], [])
        self.assertEqual(preview["bindings"]["gw"]["state"], "bound_block")

        # 5. Save via DSL and verify export
        status, saved = self._req("POST", "/api/flowchart/blueprints/save", {"plan_id": pid, "dsl": dsl_text})
        self.assertEqual(status, 200)
        self.assertEqual(saved["active"]["plan"]["title"], "双视角验证")
        self.assertEqual(saved["active"]["bindings"]["runner"]["matched_block"]["symbol"], "run_job")

        status, exp = self._req("GET", f"/api/flowchart/export?plan_id={pid}&lang=zh")
        self.assertEqual(status, 200)
        self.assertIn("双视角验证", exp["markdown"])
        self.assertIn("verify_signature", exp["markdown"])

        # 6. Delete blueprint
        status, deleted = self._req("POST", "/api/flowchart/blueprints/delete", {"plan_id": pid})
        self.assertEqual(status, 200)
        self.assertEqual(deleted["plans"], [])


if __name__ == "__main__":
    unittest.main()
