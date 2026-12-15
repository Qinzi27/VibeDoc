"""Local rule storage and the guarded project-map rules handler."""

from concurrent.futures import ThreadPoolExecutor
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from core import map_rules
from tests import test_map_layout_api as layout


ROUTE = "/api/workspace/project-map/rules"
DENY = {"kind": "deny", "from": "ui", "to": "__root__"}
ALLOW = {"kind": "allow", "from": "核心/子模块", "to": "ui"}


def payload(state, rules):
    return {"project_id": state["project_id"], "revision": state["revision"], "rules": rules}


class MapRulesTests(unittest.TestCase):
    def setUp(self):
        project = layout.MapLayoutApiTests()
        self.addCleanup(project.doCleanups)
        project.setUp()
        self.app, self.ssh, self.ws = project.app, project.ssh, project.ws
        self.folder = project.root / "data" / "map_rules"
        self.layout_request = project.request

    def request(self, body=None, *, status=200, query="", headers=None):
        cls = self.app.VibeDocRequestHandler
        h = cls.__new__(cls)
        h.server = SimpleNamespace(server_address=("127.0.0.1", 8765))
        h.path = ROUTE + query
        h.command = "GET" if body is None else "POST"
        h.request_version = "HTTP/1.1"
        h.requestline = f"{h.command} {h.path} HTTP/1.1"
        raw = b"" if body is None else body if isinstance(body, bytes) else json.dumps(body).encode()
        h.headers = {"Host": "127.0.0.1:8765", "Content-Type": "application/json",
                     "Content-Length": str(len(raw)), **(headers or {})}
        h.rfile = io.BytesIO(raw)
        h.wfile = io.BytesIO()
        (h.do_GET if body is None else h.do_POST)()
        headers, response = h.wfile.getvalue().split(b"\r\n\r\n", 1)
        self.assertIn(f" {status} ".encode(), headers.splitlines()[0], response)
        data = json.loads(response)
        self.assertEqual(data["ok"], status == 200)
        return data

    def test_project_identity_persistence_and_layout_are_independent(self):
        first = self.request()
        self.assertEqual(set(first), {"ok", "project_id", "workspace_path", "revision", "rules"})
        self.assertRegex(first["revision"], r"^[0-9a-f]{64}$")
        self.assertEqual(first["workspace_path"], str(self.ws))
        self.assertEqual(first["rules"], [])
        self.assertEqual(self.request(payload(first, [])), first)
        self.assertFalse(self.folder.exists())
        layout_request = {"layout_id": first["project_id"], "scope": "workspace", "layout": layout.LAYOUT}
        self.layout_request(layout_request)
        previous_layout = self.layout_request()
        rules = [ALLOW, {**ALLOW, "to": "old/尚未恢复"}, DENY, {**DENY, "to": "legacy"}]
        saved = self.request(payload(first, rules))
        self.assertEqual(self.request(), saved)
        self.assertEqual(saved["rules"], rules)
        self.assertNotEqual(saved["revision"], first["revision"])
        self.assertEqual(self.layout_request(), previous_layout)
        second = self.ws.parents[1] / "second" / "project"
        second.mkdir(parents=True)
        with patch.dict(self.app.WORKSPACE_STATE, dir=second):
            self.assertNotEqual(first["project_id"], self.request()["project_id"])
            self.assertEqual(self.request(payload(saved, []), status=409)["error_code"], "rules_project_changed")
            self.assertEqual(self.request()["rules"], [])
        self.assertEqual(self.request(), saved)
        self.assertEqual(self.request(payload(saved, [])), first)
        self.assertEqual(list(self.ws.iterdir()), [])
        self.assertEqual(list(second.iterdir()), [])

    def test_concurrent_requests_have_one_winner_and_stale_reset_fails(self):
        first = self.request()
        key, rev = first["project_id"], first["revision"]

        def save(rule):
            try:
                return map_rules.save_rules(key, rev, [rule])
            except map_rules.RevisionConflict:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            winners = [r for r in pool.map(save, [DENY, ALLOW]) if r]
        self.assertEqual(len(winners), 1)
        self.assertEqual(self.request(payload(first, []), status=409)["error_code"], "rules_changed")
        self.assertEqual(self.request(), {**first, **winners[0]})

    def test_invalid_rules_and_duplicate_fields_cannot_change_storage(self):
        first = self.request()
        rules = [{**ALLOW, "to": str(i)} for i in range(127)] + [{**ALLOW, "to": "🐍" * 512}]
        saved = self.request(payload(first, rules))
        invalid = (None, {}, 1, [None], [DENY, DENY], [rules[0], *rules],
                   [{**DENY, "kind": "permit"}], [{**DENY, "extra": 1}], [{"from": "ui"}],
                   [DENY, {"kind": "allow", "from": "ui", "to": "other"}])
        for value in invalid:
            self.request(payload(saved, value), status=400)
        for value in (None, [], "", " ", "ui", ".", "..", "./a", "mod/../a", "mod//a", "/a", "a/",
                      "C:/a", "a\\b", "\u0000", "a\n", "a\u0080", "\ud800", "🐍" * 513):
            self.request(payload(saved, [{**DENY, "to": value}]), status=400)
        body = payload(saved, [DENY])
        for invalid_body in ([], b'{"rules": []', {**body, "scope": "repo"}, {**body, "revision": None},
                             {**body, "project_id": "../other"}, {**body, "project_id": []},
                             json.dumps(body).replace('"deny"', '"deny", "kind": "allow"').encode()):
            self.request(invalid_body, status=400)
        self.request(query="?project_id=other", status=400)
        self.request(body, query="?revision=other", status=400)
        self.assertEqual(self.request(), saved)

    def test_untrusted_and_remote_requests_do_not_reach_store_or_proxy(self):
        first = self.request()
        body = payload(first, [ALLOW])
        with patch("core.map_rules._file", side_effect=AssertionError):
            self.request(status=403, headers={"Host": "other.invalid"})
            self.request(body, status=403, headers={"Origin": "https://other.invalid"})
            self.request(body, status=415, headers={"Content-Type": "text/plain"})
            with patch.object(self.app, "REMOTE_AGENT_MODE", True):
                self.request(status=403)
                self.request(body, status=403)
            self.ssh.is_connected.return_value = True
            self.request(status=403)
            self.request(body, status=403)
            self.ssh.proxy_http.assert_not_called()
        self.assertFalse(self.folder.exists())

    def test_corruption_and_unknown_versions_fail_closed(self):
        first = self.request()
        self.folder.mkdir(parents=True)
        target = self.folder / (first["project_id"] + ".json")
        for raw in (b'{', b'{"version":true,"rules":[]}', b'{"version":2,"rules":[]}',
                    b'{"version":1,"rules":[null]}', b'{"version":1,"rules":[],"rules":[]}',
                    b' ' * (map_rules._MAX_BYTES + 1)):
            target.write_bytes(raw)
            self.assertEqual(self.request(status=500)["error_code"], "rules_unavailable")
            self.request(payload(first, [ALLOW]), status=500)
            self.assertEqual(target.read_bytes(), raw)

    def test_failed_atomic_write_preserves_existing_rules(self):
        saved = self.request(payload(self.request(), [DENY]))
        with patch("core.review_store.os.replace", side_effect=OSError("interrupted")):
            self.request(payload(saved, [ALLOW]), status=500)
        self.assertEqual(self.request(), saved)
        self.assertEqual(len(list(self.folder.iterdir())), 1)

    def test_linked_storage_and_non_digest_keys_are_refused(self):
        first = self.request()
        for key in ("../rule", "a" * 63, 0, []):
            with self.assertRaises(ValueError):
                map_rules.load_rules(key)
        self.folder.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.folder.symlink_to(self.ws, target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        self.request(status=500)
        self.request(payload(first, [ALLOW]), status=500)
        self.assertEqual(list(self.ws.iterdir()), [])
        self.folder.unlink()
        self.folder.mkdir(parents=True)
        target = self.folder / (first["project_id"] + ".json")
        target.symlink_to(self.ws / "user-code.py")
        self.request(status=500)
        self.request(payload(first, [ALLOW]), status=500)
        self.assertTrue(target.is_symlink())
