# -*- coding: utf-8 -*-
"""Tests for tsconfig/jsconfig path alias resolution across all 3 map views and incremental project_map cache."""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import arch_engine, project_map, review_architecture, workspace_collab


class TestTsPathAliasesAndMapCache(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="vibedoc-ts-cache-")
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name).resolve() / "workspace"
        self.ws.mkdir()
        project_map.clear_parse_cache()

    def _write(self, rel: str, content: str) -> Path:
        p = self.ws / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        return p

    def test_tsconfig_jsonc_paths_agree_across_live_snapshot_and_preflight(self):
        tsconfig = """
        {
          // JSONC comments and trailing commas are standard in tsconfig.json
          "compilerOptions": {
            "baseUrl": ".",
            /* path aliases */
            "paths": {
              "@/*": ["src/*"],
              "@components/*": ["./src/components/*"],
              "@env": ["src/config/env.ts"],
            },
          },
        }
        """
        files_text = {
            "tsconfig.json": tsconfig,
            "src/pages/Home.tsx": (
                "import React from 'react';\n"
                "import { Button } from '@components/Button';\n"
                "import { formatPrice } from '@/utils/price';\n"
                "import { API_URL } from '@env';\n"
                "export const view = [React, Button, formatPrice, API_URL];\n"
            ),
            "src/components/Button/index.tsx": "export const Button = () => null;\n",
            "src/utils/price.ts": "export const formatPrice = (n: number) => String(n);\n",
            "src/config/env.ts": "export const API_URL = 'https://example.invalid';\n",
            "src/features/checkout.ts": "import { formatPrice } from '@/utils/price';\nexport const c = formatPrice;\n",
        }
        for rel, text in files_text.items():
            self._write(rel, text)

        rel_list = sorted(files_text.keys())
        sources = {rel: text.encode("utf-8") for rel, text in files_text.items()}

        # 1. Live Project Map view
        stats = {"truncated": False}
        live = workspace_collab.scan_workspace_collab_index(self.ws, rel_list, map_stats=stats)
        self.assertFalse(stats["truncated"])
        live_pairs = sorted((e["from"], e["to"]) for e in live["edges"] if e["kind"] == "import")

        # 2. Git snapshot view (pure in-memory, zero disk reads)
        with patch("builtins.open", side_effect=AssertionError("unexpected disk read")):
            snap_edges = workspace_collab.snapshot_edges(sources, [])
        snap_pairs = sorted((e["from"], e["to"]) for e in snap_edges if e["kind"] == "import")

        # 3. Proposed preflight view (review_architecture.preview)
        target = "src/utils/price.ts"
        raw_target = (self.ws / target).read_bytes()
        candidate = "import { c } from '@/features/checkout';\nexport const formatPrice = (n: number) => c(n);\n"
        preview = review_architecture.preview(
            self.ws,
            rel_list,
            target,
            raw_target.decode("utf-8"),
            candidate,
            base_digest=hashlib.sha256(raw_target).hexdigest(),
        )
        self.assertEqual(preview["status"], "ok")
        before_pairs = sorted((e["from"], e["to"]) for e in preview["before"]["edges"] if e["kind"] == "import")
        after_pairs = sorted((e["from"], e["to"]) for e in preview["after"]["edges"] if e["kind"] == "import")

        expected_baseline = sorted([
            ("src/pages/Home.tsx", "src/components/Button/index.tsx"),
            ("src/pages/Home.tsx", "src/utils/price.ts"),
            ("src/pages/Home.tsx", "src/config/env.ts"),
            ("src/features/checkout.ts", "src/utils/price.ts"),
        ])
        self.assertEqual(live_pairs, expected_baseline)
        self.assertEqual(snap_pairs, expected_baseline)
        self.assertEqual(before_pairs, expected_baseline)
        self.assertEqual(
            after_pairs,
            sorted(expected_baseline + [("src/utils/price.ts", "src/features/checkout.ts")]),
        )

        # Preflight cycle detector catches the aliased cycle via arch_engine too!
        pf = arch_engine.preflight_candidate_architecture(
            self.ws, target, candidate, fail_on_new_cycle=True
        )
        self.assertFalse(pf["passed"])
        self.assertEqual(len(pf["new_file_cycles"]), 1)

    def test_tsconfig_escape_and_ambiguous_aliases_are_ignored(self):
        self._write(
            "tsconfig.json",
            '{"compilerOptions": {"paths": {"@escape/*": ["../../etc/*"], "@dup/*": ["src/*"]}}}',
        )
        self._write("src/item.js", "export const a = 1;\n")
        self._write("src/item.ts", "export const a = 1;\n")
        self._write("src/app.ts", "import '@escape/passwd';\nimport '@dup/item';\nimport 'lodash';\n")
        stats = {"truncated": False}
        live = workspace_collab.scan_workspace_collab_index(
            self.ws, ["tsconfig.json", "src/item.js", "src/item.ts", "src/app.ts"], map_stats=stats
        )
        self.assertEqual([e for e in live["edges"] if e["kind"] == "import"], [])

    def test_concurrent_tsconfig_edit_invalidates_review_architecture_preview(self):
        cfg = self._write("tsconfig.json", '{"compilerOptions": {"paths": {"@/*": ["src/*"]}}}')
        self._write("src/a.ts", "export const a = 1;\n")
        self._write("src/b.ts", "import { a } from '@/a';\nexport const b = a;\n")
        files = ["tsconfig.json", "src/a.ts", "src/b.ts"]
        raw = (self.ws / "src/a.ts").read_bytes()
        original = review_architecture._compare

        def race(*args, **kwargs):
            res = original(*args, **kwargs)
            cfg.write_text('{"compilerOptions": {"paths": {"~/*": ["src/*"]}}}', encoding="utf-8")
            return res

        with patch.object(review_architecture, "_compare", side_effect=race):
            res = review_architecture.preview(
                self.ws, files, "src/a.ts", raw.decode("utf-8"), "export const a = 2;\n",
                base_digest=hashlib.sha256(raw).hexdigest(),
            )
        self.assertEqual(res, {"status": "stale"})

    def test_project_map_incremental_parse_cache_only_reparses_changed_file(self):
        self._write("lib.py", "def helper():\n    return 1\n")
        self._write("mid.py", "from lib import helper\ndef compute():\n    return helper()\n")
        self._write("app.py", "from mid import compute\ndef main():\n    return compute()\n")
        files = ["lib.py", "mid.py", "app.py"]

        # 1st build: parses all 3 files
        with patch.object(project_map, "_analyze_module", wraps=project_map._analyze_module) as parse:
            first = project_map.build_project_map(self.ws, files)
        self.assertEqual(parse.call_count, 3)
        self.assertEqual(len(first["calls"]), 2)

        # 2nd build (unchanged): 0 parses, exact same output
        with patch.object(project_map, "_analyze_module", wraps=project_map._analyze_module) as parse:
            second = project_map.build_project_map(self.ws, files)
        self.assertEqual(parse.call_count, 0)
        self.assertEqual(second, first)

        # Edit 1 file (rename helper -> helper_v2): ONLY lib.py is reparsed, and dangling call from cached mid.py is filtered out!
        self._write("lib.py", "def helper_v2():\n    return 2\n")
        with patch.object(project_map, "_analyze_module", wraps=project_map._analyze_module) as parse:
            third = project_map.build_project_map(self.ws, files)
        self.assertEqual(parse.call_count, 1)
        self.assertEqual(
            {(c["source"], c["caller"], c["target"], c["callee"]) for c in third["calls"]},
            {("app.py", "main", "mid.py", "compute")},
        )

        # Adding a new module changes modules_signature so imports re-resolve accurately
        self._write("extra.py", "def bonus():\n    return 5\n")
        with patch.object(project_map, "_analyze_module", wraps=project_map._analyze_module) as parse:
            fourth = project_map.build_project_map(self.ws, [*files, "extra.py"])
        self.assertEqual(parse.call_count, 4)
        self.assertEqual(fourth["scanned"], 4)


if __name__ == "__main__":
    unittest.main()
