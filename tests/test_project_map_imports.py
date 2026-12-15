"""The live map and historical snapshots should agree about JS/TS imports."""

import tempfile
import unittest
from pathlib import Path

from core.workspace_collab import scan_workspace_collab_index, snapshot_edges


class MapImportTests(unittest.TestCase):
    def check_imports(self, files, expected):
        sources = {path: text.encode() for path, text in files.items()}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path, content in sources.items():
                file = root / path
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(content)
            stats = {"truncated": False}
            current = scan_workspace_collab_index(root, list(reversed(sources)), map_stats=stats)
            self.assertFalse(stats["truncated"])
        # An inline path mentioned in a comment can still be a path_ref.
        for edges in (current["edges"], snapshot_edges(sources, [])):
            self.assertCountEqual([(e["from"], e["to"]) for e in edges if e["kind"] == "import"],
                                  expected)

    def test_static_imports_reexports_and_require(self):
        files = {
            "src/main.tsx": """
                import '../lib/side.mjs?raw';
                import /* named */ { x,
                    y } from './util';
                import { y as z } from './util';
                export * from '../lib';
                export { x as compute } from "./calc.ts";
                const code = require(/* commonjs */ './data.json');
                const where = require.resolve('../lib/lib.cjs');
            """,
            "lib/side.mjs": "", "src/util.ts": "", "src/util.py": "",
            "lib/index.mts": "", "src/calc.ts": "", "src/calc.js": "",
            "src/data.json": "{}", "lib/lib.cjs": "",
        }
        self.check_imports(files, [("src/main.tsx", p) for p in (
            "lib/side.mjs", "src/util.ts", "lib/index.mts", "src/calc.ts",
            "src/data.json", "lib/lib.cjs")])

    def test_examples_in_comments_and_strings_do_not_close_a_cycle(self):
        files = {
            "a.js": r"""
                // import item from "./b.js"
                /* multiline
                   export * from "./b.js"; */
                const x = 'require("./b.js")';
                const y = "quote \" require('./b.js')";
                const z = `import "./b.js"`;
                require("./b.js" + suffix);
                obj.require("./b.js");
                await import("./b.js");
                import "./c.js";
            """,
            "b.js": "import './a.js';", "c.js": "",
        }
        self.check_imports(files, [("b.js", "a.js"), ("a.js", "c.js")])

    def test_no_ambiguous_or_nonlocal_resolution(self):
        files = {
            "src/main.ts": """
                import v from "vue";
                import "lodash";
                import "./duplicate";
                import "./only_py";
                import "./missing.ts";
                import "./sub/service.js";
                import "../../missing.ts";
                import "./main.ts";
            """,
            "lib/vue.py": "", "src/lodash.js": "", "src/only_py.py": "",
            "src/duplicate.ts": "", "src/duplicate.js": "",
            "missing.ts": "", "elsewhere/sub/service.js": "",
        }
        self.check_imports(files, [])
