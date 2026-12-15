"""In-process HTTP regressions for editor and Lab saves across UTF-8 formats."""

import codecs
import hashlib
import io
import itertools
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app
from core.review_service import ReviewService


SOURCE = "# @AI:EDIT hello\ndef hello():\n    return 1\n# @AI:END\n\n# 尾部注释"


class DocumentSaveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.ws = root / "workspace"
        self.ws.mkdir()
        self.file = self.ws / "demo.py"
        self.service = ReviewService(self.ws, data_dir=root / "history")
        for patcher in (
            mock.patch.dict(app.WORKSPACE_STATE, {"dir": self.ws}),
            mock.patch.object(app, "get_active_review_service", return_value=self.service),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def request(self, route, payload=None, status=200):
        handler = app.VibeDocRequestHandler.__new__(app.VibeDocRequestHandler)
        handler.path = route
        handler.command = "GET" if payload is None else "POST"
        handler.request_version = "HTTP/1.1"
        raw = json.dumps(payload).encode() if payload is not None else b""
        handler.headers = {"Content-Length": str(len(raw))}
        handler.rfile = io.BytesIO(raw)
        handler.wfile = io.BytesIO()
        handler._send_json = mock.Mock()
        getattr(handler, "do_" + handler.command)()
        handler._send_json.assert_called_once()
        args = handler._send_json.call_args.args
        self.assertEqual(args[1] if len(args) > 1 else 200, status, args[0].get("error"))
        return args[0]

    def document(self):
        return self.request("/api/document?path=demo.py")

    def baseline(self, doc):
        return dict(path=self.file.name, expected_workspace=str(self.ws),
                    expected_content=doc["raw_text"].replace("\r\n", "\n").replace("\r", "\n"),
                    expected_base_digest=doc["base_digest"])

    def assert_snapshot(self, response, expected):
        self.assertEqual(self.file.read_bytes(), expected)
        self.assertEqual(response["raw_text"], expected.decode("utf-8-sig"))
        self.assertEqual(response["base_digest"], hashlib.sha256(expected).hexdigest())

    def test_segment_then_source_roundtrip(self):
        for prefix, eol, trailing in itertools.product((b"", codecs.BOM_UTF8), ("\n", "\r\n"), ("", "\n")):
            with self.subTest(bom=bool(prefix), eol=eol, trailing=bool(trailing)):
                original = prefix + (SOURCE + trailing).replace("\n", eol).encode()
                self.file.write_bytes(original)
                doc = self.document()
                self.assert_snapshot(doc, original)
                seg = doc["parsed"]["segments"][0]
                block = self.request("/api/segment/update", {
                    **self.baseline(doc),
                    "expected_content": doc["raw_text"],  # Original GET payload, including CRLF.
                    "start_line": seg["start_line"], "end_line": seg["end_line"],
                    "new_raw_text": seg["raw_text"].replace("return 1", "return 2"),
                })
                edited = original.replace(b"return 1", b"return 2")
                self.assert_snapshot(block, edited)
                content = block["raw_text"].replace("\r\n", "\n").replace("return 2", "return 3")
                raw = self.request("/api/document/save", {
                    **self.baseline(block), "content": content, "include_parsed": True,
                })
                self.assertIn("return 3", raw["parsed"]["segments"][0]["raw_text"])
                edited = edited.replace(b"return 2", b"return 3")
                self.assert_snapshot(raw, edited)
                self.assert_snapshot(self.document(), edited)

    def test_all_edit_routes_reject_byte_only_external_change(self):
        self.file.write_bytes(SOURCE.encode())
        base = self.baseline(self.document())
        external = codecs.BOM_UTF8 + SOURCE.replace("\n", "\r\n").encode()
        self.file.write_bytes(external)
        for route, args in (
            ("/api/segment/update", dict(start_line=3, end_line=3, new_raw_text="    return 2")),
            ("/api/document/save", dict(content=SOURCE)),
            ("/api/lab/sandbox/apply", dict(new_content=SOURCE, confirmed=True)),
            ("/api/lab/add_constraint", dict(rule_text="Keep the API")),
            ("/api/lab/apply", dict(candidate_text=SOURCE, confirmed=True)),
        ):
            with self.subTest(route=route):
                error = self.request(route, {**base, **args}, status=409)
                self.assertEqual(error["error_code"], "document_conflict")
                self.assertEqual(self.file.read_bytes(), external)

    def test_raw_edits_preserve_mixed_endings_and_bom(self):
        original = codecs.BOM_UTF8 + b"a\r\nb\nc\r\nd\re"
        self.file.write_bytes(original)
        first = self.request("/api/document/save", {
            **self.baseline(self.document()), "content": "a\nb\nC\nd\ne",
        })
        self.assert_snapshot(first, original.replace(b"c", b"C"))
        second = self.request("/api/document/save", {
            **self.baseline(first), "content": "a\nx\nb\nC\nd\ne",
        })
        self.assert_snapshot(second, codecs.BOM_UTF8 + b"a\r\nx\r\nb\nC\r\nd\re")

    def test_segment_preserves_mixed_line_endings_and_eof(self):
        original = codecs.BOM_UTF8 + b"# comment\r\ndef hello():\n    return 1\r\n# footer"
        self.file.write_bytes(original)
        saved = self.request("/api/segment/update", {
            **self.baseline(self.document()), "start_line": 2, "end_line": 3,
            "new_raw_text": "def hello():\n    return 2",
        })
        edited = original.replace(b"return 1", b"return 2")
        self.assert_snapshot(saved, edited)
        saved = self.request("/api/segment/update", {
            **self.baseline(saved), "start_line": 4, "end_line": 4, "new_raw_text": "# footer\n# end",
        })
        self.assert_snapshot(saved, edited + b"\r\n# end")

    def test_legacy_segment_content_only_and_intervening_edit(self):
        original = codecs.BOM_UTF8 + SOURCE.replace("\n", "\r\n").encode()
        self.file.write_bytes(original)
        body = dict(path=self.file.name, expected_content=SOURCE, start_line=3, end_line=3,
                    new_raw_text="    return 2")
        self.request("/api/segment/update", {**body, "expected_content": "stale"}, status=409)
        self.assertEqual(self.file.read_bytes(), original)
        external = SOURCE.encode()  # Text unchanged, only BOM and newlines differ.
        save = self.service.save_human_edit

        def external_edit_then_save(**kwargs):
            self.file.write_bytes(external)
            return save(**kwargs)

        with mock.patch.object(self.service, "save_human_edit", side_effect=external_edit_then_save):
            self.request("/api/segment/update", body, status=409)
        self.assertEqual(self.file.read_bytes(), external)
        self.file.write_bytes(original)
        self.assert_snapshot(self.request("/api/segment/update", body), original.replace(b"return 1", b"return 2"))

    def test_new_document_cannot_overwrite_an_existing_file(self):
        create = dict(path=self.file.name, content=SOURCE, allow_create=True,
                      expected_workspace=str(self.ws), expected_base_digest="")
        self.assert_snapshot(self.request("/api/document/save", create), SOURCE.encode())
        self.request("/api/document/save", {**create, "content": "replacement"}, status=409)
        self.assertEqual(self.file.read_bytes(), SOURCE.encode())

    def test_external_edit_during_raw_save_keeps_disk_version(self):
        self.file.write_bytes(SOURCE.encode())
        body = {**self.baseline(self.document()), "content": SOURCE.replace("return 1", "return 2")}
        external = b"# external editor\n"
        fsync = os.fsync

        def change_disk_after_flush(fd):
            fsync(fd)
            if list(self.ws.glob(".vibedoc-human-*")):
                self.file.write_bytes(external)

        with mock.patch.object(os, "fsync", side_effect=change_disk_after_flush):
            self.request("/api/document/save", body, status=409)
        self.assertEqual(self.file.read_bytes(), external)
        self.assertFalse(list(self.ws.glob(".vibedoc-human-*")))

    def test_lab_apply_pins_baseline_while_preparing_proposal(self):
        self.file.write_bytes(SOURCE.encode())
        body = dict(path=self.file.name, expected_content=SOURCE, confirmed=True,
                    candidate_text=SOURCE.replace("return 1", "return 2"))
        external = codecs.BOM_UTF8 + SOURCE.encode()
        create = self.service.create_proposal

        def external_edit_then_create(**kwargs):
            self.file.write_bytes(external)
            return create(**kwargs)

        with mock.patch.object(self.service, "create_proposal", side_effect=external_edit_then_create):
            self.request("/api/lab/apply", body, status=409)
        self.assertEqual(self.file.read_bytes(), external)

    def test_lab_writes_return_exact_snapshots(self):
        original = codecs.BOM_UTF8 + SOURCE.replace("\n", "\r\n").encode()
        self.file.write_bytes(original)
        doc = self.document()
        packet = self.request("/api/lab/compile", dict(path=self.file.name, content=SOURCE))
        self.assertFalse(packet["sandbox_diff"]["has_changes"])
        proposed = SOURCE.replace("return 1", "return 2")
        applied = self.request("/api/lab/apply", {
            **self.baseline(doc), "candidate_text": proposed, "confirmed": True,
        })
        edited = original.replace(b"return 1", b"return 2")
        self.assert_snapshot(applied, edited)
        self.assertEqual(applied["receipt"]["after_hash"], applied["base_digest"][:16])
        sandbox = self.request("/api/lab/sandbox/apply", {
            **self.baseline(applied), "new_content": proposed + "\n# sandbox", "confirmed": True,
        })
        edited += b"\r\n# sandbox"
        self.assert_snapshot(sandbox, edited)
        self.assertEqual(sandbox["receipt"]["after_hash"], sandbox["base_digest"][:16])
        constrained = self.request("/api/lab/add_constraint", {
            **self.baseline(sandbox), "rule_text": "Keep the API",
        })
        self.assert_snapshot(constrained, codecs.BOM_UTF8 + b"# @AI:CONSTRAINT\r\n# Keep the API\r\n"
                             b"# @AI:END\r\n\r\n" + edited[len(codecs.BOM_UTF8):])

    def test_invalid_utf8_rejected_before_segment_write(self):
        original = b"# \xff\n"
        self.file.write_bytes(original)
        err = self.request("/api/segment/update", dict(path=self.file.name, start_line=1,
                           end_line=1, new_raw_text="# hello"), status=422)
        self.assertEqual(err["error_code"], "unsupported_encoding")
        self.assertEqual(self.file.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
