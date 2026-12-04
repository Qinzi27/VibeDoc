"""Regression tests for project-test approvals across upgrades, rechecks and revisions."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.content_adapters import run_source_checks
from core.review_service import ReviewError, ReviewService, compute_binding_digest


def project_test(checks):
    return next(check for check in checks if check["checker_id"] == "project_tests")


class ProjectTestEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.workspace = root / "project"
        self.workspace.mkdir()
        self.data = root / "reviews"
        self.target = self.workspace / "counting.py"
        self.base = "# @AI:EDIT count\ndef count():\n    return 2\n# @AI:END\n"
        self.candidate = self.base.replace("return 2", "return 3")
        self.target.write_text(self.base, encoding="utf-8")
        self.service = ReviewService(self.workspace, data_dir=self.data)

    def create(self, required=False):
        record = self.service.create_proposal(
            target_path="counting.py", candidate_text=self.candidate,
            policy_overrides={
                "test_command": [sys.executable, "-c", "from counting import count; assert count() == 3"],
                "require_tests": required, "test_timeout_sec": 5,
            },
        )
        self.assertEqual(record["policy"]["policy"]["test_timeout_sec"], 5)
        return record

    def install_legacy_record(self, status, required=False):
        record = self.create(required=required)
        rev = record["revision"]
        pid = rev["proposal_id"]
        store = self.service.store
        checks = store.list_check_results(pid, rev["revision"])
        old = project_test(checks)
        old.update(checker_version="1.0.0", status=status, waivable=True)
        if status != "NOT_RUN":
            old.update(handling="ALLOWED" if status == "PASS" else "NEEDS_REVIEW",
                       output_text="legacy test log", details={"command": ["old-test"]})
        store.replace_check_results(pid, rev["revision"], checks)
        versions = {c["checker_id"]: c["checker_version"] for c in checks}
        binding = compute_binding_digest(
            proposal_id=pid, revision=rev["revision"], target_path=record["proposal"]["target_path"],
            base_digest=rev["base_digest"], candidate_digest=rev["candidate_digest"],
            candidate_canonical_digest=rev["candidate_canonical_digest"], policy_id=rev["policy_id"],
            policy_digest=rev["policy_digest"], checker_versions=versions,
            required_evidence_digest=rev["required_evidence_digest"],
        )
        store.update_revision_bindings(pid, rev["revision"], checker_versions=versions, binding_digest=binding)
        store.save_decision(
            proposal_id=pid, revision=rev["revision"], decision="approved", actor_kind="human_ui",
            verified_by_host=True, reason="approved before upgrade", binding_digest=binding,
            base_digest=rev["base_digest"], candidate_digest=rev["candidate_digest"],
            policy_digest=rev["policy_digest"], waived_check_ids=["project_tests"] if required else [],
        )
        self.service = ReviewService(self.workspace, data_dir=self.data)
        return pid, old

    def test_old_test_and_approval_require_a_real_rerun_and_new_decision(self):
        pid, old = self.install_legacy_record("PASS")
        record = self.service.get_proposal_detail(pid)
        self.assertEqual(project_test(record["checks"])["recorded_status"], "PASS")
        self.assertEqual(project_test(record["checks"])["status"], "STALE")
        self.assertFalse(record["decisions"][0]["applies_to_current"])
        self.assertFalse(self.service.list_proposals()[0]["can_apply"])
        for action in (
            lambda: self.service.apply_proposal(pid),
            lambda: self.service.record_decision(pid, decision="approved"),
            lambda: self.service.record_decision(pid, decision="waiver", waived_check_ids=["project_tests"]),
            lambda: self.service.run_checks(pid),
        ):
            with self.assertRaises(ReviewError) as err:
                action()
            self.assertEqual(err.exception.code, "project_tests_stale")
        self.assertEqual(self.target.read_text(), self.base)
        checked = self.service.run_checks(pid, run_tests=True)
        self.assertEqual(project_test(checked["checks"])["status"], "PASS")
        self.assertFalse(checked["gate"]["authorized_by_decision"])
        self.service = ReviewService(self.workspace, data_dir=self.data)
        checked = self.service.get_proposal_detail(pid)
        receipts = [event["payload"].get("superseded_project_test") for event in checked["history"]]
        self.assertIn(old, receipts)
        self.service.record_decision(pid, decision="approved")
        self.assertTrue(self.service.apply_proposal(pid)["applied"])
        self.assertEqual(self.target.read_text(), self.candidate)

    def test_legacy_failure_and_error_are_stale_on_read(self):
        for status in ("FAIL", "ERROR"):
            with self.subTest(status=status):
                pid, _ = self.install_legacy_record(status)
                record = self.service.get_proposal_detail(pid)
                self.assertTrue(record["gate"]["project_tests_stale"])
                self.assertFalse(record["gate"]["authorized_by_decision"])
                self.assertEqual(project_test(record["checks"])["recorded_status"], status)

    def test_legacy_optional_not_run_decision_is_preserved(self):
        pid, _ = self.install_legacy_record("NOT_RUN")
        record = self.service.get_proposal_detail(pid)
        self.assertTrue(record["gate"]["can_apply"])
        self.assertTrue(record["decisions"][0]["applies_to_current"])

    def test_legacy_required_not_run_cannot_be_waived(self):
        pid, _ = self.install_legacy_record("NOT_RUN", required=True)
        record = self.service.get_proposal_detail(pid)
        self.assertFalse(record["gate"]["can_apply"])
        self.assertFalse(project_test(record["checks"])["waivable"])
        with self.assertRaises(ReviewError) as err:
            self.service.record_decision(pid, decision="waiver", waived_check_ids=["project_tests"])
        self.assertEqual(err.exception.code, "check_not_waivable")

    def test_refresh_preserves_executed_receipt_and_rerun_expires_approval(self):
        pid = self.create()["proposal"]["proposal_id"]
        first = self.service.run_checks(pid, run_tests=True)
        self.service.record_decision(pid, decision="approved")
        refresh = self.service.run_checks(pid)
        self.assertEqual(project_test(first["checks"]), project_test(refresh["checks"]))
        self.assertTrue(refresh["gate"]["can_apply"])
        second = self.service.run_checks(pid, run_tests=True)
        self.assertNotEqual(first["revision"]["binding_digest"], second["revision"]["binding_digest"])
        self.assertFalse(second["gate"]["authorized_by_decision"])
        prior = next(e["payload"]["superseded_project_test"] for e in second["history"]
                     if "superseded_project_test" in e["payload"])
        self.assertEqual(prior["details"], project_test(first["checks"])["details"])

    def test_slow_check_cannot_replace_a_new_revision(self):
        pid = self.create()["proposal"]["proposal_id"]
        def revise_during_check(**kwargs):
            self.service.revise_proposal(pid, candidate_text=self.candidate.replace("3", "4"), recheck=False)
            return run_source_checks(**kwargs)

        with patch("core.review_service.run_source_checks", side_effect=revise_during_check):
            with self.assertRaises(ReviewError) as err:
                self.service.run_checks(pid, run_tests=True)
        self.assertEqual(err.exception.code, "review_changed")
        record = self.service.get_proposal_detail(pid)
        self.assertEqual(record["revision"]["revision"], 2)
        self.assertFalse(record["checks"])
        self.assertEqual(project_test(self.service.store.list_check_results(pid, 1))["status"], "NOT_RUN")


if __name__ == "__main__":
    unittest.main()
