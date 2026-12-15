"""Rebasing should never turn an unreviewed disk change into an implicit deletion."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app
from core.review_merge import merge_revision
from core.review_service import ReviewError, ReviewService


class RebaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.service = ReviewService(self.root, data_dir=self.root / "data")

    def propose(self, original, candidate, filename="edit.py"):
        self.path = self.root / filename
        self.path.write_bytes(original.encode())
        result = self.service.create_proposal(target_path=filename, candidate_text=candidate)
        self.pid = result["proposal"]["proposal_id"]

    def rebase(self, **kwargs):
        return self.service.revise_proposal(self.pid, rebase_on_disk=True, recheck=True, **kwargs)

    def conflict(self):
        with self.assertRaises(ReviewError) as ctx:
            self.rebase()
        self.assertEqual(ctx.exception.http_status, 409)
        self.assertEqual(ctx.exception.code, "rebase_conflict")
        return ctx.exception.details

    def test_disjoint_edits_keep_disk_format_and_expire_previous_approval(self):
        base = 'def rate():\n    return 10\n\ndef label():\n    return "old"\n'
        self.propose(base, base.replace("10", "20"))
        self.service.record_decision(self.pid, decision="approved")
        disk = base.replace("old", "new").replace("\n", "\r\n").encode("utf-8-sig")
        self.path.write_bytes(disk)
        result = self.rebase()
        self.assertEqual(self.path.read_bytes(), disk)
        self.assertEqual(result["gate"]["baseline_status"], "MATCH")
        self.assertEqual(result["revision"]["revision"], 2)
        self.assertFalse(result["gate"]["can_apply"])
        self.assertFalse(result["decisions"][0]["applies_to_current"])
        self.service.record_decision(self.pid, decision="approved")
        self.service.apply_proposal(self.pid)
        self.assertEqual(self.path.read_bytes(), disk.replace(b"10", b"20"))

    def test_adjacent_and_identical_edits_and_independent_insertions(self):
        cases = [
            ("a\nb\nc", "d\nb\nc", "a\ne\nc", "d\ne\nc"),
            ("a\nb\nc", "b\nc", "a\nb\nd", "b\nd"),
            ("a\nb\n", "A\na\nb\n", "a\nb\nB\n", "A\na\nb\nB\n"),
            ("a\nb\n", "a\nnew\nb\n", "a\nB\n", "a\nnew\nB\n"),
            ("a\nb\n", "a\nnew\nb\n", "a\nnew\nb\n", "a\nnew\nb\n"),
            ("a\nb\n", "a\nnew\nb\n", "a\nb\n", "a\nnew\nb\n"),
            ("x\n"*5000, "d\n"+"x\n"*4999, "x\n"*4999+"c\n", "d\n"+"x\n"*4998+"c\n"),
        ]
        for base, disk, candidate, expected in cases:
            with self.subTest(size=len(base)):
                self.assertEqual(merge_revision(base, disk, candidate, json_config=False, choices=[]),
                                 (expected, []))

    def test_removing_final_newline_cannot_swallow_appended_line(self):
        for disk, candidate in (("a", "a\nb\n"), ("a\nb\n", "a")):
            source = "a\n", disk, candidate
            result, conflicts = merge_revision(*source, json_config=False, choices=[])
            self.assertIsNone(result)
            self.assertEqual(len(conflicts), 1)
            for side, chosen in (("candidate", candidate), ("disk", disk)):
                result, _ = merge_revision(*source, json_config=False, choices=[side])
                self.assertEqual(result, chosen)

    def test_mixed_endings_on_disk_do_not_conflict_with_unrelated_edits(self):
        self.propose("a=1\nb=2\nc=3\n", "a=1\nb=22\nc=3\n")
        disk = b"a=11\r\nb=2\nc=3\r\n"
        self.path.write_bytes(disk)
        self.rebase()
        self.assertEqual(self.path.read_bytes(), disk)
        self.service.record_decision(self.pid, decision="approved")
        self.service.apply_proposal(self.pid)
        self.assertEqual(self.path.read_bytes(), disk.replace(b"b=2", b"b=22"))

    def test_partial_overlap_does_not_discard_adjacent_independent_replacements(self):
        source = "a\nb\nc\n", "A\nB1\nc\n", "a\nB2\nC\n"
        for side, chosen in (("candidate", "B2"), ("disk", "B1")):
            result, conflicts = merge_revision(*source, json_config=False, choices=[side])
            self.assertEqual([c["location"] for c in conflicts], ["L2"])
            self.assertEqual(result, f"A\n{chosen}\nC\n")

    def test_overlap_blocks_revision_approval_and_writes_until_all_choices_are_explicit(self):
        self.propose("a=1\nb=2\nc=3\nd=4\n", "a=10\nb=2\nc=30\nd=4\n")
        disk = b"a=11\nb=2\nc=33\nd=4\n# mine\n"
        self.path.write_bytes(disk)
        details = self.conflict()
        self.assertEqual([c["location"] for c in details["conflicts"]], ["L1", "L3"])
        resolution = {"merge_id": details["merge_id"], "choices": ["candidate", "disk"]}
        for incomplete in ([], ["disk"], ["disk", "other"], "disk", None):
            with self.subTest(incomplete=incomplete), self.assertRaises(ReviewError):
                self.rebase(rebase_resolution={**resolution, "choices": incomplete})
        with self.assertRaises(ReviewError):
            self.rebase(candidate_text="pass\n")
        with self.assertRaises(ReviewError):
            self.service.record_decision(self.pid, decision="approved")
        with self.assertRaises(ReviewError):
            self.service.apply_proposal(self.pid)
        self.assertEqual(self.service.get_proposal_detail(self.pid)["revision"]["revision"], 1)
        self.assertEqual(self.path.read_bytes(), disk)

        # Exercise the same endpoint and payload as the conflict picker, without a listening socket.
        handler = app.VibeDocRequestHandler.__new__(app.VibeDocRequestHandler)
        handler.path = "/api/review/proposals/revise"
        handler.command = "POST"
        handler.request_version = "HTTP/1.1"
        body = json.dumps({"proposal_id": self.pid, "rebase_on_disk": True,
                           "rebase_resolution": resolution, "recheck": True}).encode()
        handler.headers = {"Content-Length": str(len(body))}
        handler.rfile = io.BytesIO(body)
        handler.wfile = io.BytesIO()
        results = []
        handler._send_json = lambda data, status=200: results.append((status, data))
        with patch.object(app, "get_active_review_service", return_value=self.service):
            handler.do_POST()
        status, revised = results[0]
        self.assertEqual(status, 200, revised)
        self.assertEqual(revised["candidate_text"], "a=10\nb=2\nc=33\nd=4\n# mine\n")
        self.assertEqual(self.path.read_bytes(), disk)
        self.assertFalse(revised["gate"]["can_apply"])

    def test_resolution_cannot_be_replayed_after_disk_or_proposal_changes(self):
        self.propose("a=1\n", "a=1\nb=2\n")
        self.path.write_bytes(b"a=1\nb=3\n")
        details = self.conflict()
        self.assertEqual(details["conflicts"][0]["base"], "")
        resolution = {"merge_id": details["merge_id"], "choices": ["candidate"]}
        self.path.write_bytes(b"a=1\nb=4\n")
        with self.assertRaises(ReviewError) as err:
            self.rebase(rebase_resolution=resolution)
        self.assertEqual(err.exception.code, "stale_rebase")
        self.path.write_bytes(b"a=1\nb=3\n")
        self.service.revise_proposal(self.pid, candidate_text="a=1\nb=5\n")
        with self.assertRaises(ReviewError) as err:
            self.rebase(rebase_resolution=resolution)
        self.assertEqual(err.exception.code, "stale_rebase")

    def test_compact_json_preserves_nested_disk_edits_and_distinguishes_missing_null_and_false(self):
        self.propose('{"meta":{"id":"01","n":1},"a.b":false,"drop":0,"list":[1]}',
                     '{"meta":{"id":"01","n":2},"a.b":0,"list":[true]}', "settings.json")
        disk = b'{"meta":{"id":"02","n":1},"a.b":false,"drop":null,"list":[0]}'
        self.path.write_bytes(disk)
        details = self.conflict()
        self.assertEqual([c["location"] for c in details["conflicts"]], ['$["drop"]', '$["list"]'])
        self.assertIsNone(details["conflicts"][0]["candidate"])
        self.assertEqual(details["conflicts"][0]["disk"], "null")
        revised = self.rebase(rebase_resolution={"merge_id": details["merge_id"], "choices": ["disk", "candidate"]})
        merged = json.loads(revised["candidate_text"])
        self.assertEqual(merged, {"meta": {"id": "02", "n": 2}, "a.b": 0, "drop": None, "list": [True]})
        self.assertIs(type(merged["a.b"]), int)
        self.assertIs(merged["list"][0], True)
        self.assertEqual(self.path.read_bytes(), disk)

    def test_unreadable_disk_does_not_create_a_new_baseline(self):
        self.propose("a=1\n", "a=2\n")
        self.path.write_bytes(b"\xff")
        with self.assertRaises(ReviewError) as ctx:
            self.rebase()
        self.assertEqual(ctx.exception.code, "unsupported_encoding")
        self.assertEqual(self.service.get_proposal_detail(self.pid)["revision"]["revision"], 1)


if __name__ == "__main__":
    unittest.main()
