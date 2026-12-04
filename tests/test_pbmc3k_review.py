"""Compare the desktop review service with the independently calculated PBMC3K memberships."""

import csv
import hashlib
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.qc_preview import compute_qc_preview
from core.review_service import ReviewService


ROOT = Path(__file__).resolve().parents[1]
CASE = Path("examples/review_showcase/pbmc3k")
TARGET = (CASE / "qc_config.json").as_posix()


def identity(row):
    return row["dataset_id"], row["sample_id"], row["cell_id"]


class Pbmc3kReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.workspace = Path(temp.name) / "project"
        self.data = Path(temp.name) / "reviews"
        self.case = self.workspace / CASE
        shutil.copytree(ROOT / CASE, self.case)
        self.metrics = self.case / "qc_metrics.csv"
        self.reference = self.case / "reference_membership.csv"
        self.service = ReviewService(self.workspace, data_dir=self.data)

    def proposal(self, min_features=500, max_mito_pct=10):
        result = self.service.create_proposal(
            target_path=TARGET,
            field_updates={"min_features": min_features, "max_mito_pct": max_mito_pct},
        )
        return result["proposal"]["proposal_id"]

    def test_all_cell_identities_and_transitions_match_the_independent_reference(self):
        before = self.metrics.read_bytes()
        config = (self.workspace / TARGET).read_bytes()
        proposal_id = self.proposal()
        result = self.service.compute_proposal_qc_preview(proposal_id)
        self.assertTrue(result["ok"], result["preview"].get("error"))
        self.assertFalse(result["evidence"]["is_synthetic"])
        self.assertFalse(result["preview"]["is_synthetic_fixture"])
        self.assertFalse(result["preview"]["facts"]["downstream_analysis_run"])

        # Work from the persisted artifact that a second researcher would receive.
        reopened = ReviewService(self.workspace, data_dir=self.data)
        evidence = reopened.get_proposal_detail(proposal_id)["evidence"][0]
        self.assertEqual(evidence["validity_status"], "VALID")
        preview = evidence["artifact"]
        self.assertEqual(preview["input_digest"], hashlib.sha256(before).hexdigest())
        check = preview["reference_check"]
        self.assertEqual(check["status"], "VERIFIED")
        self.assertTrue(check["metrics_match"])
        self.assertEqual(check["compared_cells"], 2700)
        self.assertEqual(check["mismatch_count"], 0)
        self.assertEqual(check["expected_input_digest"], preview["input_digest"])
        self.assertEqual(check["reference_digest"], hashlib.sha256(self.reference.read_bytes()).hexdigest())
        self.assertEqual(check["reference_digest"], check["expected_reference_digest"])
        with self.reference.open(encoding="utf-8", newline="") as stream:
            reference = list(csv.DictReader(stream))
        expected = {identity(row): (row["baseline_kept"], row["candidate_kept"]) for row in reference}
        self.assertEqual(len(reference), len(expected), "Duplicate reference barcode")
        self.assertEqual(len(expected), 2700)
        self.assertEqual(len(preview["records"]), len(expected))
        observed = {
            identity(row["identity"]): (str(int(row["baseline_passed"])), str(int(row["candidate_passed"])))
            for row in preview["records"]
        }
        self.assertEqual(observed, expected)

        baseline = {cell for cell, (keep, _) in expected.items() if keep == "1"}
        candidate = {cell for cell, (_, keep) in expected.items() if keep == "1"}
        partitions = {
            "baseline_retained": baseline, "candidate_retained": candidate,
            "newly_retained": candidate - baseline, "newly_excluded": baseline - candidate,
            "always_retained": baseline & candidate, "always_excluded": expected.keys() - (baseline | candidate),
        }
        self.assertEqual((len(baseline), len(candidate), len(candidate - baseline), len(baseline - candidate)),
                         (2643, 2481, 25, 187))
        for name, cells in partitions.items():
            with self.subTest(group=name):
                self.assertEqual([identity(row) for row in preview["sets"][name]], sorted(cells))
                self.assertEqual(preview["totals"][name + "_count"], len(cells))
        self.assertEqual(self.metrics.read_bytes(), before)
        self.assertEqual((self.workspace / TARGET).read_bytes(), config)

    def test_user_thresholds_keep_preview_with_no_claim_of_reference_agreement(self):
        result = self.service.compute_proposal_qc_preview(self.proposal(min_features=400))
        self.assertTrue(result["ok"])
        preview = result["preview"]
        self.assertTrue(preview["approvable"])
        self.assertEqual(preview["totals"]["total_evaluated"], 2700)
        self.assertEqual(preview["reference_check"]["status"], "NOT_APPLICABLE")
        self.assertEqual(preview["reference_check"]["compared_cells"], 0)

    def test_changed_input_bytes_invalidate_approval_even_if_membership_is_unchanged(self):
        pid = self.proposal()
        result = self.service.compute_proposal_qc_preview(pid)
        self.assertEqual(result["preview"]["reference_check"]["status"], "VERIFIED")
        self.service.record_decision(pid, decision="approved", reason="Reviewed the verified sample")
        self.assertTrue(self.service.get_proposal_detail(pid, include_evidence_artifacts=False)["gate"]["can_apply"])
        # A trailing blank line leaves every cell and threshold unchanged.
        with self.metrics.open("ab") as stream:
            stream.write(b"\n")
        detail = self.service.get_proposal_detail(pid, include_evidence_artifacts=False)
        self.assertEqual(detail["evidence"][0]["validity_status"], "STALE")
        self.assertFalse(detail["gate"]["can_apply"])
        changed = self.service.compute_proposal_qc_preview(pid)["preview"]["reference_check"]
        self.assertEqual(changed["status"], "INPUT_CHANGED")
        self.assertFalse(changed["metrics_match"])
        self.assertEqual(changed["compared_cells"], 0)

    def test_damaged_bundled_reference_invalidates_receipt_and_prevents_verified_reuse(self):
        pid = self.proposal()
        # Represent replacing the installed reference without altering the actual bundle.
        installed_reference = self.data.parent / "installed_reference.csv"
        shutil.copyfile(self.reference, installed_reference)
        with patch("core.pbmc_reference.REFERENCE_PATH", installed_reference):
            first = self.service.compute_proposal_qc_preview(pid)
            self.assertEqual(first["preview"]["reference_check"]["status"], "VERIFIED")
            self.service.record_decision(pid, decision="approved", reason="Reviewed all cell identities")
            with installed_reference.open("ab") as stream:
                stream.write(b"\n")
            detail = self.service.get_proposal_detail(pid, include_evidence_artifacts=False)
            self.assertEqual(detail["evidence"][0]["validity_status"], "STALE")
            self.assertFalse(detail["gate"]["can_apply"])
            failed = self.service.compute_proposal_qc_preview(pid)
            self.assertFalse(failed["ok"])
            self.assertFalse(failed["preview"]["approvable"])
            self.assertEqual(failed["preview"]["reference_check"]["status"], "REFERENCE_UNAVAILABLE")
            self.assertEqual(failed["preview"]["error_code"], "pbmc_reference_unavailable")

    def test_swapped_barcodes_are_detected_even_when_all_counts_agree(self):
        def swap_two_cells(**kwargs):
            preview = compute_qc_preview(**kwargs)
            kept = preview["sets"]["newly_retained"][0]
            excluded = preview["sets"]["newly_excluded"][0]
            # A row-join error could assign the right QC decisions to the wrong barcodes.
            replacements = {identity(kept): dict(excluded), identity(excluded): dict(kept)}
            for row in preview["records"]:
                key = identity(row["identity"])
                if key in replacements:
                    row["identity"] = replacements[key]
            for group in preview["sets"].values():
                group[:] = [replacements.get(identity(cell), cell) for cell in group]
            return preview

        pid = self.proposal()
        first = self.service.compute_proposal_qc_preview(pid)
        self.assertEqual(first["preview"]["reference_check"]["status"], "VERIFIED")
        self.service.record_decision(pid, decision="approved", reason="Verified the original output")
        with patch("core.review_service.compute_qc_preview", side_effect=swap_two_cells):
            result = self.service.compute_proposal_qc_preview(pid)
        self.assertFalse(result["ok"])
        self.assertFalse(result["preview"]["approvable"])
        self.assertFalse(result["proposal"]["gate"]["can_apply"])
        self.assertEqual(result["preview"]["error_code"], "pbmc_reference_mismatch")
        self.assertEqual(result["preview"]["reference_check"]["status"], "MISMATCH")
        self.assertEqual(result["preview"]["reference_check"]["mismatch_count"], 2)
