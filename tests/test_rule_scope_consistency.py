"""The same static import rules must see the same inputs in all three views."""

import unittest
from urllib.parse import urlencode

from core import project, workspace_collab
from tests import test_git_changes_api as git_api


@unittest.skipUnless(git_api.GIT, "Git is required to compare map snapshots")
class RuleScopeTests(unittest.TestCase):
    def setUp(self):
        fixture = git_api.GitChangesApiTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.ws, self.get, self.write = fixture.ws, fixture.get, fixture.write
        self.git = fixture.git
        self.service = fixture.app.get_active_review_service()
        self.git("init", "-q")

    def check_views(self, target, candidate, visible, before, after):
        self.git("add", ".")
        self.git("commit", "-qm", "Original imports")
        original = self.get()
        detail = self.service.create_proposal(target_path=target, candidate_text=candidate)
        proposed = self.get("/api/review/architecture?" + urlencode({
            "id": detail["proposal"]["proposal_id"],
            "binding": detail["revision"]["binding_digest"],
        }))["architecture"]
        self.write(target, candidate)
        saved = self.get()
        git = self.get(git_api.ARCHITECTURE)["architecture"]
        for graph in (proposed, git):
            self.assertEqual(graph["status"], "ok")

        for side, live, expected in (("before", original, before), ("after", saved, after)):
            self.assertFalse(live["truncated"] or live["python"]["truncated"])
            for view in (live, proposed[side], git[side]):
                self.assertEqual({f["path"] for f in view["files"]}, visible)
                pairs = [(e["from"], e["to"]) for e in view["edges"] if e["kind"] == "import"]
                if view is live:
                    pairs.extend((e["source"], e["target"]) for e in live["python"]["imports"])
                self.assertCountEqual(pairs, [(target, destination) for destination in expected])

    def test_mixed_case_python_extensions_use_ast_and_ignore_docstrings(self):
        target = "web/page.PY"
        self.write(target, '"""\nimport docs.example\n"""\nfrom db import data\n')
        self.write("db/data.Py", "n = 1\n")
        self.write("docs/example.py", "n = 2\n")
        self.check_views(target, "from docs import example\n",
                         {target, "db/data.Py", "docs/example.py"}, ["db/data.Py"], ["docs/example.py"])

    def test_plugin_metadata_is_visible_and_environment_folders_are_not(self):
        target = "web/page.js"
        metadata = ".claude-plugin/plugin.json"
        self.write(metadata, "{}")
        omitted = ["virtualenv", "venv3", "pkg.egg-info", "vendor", "target", ".private"]
        for folder in omitted:
            self.write(folder + "/config.js", "")
        imports = "".join(f"import '../{folder}/config.js';\n" for folder in omitted)
        self.write(target, imports + f"import '../{metadata}';\n")
        self.check_views(target, imports, {target, metadata}, [metadata], [])

        # The non-map navigator and legacy collaboration graph retain their scope.
        legacy = project.scan_workspace_files(self.ws, self.ws.parent)
        self.assertIn("virtualenv/config.js", legacy)
        graph = workspace_collab.scan_workspace_collab_index(self.ws, legacy)
        self.assertIn({"from": target, "to": "virtualenv/config.js", "kind": "import"}, graph["edges"])
