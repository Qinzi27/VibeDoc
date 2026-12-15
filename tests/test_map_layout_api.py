"""Exercise the project layout API through the real HTTP handler without a socket."""

import io
import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


ROUTE = "/api/workspace/project-map/layout"
LAYOUT = {
    "zoom": 1.25, "x": -0.125, "y": 0.1, "selected": "核心",
    "nodes": [{"id": "核心", "x": 0.7, "y": 0.3}, {"id": "ui", "x": 0.2, "y": 0.8}],
}


class MapLayoutApiTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.ws = self.root / "first" / "project"
        self.ws.mkdir(parents=True)
        stack.enter_context(patch.dict(os.environ, {
            "VIBEDOC_DATA_DIR": str(self.root / "data"), "VIBEDOC_PACKAGED": "0",
        }))
        import app
        self.app = app
        self.ssh = Mock(spec=app.REMOTE_SSH_MANAGER)
        self.ssh.get_active_session_public.return_value = None
        self.ssh.is_connected.return_value = False
        stack.enter_context(patch.multiple(
            app, ROOT_DIR=self.root / "app", DEFAULT_WORKSPACE=self.root / "app",
            WORKSPACE_STATE={"dir": self.ws}, REMOTE_AGENT_MODE=False, REMOTE_SSH_MANAGER=self.ssh,
        ))

    def request(self, payload=None, *, status=200):
        cls = self.app.VibeDocRequestHandler
        h = cls.__new__(cls)
        h.server = SimpleNamespace(server_address=("127.0.0.1", 8765))
        h.path = ROUTE
        h.command = "GET" if payload is None else "POST"
        h.request_version = "HTTP/1.1"
        h.requestline = f"{h.command} {ROUTE} HTTP/1.1"
        body = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode()
        h.headers = {"Host": "127.0.0.1:8765", "Content-Type": "application/json",
                     "Content-Length": str(len(body))}
        h.rfile = io.BytesIO(body)
        h.wfile = io.BytesIO()
        (h.do_GET if payload is None else h.do_POST)()
        headers, raw = h.wfile.getvalue().split(b"\r\n\r\n", 1)
        self.assertIn(f" {status} ".encode(), headers.splitlines()[0], raw)
        data = json.loads(raw)
        self.assertEqual(data["ok"], status == 200)
        return data

    def test_switch_same_named_projects_rejects_delayed_save_and_reset(self):
        first = self.request()
        self.assertRegex(first["layout_id"], r"^[a-f0-9]{64}$")
        self.assertEqual(first["workspace_path"], str(self.ws))
        self.assertEqual(first["remote_session"], "")
        self.assertEqual(first["layouts"], {})
        payload = {"layout_id": first["layout_id"], "scope": "workspace", "layout": LAYOUT}
        self.request(payload)
        other = self.root / "second" / "project"
        other.mkdir(parents=True)
        self.app.WORKSPACE_STATE["dir"] = other
        second = self.request()
        self.assertNotEqual(first["layout_id"], second["layout_id"])
        self.assertEqual(second["layouts"], {})
        alternate = dict(LAYOUT, zoom=2)
        self.request(dict(payload, layout_id=second["layout_id"], layout=alternate))
        self.request(payload, status=409)
        self.request(dict(payload, layout=None), status=409)
        self.assertEqual(self.request()["layouts"], {"workspace": alternate})
        self.app.WORKSPACE_STATE["dir"] = self.ws
        self.assertEqual(self.request()["layouts"], {"workspace": LAYOUT})
        self.assertEqual(list(self.ws.iterdir()), [])
        self.assertEqual(list(other.iterdir()), [])

    def test_scope_preference_and_reset_are_independent(self):
        key = self.request()["layout_id"]
        repo = {"layout_id": key, "scope": "repo"}
        workspace = {"layout_id": key, "scope": "workspace"}
        self.request(repo, status=400)
        with patch.multiple(self.app, ROOT_DIR=self.ws, DEFAULT_WORKSPACE=self.ws):
            self.request(dict(workspace, layout=LAYOUT))
            full = dict(LAYOUT, zoom=2, trace={"from": "ui", "to": "核心", "refs": False})
            self.request(dict(repo, layout=full))
            self.assertEqual(self.request()["scope"], "repo")
            with patch.object(self.app, "is_packaged_runtime", return_value=True):
                restricted = self.request()
                self.assertEqual(restricted["scope"], "workspace")
                self.assertEqual(restricted["layouts"], {"workspace": LAYOUT})
                self.request(dict(repo, layout=None), status=400)
            self.request(workspace)
            saved = self.request()
            self.assertEqual(saved["scope"], "workspace")
            self.assertEqual(saved["layouts"], {"workspace": LAYOUT, "repo": full})
            self.request(dict(repo, layout=None))
            self.assertEqual(self.request()["layouts"], {"workspace": LAYOUT})

    def test_invalid_payload_cannot_overwrite_last_layout(self):
        valid = {"layout_id": self.request()["layout_id"], "scope": "workspace", "layout": LAYOUT}
        self.request(valid)
        for changes in ({"scope": "../repo"}, {"layout": "bad"},
                        {"layout": dict(LAYOUT, zoom=1000)},
                        {"layout": dict(LAYOUT, nodes=[{"id": "ui", "x": [], "y": 0.2}])}):
            with self.subTest(changes=changes):
                self.request(dict(valid, **changes), status=400)
        self.assertEqual(self.request()["layouts"], {"workspace": LAYOUT})

    def test_ssh_layout_is_local_and_survives_reconnection_to_the_same_target(self):
        local_key = self.request()["layout_id"]
        remote = dict(connected=True, user="dev", host="build.example", port=22, session_id="one",
                      remote_path="/srv/project", local_tunnel_port=9876, writable=False)
        self.ssh.is_connected.return_value = True
        self.ssh.get_active_session_public.return_value = remote
        first = self.request()
        self.assertEqual(first["workspace_path"], remote["remote_path"])
        self.assertEqual(first["remote_session"], "one")
        self.assertNotEqual(first["layout_id"], local_key)
        payload = {"layout_id": first["layout_id"], "scope": "workspace", "layout": LAYOUT}
        self.request(payload)
        remote.update(session_id="two", local_tunnel_port=1111)
        reopened = self.request()
        self.assertEqual(reopened["remote_session"], "two")
        self.assertEqual(reopened["layout_id"], first["layout_id"])
        self.assertEqual(reopened["layouts"], {"workspace": LAYOUT})
        for change in ({"user": "other"}, {"host": "other.example"}, {"remote_path": "/tmp/project"}):
            with self.subTest(change=change):
                self.ssh.get_active_session_public.return_value = dict(remote, **change)
                self.assertEqual(self.request()["layouts"], {})
                self.request(payload, status=409)
        self.ssh.proxy_http.assert_not_called()

    def test_remote_agent_does_not_expose_desktop_layout_storage(self):
        key = self.request()["layout_id"]
        with patch.object(self.app, "REMOTE_AGENT_MODE", True):
            self.request(status=403)
            self.request({"layout_id": key, "scope": "workspace", "layout": LAYOUT}, status=403)
        self.assertEqual(self.request()["layouts"], {})

    def test_storage_failures_do_not_claim_success(self):
        payload = {"layout_id": self.request()["layout_id"], "scope": "workspace", "layout": LAYOUT}
        with patch("core.map_layout.load_layout", side_effect=OSError("unavailable")):
            self.request(status=500)
        with patch("core.map_layout.save_layout", side_effect=OSError("read-only")):
            self.request(payload, status=500)
        self.assertEqual(self.request()["layouts"], {})
