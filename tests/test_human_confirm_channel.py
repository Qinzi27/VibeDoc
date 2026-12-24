# -*- coding: utf-8 -*-
"""Tests for the desktop-shell stdin-secret human confirmation channel (Item 4 Option 3)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import secrets
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import app as vibedoc_app
from core.review_service import ReviewService

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PY = (
    "# @AI:LOCK tax\n"
    "def tax():\n"
    "    return 0.08\n"
    "# @AI:END\n\n"
    "# @AI:EDIT price\n"
    "def price(n):\n"
    "    return n * 2\n"
    "# @AI:END\n"
)


class TestHumanConfirmChannel(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="vibedoc-confirm-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.ws = self.root / "workspace"
        self.ws.mkdir()
        self.data_dir = self.root / "data"
        self.data_dir.mkdir()
        self.target = self.ws / "calc.py"
        self.target.write_text(SAMPLE_PY, encoding="utf-8")
        self.secret = secrets.token_hex(32)

        env_patch = mock.patch.dict(os.environ, {"VIBEDOC_DATA_DIR": str(self.data_dir)})
        env_patch.start()
        self.addCleanup(env_patch.stop)

        ws_patch = mock.patch.dict(vibedoc_app.WORKSPACE_STATE, {"dir": self.ws})
        ws_patch.start()
        self.addCleanup(ws_patch.stop)

        # Isolate active review service cache for this temp workspace
        svc_patch = mock.patch.object(
            vibedoc_app,
            "get_active_review_service",
            side_effect=lambda: ReviewService(self.ws, data_dir=self.data_dir, reconcile_on_init=False),
        )
        svc_patch.start()
        self.addCleanup(svc_patch.stop)

        ssh_patch = mock.patch.object(vibedoc_app.REMOTE_SSH_MANAGER, "is_connected", return_value=False)
        ssh_patch.start()
        self.addCleanup(ssh_patch.stop)

    def _call(self, method: str, path: str, body=None, *, secret_enabled: bool = True, headers=None):
        cls = vibedoc_app.VibeDocRequestHandler
        h = cls.__new__(cls)
        srv = SimpleNamespace(
            server_address=("127.0.0.1", 8765),
            vibedoc_allowed_hosts=("127.0.0.1", "localhost", "[::1]"),
        )
        if secret_enabled:
            srv.vibedoc_confirm_secret = self.secret
        h.server = srv
        h.path = path
        h.command = method
        h.request_version = "HTTP/1.1"
        h.requestline = f"{method} {path} HTTP/1.1"
        raw = b"" if body is None else json.dumps(body).encode("utf-8")
        hdrs = {
            "Host": "127.0.0.1:8765",
            "Content-Type": "application/json",
            "Content-Length": str(len(raw)),
        }
        if headers:
            hdrs.update(headers)
        h.headers = hdrs
        h.rfile = io.BytesIO(raw)
        h.wfile = io.BytesIO()
        (h.do_GET if method == "GET" else h.do_POST)()
        raw_out = h.wfile.getvalue()
        head, resp_body = raw_out.split(b"\r\n\r\n", 1)
        status = int(head.splitlines()[0].split()[1])
        return status, resp_body

    def test_unauthenticated_local_http_blocked_on_all_six_sensitive_routes(self):
        # Health reports boolean flag only, never the secret!
        st, raw = self._call("GET", "/api/health")
        self.assertEqual(st, 200)
        health = json.loads(raw)
        self.assertTrue(health["human_confirm_required"])
        self.assertNotIn(self.secret, raw.decode("utf-8"))

        # Index HTML also never leaks the secret
        st_idx, raw_idx = self._call("GET", "/")
        self.assertEqual(st_idx, 200)
        self.assertNotIn(self.secret, raw_idx.decode("utf-8", errors="ignore"))

        # Creating a proposal via HTTP succeeds as external_unknown / verified_by_host=False
        cand = SAMPLE_PY.replace("return n * 2", "return n * 3")
        st_p, raw_p = self._call("POST", "/api/review/proposals", {
            "target_path": "calc.py",
            "candidate_text": cand,
            "source_kind": "human",
        })
        self.assertEqual(st_p, 200)
        prop_detail = json.loads(raw_p)
        self.assertFalse(prop_detail["proposal"]["verified_by_host"])
        self.assertEqual(prop_detail["proposal"]["source_kind"], "external_unknown")
        pid = prop_detail["proposal"]["proposal_id"]
        binding = prop_detail["revision"]["binding_digest"]

        svc = ReviewService(self.ws, data_dir=self.data_dir, reconcile_on_init=False)
        history_before = len(svc.store.list_history_events(target_path="calc.py", limit=200))

        # Without secret OR with wrong secret -> ALL 6 high-authority endpoints return 403 and write ZERO history!
        for hdrs in ({}, {"X-VibeDoc-Confirm-Secret": "wrong-" + self.secret}):
            for route, payload in (
                ("/api/review/proposals/decision", {"proposal_id": pid, "decision": "approved", "expected_binding_digest": binding}),
                ("/api/review/proposals/apply", {"proposal_id": pid, "revision": 1}),
                ("/api/review/authorizations", {"title": "forged", "allowed_paths": ["*"]}),
                ("/api/review/authorizations/revoke", {"auth_id": "auth_nonexistent"}),
                ("/api/workspace/git/action", {"action": "commit", "confirmed": True, "workspace": str(self.ws)}),
                ("/api/lab/apply", {
                    "path": "calc.py",
                    "candidate_text": cand,
                    "expected_content": SAMPLE_PY,
                    "expected_base_digest": hashlib.sha256(self.target.read_bytes()).hexdigest(),
                    "expected_workspace": str(self.ws),
                    "confirmed": True,
                }),
            ):
                with self.subTest(route=route, has_wrong=bool(hdrs)):
                    st_bad, raw_bad = self._call("POST", route, payload, headers=hdrs)
                    self.assertEqual(st_bad, 403, raw_bad)
                    err = json.loads(raw_bad)
                    self.assertEqual(err["error_code"], "human_confirmation_required")
                    self.assertNotIn(self.secret, raw_bad.decode("utf-8"))

        self.assertEqual(len(svc.store.list_history_events(target_path="calc.py", limit=200)), history_before)
        self.assertEqual(self.target.read_text(encoding="utf-8"), SAMPLE_PY)

    def test_valid_confirm_secret_completes_decision_apply_and_auth_as_human_ui(self):
        cand = SAMPLE_PY.replace("return n * 2", "return n * 4")
        st_p, raw_p = self._call("POST", "/api/review/proposals", {
            "target_path": "calc.py",
            "candidate_text": cand,
        })
        self.assertEqual(st_p, 200)
        prop_detail = json.loads(raw_p)
        pid = prop_detail["proposal"]["proposal_id"]
        binding = prop_detail["revision"]["binding_digest"]
        auth_hdr = {"X-VibeDoc-Confirm-Secret": self.secret}

        # 1. Approve with secret -> 200, actor_kind == human_ui
        st_d, raw_d = self._call("POST", "/api/review/proposals/decision", {
            "proposal_id": pid,
            "decision": "approved",
            "reason": "Confirmed in native desktop dialog",
            "expected_binding_digest": binding,
        }, headers=auth_hdr)
        self.assertEqual(st_d, 200, raw_d)
        dec_out = json.loads(raw_d)
        self.assertEqual(dec_out["decision"]["actor_kind"], "human_ui")
        self.assertTrue(dec_out["proposal"]["gate"]["can_apply"])

        # 2. Apply with secret -> 200, writes file, receipt records actor_kind == human_ui
        st_a, raw_a = self._call("POST", "/api/review/proposals/apply", {
            "proposal_id": pid,
            "revision": 1,
            "idempotency_key": "desktop_confirmed_1",
        }, headers=auth_hdr)
        self.assertEqual(st_a, 200, raw_a)
        app_out = json.loads(raw_a)
        self.assertEqual(app_out["receipt"]["actor_kind"], "human_ui")
        self.assertEqual(self.target.read_text(encoding="utf-8"), cand)

        # 3. Create & revoke task authorization with secret -> 200
        st_c, raw_c = self._call("POST", "/api/review/authorizations", {
            "title": "Edit calc.py",
            "allowed_paths": ["calc.py"],
            "allowed_objects": ["*"],
            "operation": "apply_in_scope",
        }, headers=auth_hdr)
        self.assertEqual(st_c, 200, raw_c)
        aid = json.loads(raw_c)["authorization"]["auth_id"]

        st_r, raw_r = self._call("POST", "/api/review/authorizations/revoke", {
            "auth_id": aid,
        }, headers=auth_hdr)
        self.assertEqual(st_r, 200, raw_r)
        self.assertEqual(json.loads(raw_r)["authorization"]["status"], "revoked")

        # 4. /api/lab/apply with confirmed=True + valid secret -> 200 and updates file
        cand2 = cand.replace("return n * 4", "return n * 5")
        # The editor preserves the receipt's disk-byte digest, including CRLF.
        digest = app_out["receipt"]["after_digest"]
        self.assertEqual(digest, hashlib.sha256(self.target.read_bytes()).hexdigest())
        st_lab, raw_lab = self._call("POST", "/api/lab/apply", {
            "path": "calc.py",
            "candidate_text": cand2,
            "expected_content": cand,
            "expected_base_digest": digest,
            "expected_workspace": str(self.ws),
            "confirmed": True,
        }, headers=auth_hdr)
        self.assertEqual(st_lab, 200, raw_lab)
        self.assertEqual(self.target.read_text(encoding="utf-8"), cand2)

    def test_crlf_lab_uses_disk_digest_and_preserves_line_endings(self):
        raw = SAMPLE_PY.replace("\n", "\r\n").encode("utf-8")
        self.target.write_bytes(raw)
        headers = {"X-VibeDoc-Confirm-Secret": self.secret}
        candidate = SAMPLE_PY.replace("return n * 2", "return n * 7")
        payload = {
            "path": "calc.py", "candidate_text": candidate, "expected_content": SAMPLE_PY,
            "expected_base_digest": hashlib.sha256(SAMPLE_PY.encode()).hexdigest(),
            "expected_workspace": str(self.ws), "confirmed": True,
        }
        code, error = self._call("POST", "/api/lab/apply", payload, headers=headers)
        self.assertEqual((code, json.loads(error)["error_code"]), (409, "document_conflict"))
        self.assertEqual(self.target.read_bytes(), raw)
        code, document = self._call("GET", "/api/document?path=calc.py")
        self.assertEqual(code, 200, document)
        payload["expected_base_digest"] = json.loads(document)["base_digest"]
        self.assertEqual(payload["expected_base_digest"], hashlib.sha256(raw).hexdigest())
        code, response = self._call("POST", "/api/lab/apply", payload, headers=headers)
        self.assertEqual(code, 200, response)
        self.assertEqual(self.target.read_bytes(), candidate.replace("\n", "\r\n").encode("utf-8"))

    def test_cli_confirm_secret_stdin_fails_closed_on_missing_or_short_secret(self):
        for bad_stdin in ("", "\n", "too-short\n", "CONFIRM_SECRET=short\n"):
            with self.subTest(bad_stdin=bad_stdin):
                proc = subprocess.run(
                    [sys.executable, str(ROOT / "app.py"), "--no-window", "--port", "0", "--confirm-secret-stdin"],
                    cwd=ROOT,
                    input=bad_stdin,
                    capture_output=True,
                    encoding="utf-8",
                    timeout=10,
                )
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn("confirmation secret", proc.stderr.lower())


if __name__ == "__main__":
    unittest.main()
