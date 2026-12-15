"""Exercise the module router independently of card placement and the webview."""

import itertools
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


MODULE = Path(__file__).resolve().parents[1] / "ui" / "module-graph.js"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")


def card(name, x, y, w=164, h=58):
    return dict(id=name, x=x, y=y, w=w, h=h)


def link(source, target, kind="import", **flags):
    return {"from": source, "to": target, "kind": kind, **flags}


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class ModuleRouteTests(unittest.TestCase):
    def route(self, cards, links, width, height):
        args = json.dumps([cards, links, width, height])
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "check.js"
            script.write_text(
                "const window = {};\n" + MODULE.read_text(encoding="utf-8") +
                "\nconst run = () => window.VibeModuleGraph.routes(..." + args + ");\n"
                "(typeof print === 'function' ? print : console.log)(JSON.stringify([run(), run()]));",
                encoding="utf-8",
            )
            result = subprocess.run([ENGINE, str(script)], capture_output=True, encoding="utf-8", timeout=15)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            paths, repeated = json.loads(result.stdout)

        self.assertEqual(paths, repeated, "Identical geometry must restore the same routes")
        self.assertEqual(len(paths), len(links))
        by_id = {c["id"]: c for c in cards}
        for edge, points in zip(links, paths):
            with self.subTest(edge=edge):
                self.assertGreaterEqual(len(points), 2)
                for x, y in points:
                    self.assertTrue(0 <= x <= width and 0 <= y <= height, (x, y))
                for end, (x, y) in (("from", points[0]), ("to", points[-1])):
                    c = by_id[edge[end]]
                    gap = max(abs(x - c["x"]) - c["w"] / 2, abs(y - c["y"]) - c["h"] / 2)
                    self.assertTrue(-0.01 <= gap <= 8, (end, c, points))
                # Check the entire segment, not just its two waypoints.
                for (x, y), (u, v) in zip(points, points[1:]):
                    self.assertTrue((x == u) != (y == v), points)
                    for c in cards:
                        dx, dy = c["w"] / 2 - 0.01, c["h"] / 2 - 0.01
                        through = (min(x, u) < c["x"] + dx and max(x, u) > c["x"] - dx and
                                   min(y, v) < c["y"] + dy and max(y, v) > c["y"] - dy)
                        self.assertFalse(through, (c, points))
        return paths

    def test_unconnected_card_dragged_across_a_link(self):
        ends = [card("a", 115, 133), card("b", 645, 133)]
        links = [link("a", "b", traced=True)]
        before = self.route(ends + [card("c", 362.5, 51.25)], links, 760, 270)
        after = self.route(ends + [card("c", 362.5, 127.75)], links, 760, 270)
        self.assertNotEqual(before, after)

    def test_parallel_and_reciprocal_links_use_separate_ports(self):
        cards = [card("a", 117, 95), card("b", 391, 95)]
        links = [link("a", "b"), link("b", "a"), link("a", "b", "ref")]
        forward, reverse, reference = self.route(cards, links, 508, 190)
        for ends in ((forward[0], reverse[-1], reference[0]), (forward[-1], reverse[0], reference[-1])):
            self.assertEqual(len(set(map(tuple, ends))), 3)

    def test_manual_layout_with_tight_gaps_keeps_arrowheads_outside_cards(self):
        # The drag handler permits 7px horizontal and 11px vertical gaps.
        # None of the hub's normal side exits is clear at these distances.
        cards = [card("hub", 280, 128), card("left", 109, 128), card("right", 451, 128),
                 card("top", 280, 59), card("bottom", 280, 197)]
        self.route(cards, [link("hub", "left"), link("top", "hub")], 560, 256)

    def test_one_column_leaves_a_route_past_intermediate_rows(self):
        cards = [card(str(i), 108, 42 + 76 * i, 184, 52) for i in range(6)]
        links = [link("0", "5"), link("5", "0", "ref"), link("2", "3"), link("1", "4")]
        self.route(cards, links, 216, 464)

    def test_busy_single_column_does_not_stack_wires_at_the_middle_card(self):
        cards = [card(str(i), 108, 42 + 76 * i, 156, 52) for i in range(12)]
        links = [link(str(i % 5), str(6 + i % 6)) for i in range(12)]
        paths = self.route(cards, links, 216, 920)
        # All twelve links have to pass this card, even though it has no links.
        y = cards[5]["y"]
        lanes = [x for path in paths for (x, y1), (_, y2) in zip(path, path[1:])
                 if min(y1, y2) < y < max(y1, y2)]
        self.assertEqual(len(lanes), len(links))
        self.assertEqual(len(set(lanes)), len(links))

    def test_simple_fan_uses_distinct_ports_without_crossings(self):
        cards = [card("hub", 160, 146)] + [card(name, 478, y) for name, y in zip("abc", (50, 146, 242))]
        links = [link("hub", "a"), link("hub", "b", active=True), link("hub", "c", "ref")]
        paths = self.route(cards, links, 640, 292)
        self.assertEqual(len({tuple(points[0]) for points in paths}), len(links))
        for first, second in itertools.combinations(paths, 2):
            for (a, b), (c, d) in itertools.product(zip(first, first[1:]), zip(second, second[1:])):
                # Separate links on this simple fan need not touch, even at bends.
                self.assertTrue(any(max(a[i], b[i]) < min(c[i], d[i]) or
                                    max(c[i], d[i]) < min(a[i], b[i]) for i in (0, 1)), (first, second))
