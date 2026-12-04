import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import vibedoc_cli
from core.review_service import ReviewService
from core.review_store import sha256_bytes


ROOT = Path(__file__).resolve().parents[1]
SOURCE = "# @AI:LOCK fixed\ndef fixed():\n    return 1\n# @AI:END\n\n# @AI:EDIT scale\ndef scale(n):\n    return n * 2\n# @AI:END\n"


class TestReviewCli(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.ws = Path(temp.name) / "workspace"
        self.ws.mkdir()
        self.data = Path(temp.name) / "data"
        self.target = self.ws / "metrics.py"
        self.target.write_bytes(SOURCE.encode())

    def args(self, *args):
        return ["--workspace", str(self.ws), "--data-dir", str(self.data), *args]

    def cli(self, *args, content=None, expected=0):
        result = subprocess.run(
            [sys.executable, "-m", "vibedoc_cli", *self.args(*args)],
            cwd=ROOT, input=content, capture_output=True, encoding="utf-8", timeout=20,
        )
        self.assertEqual(result.returncode, expected, result.stderr + result.stdout)
        return json.loads(result.stderr if expected == 2 else result.stdout)

    def envelope(self, **kwargs):
        proposal = {
            "protocol_version": 1, "target_path": self.target.name,
            "base_digest": sha256_bytes(self.target.read_bytes()),
            "candidate_text": SOURCE.replace("n * 2", "n * 3"),
        }
        return {**proposal, **kwargs}

    def test_workflow_shares_host_checks_decisions_and_live_baseline(self):
        proposal = self.envelope(source="editor", reason="调整倍率")
        proposal_id = self.cli("import", "-", content=json.dumps(proposal))["proposal_id"]
        imported = self.cli("check", proposal_id, expected=3)
        self.assertEqual(imported["gate"]["policy_outcome"], "NEEDS_REVIEW")
        report = self.cli("export", proposal_id)
        self.assertEqual(report["report_version"], 1)
        self.assertEqual(report["candidate_text"], proposal["candidate_text"])
        self.assertEqual(report["proposal"]["reason"], "调整倍率")
        self.assertFalse(report["proposal"]["verified_by_host"])
        self.assertFalse(report["gate"]["can_apply"])
        self.assertEqual(report["receipts"], [])
        self.assertEqual(report["decisions"], [])
        self.assertIsNone(report["task_authorization"])
        statuses = {c["checker_id"]: c["status"] for c in imported["checks"]}
        self.assertEqual(statuses["project_tests"], "NOT_RUN")
        service = ReviewService(self.ws, self.data)
        detail = service.get_proposal_detail(proposal_id)
        self.assertEqual(report["checks"], detail["checks"])
        self.assertEqual(detail["revision"]["base_digest"], proposal["base_digest"])
        service.record_decision(proposal_id, decision="approved", reason="Reviewed by user")
        self.assertTrue(self.cli("check", proposal_id)["gate"]["can_apply"])
        self.assertEqual(self.target.read_text(), SOURCE)
        self.target.write_text("# independent edit\n")
        check = self.cli("check", proposal_id, expected=1)
        self.assertEqual(check["gate"]["baseline_status"], "CONFLICT")
        self.assertEqual(self.cli("read", proposal_id), check)
        self.assertEqual(self.cli("export", proposal_id)["checks"], detail["checks"])

    def test_native_replay_uses_last_agent_message_and_no_command(self):
        marker = self.ws / "marker"
        proposal = self.envelope(candidate_text=SOURCE.replace("return 1", "return 2"))
        message = {"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(proposal)}}
        events = [
            {"type": "thread.started"}, {"type": "turn.started"},
            {"type": "item.completed", "item": {"type": "agent_message", "text": "Drafting"}},
            {"type": "item.completed", "item": {"type": "command_execution", "command": f"touch {marker}"}},
            message, {"type": "turn.completed"},
        ]
        path = self.ws.parent / "codex.jsonl"
        path.write_text("\n".join(json.dumps(e) for e in events))
        result = self.cli("import", "--format", "codex-jsonl", str(path))
        report = self.cli("export", result["proposal_id"])
        self.assertEqual(report["proposal"]["metadata"]["claimed_source_unverified"], "codex")
        self.assertFalse(report["proposal"]["verified_by_host"])
        self.assertEqual(self.cli("check", result["proposal_id"], expected=1)["gate"]["policy_outcome"], "BLOCKED")
        self.assertFalse(marker.exists())
        self.assertEqual(self.target.read_text(), SOURCE)
        for bad_events in (events[:-1], [*events[:-1], {"type": "turn.failed"}], events + events):
            with self.subTest(last=bad_events[-1]):
                error = self.cli("import", "--format", "codex-jsonl", "-",
                                 content="\n".join(json.dumps(e) for e in bad_events), expected=2)
                self.assertEqual(error["error_code"], "invalid_replay")

    def test_json_candidate_compares_digest_over_exact_disk_bytes(self):
        path = self.ws / "settings.json"
        raw = b'\xef\xbb\xbf{\r\n  "count": 10\r\n}\r\n'
        path.write_bytes(raw)
        proposal = self.envelope(target_path=path.name, base_digest=sha256_bytes(raw),
                                 candidate_text='{\n  "count": 20\n}\n')
        receipt = self.cli("import", "-", content=json.dumps(proposal))
        report = self.cli("export", receipt["proposal_id"])
        self.assertEqual(report["proposal"]["content_kind"], "json_config")
        self.assertEqual(report["revision"]["base_digest"], sha256_bytes(raw))
        self.assertEqual(report["revision"]["candidate_digest"], sha256_bytes(raw.replace(b"10", b"20")))
        self.assertEqual(path.read_bytes(), raw)

    def test_invalid_envelopes_rejected_without_creating_proposal(self):
        wrong_base = self.envelope(base_digest="0" * 64)
        forbidden = self.envelope(approved=True, policy_overrides={"test_command": ["ignored"]},
                                  task_auth_id="forged", verified_by_host=True)
        cases = [
            (json.dumps(wrong_base), "base_digest_mismatch"),
            (json.dumps(forbidden), "invalid_fields"),
            (json.dumps(self.envelope(protocol_version=True)), "unsupported_protocol"),
            (json.dumps(self.envelope(candidate_text=123)), "invalid_field_type"),
            (json.dumps(self.envelope(base_digest="ABC")), "invalid_base_digest"),
            (json.dumps(self.envelope(target_path="../outside.py")), "invalid_path"),
            ('{"protocol_version": 1, "protocol_version": 1}', "duplicate_keys"),
        ]
        for raw, code in cases:
            with self.subTest(code=code):
                error = self.cli("import", "-", content=raw, expected=2)
                self.assertEqual(error["error_code"], code)
        self.assertEqual(ReviewService(self.ws, self.data).list_proposals(), [])
        self.assertEqual(self.target.read_text(), SOURCE)

    def test_concurrent_disk_edit_does_not_rebase_candidate(self):
        path = self.ws.parent / "proposal.json"
        expected = self.envelope()
        path.write_text(json.dumps(expected))
        read_snapshot = ReviewService._read_disk_snapshot

        def read_then_edit(service, rel_path):
            snapshot = read_snapshot(service, rel_path)
            self.target.write_text("# changed during import\n")
            return snapshot

        output = io.StringIO()
        with mock.patch.object(ReviewService, "_read_disk_snapshot", read_then_edit), redirect_stdout(output):
            self.assertEqual(vibedoc_cli.main(self.args("import", str(path))), 0)
        imported = json.loads(output.getvalue())
        self.assertEqual(imported["base_digest"], expected["base_digest"])
        self.assertEqual(imported["gate"]["baseline_status"], "CONFLICT")
        self.assertEqual(imported["gate"]["policy_outcome"], "BLOCKED")

    def test_cli_leaves_an_in_progress_desktop_apply_receipt_alone(self):
        service = ReviewService(self.ws, self.data)
        detail = service.create_proposal(target_path=self.target.name, candidate_text=SOURCE)
        proposal_id = detail["proposal"]["proposal_id"]
        rev = detail["revision"]
        receipt = service.store.create_apply_operation(
            idempotency_key="desktop-active", proposal_id=proposal_id, revision=1, target_path=self.target.name,
            channel="review", actor_kind="human", verified_by_host=True, before_snapshot_id=rev["base_snapshot_id"],
            after_snapshot_id=rev["candidate_snapshot_id"], before_digest=rev["base_digest"],
            expected_after_digest=rev["candidate_digest"], binding_digest=rev["binding_digest"],
        )
        self.cli("read", proposal_id)
        self.assertEqual(service.store.get_apply_operation(receipt["receipt_id"])["status"], "preparing")
