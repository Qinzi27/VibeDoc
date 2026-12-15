"""Check the production module map without a webview or external packages."""

from html.parser import HTMLParser
import itertools
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

MODULE = Path(__file__).resolve().parents[1] / "ui" / "module-graph.js"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")
ENGINE = str(JSC) if JSC.is_file() else shutil.which("node")


class Graph(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.buttons = {}
        self.arrows = []
        self.routes = []
        self.wires = []
        self.hit_targets = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "button" and "data-module" in attrs:
            self.buttons[attrs["data-module"]] = attrs
        elif tag == "svg":
            _, _, self.width, self.height = map(int, attrs["viewbox"].split())
            self.svg = attrs
        elif tag == "g" and "mg-edge" in attrs.get("class", "").split():
            self.wires.append(attrs)
        elif tag == "use" and attrs.get("class") == "mg-hit":
            self.hit_targets.append(attrs["href"])
        elif tag == "path":
            if "transform" in attrs:
                self.arrows.append(attrs["transform"])
            elif "d" in attrs:
                self.routes.append(attrs["d"])

    def boxes(self):
        for attrs in self.buttons.values():
            left, top, w, h = map(float, re.findall(r"[\d.]+", attrs["style"]))
            yield (left * self.width / 100, top, (left + w) * self.width / 100, top + h)


def model(n):
    return {
        "nodes": [{"id": str(i), "label": f"Module {i}", "files": 2, "functions": i} for i in range(n)],
        "edges": [{"from": str(i), "to": str(i + 1), "count": 1, "kind": "import"} for i in range(n - 1)],
        "selected": "0",
    }


@unittest.skipUnless(ENGINE, "Requires JavaScriptCore or Node")
class ModuleGraphTests(unittest.TestCase):
    def render(self, *cases):
        with tempfile.TemporaryDirectory() as tmp:
            js = Path(tmp) / "check.js"
            js.write_text("const window = {};\n" + MODULE.read_text(encoding="utf-8") +
                          "\nconst cases = " + json.dumps(cases) + ";\n" +
                          "for (const item of cases) {"
                          "  if (item.heat) {"
                          "    item.heat.byModule = new Map(item.heat.byModule);"
                          "    item.heat.links = new Set(item.heat.links.map(pair=>JSON.stringify(pair)));"
                          "  }"
                          "  if (item.trace) item.trace.path = item.trace.path.map(i=>item.edges[i]);"
                          "}\n" +
                          "(typeof print === 'function' ? print : console.log)("
                          "JSON.stringify(cases.map(window.VibeModuleGraph.render)));", encoding="utf-8")
            run = subprocess.run([ENGINE, str(js)], capture_output=True, encoding="utf-8", timeout=15)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            return json.loads(run.stdout)

    def test_escaping_disconnected_nodes_and_counts(self):
        name = 'src/"><img src=x>&a'
        data = {"nodes": [{"id": name, "label": name, "files": 1, "functions": 2, "proposals": 1}],
                "edges": [{"from": name, "to": "not-in-graph"}], "selected": name}
        empty, html, english = self.render({}, data, dict(data, en=True))
        self.assertEqual(empty, "")
        self.assertNotIn("<img", html)
        graph = Graph(html)
        self.assertEqual(list(graph.buttons), [name])
        self.assertIn(name, graph.buttons[name]["title"])
        self.assertIn("1 个提案", graph.buttons[name]["aria-label"])
        self.assertIn("1 file · 2 functions", english)
        self.assertIn("No cross-module links detected", english)
        self.assertFalse(graph.arrows)

    def test_cycle_and_selection_do_not_move_the_buttons(self):
        data = model(6)
        data["edges"] += [{"from": "1", "to": "0", "count": 3, "kind": "ref"},
                          {"from": "3", "to": "3", "count": 1, "kind": "import"}]
        first, second = self.render(data, dict(data, selected="5"))
        a, b = Graph(first), Graph(second)
        self.assertEqual(a.buttons["0"]["aria-pressed"], "true")
        self.assertEqual(b.buttons["0"]["aria-pressed"], "false")
        self.assertEqual(b.buttons["5"]["aria-pressed"], "true")
        self.assertIn("mg-neighbor", a.buttons["1"]["class"])
        self.assertEqual(len(a.arrows), 6)
        self.assertIn("Module 1 → Module 0 · 引用 × 3", first)
        self.assertIn("mg-edge mg-ref mg-active", first)
        self.assertEqual({k: v["style"] for k, v in a.buttons.items()},
                         {k: v["style"] for k, v in b.buttons.items()})
        pair = model(2)
        pair["edges"].append(data["edges"][-2])
        graph = Graph(self.render(pair)[0])
        self.assertEqual(len(set(graph.arrows)), 2)
        self.assertTrue(any("rotate(180)" in arrow for arrow in graph.arrows))
        self.assertTrue(any("rotate(0)" in arrow for arrow in graph.arrows))

    def test_interactive_wire_labels_and_hit_targets_preserve_geometry(self):
        data = model(3)
        name = 'src/"><img src=x>&a'
        data["nodes"][0]["label"] = name
        data["edges"][0]["count"] = 4
        data["edges"][1].update(count=3, pairs=[{"kind": k} for k in ("script_ref", "import", "doc_ref")])
        static, zh, en = self.render(data, dict(data, interactive=True), dict(data, interactive=True, en=True))
        reference = Graph(static)
        self.assertEqual(reference.svg["aria-hidden"], "true")
        self.assertFalse(reference.hit_targets)
        self.assertTrue(all("tabindex" not in wire for wire in reference.wires))
        for html, label in ((zh, "导入"), (en, "Imports")):
            graph = Graph(html)
            self.assertNotIn("<img", html)
            self.assertEqual(graph.svg["role"], "group")
            self.assertNotIn("aria-hidden", graph.svg)
            self.assertEqual(graph.routes, reference.routes)
            self.assertEqual(graph.arrows, reference.arrows)
            self.assertEqual(graph.hit_targets, ["#mg-line-0", "#mg-line-1"])
            self.assertEqual([g["tabindex"] for g in graph.wires], ["-1", "0"])
            self.assertTrue(all(g["role"] == "button" and g["aria-pressed"] == "false" for g in graph.wires))
            self.assertEqual(graph.wires[1]["aria-label"], f"{name} → Module 1 · {label} × 4")
            refs = "引用" if html == zh else "References"
            mixed = f"Module 1 → Module 2 · {label} × 1 · {refs} × 2"
            self.assertEqual(graph.wires[0]["aria-label"], mixed)
            self.assertIn(f"<title>{mixed}</title>", html)

    def test_heat_preserves_geometry_proposals_and_accessible_file_counts(self):
        base = dict(model(6), interactive=True, width=960)
        base["nodes"][3]["proposals"] = 2
        heat = {"byModule": [["0", {"changed": 1}], ["1", {"changed": 2}],
                             ["2", {"changed": 4}], ["3", {"changed": 5, "risk": 1, "affected": 2}],
                             ["4", {"affected": 3}], ["5", {"changed": 0, "risk": -1}]],
                "links": [["0", "1"]]}
        normal, empty, zh, en = self.render(
            base, dict(base, heat={"byModule": [], "links": []}), dict(base, heat=heat), dict(base, heat=heat, en=True))
        self.assertEqual(normal, empty)
        before, marked = Graph(normal), Graph(zh)
        self.assertEqual(before.routes, marked.routes)
        self.assertEqual(before.arrows, marked.arrows)
        self.assertEqual(before.hit_targets, marked.hit_targets)
        self.assertEqual(list(before.boxes()), list(marked.boxes()))
        self.assertEqual(before.buttons["5"], marked.buttons["5"])
        for i, tone in enumerate(["warm-1", "warm-2", "warm-2", "warm-3", "caller"]):
            self.assertIn("mg-" + tone, marked.buttons[str(i)]["class"].split())
        self.assertEqual(marked.buttons["0"]["aria-pressed"], "true")
        self.assertEqual(zh.count('class="mg-risk"'), 1)
        self.assertIn('class="mg-risk">! 1</span>', zh)
        self.assertIn("改动 5 · 调用方 2", zh)
        self.assertIn("5 changed · 2 callers", en)
        self.assertIn('class="mg-proposals">2</span>', zh)
        for phrase in ("5 个文件有改动", "2 个调用方文件可能受影响", "1 个文件需核对", "2 个提案"):
            self.assertIn(phrase, marked.buttons["3"]["aria-label"])
        tooltip = Graph(en).buttons["3"]["title"]
        for phrase in ("5 changed files", "2 potentially affected caller files", "1 file to check", "2 proposals"):
            self.assertIn(phrase, tooltip)

    def test_heat_marks_only_matching_directed_imports_and_respects_trace_and_filters(self):
        data = dict(model(3), interactive=True, selected="1", en=True)
        data["edges"].extend([{"from": "1", "to": "0", "count": 1, "kind": "import"},
                              {"from": "2", "to": "1", "count": 1, "kind": "ref"}])
        heat = {"byModule": [["0", {"changed": 1, "affected": 2}]], "links": [["0", "1"], ["2", "1"]]}
        trace = {"from": "0", "to": "2", "path": [0, 1]}
        marked, outgoing, traced, narrow = self.render(
            dict(data, heat=heat), dict(data, heat=heat, linkFilter="out"),
            dict(data, heat=heat, trace=trace), dict(data, heat=heat, width=300))
        for html in (marked, traced, narrow):
            graph = Graph(html)
            highlights = [w for w in graph.wires if "mg-impact" in w["class"].split()]
            self.assertEqual(len(highlights), 1)
            wire = highlights[0]
            self.assertEqual((wire["data-from"], wire["data-to"]), ("0", "1"))
            self.assertIn("Potentially affected call path", wire["aria-label"])
            if html == traced:
                self.assertIn("mg-traced", wire["class"])
                self.assertIn("mg-on-path", graph.buttons["0"]["class"])
        self.assertNotIn("mg-impact", outgoing)
        self.assertIn("Δ 1 · ↗ 2", narrow)
        self.assertIn("1 changed file", Graph(narrow).buttons["0"]["aria-label"])

    def test_comparison_exposes_file_and_pair_deltas_without_heat_trace_or_proposals(self):
        base = dict(model(5), interactive=True, width=980)
        base["nodes"][0]["label"] = 'old/<bad>"'
        for group in (base["nodes"], base["edges"]):
            for row, delta, before, after in zip(group, ["removed", "added", "modified", "unchanged"],
                                                 [3, 0, 2, 1], [0, 4, 2, 1]):
                row.update(delta=delta, beforeCount=before, afterCount=after)
        base["edges"][2].update(kind="ref", count=4, pairs=[{"kind": "doc_ref"}] * 4)
        compare = dict(base, comparison=True, heat={"byModule": [["0", {"changed": 1}]], "links": [["0", "1"]]},
                       trace={"from": "0", "to": "1", "path": [0]})
        compare["nodes"] = [dict(n, proposals=3) for n in base["nodes"]]
        old, zh, en, partial = self.render(base, compare, dict(compare, en=True),
                                          dict(compare, edges=[], partial=True))
        graph = Graph(zh)
        self.assertEqual(list(graph.boxes()), list(Graph(old).boxes()))
        self.assertEqual(graph.hit_targets, Graph(old).hit_targets)
        self.assertNotIn("未识别到跨模块关系", partial)
        for term in ("mg-risk", "mg-heat", "mg-traced", "mg-proposals", "mg-route-slot", "<bad>", "函数"):
            self.assertNotIn(term, zh)
        for idx, delta in enumerate(["removed", "added", "modified"]):
            self.assertIn(f"mg-{delta}", graph.buttons[str(idx)]["class"])
            edge = next(w for w in graph.wires if w["data-from"] == str(idx))
            self.assertIn(f"mg-{delta}", edge["class"])
        self.assertIn("移除 · 文件 3 → 0", graph.buttons["0"]["aria-label"])
        self.assertIn("变化 · 文件关系 2 → 2 · 引用", zh)
        self.assertNotIn("引用 × 4", zh)
        self.assertIn("Added · Files 0 → 4", Graph(en).buttons["1"]["title"])
        self.assertIn("Removed · File links 3 → 0", en)
        self.assertIn("Changed · File links 2 → 2", en)
        self.assertEqual(zh.count('class="mg-delta-mark"'), 3)
        self.assertEqual(len(set(re.findall(r'<path d="([^"]+)" fill="currentColor" transform=', zh))), 3)
        for sign in ("+", "−", "Δ"):
            self.assertIn(f">{sign}</text>", zh)

    def test_comparison_focus_pins_both_endpoints_and_direction_even_at_capacity(self):
        data = dict(model(60), interactive=True, comparison=True)
        data["edges"] = [{"from": str(a), "to": str(b), "kind": "import", "delta": "added",
                          "beforeCount": 0, "afterCount": 1, "count": 1}
                         for a, b in itertools.permutations(range(13), 2)]
        data["edges"].extend([{"from": "57", "to": "58", "kind": "ref", "delta": "unchanged"},
                              {"from": "58", "to": "57", "kind": "ref", "delta": "unchanged"}])
        target = {"from": "58", "to": "57"}
        old, focused, filtered = self.render(data, dict(data, focusEdge=target),
                                             dict(data, focusEdge=target, linkFilter="out"))
        self.assertNotIn("57", Graph(old).buttons)
        self.assertEqual(len(Graph(focused).wires), 18)
        for html in (focused, filtered):
            graph = Graph(html)
            self.assertLessEqual(len(graph.buttons), 12)
            self.assertTrue({"0", "57", "58"} <= graph.buttons.keys())
            focused_wire, = [w for w in graph.wires if w["tabindex"] == "0"]
            self.assertEqual((focused_wire["data-from"], focused_wire["data-to"]), ("58", "57"))
            self.assertNotIn("mg-traced", focused_wire["class"])
            self.assertNotIn("mg-route-slot", html)
            self.assertNotIn("NaN", html)

    def test_small_maps_fit_grid_including_narrow_views(self):
        cases = [dict(model(n), width=w) for w in (216, 330, 548, 640, 809, 810, 1120)
                 for n in (1, 2, 4, 6, 7, 12)]
        for case, html in zip(cases, self.render(*cases)):
            with self.subTest(width=case["width"], nodes=len(case["nodes"])):
                graph = Graph(html)
                self.assertEqual(graph.width, case["width"])
                self.assertEqual(len(graph.buttons), len(case["nodes"]))
                self.assertEqual(len(graph.routes), len(case["edges"]))
                for x, y, right, bottom in graph.boxes():
                    self.assertTrue(0 <= x < right <= graph.width)
                    self.assertTrue(0 <= y < bottom <= graph.height)
                for a, b in itertools.combinations(graph.boxes(), 2):
                    self.assertTrue(a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])
                if case["width"] >= 548:
                    self.assertLessEqual(graph.height, 320)

    def test_large_maps_keep_selection_and_report_omitted_nodes_and_links(self):
        data = model(300)
        data["selected"] = "291"
        data["edges"].extend({"from": str(i), "to": str(j), "kind": "ref", "count": 1}
                             for i, j in itertools.permutations(range(18), 2) if j != i + 1)
        html = self.render(data)[0]
        graph = Graph(html)
        self.assertEqual(len(graph.buttons), 12)
        self.assertEqual(len(graph.arrows), 18)
        self.assertEqual(graph.buttons["291"]["aria-pressed"], "true")
        self.assertTrue({"290", "292"} <= graph.buttons.keys())
        self.assertIn("显示 12 / 300 个模块 · 18 /", html)
        self.assertNotIn("NaN", html)

    def test_direction_filter_precedes_link_cap_and_keeps_card_positions(self):
        data = model(16)
        data["edges"] = [{"from": "0", "to": str(i), "kind": "import", "count": 3}
                         for i in range(1, 16)]
        data["edges"] += [{"from": str(i), "to": "0", "kind": "ref", "count": 1}
                          for i in range(1, 16)]
        full, incoming, outgoing, direct = self.render(
            *(dict(data, linkFilter=mode, width=960, en=True) for mode in ("all", "in", "out", "direct")))
        baseline = Graph(full)
        self.assertEqual(len(baseline.routes), 18)
        self.assertEqual(full.count('data-to="0"'), 7)
        for html, endpoint in [(incoming, 'data-to="0"'), (outgoing, 'data-from="0"')]:
            self.assertEqual(html.count(endpoint), 11)
            self.assertEqual(len(Graph(html).routes), 11)
            self.assertIn("Showing 11 / 15 matching links", html)
        self.assertIn("Showing 18 / 30 matching links", direct)
        for html in (incoming, outgoing, direct):
            self.assertEqual({k: v["style"] for k, v in baseline.buttons.items()},
                             {k: v["style"] for k, v in Graph(html).buttons.items()})

    def test_hidden_neighbor_is_distinguished_from_no_matches(self):
        data = model(13)
        data["edges"] = [{"from": "0", "to": str(i), "kind": "import"} for i in range(1, 12)]
        hidden = dict(data, edges=data["edges"] + [{"from": "12", "to": "0", "kind": "ref"}])
        empty, partial = self.render(dict(data, linkFilter="in"), dict(hidden, linkFilter="in"))
        self.assertFalse(Graph(empty).routes)
        self.assertIn("没有符合条件的连线", empty)
        self.assertFalse(Graph(partial).routes)
        self.assertIn("0 / 1 条匹配关系", partial)


if __name__ == "__main__":
    unittest.main()
