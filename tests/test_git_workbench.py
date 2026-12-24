"""End-to-end Git task provenance and native confirmation in disposable repositories."""

import json
import os
import secrets
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from core import git_tasks
from core.review_store import ReviewStore
from tests import test_git_changes_api as git_api

ROUTE = "/api/workspace/git/"
ORDER = "shop/order.py"
BASE = "from .price import price\ndef total(): return price()\n"
EDIT = BASE.replace("return price()", "return price() + 1")
REVISED = BASE.replace("return price()", "return price() + 2")


@unittest.skipUnless(git_api.GIT, "Local Git required")
class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        from tests import test_human_confirm_channel as native

        project = git_api.GitChangesApiTests()
        self.addCleanup(project.doCleanups)
        project.setUp()
        self.ws, self.app, self.get = project.ws, project.app, project.get
        self.git, self.write = project.git, project.write
        isolate = patch.dict(os.environ, {"HOME": str(self.ws.parent), "XDG_CONFIG_HOME": str(self.ws.parent)})
        isolate.start()
        self.addCleanup(isolate.stop)
        self.head = project.baseline()
        self.query = "?" + urlencode({"workspace": str(self.ws)})
        # Reuse the native channel's in-memory request helper with an actual
        # server identity, Host header, request bytes and confirmation secret.
        self.native = native.TestHumanConfirmChannel()
        self.native.secret = secrets.token_hex(32)
        self.confirm = {"X-VibeDoc-Confirm-Secret": self.native.secret}

    def tasks(self):
        return self.get(ROUTE + "tasks" + self.query)

    def post(self, payload, *, headers=None, status=200, route=ROUTE + "action"):
        actual, raw = self.native._call("POST", route, payload, headers=headers)
        self.assertEqual(actual, status, raw)
        self.assertNotIn(self.native.secret, raw.decode())
        return json.loads(raw)

    def test_cold_read_and_demo_or_human_proposals_do_not_make_ai_tasks(self):
        with patch.object(ReviewStore, "reconcile_pending_operations") as reconcile:
            self.assertEqual(self.tasks()["items"], [])
            reconcile.assert_not_called()
        service = self.app.get_active_review_service()
        for kwargs in ({"source_kind": "human"}, {"source_kind": "demo_simulator"},
                       {"source_kind": "model", "is_demo": True},
                       {"source_kind": "external_unknown", "metadata": {"claimed_source_kind": "demo_simulator"}}):
            service.create_proposal(target_path=ORDER, candidate_text=EDIT, **kwargs)
        self.assertEqual(git_tasks.report(service)["items"], [])
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_task_snapshot_tracks_current_revision_disk_index_and_commit_independently(self):
        service = self.app.get_active_review_service()
        auth = service.create_task_authorization(title="Adjust pricing", allowed_paths=[ORDER],
                                                 allowed_objects=["total"], operation="apply_in_scope")
        first = service.create_proposal(target_path=ORDER, candidate_text=EDIT, title="Refine total",
                                        source_kind="agent_workspace", task_auth_id=auth["auth_id"],
                                        reason="private review reason", metadata={"prompt": "private input"})
        pid = first["proposal"]["proposal_id"]
        old_binding = first["revision"]["binding_digest"]
        initial, = self.tasks()["items"]
        self.assertEqual(initial["binding_digest"], old_binding)
        current = service.revise_proposal(pid, candidate_text=REVISED, recheck=True)
        snapshot = self.tasks()
        self.assertEqual(snapshot["head"], self.head)
        row, = snapshot["items"]
        self.assertEqual((row["proposal_id"], row["revision"]), (pid, 2))
        self.assertEqual((row["task"], row["task_title"]), (auth["auth_id"], auth["title"]))
        self.assertTrue(row["verified_channel"])
        self.assertEqual(row["source"], "agent_workspace")
        self.assertNotEqual(row["binding_digest"], old_binding)
        self.assertEqual(row["binding_digest"], current["revision"]["binding_digest"])
        self.assertEqual((row["disk"], row["head"]), ("base", "base"))
        self.assertEqual((row["group_count"], row["added"], row["removed"]), (1, 1, 1))
        self.assertEqual(row["groups"][0]["base_span"], [2, 1])
        self.assertEqual(row["groups"][0]["cand_span"], [2, 1])
        self.assertFalse(row["groups"][0]["protected"])
        for marker in ("private review reason", "private input", "return price()", "candidate_text", "base_text"):
            self.assertNotIn(marker, json.dumps(snapshot))

        self.assertTrue(service.apply_proposal(pid, expected_revision=2)["applied"])
        applied, = self.tasks()["items"]
        self.assertEqual((applied["status"], applied["disk"], applied["head"]), ("applied", "candidate", "base"))
        self.git("add", ORDER)
        self.write(ORDER, EDIT)
        staged, = self.tasks()["items"]
        self.assertEqual((staged["disk"], staged["head"]), ("different", "base"))
        self.git("commit", "-qm", "Applied reviewed revision")
        committed = self.tasks()
        self.assertEqual(committed["head"], self.git("rev-parse", "HEAD"))
        self.assertNotEqual(committed["head"], self.head)
        final, = committed["items"]
        self.assertEqual((final["disk"], final["head"]), ("different", "candidate"))
        (self.ws / ORDER).unlink()
        missing, = self.tasks()["items"]
        self.assertEqual((missing["disk"], missing["head"]), ("unknown", "candidate"))
        self.assertFalse((self.ws / ORDER).exists())

    def test_http_source_claim_is_not_a_verified_channel_and_protected_code_is_not_exposed(self):
        detail = self.post({"target_path": git_api.PRICE, "source_kind": "agent_sandbox",
                            "candidate_text": git_api.BASE.replace("head marker", "private candidate"),
                            "title": "Adjust price", "reason": "internal reasoning",
                            "metadata": {"prompt": "sensitive input"}, "verified_by_host": True},
                           route="/api/review/proposals")
        row, = self.tasks()["items"]
        self.assertEqual(row["source"], "unknown")
        self.assertFalse(row["verified_channel"])
        self.assertEqual(row["task"], detail["proposal"]["proposal_id"])
        self.assertTrue(row["groups"][0]["protected"])
        for marker in ("head marker", "private candidate", "sensitive input", "internal reasoning"):
            self.assertNotIn(marker, json.dumps(row))

    def test_bounded_report_with_untracked_file_and_no_head_match(self):
        self.write("extra.py", "n = 1\n")
        service = self.app.get_active_review_service()
        for candidate in ("n = 2\n", "n = 3\n"):
            service.create_proposal(target_path="extra.py", candidate_text=candidate, source_kind="model")
        with patch.object(git_tasks, "LIMIT", 1):
            report = self.tasks()
        self.assertTrue(report["more"])
        self.assertEqual(report["limit"], 1)
        row, = report["items"]
        self.assertEqual((row["disk"], row["head"]), ("base", "unknown"))

    def test_native_confirmation_and_workspace_pin_are_required_before_index_mutation(self):
        self.write(ORDER, EDIT)
        status = self.get(ROUTE + "status" + self.query)
        payload = {"action": "stage", "confirmed": True, "workspace": str(self.ws),
                   "binding": status["binding"], "paths": [ORDER]}
        for headers in ({}, {"X-VibeDoc-Confirm-Secret": "incorrect"}):
            self.assertEqual(self.post(payload, headers=headers, status=403)["error_code"],
                             "human_confirmation_required")
        self.assertEqual(self.post(dict(payload, workspace="/other"), headers=self.confirm,
                                   status=409)["error_code"], "workspace_changed")
        with patch.object(self.app.REMOTE_SSH_MANAGER, "is_connected", return_value=True):
            self.assertEqual(self.post(payload, headers=self.confirm, status=403)["error_code"], "git_local_only")
        self.assertEqual(self.post(dict(payload, confirmed=False), headers=self.confirm,
                                   status=409)["error_code"], "git_action")
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
        result = self.post(payload, headers=self.confirm)
        self.assertEqual(result["files"][0]["index"], "M")
        self.assertEqual(self.git("diff", "--cached", "--name-only"), ORDER)
        self.assertEqual(self.post(payload, headers=self.confirm, status=409)["error_code"], "git_changed")
        self.post(dict(payload, action="unstage", binding=result["binding"]), headers=self.confirm)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
        self.assertEqual((self.ws / ORDER).read_text(encoding="utf-8"), EDIT)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.head)
