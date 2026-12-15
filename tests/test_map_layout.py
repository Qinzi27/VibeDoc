"""Persistence, isolation and recovery of project-map preferences."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from core.map_layout import layout_id, load_layout, save_layout


EMPTY = {"scope": "workspace", "layouts": {}}
VIEW = {"zoom": 1.25, "x": -.125, "y": .1, "selected": "核心/场景 & <入口>",
        "nodes": [{"id": "核心/场景 & <入口>", "x": .1, "y": .9},
                  {"id": "__proto__", "x": 0, "y": 1}],
        "trace": {"from": "核心/场景 & <入口>", "to": "", "refs": False}}


class MapLayoutTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.ws = self.root / "one" / "app"
        self.ws.mkdir(parents=True)
        self.data = self.root / "data"
        self.folder = self.data / "map_layouts"
        env = patch.dict(os.environ, {"VIBEDOC_DATA_DIR": str(self.data)})
        env.start()
        self.addCleanup(env.stop)
        self.key = layout_id(str(self.ws))
        self.file = self.folder / (self.key + ".json")

    def test_persists_by_canonical_project_path_outside_workspace(self):
        self.assertEqual(load_layout(self.key), EMPTY)
        self.assertFalse(self.data.exists())
        save_layout(self.key, "repo", VIEW)
        alias = layout_id(str(self.ws / ".." / "app"))
        self.assertEqual(load_layout(alias), {"scope": "repo", "layouts": {"repo": VIEW}})
        self.assertEqual(load_layout(layout_id(str(self.root / "two" / "app"))), EMPTY)
        self.assertEqual(list(self.ws.iterdir()), [])
        self.assertRegex(self.key, "^[0-9a-f]{64}$")
        self.assertNotIn(str(self.ws), self.file.read_text(encoding="utf-8"))
        self.assertNotIn("version", load_layout(self.key))

    def test_remote_key_is_stable_across_connections_and_separates_hosts(self):
        session = dict(user="dev", host="Example.ORG", port=0, session_id="one", local_tunnel_port=9041)
        path = str(self.ws)
        remote = layout_id(path, session)
        self.assertNotEqual(remote, self.key)
        self.assertEqual(remote, layout_id(path + "/.", dict(session, host="example.org", port=22,
                                                            session_id="two", local_tunnel_port=1337)))
        for field in (dict(user="root"), dict(host="second"), dict(port=9999)):
            self.assertNotEqual(remote, layout_id(path, dict(session, **field)))
        self.assertNotEqual(remote, layout_id(path + "/nested", session))
        save_layout(remote, "workspace", VIEW)
        self.assertEqual(load_layout(self.key), EMPTY)
        self.assertNotIn("Example.ORG", (self.folder / (remote + ".json")).read_text(encoding="utf-8"))

    def test_scope_only_switch_and_independent_reset(self):
        other = {"zoom": .5, "x": -3, "y": 1, "nodes": []}
        save_layout(self.key, "repo", VIEW)
        save_layout(self.key, "workspace", other)
        save_layout(self.key, "repo")
        self.assertEqual(load_layout(self.key), {"scope": "repo", "layouts": {"repo": VIEW, "workspace": other}})
        save_layout(self.key, "workspace", ...)
        self.assertEqual(load_layout(self.key)["scope"], "workspace")
        save_layout(self.key, "repo", None)
        self.assertEqual(load_layout(self.key), {"scope": "repo", "layouts": {"workspace": other}})
        save_layout(self.key, "workspace", None)
        self.assertEqual(load_layout(self.key), EMPTY)

    def test_invalid_payload_never_replaces_valid_state(self):
        save_layout(self.key, "repo", VIEW)
        before = self.file.read_bytes()
        invalid = [[], {}, dict(VIEW, zoom=True), dict(VIEW, zoom=3.001), dict(VIEW, x=float("nan")),
                   dict(VIEW, y=-3.01), dict(VIEW, selected=""), dict(VIEW, selected="\ud800"),
                   dict(VIEW, trace={"from": "a", "to": "b", "refs": 1}), dict(VIEW, source="unexpected"),
                   dict(VIEW, nodes=[{"id": "x", "x": .5, "y": float("inf")}]),
                   dict(VIEW, nodes=[{"id": "x", "x": 0, "y": .9}] * 2),
                   dict(VIEW, nodes=[{"id": str(i), "x": 0, "y": 0} for i in range(257)])]
        for bad in invalid:
            with self.assertRaises(ValueError):
                save_layout(self.key, "repo", bad)
        with self.assertRaises(ValueError):
            save_layout(self.key, "other", VIEW)
        self.assertEqual(self.file.read_bytes(), before)

    def test_corrupt_data_does_not_block_restore_of_a_valid_scope(self):
        self.folder.mkdir(parents=True)
        for invalid in (b"{", b"\xff", b"[]", b'{"version":2,"scope":"repo","layouts":{}}'):
            self.file.write_bytes(invalid)
            self.assertEqual(load_layout(self.key), EMPTY)
            self.assertEqual(self.file.read_bytes(), invalid)
        state = {"version": 1, "scope": "workspace", "layouts": {"workspace": VIEW, "repo": {"zoom": 999}}}
        self.file.write_text(json.dumps(state), encoding="utf-8")
        self.assertEqual(load_layout(self.key), {"scope": "workspace", "layouts": {"workspace": VIEW}})
        save_layout(self.key, "repo", VIEW)
        self.assertEqual(load_layout(self.key)["layouts"], {"workspace": VIEW, "repo": VIEW})

    def test_invalid_filename_and_redirected_storage_are_rejected(self):
        for bad in (None, "", "app\x00"):
            with self.assertRaises(ValueError):
                layout_id(bad)
        for bad in ({}, {"host": "target", "port": False}, {"host": "target", "port": 65536}):
            with self.assertRaises(ValueError):
                layout_id("/srv", bad)
        for bad in ("", "..", "../" + self.key, self.key + ".json", self.key + "\n", None):
            with self.assertRaises(ValueError):
                save_layout(bad, "repo", VIEW)
            with self.assertRaises(ValueError):
                load_layout(bad)
        self.data.mkdir()
        try:
            self.folder.symlink_to(self.ws, target_is_directory=True)
        except OSError as exc:
            self.skipTest(str(exc))
        with self.assertRaises(OSError):
            save_layout(self.key, "workspace", VIEW)
        self.assertEqual(list(self.ws.iterdir()), [])
        self.folder.unlink()
        self.folder.mkdir()
        self.file.symlink_to(self.ws / "unknown")
        with self.assertRaises(OSError):
            load_layout(self.key)
        with self.assertRaises(OSError):
            save_layout(self.key, "repo", VIEW)

    def test_failed_replace_retains_previous_layout_and_removes_staging_file(self):
        save_layout(self.key, "workspace", VIEW)
        with patch("os.replace", side_effect=OSError("full disk")), self.assertRaises(OSError):
            save_layout(self.key, "workspace", None)
        self.assertEqual(load_layout(self.key)["layouts"]["workspace"], VIEW)
        self.assertEqual(list(self.folder.iterdir()), [self.file])

    def test_parallel_request_merges_do_not_discard_another_scope(self):
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(save_layout, self.key, scope, VIEW) for scope in ("repo", "workspace")]
            for future in futures:
                future.result()
        self.assertEqual(load_layout(self.key)["layouts"], {"workspace": VIEW, "repo": VIEW})


if __name__ == "__main__":
    unittest.main()
