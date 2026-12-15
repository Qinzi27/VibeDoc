"""Exercise the project map and legacy graph through the local HTTP handler."""

import io
import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch


MAP = "/api/workspace/project-map"
PROPOSALS = "/api/review/proposals"


class ProjectOverviewTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.ws = self.root / "workspace"
        self.ws.mkdir()
        stack.enter_context(patch.dict(os.environ, {
            "VIBEDOC_DATA_DIR": str(self.root / "data"), "VIBEDOC_PACKAGED": "0",
        }))
        import app
        self.app = app
        stack.enter_context(patch.multiple(
            app, ROOT_DIR=self.root / "app", DEFAULT_WORKSPACE=self.root / "app",
            WORKSPACE_STATE={"dir": self.ws}, REMOTE_AGENT_MODE=False,
        ))
        stack.enter_context(patch.object(app.REMOTE_SSH_MANAGER, "is_connected", return_value=False))
        stack.enter_context(patch.object(app.core.review_service, "_SERVICE_CACHE", {}))

    def write(self, rel, text):
        target = self.ws / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def get(self, route=MAP, *, status=200):
        # Exercise routing, JSON serialization and response status without a TCP port.
        cls = self.app.VibeDocRequestHandler
        handler = cls.__new__(cls)
        handler.path = route
        handler.command = "GET"
        handler.request_version = "HTTP/1.1"
        handler.requestline = f"GET {route} HTTP/1.1"
        handler.headers = {}
        handler.rfile = io.BytesIO()
        handler.wfile = io.BytesIO()
        handler.do_GET()
        headers, body = handler.wfile.getvalue().split(b"\r\n\r\n", 1)
        self.assertIn(f" {status} ".encode(), headers.splitlines()[0], body)
        data = json.loads(body)
        self.assertEqual(data["ok"], status == 200)
        return data

    def proposal(self):
        self.write("shop/prices.py", "def price(): return 'private source marker'\n")
        self.write("shop/order.py", "def total(): return 0\n")
        return self.app.get_active_review_service().create_proposal(
            target_path="shop/order.py",
            candidate_text="from .prices import price\ndef total(): return price()  # private candidate\n",
        )

    @staticmethod
    def diff_route(row):
        return f"{MAP}/diff?id={row['proposal_id']}&binding={row['binding_digest']}"

    def test_packaged_example_is_read_only_and_separate_from_current_workspace(self):
        app_root = Path(__file__).resolve().parents[1]
        with patch.object(self.app, "ROOT_DIR", app_root):
            result = self.get(MAP + "/example")
        self.assertTrue(result["example"])
        diff = result["diff"]
        self.assertEqual(diff["status"], "ok")
        self.assertEqual(diff["scanned"], 2)
        self.assertEqual(diff["functions"][0]["name"], "order_summary")
        self.assertCountEqual([(e["callee"], e["status"]) for e in diff["calls"]],
                              [("calculate_discount", "removed"), ("invoice_total", "added")])
        self.assertEqual(list(self.ws.iterdir()), [])
        self.assertEqual(self.get(PROPOSALS)["proposals"], [])

    def test_diff_uses_listed_revision_and_does_not_write_or_expose_source(self):
        detail = self.proposal()
        row, = self.get(PROPOSALS)["proposals"]
        self.assertEqual(row["binding_digest"], detail["revision"]["binding_digest"])
        before = {p: p.read_bytes() for p in self.ws.rglob("*") if p.is_file()}
        with patch.object(self.app, "get_active_workspace", side_effect=[self.ws, self.root]) as active:
            response = self.get(self.diff_route(row))
        active.assert_called_once()
        self.assertEqual(response["workspace_path"], str(self.ws))
        for name in ("proposal_id", "target_path", "binding_digest"):
            self.assertEqual(response[name], row[name])
        diff = response["diff"]
        self.assertTrue(diff["ok"])
        self.assertEqual(diff["functions"], [
            {"name": "total", "status": "modified", "before_line": 1, "after_line": 2},
        ])
        self.assertEqual(diff["imports"], [
            {"source": "shop/order.py", "target": "shop/prices.py", "status": "added"},
        ])
        self.assertEqual(diff["calls"], [{
            "source": "shop/order.py", "caller": "total", "target": "shop/prices.py",
            "callee": "price", "status": "added",
        }])
        for marker in ("private source marker", "private candidate", "def total():"):
            self.assertNotIn(marker, json.dumps([row, response]))
        self.assertEqual(before, {p: p.read_bytes() for p in self.ws.rglob("*") if p.is_file()})
        after = self.get("/api/review/proposal?id=" + row["proposal_id"])
        for name in ("history", "gate", "checks", "decisions", "revision"):
            self.assertEqual(after[name], detail[name])

    def test_diff_rechecks_revision_after_scan_and_rejects_closed_proposals(self):
        self.proposal()
        service = self.app.get_active_review_service()
        first, = self.get(PROPOSALS)["proposals"]
        pid = first["proposal_id"]
        route = self.diff_route(first)
        engine = self.app.core.project_map
        scan = engine.build_project_map_diff

        def revise_during_scan(*args, **kwargs):
            result = scan(*args, **kwargs)
            service.revise_proposal(pid, candidate_text="def total(): return 2\n", recheck=True)
            return result

        with patch.object(engine, "build_project_map_diff", side_effect=revise_during_scan):
            self.assertEqual(self.get(route, status=409)["error_code"], "stale_impact")
        self.assertEqual(self.get(route, status=409)["error_code"], "stale_impact")
        latest, = self.get(PROPOSALS)["proposals"]
        self.assertNotEqual(first["binding_digest"], latest["binding_digest"])
        self.assertEqual(self.get(self.diff_route(latest))["diff"]["calls"], [])
        service.record_decision(pid, decision="rejected")
        self.assertEqual(self.get(self.diff_route(latest), status=409)["error_code"], "closed_proposal")

    def test_diff_requires_current_workspace_python_proposal_and_verified_snapshots(self):
        self.proposal()
        row, = self.get(PROPOSALS)["proposals"]
        for query in ("id=" + row["proposal_id"], "binding=" + row["binding_digest"]):
            self.assertEqual(self.get(f"{MAP}/diff?{query}", status=400)["error_code"], "missing_revision")
        route = self.diff_route(row)
        other = self.root / "other"
        other.mkdir()
        with patch.dict(self.app.WORKSPACE_STATE, dir=other):
            self.assertEqual(self.get(route, status=404)["error_code"], "proposal_not_found")
        service = self.app.get_active_review_service()
        with patch.object(service.store, "read_snapshot_bytes", return_value=b"changed"):
            self.assertEqual(self.get(route, status=409)["error_code"], "snapshot_missing")
        self.write("config.json", '{"amount":1}\n')
        service.create_proposal(target_path="config.json", candidate_text='{"amount":2}\n')
        config, = self.get(PROPOSALS + "?path=config.json")["proposals"]
        self.assertEqual(self.get(self.diff_route(config), status=422)["error_code"], "unsupported_impact")

    def test_diff_distinguishes_incomplete_inventory_and_disk_drift_from_no_changes(self):
        self.proposal()
        row, = self.get(PROPOSALS)["proposals"]
        route = self.diff_route(row)
        with patch.multiple(self.app, ROOT_DIR=self.ws, DEFAULT_WORKSPACE=self.ws):
            hidden = self.get(route)["diff"]
            self.assertTrue(self.get(route + "&scope=repo")["diff"]["ok"])
        # Adding a BOM changes only the bytes. This catches missing base_digest
        # wiring even when the engine sees identical normalized source.
        target = self.ws / row["target_path"]
        target.write_bytes(b"\xef\xbb\xbf" + target.read_bytes())
        drift = self.get(route)["diff"]
        self.write("tree/" * 13 + "omitted.py", "def omitted(): pass\n")
        partial = self.get(route)["diff"]
        for diff, status in ((hidden, "incomplete"), (drift, "stale"), (partial, "incomplete")):
            self.assertFalse(diff["ok"])
            self.assertEqual(diff["status"], status)
            for key in ("functions", "imports", "calls"):
                self.assertEqual(diff[key], [])

    def test_modules_and_direct_calls_share_one_import_edge(self):
        self.write("README.md", "[Checkout](shop/checkout.py#checkout)\n")
        self.write("shop/checkout.py", "from .rates import price\nfrom .rates import label\n"
                   "def checkout(): return price()\n")
        self.write("shop/rates.py", "# @AI:EDIT price\ndef price(): return 2\n# @AI:END\n"
                   "def label(): return 'private source marker'\n")
        self.write("shop/options.json", "{}")
        self.write("web/main.js", "import {format} from './format.js';\n")
        self.write("web/format.js", "export const format = String;\n")
        before = {p: p.read_bytes() for p in self.ws.rglob("*") if p.is_file()}
        result = self.get()
        self.assertEqual(result["workspace_path"], str(self.ws))
        self.assertFalse(result["can_include_app"])
        self.assertFalse(result["truncated"])
        files = {f["path"]: f for f in result["files"]}
        self.assertEqual(set(files), {p.relative_to(self.ws).as_posix() for p in before})
        self.assertEqual(files["README.md"]["module_id"], "__root__")
        self.assertEqual(files["shop/checkout.py"]["module_id"], "shop")
        self.assertEqual(files["shop/rates.py"]["tag_counts"]["EDIT"], 1)
        self.assertEqual(files["shop/options.json"]["language"], "JSON")
        self.assertEqual(files["web/main.js"]["language"], "JavaScript")
        self.assertCountEqual(result["edges"], [
            {"from": "README.md", "to": "shop/checkout.py", "kind": "doc_ref"},
            {"from": "web/main.js", "to": "web/format.js", "kind": "import"},
        ])
        python = result["python"]
        self.assertEqual(python["scanned"], 2)
        self.assertEqual(python["imports"], [{"source": "shop/checkout.py", "target": "shop/rates.py"}])
        self.assertEqual(python["calls"], [{
            "source": "shop/checkout.py", "caller": "checkout", "target": "shop/rates.py", "callee": "price",
        }])
        self.assertNotIn("private source marker", json.dumps(result))
        self.assertEqual(before, {p: p.read_bytes() for p in self.ws.rglob("*") if p.is_file()})

    def test_legacy_graph_keeps_imports_and_existing_depth(self):
        self.write("main.py", "from helper import total\n")
        self.write("helper.py", "def total(): return 42\n")
        deep = "src/one/two/three/four/five/deep.py"
        self.write(deep, "def nested(): return True\n")
        for folder in ("node_modules", "dist", ".git", "build", "venv", "__pycache__"):
            self.write(f"{folder}/ignored.py", "def ignored(): pass\n")
        result = self.get()
        self.assertFalse(result["truncated"])
        self.assertEqual({f["path"] for f in result["files"]}, {"main.py", "helper.py", deep})
        self.assertEqual(result["edges"], [])
        self.assertEqual(result["python"]["imports"], [{"source": "main.py", "target": "helper.py"}])
        # Packaged mode skips development hot reload of modules shared with other tests.
        with patch.object(self.app, "is_packaged_runtime", return_value=True):
            graph = self.get("/api/workspace/graph")
        self.assertEqual(set(graph["files_meta"]), {"main.py", "helper.py"})
        self.assertEqual(graph["summary"]["total_files"], 2)
        self.assertEqual(graph["modules"][0]["id"], "__root__")
        self.assertEqual(graph["edges"], [{"from": "main.py", "to": "helper.py", "kind": "import"}])

    def test_partial_scan_keeps_files_without_dangling_function_links(self):
        self.write("tree/" * 13 + "outside.py", "def ignored(): pass\n")
        self.write("main.py", "from broken import run\ndef start(): return run()\n")
        self.write("broken.py", "def run(:\n")
        self.write("docs/notes.md", "# Kept\n")
        result = self.get()
        self.assertTrue(result["truncated"])
        self.assertTrue(result["python"]["truncated"])
        self.assertEqual({f["path"] for f in result["files"]}, {"main.py", "broken.py", "docs/notes.md"})
        self.assertEqual(result["python"]["imports"], [])
        self.assertEqual(result["python"]["calls"], [])

    def test_symlink_files_and_directories_are_skipped(self):
        self.write("kept.py", "def show(): pass\n")
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "foreign.py").write_text("def foreign(): pass\n", encoding="utf-8")
        try:
            (self.ws / "linked.py").symlink_to(outside / "foreign.py")
            (self.ws / "linked").symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Symlinks unavailable")
        result = self.get()
        for files in (result["files"], result["python"]["files"]):
            self.assertEqual([f["path"] for f in files], ["kept.py"])

    def test_only_local_dev_workspace_can_expand_demo_to_repository(self):
        self.write("README.md", "# Demo\n")
        self.write("examples/demo/start.py", "def demo(): pass\n")
        self.write("app.py", "from core.feature import run\n")
        self.write("core/feature.py", "def run(): pass\n")
        demo = {"README.md", "examples/demo/start.py"}
        all_files = demo | {"app.py", "core/feature.py"}

        def check(scope, can_include_app, expected):
            result = self.get(MAP + scope)
            self.assertEqual(result["can_include_app"], can_include_app)
            self.assertEqual({f["path"] for f in result["files"]}, expected)
            self.assertEqual({f["path"] for f in result["python"]["files"]},
                             {rel for rel in expected if rel.endswith(".py")})

        check("", False, all_files)
        with patch.multiple(self.app, ROOT_DIR=self.ws, DEFAULT_WORKSPACE=self.ws):
            check("", True, demo)
            check("?scope=repo", True, all_files)
            check("", True, demo)
            with patch.object(self.app, "is_packaged_runtime", return_value=True):
                check("?scope=repo", False, demo)
            with patch.object(self.app, "REMOTE_AGENT_MODE", True):
                check("?scope=repo", False, demo)

    def test_request_uses_one_workspace_snapshot(self):
        self.write("first.py", "def f(): return 1\n")
        with patch.object(self.app, "get_active_workspace", side_effect=[self.ws, self.root]) as active:
            result = self.get()
        active.assert_called_once()
        self.assertEqual(result["workspace_path"], str(self.ws))
        self.assertEqual([f["path"] for f in result["python"]["files"]], ["first.py"])
