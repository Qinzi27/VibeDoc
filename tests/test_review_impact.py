"""Behavioral tests for direct neighbors and same-file two-hop caller paths."""

import json
import textwrap
import unittest
from unittest.mock import patch

from core import review_impact
from core.review_impact import build_review_impact


def _nodes(graph):
    return {item["id"]: item["status"] for item in graph["nodes"]}


def _edges(graph):
    return {(item["source"], item["target"]): item["status"] for item in graph["edges"]}


class ReviewImpactTests(unittest.TestCase):
    def test_only_one_hop_around_changes_with_line_numbers_and_no_duplicate_edges(self):
        before = textwrap.dedent("""\
            def start(): return caller()
            def caller(): return rate() + rate()
            def rate(): return multiplier() * 2
            def multiplier(): return other()
            def other(): return 10
        """)
        after = "# prepended line\n" + before.replace("* 2", "* 3")
        graph = build_review_impact(before, after)
        self.assertEqual(graph["status"], "ok")
        self.assertFalse(graph["truncated"])
        self.assertEqual(_nodes(graph), {"caller": "unchanged", "rate": "modified", "multiplier": "unchanged"})
        self.assertEqual(graph["nodes"][0], {"id": "rate", "status": "modified", "before_line": 3, "after_line": 4})
        self.assertEqual(len(graph["edges"]), 2)
        self.assertEqual(_edges(graph), {("caller", "rate"): "unchanged", ("rate", "multiplier"): "unchanged"})
        self.assertEqual(graph["indirect"], [
            {"source": "start", "via": "caller", "target": "rate", "status": "unchanged",
             "before_line": 1, "after_line": 2},
        ])
        self.assertEqual(json.loads(json.dumps(graph)), graph)

    def test_cannot_join_calls_from_different_revisions(self):
        old = "def a(): return b()\ndef b(): return 0\ndef c(): return 1\n"
        new = "def a(): return 0\ndef b(): return c()\ndef c(): return 2\n"
        for left, right in ((old, new), (new, old)):
            graph = build_review_impact(left, right)
            self.assertEqual(set(_edges(graph)), {("a", "b"), ("b", "c")})
            self.assertEqual(graph["indirect"], [])

    def test_direct_call_wins_on_each_side_and_cycles_are_excluded(self):
        old = textwrap.dedent("""\
            def target(): return relay() + target() + 1
            def relay(): return target() + relay()
            def run(): return relay() + target()
        """)
        new = old.replace("+ 1", "+ 2").replace("def run(): return relay() + target()", "def run(): return relay()")
        for left, right, status, lines in ((old, new, "added", (None, 3)), (new, old, "removed", (3, None))):
            graph = build_review_impact(left, right)
            self.assertEqual(graph["indirect"], [
                {"source": "run", "via": "relay", "target": "target", "status": status,
                 "before_line": lines[0], "after_line": lines[1]},
            ])

    def test_indirect_callers_exclude_rebound_sources_and_limit_to_two_hops(self):
        old = textwrap.dedent("""\
            def rate(): return 1
            def quote(): return rate()
            def submit(): return quote()
            def run(): return submit()
            def shadow(): return quote()
        """)
        new = old.replace("return 1", "return 2") + "shadow = plugin\n"
        graph = build_review_impact(old, new)
        self.assertEqual(graph["indirect"], [
            {"source": "submit", "via": "quote", "target": "rate", "status": "unchanged",
             "before_line": 3, "after_line": 3},
        ])

    def test_indirect_limits_and_visible_intermediates(self):
        old = "def rate(): return 1\ndef quote(): return rate()\ndef run(): return quote()\n"
        new = old.replace("return 1", "return 2") + "def submit(): return quote()\n"
        with patch.object(review_impact, "_MAX_INDIRECT_PATHS", 2):
            graph = build_review_impact(old, new)
            self.assertEqual(len(graph["indirect"]), 2)
            self.assertFalse(graph["truncated"])
        with patch.object(review_impact, "_MAX_INDIRECT_PATHS", 1):
            limited = build_review_impact(old, new)
            self.assertEqual(limited["indirect"], graph["indirect"][:1])
            self.assertEqual(limited["indirect"][0]["source"], "submit")
            self.assertTrue(limited["truncated"])
        with patch.object(review_impact, "_MAX_GRAPH_EDGES", 1):
            limited = build_review_impact(old, new)
            self.assertTrue(limited["truncated"])
            self.assertNotIn(("quote", "rate"), _edges(limited))
            self.assertEqual(limited["indirect"], [])

    def test_rename_is_removal_and_addition_with_corresponding_edges(self):
        before = "def old(): return 1\ndef run(): return old()\n"
        graph = build_review_impact(before, before.replace("old", "new"))
        self.assertEqual(_nodes(graph), {"old": "removed", "new": "added", "run": "modified"})
        self.assertEqual(_edges(graph), {("run", "old"): "removed", ("run", "new"): "added"})
        positions = {item["id"]: (item["before_line"], item["after_line"]) for item in graph["nodes"]}
        self.assertEqual(positions, {"old": (1, None), "new": (None, 1), "run": (2, 2)})

    def test_async_methods_receiver_resolution_and_recursion(self):
        source = textwrap.dedent("""\
            async def process(): return await A.value()
            class A:
                @classmethod
                async def value(cls): return cls.calc(2)
                @staticmethod
                def calc(n): return A.calc(n - 1) if n else 0
                def use(self): return self.calc(3)
            class B:
                def calc(self): return 1
                def use(self): return self.calc()
        """)
        graph = build_review_impact(source, source.replace("else 0", "else 1"))
        self.assertEqual(_nodes(graph), {"A.calc": "modified", "A.use": "unchanged", "A.value": "unchanged"})
        self.assertEqual(_edges(graph), {("A.calc", "A.calc"): "unchanged", ("A.use", "A.calc"): "unchanged",
                                        ("A.value", "A.calc"): "unchanged"})
        self.assertEqual(graph["indirect"], [
            {"source": "process", "via": "A.value", "target": "A.calc", "status": "unchanged",
             "before_line": 1, "after_line": 1},
        ])
        graph = build_review_impact(source, source.replace("cls.calc(2)", "cls.calc(3)"))
        self.assertEqual(_nodes(graph)["process"], "unchanged")
        self.assertEqual(_edges(graph)["process", "A.value"], "unchanged")

    def test_unresolved_dynamic_local_bindings_and_nested_bodies_are_not_inferred(self):
        source = textwrap.dedent("""\
            def score(): return 1
            def direct(xs): return [score() for x in xs]
            def unknown(obj): return obj.score()
            def param(score): return score()
            def alias():
                other = score
                return other()
            def shadow():
                from lib import score
                return score()
            def assigned():
                score = lookup()
                return score()
            def nested():
                def later(): return score()
                return lambda: score()
            def nested_shadow():
                def score(): return 0
                return score()
            class Service:
                def score(self): return 2
                @staticmethod
                def other(self): return self.score()
        """)
        graph = build_review_impact(source, source.replace("return 1", "return 10"))
        self.assertEqual(_edges(graph), {("direct", "score"): "unchanged"})
        graph = build_review_impact(source, source.replace("return 2", "return 20"))
        self.assertEqual(_nodes(graph), {"Service.score": "modified"})
        self.assertEqual(graph["edges"], [])

    def test_duplicate_and_rebound_names_never_become_guessed_call_targets(self):
        for extra in ("def value(): return 1", "value = plugin", "from lib import value", "from lib import *"):
            with self.subTest(extra=extra):
                source = f"def value(): return 0\n{extra}\ndef run(): return value()\n"
                graph = build_review_impact(source, source.replace("return value()", "return value() + 1"))
                self.assertEqual(_nodes(graph), {"run": "modified"})
                self.assertFalse(graph["edges"])
                self.assertEqual(build_review_impact(source, source.replace(extra, ""))["status"], "empty")

    def test_comments_line_motion_and_module_only_changes_are_empty(self):
        base = "def f(x): return x\n"
        for left, right in (("", "a=1"), (base, "# comment\n\ndef f(x):\n    return x  # moved\n")):
            self.assertEqual(build_review_impact(left, right),
                             {"status": "empty", "nodes": [], "edges": [], "truncated": False})
        self.assertEqual(_nodes(build_review_impact(base, "@decorator\n" + base)), {"f": "modified"})

    def test_unparseable_or_oversize_side_does_not_fabricate_a_graph(self):
        base = "def f(): pass"
        for invalid, status in (("def incomplete(", "invalid"), ("\x00", "invalid"),
                                ("#" * (review_impact._MAX_SOURCE_CHARS + 1), "too_large"),
                                ("x=0\n" * 12000, "too_large")):
            for left, right in ((base, invalid), (invalid, base)):
                self.assertEqual(build_review_impact(left, right),
                                 {"status": status, "nodes": [], "edges": [], "truncated": False})

    def test_graph_bounds_prioritize_changes_and_keep_references_valid(self):
        base = "def x(): return 0\ndef a(): return x()\ndef b(): return x()\ndef c(): return x()"
        after = base.replace("return 0", "return c()")
        with patch.object(review_impact, "_MAX_GRAPH_NODES", 3), patch.object(review_impact, "_MAX_GRAPH_EDGES", 1):
            graph = build_review_impact(base, after)
            self.assertEqual(graph, build_review_impact(base, after))
            self.assertTrue(graph["truncated"])
            self.assertEqual(len(graph["nodes"]), 3)
            self.assertEqual(_edges(graph), {("x", "c"): "added"})
            self.assertEqual(graph["nodes"][0]["id"], "x")
            self.assertTrue(all(name in _nodes(graph) for pair in _edges(graph) for name in pair))


if __name__ == "__main__":
    unittest.main()
