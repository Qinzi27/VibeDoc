"""Git selection previews and proposals through the local HTTP handler."""

import io
import json
import unittest
from unittest.mock import patch

from tests import test_git_changes_api as git_api


PREVIEW = git_api.ROUTE + "/preview"
PROPOSE = git_api.ROUTE + "/proposal"
DEFINITION = git_api.ROUTE + "/definition"
QUEUE = git_api.overview.PROPOSALS
BASE = ("# @AI:LOCK price\ndef price():\n    return 'head price'\n# @AI:END\n"
        "\ndef note():\n    n = 3\n    # Format the note.\n    return 'head note' * n\n")
SAVED = BASE.replace("head", "local")


@unittest.skipUnless(git_api.GIT, "Requires local Git")
class GitSelectionApiTests(unittest.TestCase):
    def setUp(self):
        project = git_api.GitChangesApiTests()
        self.addCleanup(project.doCleanups)
        project.setUp()
        project.baseline()
        self.app, self.ws, self.get = project.app, project.ws, project.get
        self.git = project.git
        self.file = self.ws / git_api.PRICE
        self.file.write_bytes(BASE.encode())
        project.git("add", git_api.PRICE)
        project.git("commit", "-qm", "Two independent functions")
        self.file.write_bytes(SAVED.replace("\n", "\r\n").encode("utf-8-sig"))
        self.payload = {"path": git_api.PRICE, "scope": "workspace", "restore": [2],
                        "binding": self.get(git_api.ROUTE)["binding"]}
        self.definition = {"path": git_api.PRICE, "scope": "workspace", "binding": self.payload["binding"],
                           "name": "price", "side": "saved"}

    def post(self, route, data, status=200):
        cls = self.app.VibeDocRequestHandler
        handler = cls.__new__(cls)
        handler.path = route
        handler.command = "POST"
        handler.request_version = "HTTP/1.1"
        handler.requestline = f"POST {route} HTTP/1.1"
        body = json.dumps(data).encode()
        handler.headers = {"Content-Length": str(len(body)), "Content-Type": "application/json"}
        handler.rfile = io.BytesIO(body)
        handler.wfile = io.BytesIO()
        handler.do_POST()
        headers, raw = handler.wfile.getvalue().split(b"\r\n\r\n", 1)
        self.assertIn(f" {status} ".encode(), headers.splitlines()[0], raw)
        result = json.loads(raw)
        self.assertEqual(result["ok"], status == 200)
        return result

    def test_bound_definitions_include_unchanged_callers_and_exact_proposed_source(self):
        def contents():
            return {p: p.read_bytes() for p in self.ws.rglob("*") if p.is_file()}

        before = contents()
        peer = dict(self.definition, path="shop/order.py", name="total")
        for side in ("head", "saved"):
            row = self.post(DEFINITION, dict(peer, side=side))
            self.assertEqual(row["lines"], ["def total(): return price()"])
            self.assertEqual(row["definition_line"], 2)

        preview = self.post(PREVIEW, self.payload)
        proposed = dict(self.definition, side="proposed", restore=[2], preview_digest=preview["preview_digest"])
        for request, text in ((dict(self.definition, side="head"), BASE),
                              (self.definition, SAVED), (proposed, SAVED)):
            row = self.post(DEFINITION, request)
            for key in ("path", "name", "side", "binding"):
                self.assertEqual(row[key], request[key])
            self.assertEqual(row["workspace_path"], str(self.ws))
            self.assertEqual((row["start_line"], row["definition_line"], row["end_line"]), (2, 2, 3))
            self.assertEqual(row["lines"], text.splitlines()[1:3])
            self.assertFalse(row["truncated"])
            self.assertNotIn("def note", json.dumps(row))

        # The preview keeps price from disk but restores note from HEAD.
        note = self.post(DEFINITION, dict(proposed, name="note", candidate_text="def note(): return 0"))
        self.assertEqual(note["lines"], BASE.splitlines()[5:9])
        self.assertEqual(note["preview_digest"], preview["preview_digest"])
        self.assertEqual(contents(), before)
        self.assertEqual(self.get(QUEUE)["proposals"], [])

    def test_definition_rejects_stale_projects_and_mismatched_previews(self):
        preview = self.post(PREVIEW, self.payload)
        proposed = dict(self.definition, side="proposed", restore=[2], preview_digest=preview["preview_digest"])
        self.post(DEFINITION, dict(self.definition, side="proposed", restore=[2]), 409)
        self.post(DEFINITION, dict(proposed, preview_digest="0" * 64), 409)
        self.post(DEFINITION, dict(proposed, restore=[1]), 409)
        (self.ws / "shop/order.py").write_bytes(b"def total(): return 42\n")
        for request in (self.definition, dict(self.definition, side="head"), proposed):
            result = self.post(DEFINITION, request, 409)
            self.assertNotIn("lines", result)
        self.assertEqual(self.get(QUEUE)["proposals"], [])

    def test_definition_rejects_unknown_symbols_paths_bad_input_and_remote_projects(self):
        for invalid in ({"name": ["price"]}, {"path": True}, {"binding": 1}, {"side": {}}, {"side": "disk"},
                        {"side": "proposed", "restore": [True]}):
            with self.subTest(invalid=invalid):
                self.post(DEFINITION, dict(self.definition, **invalid), 400)
        for unknown in ({"name": "missing"}, {"path": "missing.py"}, {"path": "shop/../shop/price.py"},
                        {"path": str(self.file)}):
            with self.subTest(unknown=unknown):
                result = self.post(DEFINITION, dict(self.definition, **unknown), 404)
                self.assertNotIn("lines", result)
        with patch.object(self.app, "REMOTE_AGENT_MODE", True), patch("core.git_snapshot.capture") as read:
            self.post(DEFINITION, self.definition, 403)
            read.assert_not_called()
        with patch.object(self.app.REMOTE_SSH_MANAGER, "is_connected", return_value=True), \
                patch("core.git_snapshot.capture") as read:
            self.post(DEFINITION, self.definition, 403)
            read.assert_not_called()

    def test_impact_follows_only_selected_groups_and_saved_cross_file_callers(self):
        # Neither the renamed function nor its direct and indirect callers exist in HEAD.
        self.file.write_bytes(SAVED.replace("def note", "def label").encode())
        (self.ws / "shop/order.py").write_bytes(
            b"from .price import label, price\ndef total(): return price() + label()\n")
        (self.ws / "receipt.py").write_bytes(b"from shop.order import total\ndef render(): return total()\n")
        binding = self.get(git_api.ROUTE)["binding"]
        restore_note = dict(self.payload, binding=binding)
        preview = self.post(PREVIEW, restore_note)
        impact = preview["impact"]
        self.assertEqual(impact["status"], "ok")
        self.assertFalse(impact["at_risk_truncated"])
        self.assertEqual(impact["at_risk"], [
            {"source": "shop/order.py", "caller": "total", "target": git_api.PRICE, "callee": "label"}])
        analysis = impact["analysis"]
        self.assertEqual({f["name"]: f["status"] for f in analysis["functions"]},
                         {"label": "removed", "note": "added"})
        self.assertEqual(analysis["indirect"], [
            {"source": "receipt.py", "caller": "render", "via_path": "shop/order.py", "via": "total",
             "target": git_api.PRICE, "callee": "label", "status": "removed"}])
        self.assertNotIn("local price", json.dumps(impact))
        # Inspecting a removed function must not silently fall back to disk.
        proposed = dict(restore_note, side="proposed", name="label", preview_digest=preview["preview_digest"])
        self.post(DEFINITION, proposed, 404)
        saved = self.post(DEFINITION, dict(self.definition, binding=binding, name="label"))
        self.assertEqual(saved["lines"][0], "def label():")
        other = self.post(PREVIEW, dict(restore_note, restore=[1]))["impact"]
        self.assertEqual(other["at_risk"], [])
        self.assertEqual([f["name"] for f in other["analysis"]["functions"]], ["price"])
        self.assertEqual(self.get(QUEUE)["proposals"], [])

    def test_text_restore_has_no_python_impact(self):
        readme = self.ws / "README.md"
        readme.write_bytes(b"# Before\n")
        self.git("add", "README.md")
        self.git("commit", "-qm", "Markdown baseline")
        readme.write_bytes(b"# After\n")
        payload = dict(self.payload, path="README.md", binding=self.get(git_api.ROUTE)["binding"], restore=[1])
        result = self.post(PREVIEW, payload)
        self.assertIsNone(result["impact"])
        self.assertEqual(result["detail"]["candidate_text"], "# Before\n")

    @patch("core.parser.build_flowchart_outline", side_effect=AssertionError("Unexpected flowchart"))
    def test_keep_current_price_restore_only_note_and_require_approval(self, _outline):
        index = self.ws / ".git" / "index"
        original = (self.file.read_bytes(), index.read_bytes())
        detail = self.get(git_api.GitChangesApiTests.detail(self.payload["binding"]))["detail"]
        price, note = detail["groups"]
        self.assertEqual([price["id"], note["id"]], [1, 2])
        self.assertEqual((price["before_line"], price["after_line"]), (3, 3))
        self.assertEqual((price["removed"], price["added"], price["protected"]), (1, 1, ["LOCK"]))
        self.assertEqual((note["removed"], note["added"], note["protected"]), (1, 1, []))

        preview = self.post(PREVIEW, self.payload)
        expected = SAVED.replace("local note", "head note")
        self.assertEqual(preview["detail"]["base_text"], SAVED)
        self.assertEqual(preview["detail"]["candidate_text"], expected)
        self.assertEqual(self.get(QUEUE)["proposals"], [])
        self.assertEqual((self.file.read_bytes(), index.read_bytes()), original)

        created = self.post(PROPOSE, dict(self.payload, preview_digest=preview["preview_digest"]))
        svc = self.app.get_active_review_service()
        data = svc.get_proposal_detail(created["proposal_id"])
        self.assertEqual(data["revision"]["binding_digest"], created["revision_binding"])
        self.assertEqual(data["proposal"]["target_path"], git_api.PRICE)
        self.assertEqual(data["proposal"]["source_kind"], "external_unknown")
        self.assertFalse(data["proposal"]["verified_by_host"])
        self.assertTrue(data["policy"]["policy"]["require_per_revision_approval"])
        self.assertFalse(data["policy"]["policy"]["allow_task_authorization_apply"])
        self.assertEqual((data["base_text"], data["candidate_text"]), (SAVED, expected))
        candidate = svc.store.read_snapshot_bytes(data["revision"]["candidate_snapshot_id"])
        self.assertEqual(candidate, expected.replace("\n", "\r\n").encode("utf-8-sig"))
        self.assertFalse(data["gate"]["can_apply"])
        self.assertEqual(data["decisions"], [])
        denied = self.post(QUEUE + "/apply", {"proposal_id": created["proposal_id"], "revision": 1}, 422)
        self.assertEqual(denied["error_code"], "approval_required")
        self.assertEqual((self.file.read_bytes(), index.read_bytes()), original)

        self.post(QUEUE + "/decision", {"proposal_id": created["proposal_id"], "decision": "approved",
                                      "expected_binding_digest": created["revision_binding"],
                                      "reason": "Checked the exact preview"})
        self.assertEqual((self.file.read_bytes(), index.read_bytes()), original)
        self.post(QUEUE + "/apply", {"proposal_id": created["proposal_id"], "revision": 1,
                                    "idempotency_key": "test-selective-restore"})
        self.assertEqual(self.file.read_bytes(), candidate)
        self.assertEqual(index.read_bytes(), original[1])

    def test_excess_hunks_are_view_only_without_building_review_dependencies(self):
        with patch("core.git_changes._MAX_HUNKS", 1), patch(
                "core.content_adapters.extract_source_change_groups") as extract:
            detail = self.get(git_api.GitChangesApiTests.detail(self.payload["binding"]))["detail"]
            self.assertEqual(detail["candidate_text"], SAVED)
            self.assertEqual(detail["groups"], [])
            self.post(PREVIEW, dict(self.payload, restore=[1]), 422)
            extract.assert_not_called()

    def test_previews_preserve_unselected_groups_and_are_not_interchangeable(self):
        price_only = dict(self.payload, restore=[1])
        first = self.post(PREVIEW, price_only)
        self.assertEqual(first["detail"]["candidate_text"], SAVED.replace("local price", "head price"))
        both = self.post(PREVIEW, dict(self.payload, restore=[1, 2]))
        self.assertEqual(both["detail"]["candidate_text"], BASE)
        self.post(PROPOSE, self.payload, 409)
        self.post(PROPOSE, dict(self.payload, preview_digest=first["preview_digest"]), 409)
        self.post(PROPOSE, dict(self.payload, preview_digest="0" * 64), 409)
        self.assertEqual(self.get(QUEUE)["proposals"], [])

    def test_dependent_edits_in_one_function_are_restored_together(self):
        self.file.write_bytes(SAVED.replace("n = 3", "n = 4").encode())
        binding = self.get(git_api.ROUTE)["binding"]
        detail = self.get(git_api.GitChangesApiTests.detail(binding))["detail"]
        price, note = detail["groups"]
        self.assertEqual((price["id"], note["id"]), (1, 2))
        self.assertEqual((note["added"], note["removed"]), (2, 2))
        preview = self.post(PREVIEW, dict(self.payload, binding=binding, restore=[note["id"]]))
        self.assertEqual(preview["detail"]["candidate_text"], BASE.replace("head price", "local price"))

    def test_recheck_snapshot_after_preview_even_if_only_a_caller_changed(self):
        preview = self.post(PREVIEW, self.payload)
        (self.ws / "shop/order.py").write_bytes(b"def total(): return 2\n")
        self.post(PREVIEW, self.payload, 409)
        self.post(PROPOSE, dict(self.payload, preview_digest=preview["preview_digest"]), 409)
        self.assertEqual(self.get(QUEUE)["proposals"], [])

    def test_recheck_disk_bytes_during_proposal_creation(self):
        preview = self.post(PREVIEW, self.payload)
        service = self.app.get_active_review_service()
        create = service.create_proposal

        def change_file_before_read(**kwargs):
            self.file.write_bytes(SAVED.encode())  # Same text, changed BOM and newlines.
            return create(**kwargs)

        with patch.object(service, "create_proposal", side_effect=change_file_before_read):
            self.post(PROPOSE, dict(self.payload, preview_digest=preview["preview_digest"]), 409)
        self.assertEqual(self.file.read_bytes(), SAVED.encode())
        self.assertEqual(self.get(QUEUE)["proposals"], [])

    def test_invalid_group_ids_and_remote_requests_are_rejected(self):
        for restore in ([], [1, 1], [0], [-1], [3], ["1"], [True], [1.0], [None], "1"):
            with self.subTest(restore=restore):
                self.post(PREVIEW, dict(self.payload, restore=restore), 400)
        with patch.object(self.app, "REMOTE_AGENT_MODE", True), patch("core.git_snapshot.capture") as read:
            self.post(PREVIEW, self.payload, 403)
            self.post(PROPOSE, dict(self.payload, preview_digest="0" * 64), 403)
            read.assert_not_called()
        self.assertEqual(self.get(QUEUE)["proposals"], [])

    def test_whole_file_additions_removals_and_format_only_edits_are_not_selectable(self):
        self.file.write_bytes(BASE.replace("\n", "\r\n").encode("utf-8-sig"))
        (self.ws / "new.py").write_bytes(b"def new(): return 42\n")
        (self.ws / "old.py").unlink()
        binding = self.get(git_api.ROUTE)["binding"]
        for path in ("new.py", "old.py", git_api.PRICE):
            detail = self.get(git_api.GitChangesApiTests.detail(binding, path))["detail"]
            self.assertFalse(detail.get("groups"))
            self.post(PREVIEW, dict(self.payload, path=path, binding=binding, restore=[1]), 422)
        self.assertEqual(self.get(QUEUE)["proposals"], [])
