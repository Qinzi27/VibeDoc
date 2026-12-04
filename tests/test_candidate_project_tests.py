"""Run project tests through the proposal API and check which revision they see."""

import codecs
import hashlib
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from core.review_service import ReviewError, ReviewService


class CandidateProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.workspace = self.root / "project"
        package = self.workspace / "analysis"
        package.mkdir(parents=True)
        (package / "__init__.py").touch()
        self.dependency = package / "defaults.py"
        self.dependency.write_bytes(b"BASE = 2\n")
        self.target = package / "scoring.py"
        source = (
            "from .defaults import BASE\n\n"
            "# @AI:EDIT score\n"
            "def score():\n"
            "    return BASE\n"
            "# @AI:END\n"
        )
        self.candidate = source.replace("return BASE", "return BASE + 1")
        self.baseline_bytes = codecs.BOM_UTF8 + source.replace("\n", "\r\n").encode()
        self.target.write_bytes(self.baseline_bytes)
        self.service = ReviewService(self.workspace, data_dir=self.root / "reviews")
        self.command = [sys.executable, "-B", "check_result.py"]

    def proposal(self, test_script, command=None):
        (self.workspace / "check_result.py").write_text(test_script, encoding="utf-8")
        record = self.service.create_proposal(
            target_path="analysis/scoring.py",
            candidate_text=self.candidate,
            policy_overrides={
                "require_tests": True,
                "test_command": command if command is not None else self.command,
            },
        )
        return record["proposal"]["proposal_id"]

    def check(self, pid):
        detail = self.service.run_checks(pid, run_tests=True)
        result = next(c for c in detail["checks"] if c["checker_id"] == "project_tests")
        self.assertEqual(self.target.read_bytes(), self.baseline_bytes)
        return result, detail

    def test_passing_baseline_cannot_mask_failing_candidate(self):
        pid = self.proposal("from analysis.scoring import score\nassert score() == 2\n")
        check, detail = self.check(pid)
        self.assertEqual(check["status"], "FAIL", check)
        self.assertIn("AssertionError", check["output_text"])
        self.assertEqual(check["checked_digest"], detail["revision"]["candidate_digest"])
        self.assertFalse(detail["gate"]["can_apply"])

    def test_passing_candidate_runs_in_its_own_project_with_exact_bytes(self):
        pid = self.proposal(
            "from pathlib import Path\n"
            "from hashlib import sha256\n"
            "from analysis.scoring import score\n"
            "print(sha256(Path('analysis/scoring.py').read_bytes()).hexdigest())\n"
            "assert score() == 3\n"
            "Path('test-output.txt').write_text('done')\n"
        )
        check, detail = self.check(pid)
        self.assertEqual(check["status"], "PASS", check)
        candidate_bytes = codecs.BOM_UTF8 + self.candidate.replace("\n", "\r\n").encode()
        digest = hashlib.sha256(candidate_bytes).hexdigest()
        self.assertEqual(detail["revision"]["candidate_digest"], digest)
        self.assertIn(digest, check["output_text"])
        self.assertEqual(check["details"]["tested_candidate_digest"], digest)
        self.assertRegex(check["details"]["input_tree_digest"], r"^[0-9a-f]{64}$")
        self.assertFalse((self.workspace / "test-output.txt").exists())

    def test_timeout_leaves_workspace_unchanged_and_blocks_required_test(self):
        pid = self.proposal(
            "from pathlib import Path\nimport time\n"
            "Path('test-output.txt').touch()\ntime.sleep(5)\n"
        )
        self.service.update_proposal_policy(pid, {"test_timeout_sec": 1})
        check, detail = self.check(pid)
        self.assertEqual(check["status"], "ERROR", check)
        self.assertFalse(detail["gate"]["can_apply"])
        self.assertFalse((self.workspace / "test-output.txt").exists())

    def test_missing_runner_blocks_required_test(self):
        pid = self.proposal("", command=["vibedoc-nonexistent-test-runner-for-fixture"])
        check, detail = self.check(pid)
        self.assertEqual(check["status"], "ERROR", check)
        self.assertFalse(detail["gate"]["can_apply"])

    def test_symlink_to_external_file_stops_command_before_it_runs(self):
        external = self.root / "external-data.txt"
        external.write_bytes(b"data")
        try:
            (self.workspace / "shared-data.txt").symlink_to(external)
        except (NotImplementedError, OSError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        marker = self.root / "command-started"
        pid = self.proposal(f"from pathlib import Path\nPath({str(marker)!r}).touch()\n")
        check, detail = self.check(pid)
        self.assertEqual(check["status"], "ERROR", check)
        self.assertFalse(detail["gate"]["can_apply"])
        self.assertFalse(marker.exists())

    def test_dependency_change_invalidates_test_and_approval_and_requires_rerun(self):
        pid = self.proposal("from analysis.scoring import score\nassert score() % 2 == 1\n")
        first, _ = self.check(pid)
        self.assertEqual(first["status"], "PASS", first)
        self.service.record_decision(pid, decision="approved", reason="Verified score")
        self.assertTrue(self.service.get_proposal_detail(pid)["gate"]["can_apply"])

        self.dependency.write_bytes(b"BASE = 4\n")
        detail = self.service.get_proposal_detail(pid)
        stale = next(c for c in detail["checks"] if c["checker_id"] == "project_tests")
        self.assertEqual(stale["status"], "STALE", stale)
        self.assertFalse(detail["gate"]["can_apply"])
        self.assertFalse(detail["decisions"][0]["applies_to_current"])
        with self.assertRaises(ReviewError):
            self.service.apply_proposal(pid)

        fresh, detail = self.check(pid)
        self.assertEqual(fresh["status"], "PASS", fresh)
        self.assertNotEqual(first["details"]["input_tree_digest"], fresh["details"]["input_tree_digest"])
        self.assertFalse(detail["gate"]["can_apply"])
        self.service.record_decision(pid, decision="approved", reason="Verified updated inputs")
        self.assertTrue(self.service.get_proposal_detail(pid)["gate"]["can_apply"])

    def test_workspace_input_change_during_successful_command_invalidates_result(self):
        # Coordinate an independent edit after the project test reads its input.
        ready, changed = self.root / "test-started", self.root / "dependency-changed"
        pid = self.proposal(
            "import time\nfrom pathlib import Path\n"
            "from analysis.defaults import BASE\nassert BASE == 2\n"
            f"Path({str(ready)!r}).touch()\n"
            "for _ in range(1000):\n"
            f"    if Path({str(changed)!r}).exists():\n"
            "        break\n"
            "    time.sleep(0.01)\n"
            "else:\n    raise RuntimeError('independent update did not arrive')\n"
        )
        stop = threading.Event()

        def edit_dependency():
            while not stop.wait(0.01):
                if ready.exists():
                    self.dependency.write_bytes(b"BASE = 9\n")
                    changed.touch()
                    return

        editor = threading.Thread(target=edit_dependency)
        editor.start()
        try:
            check, detail = self.check(pid)
        finally:
            stop.set()
            editor.join()
        self.assertTrue(changed.is_file(), "the concurrent edit never ran")
        self.assertEqual(self.dependency.read_bytes(), b"BASE = 9\n")
        self.assertEqual(check["status"], "ERROR", check)
        self.assertFalse(detail["gate"]["can_apply"])


if __name__ == "__main__":
    unittest.main()
