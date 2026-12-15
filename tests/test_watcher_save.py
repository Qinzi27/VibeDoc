"""Timeline recovery must keep the selected bytes and respect newer edits."""

import codecs
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.review_service import ReviewService
from core.watcher import CollabWatchManager


ROOT = Path(__file__).resolve().parents[1]
BASE = """# @AI:LOCK
def label():
    return "原文"
# @AI:END

# @AI:EDIT
def count():
    return 1
# @AI:END
"""
EDIT = BASE.replace("return 1", "return 200")
CHANGED = EDIT.replace("原文", "modified")


class WatcherSaveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name).resolve() / "workspace"
        self.ws.mkdir()
        self.path = self.ws / "示例.py"
        self.svc = ReviewService(self.ws, data_dir=self.ws.parent / "data")
        service = patch("core.watcher.get_review_service", return_value=self.svc)
        service.start()
        self.addCleanup(service.stop)
        self.watch = CollabWatchManager()

    def start(self, baseline, changed):
        self.path.write_bytes(baseline)
        self.watch.start_session(self.ws, ROOT, self.path.name)
        self.path.write_bytes(changed)
        return self.watch.poll(self.ws, ROOT)["focus_detail"]["current_hash"]

    def assert_saved(self, result, expected):
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.path.read_bytes(), expected)
        digest = hashlib.sha256(expected).hexdigest()
        self.assertEqual(result["base_digest"], digest)
        self.assertEqual(result["raw_text"], expected.decode("utf-8-sig"))
        self.assertEqual(result["watch"]["focus_detail"]["current_hash"], digest[:16])
        receipt = self.svc.store.get_apply_operation(result["receipt"]["receipt_id"])
        self.assertEqual(receipt["after_digest"], digest)
        self.assertEqual(receipt["actor_kind"], "human_ui")
        self.assertEqual(self.svc.store.read_snapshot_bytes(receipt["after_snapshot_id"]), expected)

    def test_lock_restore_and_step_replay_roundtrip(self):
        for bom in (b"", codecs.BOM_UTF8):
            for newline in (b"\n", b"\r\n"):
                with self.subTest(bom=bom, newline=newline):
                    def encode(text):
                        return bom + text.encode().replace(b"\n", newline)

                    current = self.start(encode(BASE), encode(CHANGED))
                    result = self.watch.restore_locks_for_file(self.ws, self.path.name, current)
                    self.assert_saved(result, encode(EDIT))
                    self.assertEqual(result["auto_restored_locks"], 1)
                    self.assert_saved(self.watch.revert_file_to_step(self.ws, self.path.name), encode(BASE))
                    self.assert_saved(self.watch.revert_file_to_step(self.ws, self.path.name, 1), encode(CHANGED))
                    self.assertEqual(self.watch.poll(self.ws, ROOT)["total_steps"], 4)

    def test_replay_restores_format_even_if_external_editor_changed_it(self):
        original = codecs.BOM_UTF8 + BASE.replace("\n", "\r\n").encode()
        self.start(original, CHANGED.encode())
        self.assert_saved(self.watch.revert_file_to_step(self.ws, self.path.name), original)
        self.assert_saved(self.watch.revert_file_to_step(self.ws, self.path.name, 1), CHANGED.encode())

    def test_recovery_rejects_unseen_disk_changes_and_stale_client(self):
        stale = self.start(BASE.encode(), CHANGED.encode())
        newer = codecs.BOM_UTF8 + CHANGED.encode()
        self.path.write_bytes(newer)
        for action in (self.watch.restore_locks_for_file, self.watch.revert_file_to_step):
            self.assertEqual(action(self.ws, self.path.name)["error"], "document_conflict")
        self.watch.poll(self.ws, ROOT)
        for action in (self.watch.restore_locks_for_file, self.watch.revert_file_to_step):
            result = action(self.ws, self.path.name, expected_current_hash=stale)
            self.assertEqual(result["error"], "document_conflict")
        self.assertEqual(self.path.read_bytes(), newer)
        self.assertEqual(self.svc.get_history()["receipts"], [])

    def test_deleted_file_needs_explicit_confirmation_and_must_still_be_absent(self):
        original = codecs.BOM_UTF8 + BASE.replace("\n", "\r\n").encode()
        self.start(original, EDIT.encode())
        self.path.unlink()

        def revert(expected=None):
            return self.watch.revert_file_to_step(self.ws, self.path.name, expected_current_hash=expected)

        self.assertEqual(revert()["error"], "document_conflict")
        deleted = self.watch.poll(self.ws, ROOT)["focus_detail"]["current_hash"]
        self.assertEqual(deleted, "DELETED")
        self.assertEqual(revert()["error"], "document_conflict")
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b"# restored elsewhere\n")
        self.assertEqual(revert(deleted)["error"], "document_conflict")
        self.assertEqual(self.path.read_bytes(), b"# restored elsewhere\n")
        self.path.unlink()
        self.assert_saved(revert(deleted), original)

    def test_invalid_utf8_cannot_be_replayed_as_replacement_characters(self):
        self.start(BASE.encode(), b"\xff\xfe")
        result = self.watch.revert_file_to_step(self.ws, self.path.name)
        self.assertFalse(result["ok"])
        self.assertEqual(self.path.read_bytes(), b"\xff\xfe")
        self.assertEqual(self.svc.get_history()["receipts"], [])

    def test_absent_versions_do_not_clear_existing_files(self):
        self.watch.start_session(self.ws, ROOT)
        self.path.write_bytes(b"")
        self.watch.poll(self.ws, ROOT)
        self.path.unlink()
        self.watch.poll(self.ws, ROOT)
        self.path.write_bytes(BASE.encode())
        self.watch.poll(self.ws, ROOT)
        for step in (0, 2):
            result = self.watch.revert_file_to_step(self.ws, self.path.name, step)
            self.assertEqual(result["error"], "snapshot_missing")
            self.assertEqual(self.path.read_bytes(), BASE.encode())
        # A real, zero-length version still has a restorable snapshot.
        self.assert_saved(self.watch.revert_file_to_step(self.ws, self.path.name, 1), b"")
