"""Revision-bound architecture previews through the real HTTP request handler."""

import json
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from core import review_architecture
from tests import test_project_overview as overview


ROUTE = "/api/review/architecture"


class ReviewArchitectureApiTests(unittest.TestCase):
    def setUp(self):
        project = overview.ProjectOverviewTests()
        self.addCleanup(project.doCleanups)
        project.setUp()
        self.app, self.ws, self.write, self.get = project.app, project.ws, project.write, project.get
        self.svc = self.app.get_active_review_service()
        self.proposal = project.proposal

    @staticmethod
    def query(detail):
        return ROUTE + "?" + urlencode({
            "id": detail["proposal"]["proposal_id"], "binding": detail["revision"]["binding_digest"],
        })

    def test_example_closes_cycle_without_reading_workspace_or_creating_a_proposal(self):
        self.write("billing/prices.py", "private_workspace_marker = 1\n")
        before = {f: f.read_bytes() for f in self.ws.rglob("*") if f.is_file()}
        with patch.object(self.app, "_map_inventory", side_effect=AssertionError), \
                patch.object(self.app, "get_active_review_service", side_effect=AssertionError):
            response = self.get(ROUTE + "/example")
        self.assertNotIn("private_workspace_marker", json.dumps(response))
        graph = response["architecture"]
        self.assertEqual(graph["status"], "ok")
        self.assertEqual(graph["before"]["edges"], [
            {"from": "checkout/order.py", "to": "billing/prices.py", "kind": "import"}])
        self.assertCountEqual(graph["after"]["edges"], graph["before"]["edges"] + [
            {"from": "billing/prices.py", "to": "checkout/order.py", "kind": "import", "line": 1}])
        self.assertTrue(response["candidate_text"].splitlines()[0].startswith("from checkout.order import "))
        self.assertTrue(response["revision"]["diff_payload"]["diff_lines"])
        self.assertEqual(self.svc.list_proposals(), [])
        self.assertEqual(before, {f: f.read_bytes() for f in self.ws.rglob("*") if f.is_file()})

    def test_preview_adds_the_proposed_import_only_without_git_writes_or_decisions(self):
        detail = self.proposal()
        # A saved but uncommitted peer participates on both sides.
        self.write("shop/prices.py", "from .order import total\ndef price(): return 'private source marker'\n")
        before = {f: f.read_bytes() for f in self.ws.rglob("*") if f.is_file()}
        response = self.get(self.query(detail))
        self.assertEqual(response["workspace_path"], str(self.ws))
        self.assertEqual(response["proposal_id"], detail["proposal"]["proposal_id"])
        self.assertEqual(response["binding_digest"], detail["revision"]["binding_digest"])
        self.assertEqual(response["target_path"], "shop/order.py")
        self.assertEqual(response["revision"], 1)
        graph = response["architecture"]
        self.assertEqual(graph["status"], "ok")
        self.assertEqual(graph["before"]["edges"], [
            {"from": "shop/prices.py", "to": "shop/order.py", "kind": "import"}])
        self.assertCountEqual(graph["after"]["edges"], graph["before"]["edges"] + [
            {"from": "shop/order.py", "to": "shop/prices.py", "kind": "import", "line": 1}])
        for marker in ("private source marker", "private candidate", "def total():"):
            self.assertNotIn(marker, json.dumps(response))
        self.assertEqual(before, {f: f.read_bytes() for f in self.ws.rglob("*") if f.is_file()})
        after = self.svc.get_proposal_detail(response["proposal_id"])
        for key in ("gate", "history", "revision", "decisions", "checks", "receipts"):
            self.assertEqual(after[key], detail[key])

    def test_typescript_and_javascript_without_relaxing_python_only_impact(self):
        self.write("app/service.ts", "export const service = 1;\n")
        self.write("data/store.js", "import '../app/service.ts';\n")
        detail = self.svc.create_proposal(target_path="app/service.ts",
                                          candidate_text="// new edge\nimport '../data/store.js';\n")
        url = self.query(detail)
        graph = self.get(url)["architecture"]
        self.assertEqual(graph["status"], "ok")
        self.assertIn({"from": "app/service.ts", "to": "data/store.js", "kind": "import", "line": 2},
                      graph["after"]["edges"])
        for prefix in ("/api/review/impact", overview.MAP + "/diff"):
            self.assertEqual(self.get(url.replace(ROUTE, prefix), status=422)["error_code"], "unsupported_impact")
        self.write("settings.json", "{}")
        config = self.svc.create_proposal(target_path="settings.json", candidate_text='{"a":1}')
        self.assertEqual(self.get(self.query(config))["architecture"], {"status": "unsupported"})

    def test_invalid_inputs_and_workspaces_never_redirect_or_expand_the_scan(self):
        url = self.query(self.proposal())
        with patch.object(self.app, "_map_inventory") as scan:
            for bad in (ROUTE, ROUTE + "?id=x", ROUTE + "?binding=y", url + "&binding=",
                        url + "&scope=repo&scope=workspace", url + "&scope=invalid",
                        url + "&candidate_text=override", url + "&path=other.py"):
                self.get(bad, status=400)
            scan.assert_not_called()
        other = self.ws.parent / "other"
        other.mkdir()
        with patch.dict(self.app.WORKSPACE_STATE, dir=other):
            self.assertEqual(self.get(url, status=404)["error_code"], "proposal_not_found")
        with patch.multiple(self.app, ROOT_DIR=self.ws, DEFAULT_WORKSPACE=self.ws):
            self.assertEqual(self.get(url)["architecture"], {"status": "incomplete"})
            self.assertEqual(self.get(url + "&scope=repo")["architecture"]["status"], "ok")

    def test_no_result_for_drift_snapshot_damage_or_incomplete_scan(self):
        url = self.query(self.proposal())
        with patch.object(self.svc.store, "read_snapshot_bytes", return_value=b"corrupt"):
            self.assertEqual(self.get(url, status=409)["error_code"], "snapshot_missing")
        with patch.object(self.app, "_map_inventory", return_value=(
                ["shop/order.py"], {"truncated": True}, False, False)):
            self.assertEqual(self.get(url)["architecture"], {"status": "incomplete"})
        self.write("shop/order.py", "\ufeffdef total(): return 0\n")
        self.assertEqual(self.get(url)["architecture"], {"status": "stale"})

    def test_revise_or_reject_during_scan_invalidates_the_result(self):
        for action, error in (("revise", "stale_impact"), ("reject", "closed_proposal")):
            detail = self.proposal()
            pid = detail["proposal"]["proposal_id"]
            url = self.query(detail)
            preview = review_architecture.preview

            def change(*args, **kwargs):
                result = preview(*args, **kwargs)
                if action == "revise":
                    self.svc.revise_proposal(pid, candidate_text="def total(): return 7\n", recheck=True)
                else:
                    self.svc.record_decision(pid, decision="rejected")
                return result

            with self.subTest(action=action), patch.object(review_architecture, "preview", side_effect=change):
                self.assertEqual(self.get(url, status=409)["error_code"], error)
                self.assertEqual(self.get(url, status=409)["error_code"], error)

    def test_approved_proposal_can_be_previewed_until_applied(self):
        self.write("value.py", "value = 1\n")
        detail = self.svc.create_proposal(target_path="value.py", candidate_text="value = 2\n")
        pid = detail["proposal"]["proposal_id"]
        url = self.query(detail)
        self.svc.record_decision(pid, decision="approved")
        self.assertEqual(self.get(url)["architecture"]["status"], "ok")
        self.svc.apply_proposal(pid)
        self.assertEqual(self.get(url, status=409)["error_code"], "closed_proposal")

    def test_cold_preview_keeps_recovery_for_normal_startup(self):
        url = self.query(self.proposal())
        self.app.core.review_service.clear_review_service_cache()
        with patch.object(type(self.svc.store), "reconcile_pending_operations") as recover:
            self.assertEqual(self.get(url)["architecture"]["status"], "ok")
            recover.assert_not_called()
            self.app.get_active_review_service()
            recover.assert_called_once()

    def test_remote_never_forwards_proposal_or_scans_local_files(self):
        url = self.query(self.proposal())
        manager = self.app.REMOTE_SSH_MANAGER
        with patch.object(manager, "proxy_http") as proxy, patch.object(self.app, "_map_inventory") as scan:
            for agent in (False, True):
                with patch.object(self.app, "REMOTE_AGENT_MODE", agent), \
                     patch.object(manager, "is_connected", return_value=not agent):
                    self.assertEqual(self.get(url)["architecture"], {"status": "remote"})
            proxy.assert_not_called()
            scan.assert_not_called()
