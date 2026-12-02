# -*- coding: utf-8 -*-
"""
VibeDoc 文件夹待定事项列表 (Per-Workspace Backlog) 单元测试与 HTTP 接口测试。
"""

import io
import json
import tempfile
import unittest
from pathlib import Path

import app as vibedoc_app
from core import backlog
from core.project import scan_workspace_files


class BacklogCoreTests(unittest.TestCase):
    """验收按文件夹独立存储、增删改排序、只读回退与 Markdown 导出。"""

    def test_lazy_load_does_not_create_files_and_isolates_workspaces(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-bl-a-") as dir_a, tempfile.TemporaryDirectory(
            prefix="vibedoc-bl-b-"
        ) as dir_b:
            ws_a = Path(dir_a)
            ws_b = Path(dir_b)

            initial = backlog.load_backlog(ws_a)
            self.assertTrue(initial["ok"])
            self.assertFalse(initial["persisted"])
            self.assertEqual(initial["items"], [])
            self.assertFalse((ws_a / ".vibedoc").exists())

            added = backlog.add_item(
                ws_a,
                title="提高 cjs 文件的可读能力",
                category="feature",
                priority="high",
                notes="优化 require / module.exports 展示",
                linked_file="core/languages.py",
                tags="cjs, 可读性",
            )
            self.assertTrue(added["ok"])
            self.assertTrue(added["persisted"])
            self.assertEqual(added["summary"]["total"], 1)
            self.assertEqual(added["summary"]["active"], 1)
            self.assertEqual(added["summary"]["by_category"]["feature"], 1)
            self.assertEqual(added["item"]["tags"], ["cjs", "可读性"])
            self.assertTrue((ws_a / ".vibedoc" / "backlog.json").exists())

            # .vibedoc 目录不应出现在项目文件树扫描结果中
            scanned = scan_workspace_files(ws_a, vibedoc_app.ROOT_DIR)
            self.assertFalse(any(".vibedoc" in p for p in scanned))

            # 另一个文件夹完全隔离
            other = backlog.load_backlog(ws_b)
            self.assertEqual(other["items"], [])
            self.assertFalse((ws_b / ".vibedoc").exists())

    def test_crud_reorder_clear_done_and_export(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-bl-crud-") as tmp:
            ws = Path(tmp)

            # 拒绝空标题
            bad = backlog.add_item(ws, title="   ")
            self.assertFalse(bad["ok"])

            r1 = backlog.add_item(ws, title="提高 cjs 文件的可读能力", category="feature", priority="high")
            r2 = backlog.add_item(ws, title="独立终端日志查看器", category="app", priority="medium")
            id1 = r1["item"]["id"]
            id2 = r2["item"]["id"]

            # 最新添加的排在最前面
            loaded = backlog.load_backlog(ws)
            self.assertEqual([it["id"] for it in loaded["items"]], [id2, id1])

            # 上下移动排序
            moved = backlog.reorder_items(ws, item_id=id1, direction="up")
            self.assertTrue(moved["ok"])
            self.assertEqual([it["id"] for it in moved["items"]], [id1, id2])

            # 更新状态、备注与防路径穿越 linked_file
            upd = backlog.update_item(
                ws,
                id2,
                {
                    "status": "done",
                    "notes": "已完成原型",
                    "linked_file": "../../etc/passwd",
                },
            )
            self.assertTrue(upd["ok"])
            self.assertEqual(upd["item"]["status"], "done")
            self.assertEqual(upd["item"]["linked_file"], "")
            self.assertEqual(upd["summary"]["done"], 1)
            self.assertEqual(upd["summary"]["active"], 1)

            # Markdown 导出包含中英文与分组
            md_zh = backlog.export_backlog_markdown(ws, lang="zh")
            self.assertTrue(md_zh["ok"])
            self.assertIn("提高 cjs 文件的可读能力", md_zh["markdown"])
            self.assertIn("独立终端日志查看器", md_zh["markdown"])
            self.assertIn("[x]", md_zh["markdown"])
            self.assertIn("待定功能", md_zh["markdown"])
            self.assertIn("待定应用", md_zh["markdown"])

            md_en = backlog.export_backlog_markdown(ws, lang="en")
            self.assertIn("Features / Enhancements", md_en["markdown"])
            self.assertIn("Apps / Modules", md_en["markdown"])

            # 清理已完成
            cleared = backlog.clear_done_items(ws)
            self.assertTrue(cleared["ok"])
            self.assertEqual(cleared["removed_count"], 1)
            self.assertEqual([it["id"] for it in cleared["items"]], [id1])

            # 删除剩余项
            deleted = backlog.delete_item(ws, id1)
            self.assertTrue(deleted["ok"])
            self.assertEqual(deleted["items"], [])

    def test_seeded_project_backlog_has_cjs_item(self):
        seeded = vibedoc_app.ROOT_DIR / ".vibedoc" / "backlog.json"
        if not seeded.is_file():
            self.skipTest("Seeded workspace .vibedoc/backlog.json is not present in clean checkout")
        data = backlog.load_backlog(vibedoc_app.ROOT_DIR)
        self.assertTrue(data["ok"])
        self.assertTrue(any("cjs" in it["title"].lower() for it in data["items"]))


class BacklogHttpApiTests(unittest.TestCase):
    """直接驱动 VibeDocRequestHandler 端到端验证 /api/backlog/* 路由与响应（无需绑定端口）。"""

    def setUp(self):
        self._orig_ws = vibedoc_app.WORKSPACE_STATE["dir"]
        self._tmp = tempfile.TemporaryDirectory(prefix="vibedoc-bl-http-")
        self.ws_dir = Path(self._tmp.name)
        vibedoc_app.WORKSPACE_STATE["dir"] = self.ws_dir

    def tearDown(self):
        vibedoc_app.WORKSPACE_STATE["dir"] = self._orig_ws
        self._tmp.cleanup()

    def _invoke_handler(self, method: str, path: str, payload=None):
        body = json.dumps(payload).encode("utf-8") if payload is not None else b""
        handler = vibedoc_app.VibeDocRequestHandler.__new__(vibedoc_app.VibeDocRequestHandler)
        handler.path = path
        handler.command = method
        handler.request_version = "HTTP/1.1"
        handler.headers = {"Content-Length": str(len(body))}
        handler.rfile = io.BytesIO(body)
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

    def test_http_endpoints_full_lifecycle(self):
        status, data = self._invoke_handler("GET", "/api/backlog")
        self.assertEqual(status, 200)
        self.assertEqual(data["items"], [])

        status, added = self._invoke_handler(
            "POST",
            "/api/backlog/add",
            {"title": "提高 cjs 文件的可读能力", "category": "feature", "priority": "high"},
        )
        self.assertEqual(status, 200)
        item_id = added["item"]["id"]

        status, updated = self._invoke_handler(
            "POST",
            "/api/backlog/update",
            {"id": item_id, "status": "in_progress", "notes": "补充 require 依赖图"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["item"]["status"], "in_progress")

        status, reordered = self._invoke_handler(
            "POST",
            "/api/backlog/reorder",
            {"id": item_id, "direction": "up"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(reordered["items"]), 1)

        status, exported = self._invoke_handler("GET", "/api/backlog/export?lang=zh")
        self.assertEqual(status, 200)
        self.assertIn("提高 cjs 文件的可读能力", exported["markdown"])

        status, missing = self._invoke_handler("POST", "/api/backlog/delete", {"id": "nonexistent"})
        self.assertEqual(status, 404)
        self.assertFalse(missing["ok"])

        status, deleted = self._invoke_handler("POST", "/api/backlog/delete", {"id": item_id})
        self.assertEqual(status, 200)
        self.assertEqual(deleted["items"], [])

        status, cleared = self._invoke_handler("POST", "/api/backlog/clear_done", {})
        self.assertEqual(status, 200)
        self.assertEqual(cleared["removed_count"], 0)


if __name__ == "__main__":
    unittest.main()
