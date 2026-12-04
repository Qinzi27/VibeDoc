# -*- coding: utf-8 -*-
"""
VibeDoc 多语言解析、扫描、渲染与无损写回验收测试套件。
"""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from core.languages import get_language_by_filename, get_supported_extensions
from core.parser import parse_document, update_segment_in_document
from core.project import detect_project_profile, scan_workspace_files

ROOT_DIR = Path(__file__).resolve().parent.parent


JSC_PATH = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")


def _run_frontend_renderer_check(cases):
    """使用 macOS 内置 JavaScriptCore (jsc) 或 Node.js 加载 ui/renderers.js 并验收前端渲染与语法高亮输出。"""
    if JSC_PATH.exists():
        with tempfile.TemporaryDirectory() as tmp:
            data_path = Path(tmp) / "cases.json"
            harness_path = Path(tmp) / "harness.js"
            data_path.write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
            harness_path.write_text(
                "\n".join([
                    "var window = {};",
                    f"load({json.dumps(str(ROOT_DIR / 'ui' / 'renderers.js'))});",
                    "var reg = window.VibeRendererRegistry;",
                    f"var input = JSON.parse(readFile({json.dumps(str(data_path))}));",
                    "var results = input.map(function(c) {",
                    "  var rendered = c.segments.map(function(seg) { return reg.renderSegment(seg, c.filename); });",
                    "  var flowchartHtml = reg.renderFlowchart(c.flowchart, 'canvas');",
                    "  var meta = reg.getLanguageMeta(c.filename);",
                    "  var wrapped = reg.wrapAiTagForFile(c.filename, 'LOCK', ['sample_line']);",
                    "  return { filename: c.filename, rendered: rendered, flowchartHtml: flowchartHtml, meta: meta ? { id: meta.id, tag: meta.tag, icon: meta.icon } : null, wrapped: wrapped };",
                    "});",
                    "print(JSON.stringify(results));",
                ]),
                encoding="utf-8",
            )
            proc = subprocess.run(
                [str(JSC_PATH), str(harness_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=True,
            )
            return json.loads(proc.stdout)

    script = r"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync(process.argv[1], 'utf8');
const sandbox = { window: {} };
vm.createContext(sandbox);
vm.runInContext(code, sandbox);
const reg = sandbox.window.VibeRendererRegistry;
const input = JSON.parse(fs.readFileSync(0, 'utf8'));
const results = input.map((c) => {
  const rendered = c.segments.map((seg) => reg.renderSegment(seg, c.filename));
  const flowchartHtml = reg.renderFlowchart(c.flowchart, 'canvas');
  const meta = reg.getLanguageMeta(c.filename);
  const wrapped = reg.wrapAiTagForFile(c.filename, 'LOCK', ['sample_line']);
  return { filename: c.filename, rendered, flowchartHtml, meta: meta ? { id: meta.id, tag: meta.tag, icon: meta.icon } : null, wrapped };
});
process.stdout.write(JSON.stringify(results));
"""
    proc = subprocess.run(
        ["node", "-e", script, str(ROOT_DIR / "ui" / "renderers.js")],
        input=json.dumps(cases, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return json.loads(proc.stdout)


class Tier1LanguageTests(unittest.TestCase):
    """第一档验收：TypeScript / TSX / JSX、HTML、CSS。"""

    def test_tier1_extensions_registered_and_scanned(self):
        exts = get_supported_extensions()
        for ext in (".ts", ".mts", ".cts", ".tsx", ".jsx", ".html", ".htm", ".css", ".scss", ".less"):
            self.assertIn(ext, exts)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "tsconfig.json").write_text('{"compilerOptions":{}}', encoding="utf-8")
            (root / "src").mkdir()
            (root / "src" / "App.tsx").write_text("export function App() { return <div/>; }\n", encoding="utf-8")
            (root / "src" / "styles.css").write_text(":root { --c: #000; }\n", encoding="utf-8")
            (root / "index.html").write_text("<!DOCTYPE html><html><head><title>T</title></head><body></body></html>\n", encoding="utf-8")

            files = scan_workspace_files(root, ROOT_DIR)
            self.assertIn("src/App.tsx", files)
            self.assertIn("src/styles.css", files)
            self.assertIn("index.html", files)

            profile = detect_project_profile(root, files, ROOT_DIR)
            self.assertEqual(profile["project_type"], "ts_project")

    def test_tsx_parsing_flowchart_ai_blocks_and_lossless_edit(self):
        sample = """\
// Dashboard component
import React, {
  useState,
  useEffect,
} from "react";
import type { MetricItem } from "./types";

export interface DashboardProps {
  title: string;
  items: MetricItem[];
}

// @AI:LOCK format_metric
export function formatMetric(value: number): string {
  // Format metric with unit
  return `${value.toFixed(1)}%`;
}
// @AI:END

export const MetricBadge: React.FC<{ value: number }> = ({ value }) => {
  const label = formatMetric(value);
  return <span className="badge">{label}</span>;
};

export function Dashboard({ title, items }: DashboardProps) {
  const [selected, setSelected] = useState(0);
  return (
    <section>
      <h1>{title}</h1>
      <MetricBadge value={items[selected]?.score ?? 0} />
    </section>
  );
}
"""
        parsed = parse_document(sample, filename="src/Dashboard.tsx")
        self.assertEqual(parsed["language"]["tag"], "TSX")
        segs = parsed["segments"]
        self.assertGreaterEqual(len(segs), 5)

        ai_locks = [s for s in segs if s["kind"] == "ai_block" and s["tag"] == "LOCK"]
        self.assertEqual(len(ai_locks), 1)
        self.assertIn("formatMetric", ai_locks[0]["signature"])

        # 检查流程图节点与跨块调用边（formatMetric 调用 + JSX <MetricBadge 组件调用，不误报泛型 <DashboardProps>）
        call_labels = {e["label"] for e in parsed["flowchart"]["edges"] if e["kind"] == "call"}
        self.assertIn("调用 formatMetric()", call_labels)
        self.assertIn("调用 MetricBadge()", call_labels)
        self.assertNotIn("调用 DashboardProps()", call_labels)

        # 验证单个区块无损替换
        target = next(s for s in segs if "DashboardProps" in s["raw_text"])
        replaced = target["raw_text"].replace("title: string;", "title: string;\n  subtitle?: string;")
        updated = update_segment_in_document(sample, target["start_line"], target["end_line"], replaced)
        self.assertIn("subtitle?: string;", updated)
        self.assertIn("export function Dashboard", updated)
        self.assertEqual(updated.replace("  subtitle?: string;\n", ""), sample)

    def test_html_parsing(self):
        raw = (
            "<!DOCTYPE html>\n<html>\n<head>\n  <title>Demo</title>\n"
            "  <style>body { color: #111; }</style>\n</head>\n"
            "<body>\n  <main><h1>VibeDoc</h1></main>\n"
            "  <script>console.log('ready');</script>\n</body>\n</html>\n"
        )
        parsed = parse_document(raw, filename="sample_theater.html")
        self.assertEqual(parsed["language"]["id"], "html")
        segs = parsed["segments"]
        # 应清晰拆分为 Head / <style> / Body / <script>
        self.assertGreaterEqual(len(segs), 4)
        sigs = [s["signature"] for s in segs]
        self.assertTrue(any("<style>" in sig for sig in sigs))
        self.assertTrue(any("<script>" in sig for sig in sigs))

        # 验证 HTML 中的 <!-- @AI:LOCK --> 注释标签
        ai_html = """\
<!DOCTYPE html>
<html>
<head><title>Demo</title></head>
<body>
<!-- @AI:LOCK hero_banner -->
<section id="hero">
  <h1>Locked Hero</h1>
</section>
<!-- @AI:END -->
<main><p>Editable body</p></main>
</body>
</html>
"""
        parsed_ai = parse_document(ai_html, filename="demo.html")
        self.assertEqual(parsed_ai["counts"]["LOCK"], 1)

    def test_css_parsing_ai_block_comment_and_real_style_css(self):
        sample_css = """\
/* Design tokens */
:root {
  --accent: #2563eb;
  --radius: 8px;
}

/* @AI:LOCK button_base */
.btn {
  display: inline-flex;
  padding: 6px 12px;
}
/* @AI:END */

/* ==== Layout Grid ==== */
.grid {
  display: grid;
  gap: 12px;
}

@media (max-width: 768px) {
  .grid {
    gap: 8px;
  }
}
"""
        parsed = parse_document(sample_css, filename="ui/theme.css")
        self.assertEqual(parsed["language"]["id"], "css")
        self.assertEqual(parsed["counts"]["LOCK"], 1)
        segs = parsed["segments"]
        self.assertGreaterEqual(len(segs), 4)
        self.assertTrue(any("@media" in (s["signature"] or "") for s in segs))

        # 真实仓库 2000+ 行 ui/style.css 也能拆分为合理数量的模块卡片
        real_css = (ROOT_DIR / "ui" / "style.css").read_text(encoding="utf-8")
        parsed_real = parse_document(real_css, filename="ui/style.css")
        self.assertGreaterEqual(len(parsed_real["segments"]), 15)
        self.assertLessEqual(len(parsed_real["segments"]), 200)

    def test_tier1_frontend_renderers_no_corrupted_html(self):
        cases = []
        samples = [
            ("src/App.tsx", 'import React from "react";\n\nexport interface Props { count: number; }\n\nexport const Counter: React.FC<Props> = ({ count }) => {\n  return <button className="btn">{count}</button>;\n};\n'),
            (
                "index.html",
                '<!DOCTYPE html>\n<html>\n<head>\n  <title>App</title>\n  <link rel="stylesheet" href="app.css">\n</head>\n<style>\n.btn { color: #fff; }\n</style>\n<body>\n  <main><h1>Hi</h1></main>\n  <script>\n  function run() { return 1; }\n  </script>\n</body>\n</html>\n',
            ),
            ("app.css", ':root {\n  --brand: #2563eb;\n}\n\n@media (max-width: 640px) {\n  .btn { padding: 4px; }\n}\n'),
        ]
        for fn, text in samples:
            parsed = parse_document(text, filename=fn)
            cases.append({"filename": fn, "segments": parsed["segments"], "flowchart": parsed["flowchart"]})

        results = _run_frontend_renderer_check(cases)
        for res in results:
            joined = "\n".join(res["rendered"])
            self.assertNotIn("<span <span", joined, f"Corrupted nested span in {res['filename']}")
            self.assertNotIn("\x00", joined, f"Leaked placeholder token in {res['filename']}")
            self.assertTrue(len(res["flowchartHtml"]) > 0)

        # 检查特定语言渲染特征与 @AI 标签包裹方式
        tsx_res, html_res, css_res = results
        self.assertIn("ts-header-card", tsx_res["rendered"][0])
        self.assertIn("INTERFACE", "\n".join(tsx_res["rendered"]))
        self.assertIn("COMPONENT", "\n".join(tsx_res["rendered"]))
        self.assertTrue(tsx_res["wrapped"].startswith("// @AI:LOCK"))
        self.assertIn("html-header-card", html_res["rendered"][0])
        self.assertIn("STYLE", "\n".join(html_res["rendered"]))
        self.assertIn("SCRIPT", "\n".join(html_res["rendered"]))
        self.assertTrue(html_res["wrapped"].startswith("<!-- @AI:LOCK -->"))
        self.assertIn("css-header-card", css_res["rendered"][0])
        self.assertIn("MEDIA", "\n".join(css_res["rendered"]))
        self.assertTrue(css_res["wrapped"].startswith("/* @AI:LOCK */"))


class Tier2LanguageTests(unittest.TestCase):
    """第二档验收：Go / Rust / C / C++ / Java / C# / Swift / Kotlin 通用花括号引擎。"""

    def test_tier2_extensions_and_project_detection(self):
        exts = get_supported_extensions()
        for ext in (".go", ".rs", ".c", ".h", ".cpp", ".hpp", ".java", ".cs", ".swift", ".kt", ".kts"):
            self.assertIn(ext, exts)

        marker_cases = [
            ("go.mod", "main.go", "package main\nfunc main() {}\n", "go_project"),
            ("Cargo.toml", "src/main.rs", "fn main() {}\n", "rust_project"),
            ("CMakeLists.txt", "src/main.cpp", "int main() { return 0; }\n", "c_cpp_project"),
            ("pom.xml", "App.java", "public class App {}\n", "java_project"),
            ("Demo.csproj", "Program.cs", "class Program {}\n", "csharp_project"),
            ("Package.swift", "App.swift", "struct App {}\n", "swift_project"),
        ]
        for marker, src_rel, src_body, expected_type in marker_cases:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / marker).write_text("# marker\n", encoding="utf-8")
                src_file = root / src_rel
                src_file.parent.mkdir(parents=True, exist_ok=True)
                src_file.write_text(src_body, encoding="utf-8")
                files = scan_workspace_files(root, ROOT_DIR)
                self.assertIn(src_rel, files)
                profile = detect_project_profile(root, files, ROOT_DIR)
                self.assertEqual(profile["project_type"], expected_type, f"Failed for {marker}")

    def test_go_and_rust_splitting_calls_and_ai_blocks(self):
        go_src = """\
// HTTP health server
package server

import (
\t"fmt"
\t"net/http"
)

type Server struct {
\tAddr string
}

// @AI:LOCK normalize_addr
func normalizeAddr(addr string) string {
\t// Ensure port prefix
\treturn addr
}
// @AI:END

// Start begins listening.
func (s *Server) Start() error {
\taddr := normalizeAddr(s.Addr)
\tfmt.Println(addr)
\treturn http.ListenAndServe(addr, nil)
}
"""
        parsed_go = parse_document(go_src, filename="server.go")
        self.assertEqual(parsed_go["language"]["tag"], "GO")
        self.assertEqual(parsed_go["counts"]["LOCK"], 1)
        self.assertGreaterEqual(len(parsed_go["segments"]), 4)
        go_calls = {e["label"] for e in parsed_go["flowchart"]["edges"] if e["kind"] == "call"}
        self.assertIn("调用 normalizeAddr()", go_calls)

        rust_src = """\
//! Core scoring crate
use std::collections::{
    HashMap,
    HashSet,
};

#[derive(Debug, Clone)]
pub struct ScoreCard {
    pub total: i64,
}

// @AI:EDIT compute_total
pub fn compute_total(nums: &[i64]) -> i64 {
    nums.iter().sum()
}
// @AI:END

impl ScoreCard {
    pub fn from_slice(nums: &[i64]) -> Self {
        Self { total: compute_total(nums) }
    }
}
"""
        parsed_rs = parse_document(rust_src, filename="src/lib.rs")
        self.assertEqual(parsed_rs["language"]["tag"], "RS")
        self.assertEqual(parsed_rs["counts"]["EDIT"], 1)
        self.assertGreaterEqual(len(parsed_rs["segments"]), 4)
        rs_calls = {e["label"] for e in parsed_rs["flowchart"]["edges"] if e["kind"] == "call"}
        self.assertIn("调用 compute_total()", rs_calls)

        # 验收 Go / Rust 前端渲染
        go_rs_rendered = _run_frontend_renderer_check([
            {"filename": "server.go", "segments": parsed_go["segments"], "flowchart": parsed_go["flowchart"]},
            {"filename": "src/lib.rs", "segments": parsed_rs["segments"], "flowchart": parsed_rs["flowchart"]},
        ])
        for res in go_rs_rendered:
            joined = "\n".join(res["rendered"])
            self.assertNotIn("<span <span", joined)
            self.assertNotIn("\x00", joined)
            self.assertIn("HEADER", res["rendered"][0])

    def test_c_cpp_java_csharp_swift_kotlin_splitting_and_lossless_edit(self):
        samples = [
            (
                "engine.c",
                "C",
                """\
/* Native math utilities */
#include <stdio.h>
#include <math.h>

struct Vec2 {
    double x;
    double y;
};

static double dot_prod(struct Vec2 a, struct Vec2 b) {
    return a.x * b.x + a.y * b.y;
}

int main(int argc, char **argv) {
    struct Vec2 v = {1.0, 2.0};
    printf("%f\\n", dot_prod(v, v));
    return 0;
}
""",
                "调用 dot_prod()",
            ),
            (
                "vector_ops.cpp",
                "CPP",
                """\
#include <vector>
#include <string>
using namespace std;

template <typename T>
class Accumulator {
public:
    T sum = 0;
};

double average_vec(const vector<double>& xs) {
    double s = 0;
    for (double x : xs) s += x;
    return xs.empty() ? 0.0 : s / xs.size();
}

int run_pipeline() {
    vector<double> data = {1.0, 2.0, 3.0};
    return static_cast<int>(average_vec(data));
}
""",
                "调用 average_vec()",
            ),
            (
                "UserService.java",
                "JAVA",
                """\
package com.example.app;

import java.util.List;
import java.util.Optional;

public class UserService {
    private final List<String> users;

    public String normalizeName(String raw) {
        return raw.trim().toLowerCase();
    }

    @Override
    public String toString() {
        return normalizeName("Admin");
    }
}
""",
                "调用 normalizeName()",
            ),
            (
                "OrderService.cs",
                "CS",
                """\
using System;
using System.Collections.Generic;

namespace Shop.Core;

public class OrderService
{
    private decimal ApplyDiscount(decimal amount)
    {
        return amount * 0.9m;
    }

    public decimal CalculateTotal(decimal amount)
    {
        return ApplyDiscount(amount);
    }
}
""",
                "调用 ApplyDiscount()",
            ),
            (
                "Tracker.swift",
                "SWIFT",
                """\
import Foundation

struct TrackPoint {
    let lat: Double
    let lon: Double
}

func computeDistance(_ a: TrackPoint, _ b: TrackPoint) -> Double {
    return abs(a.lat - b.lat) + abs(a.lon - b.lon)
}

func summarizeRoute(_ pts: [TrackPoint]) -> Double {
    guard pts.count >= 2 else { return 0 }
    return computeDistance(pts[0], pts[1])
}
""",
                "调用 computeDistance()",
            ),
            (
                "Router.kt",
                "KT",
                """\
package dev.vibedoc.router

import java.net.URI

data class Route(val path: String, val handler: String)

fun normalizePath(raw: String): String {
    return raw.trim().lowercase()
}

fun resolveRoute(raw: String): Route {
    val clean = normalizePath(raw)
    return Route(clean, "default")
}
""",
                "调用 normalizePath()",
            ),
        ]

        frontend_cases = []
        for fn, expected_tag, src, expected_call in samples:
            parsed = parse_document(src, filename=fn)
            self.assertEqual(parsed["language"]["tag"], expected_tag, f"Wrong tag for {fn}")
            self.assertGreaterEqual(len(parsed["segments"]), 3, f"Expected >=3 segments for {fn}")
            calls = {e["label"] for e in parsed["flowchart"]["edges"] if e["kind"] == "call"}
            self.assertIn(expected_call, calls, f"Missing call edge {expected_call} in {fn}; got {calls}")

            # 验收无损段落替换
            seg = parsed["segments"][-1]
            edited = seg["raw_text"] + "\n// edited"
            updated = update_segment_in_document(src, seg["start_line"], seg["end_line"], edited)
            self.assertTrue(updated.endswith("// edited\n"))
            self.assertEqual(updated.replace("\n// edited\n", "\n"), src)

            frontend_cases.append({"filename": fn, "segments": parsed["segments"], "flowchart": parsed["flowchart"]})

        # 用 JavaScriptCore 验收全部 6 + Go/Rust 前端卡片与高亮无损坏
        rendered_results = _run_frontend_renderer_check(frontend_cases)
        for res in rendered_results:
            joined = "\n".join(res["rendered"])
            self.assertNotIn("<span <span", joined, f"Corrupted span in {res['filename']}")
            self.assertNotIn("\x00", joined, f"Leaked placeholder in {res['filename']}")
            self.assertIn("HEADER", res["rendered"][0], f"Missing header card in {res['filename']}")
            self.assertTrue(res["wrapped"].startswith("// @AI:LOCK"), f"Wrong tag wrap for {res['filename']}")


class Tier3LanguageTests(unittest.TestCase):
    """第三档验收：R / SQL / Julia / Lua / Ruby 数据科学、查询与脚本语言。"""

    def test_tier3_extensions_and_project_detection(self):
        exts = get_supported_extensions()
        for ext in (".r", ".sql", ".jl", ".lua", ".rb"):
            self.assertIn(ext, exts)

        marker_cases = [
            ("DESCRIPTION", "analysis.R", "library(dplyr)\n", "r_project"),
            ("Project.toml", "sim.jl", "using Statistics\n", "julia_project"),
            ("Gemfile", "app.rb", "require 'json'\n", "ruby_project"),
        ]
        for marker, src_rel, src_body, expected_type in marker_cases:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / marker).write_text("meta\n", encoding="utf-8")
                (root / src_rel).write_text(src_body, encoding="utf-8")
                files = scan_workspace_files(root, ROOT_DIR)
                self.assertIn(src_rel, files)
                profile = detect_project_profile(root, files, ROOT_DIR)
                self.assertEqual(profile["project_type"], expected_type)

    def test_r_sql_julia_lua_ruby_parsing_calls_ai_blocks_and_renderers(self):
        r_src = """\
# Marine telemetry preprocessing
library(dplyr)
library(ggplot2)

# @AI:LOCK clean_tracks
clean_tracks <- function(df) {
  # Remove missing coordinates
  df[!is.na(df$lat), ]
}
# @AI:END

# Summarize Species ----
summarize_species <- function(df) {
  valid <- clean_tracks(df)
  nrow(valid)
}
"""
        sql_src = """\
-- Core analytics schema
CREATE TABLE tracks (
    track_id BIGINT PRIMARY KEY,
    species TEXT NOT NULL,
    distance_km DOUBLE PRECISION
);

-- @AI:LOCK daily_view
CREATE OR REPLACE VIEW species_summary AS
SELECT species, SUM(distance_km) AS total_km
FROM tracks
GROUP BY species;
-- @AI:END

WITH ranked AS (
    SELECT species, total_km
    FROM species_summary
)
SELECT * FROM ranked ORDER BY total_km DESC;
"""
        jl_src = """\
# Ocean diffusion simulation
using Statistics
using LinearAlgebra

struct GridConfig
    nx::Int
    dt::Float64
end

# @AI:LOCK step_energy
function step_energy(vals::Vector{Float64})
    return mean(vals)
end
# @AI:END

function run_sim(cfg::GridConfig, vals::Vector{Float64})
    return step_energy(vals) * cfg.dt
end
"""
        lua_src = """\
-- Plugin helper module
local json = require("dkjson")

local M = {}

-- @AI:LOCK clamp_val
local function clamp_val(x, lo, hi)
    if x < lo then return lo end
    if x > hi then return hi end
    return x
end
-- @AI:END

function M.score(raw)
    return clamp_val(raw, 0, 100)
end

return M
"""
        rb_src = """\
# frozen_string_literal: true
require "json"

class ReportBuilder
  # @AI:LOCK format_title
  def format_title(name)
    return "Untitled" if name.nil?
    name.strip.upcase
  end
  # @AI:END

  def build(name)
    title = format_title(name)
    { title: title }.to_json
  end
end
"""

        cases = [
            ("telemetry.R", "R", r_src, "调用 clean_tracks()", "# @AI:LOCK"),
            ("warehouse.sql", "SQL", sql_src, "引用 tracks", "-- @AI:LOCK"),
            ("diffusion.jl", "JL", jl_src, "调用 step_energy()", "# @AI:LOCK"),
            ("plugin.lua", "LUA", lua_src, "调用 clamp_val()", "-- @AI:LOCK"),
            ("report.rb", "RB", rb_src, "调用 format_title()", "# @AI:LOCK"),
        ]

        frontend_cases = []
        expected_wraps = {}
        for fn, expected_tag, src, expected_edge, expected_wrap in cases:
            parsed = parse_document(src, filename=fn)
            self.assertEqual(parsed["language"]["tag"], expected_tag, f"Wrong tag for {fn}")
            self.assertEqual(parsed["counts"]["LOCK"], 1, f"Expected 1 @AI:LOCK in {fn}")
            self.assertGreaterEqual(len(parsed["segments"]), 3, f"Expected >=3 segments in {fn}")

            edges = {e["label"] for e in parsed["flowchart"]["edges"] if e["kind"] == "call"}
            self.assertIn(expected_edge, edges, f"Missing edge {expected_edge} in {fn}; got {edges}")

            # 验收单块无损替换
            target = parsed["segments"][-1]
            edited = target["raw_text"] + "\n"
            updated = update_segment_in_document(src, target["start_line"], target["end_line"], target["raw_text"])
            self.assertEqual(updated, src, f"Identity edit was not lossless for {fn}")

            frontend_cases.append({"filename": fn, "segments": parsed["segments"], "flowchart": parsed["flowchart"]})
            expected_wraps[fn] = expected_wrap

        results = _run_frontend_renderer_check(frontend_cases)
        for res in results:
            fn = res["filename"]
            joined = "\n".join(res["rendered"])
            self.assertNotIn("<span <span", joined, f"Corrupted span in {fn}")
            self.assertNotIn("\x00", joined, f"Leaked placeholder in {fn}")
            self.assertTrue(res["wrapped"].startswith(expected_wraps[fn]), f"Wrong wrap for {fn}: {res['wrapped']}")
            self.assertTrue(len(res["flowchartHtml"]) > 0)


class ParityAndRegressionTests(unittest.TestCase):
    """全量验收：前后端语言注册一致性、Markdown 多语言围栏高亮与原有内置示例零回归。"""

    def test_backend_and_frontend_extension_parity(self):
        """确保后端支持的每一个扩展名在前端均有对应元数据与渲染器（不退化为未识别格式）。"""
        exts = sorted(get_supported_extensions())
        cases = []
        for ext in exts:
            fn = f"probe{ext}"
            parsed = parse_document("sample\n", filename=fn)
            cases.append({"filename": fn, "segments": parsed["segments"], "flowchart": parsed["flowchart"]})

        results = _run_frontend_renderer_check(cases)
        for ext, res in zip(exts, results):
            spec = get_language_by_filename(f"probe{ext}")
            self.assertIsNotNone(spec, f"Backend missing spec for {ext}")
            self.assertIsNotNone(res["meta"], f"Frontend LANG_META_BY_EXT missing {ext}")
            self.assertEqual(res["meta"]["tag"], spec.tag, f"Tag mismatch on {ext}: backend={spec.tag}, frontend={res['meta']['tag']}")
            self.assertTrue(res["rendered"], f"Empty render output for {ext}")

    def test_markdown_fenced_blocks_highlight_all_tiers(self):
        md_doc = """\
# Multi-Language Code Blocks

```tsx
export const Btn = () => <button className="ok">Go</button>;
```

```go
func main() { fmt.Println("hi") }
```

```rust
pub fn calc(x: i32) -> i32 { x + 1 }
```

```sql
SELECT id, name FROM users WHERE active = 1;
```

```r
clean <- function(df) { nrow(df) }
```
"""
        parsed = parse_document(md_doc, filename="guide.md")
        res = _run_frontend_renderer_check([
            {"filename": "guide.md", "segments": parsed["segments"], "flowchart": parsed["flowchart"]}
        ])[0]
        html = "\n".join(res["rendered"])
        self.assertNotIn("<span <span", html)
        self.assertNotIn("\x00", html)
        self.assertIn("code-tag", html)
        self.assertIn("code-kw", html)
        self.assertIn("code-type", html)

    def test_existing_builtin_examples_no_regression(self):
        """回归验证仓库内置的所有原生示例文档解析与前端渲染正常。"""
        example_files = [
            "README.md",
            "examples/vibe_template.txt",
            "examples/architecture_spec.md",
            "examples/mlx_inference.py",
            "examples/agent_router.js",
            "examples/deploy_pipeline.sh",
            "examples/agent_workflow.md",
        ]
        cases = []
        for rel in example_files:
            path = ROOT_DIR / rel
            raw = path.read_text(encoding="utf-8")
            parsed = parse_document(raw, filename=rel)
            self.assertGreater(len(parsed["segments"]), 0, f"No segments parsed for {rel}")
            self.assertGreater(len(parsed["flowchart"]["nodes"]), 0, f"No flowchart nodes for {rel}")
            cases.append({"filename": rel, "segments": parsed["segments"], "flowchart": parsed["flowchart"]})

        results = _run_frontend_renderer_check(cases)
        for res in results:
            joined = "\n".join(res["rendered"])
            self.assertNotIn("<span <span", joined, f"Corrupted span in {res['filename']}")
            self.assertNotIn("\x00", joined, f"Leaked placeholder in {res['filename']}")
            self.assertTrue(len(joined.strip()) > 0)

    def test_commonjs_cjs_readability_splitting_exports_and_deps(self):
        """验收 CommonJS (.cjs) 专属语言识别、多行 require、exports/module.exports 分块、流程图导出/依赖边及前端渲染。"""
        from core.workspace_collab import scan_workspace_collab_index

        cjs_source = """#!/usr/bin/env node
'use strict';

/**
 * Payment & Webhook CommonJS Worker
 */
const fs = require('node:fs');
const path = require('path');
const {
  readConfig,
  validateToken,
} = require('./config.cjs');
const logger = require('./utils').createLogger('worker');
require('./bootstrap.cjs');

// Format billing receipt
const formatReceipt = function (orderId, total) {
  return `${orderId}:${total}`;
};

// Parse incoming webhook payload
exports.parsePayload = async (raw) => {
  const cfg = readConfig();
  return formatReceipt(raw.id, cfg.rate);
};

// @AI:LOCK
module.exports.verifyWebhook = function verifyWebhook(req) {
  return validateToken(req.headers.token);
};
// @AI:END

async function runWorker(input) {
  if (!module.exports.verifyWebhook(input)) {
    return null;
  }
  return exports.parsePayload(input);
}

if (require.main === module) {
  runWorker({ id: 'ord_1', headers: { token: 'ok' } });
}

module.exports = {
  runWorker,
  formatReceipt,
  parsePayload: exports.parsePayload,
};
"""
        spec = get_language_by_filename("worker.cjs")
        self.assertIsNotNone(spec)
        self.assertEqual(spec.id, "commonjs")
        self.assertEqual(spec.tag, "CJS")

        parsed = parse_document(cjs_source, filename="worker.cjs")
        segs = parsed["segments"]
        self.assertEqual(parsed["counts"]["LOCK"], 1)
        # 应拆分为 Header + formatReceipt + parsePayload + verifyWebhook(LOCK) + runWorker + CLI Entry + module.exports
        self.assertGreaterEqual(len(segs), 7)

        header_seg = segs[0]
        self.assertEqual(header_seg["start_line"], 1)
        self.assertIn("require('./config.cjs')", header_seg["raw_text"])
        self.assertIn("require('./bootstrap.cjs')", header_seg["raw_text"])

        sigs = [s["signature"] for s in segs]
        self.assertTrue(any("CLI Entry" in s for s in sigs), f"Missing CLI Entry signature in {sigs}")
        self.assertTrue(
            any("module.exports" in s and "runWorker" in s and "formatReceipt" in s for s in sigs),
            f"Missing summarized module.exports signature in {sigs}",
        )

        # 流程图应包含 require 相对依赖边、函数调用边及 module.exports 导出边
        call_labels = {e["label"] for e in parsed["flowchart"]["edges"] if e["kind"] == "call"}
        self.assertIn("require ./config.cjs", call_labels)
        self.assertIn("require ./bootstrap.cjs", call_labels)
        self.assertIn("调用 formatReceipt()", call_labels)
        self.assertIn("调用 verifyWebhook()", call_labels)
        self.assertIn("调用 parsePayload()", call_labels)
        self.assertIn("导出 runWorker", call_labels)
        self.assertIn("导出 formatReceipt", call_labels)

        # 前端渲染验证：COMMONJS + NODE CLI + USE STRICT + 内置/本地 require 胶囊 + CLI ENTRY + EXPORT 接口胶囊
        res = _run_frontend_renderer_check([
            {"filename": "worker.cjs", "segments": segs, "flowchart": parsed["flowchart"]}
        ])[0]
        self.assertEqual(res["meta"]["id"], "commonjs")
        self.assertEqual(res["meta"]["tag"], "CJS")
        html = "\n".join(res["rendered"])
        self.assertNotIn("<span <span", html)
        self.assertNotIn("\x00", html)
        self.assertIn("COMMONJS", html)
        self.assertIn("NODE CLI", html)
        self.assertIn("USE STRICT", html)
        self.assertIn("cjs-req-builtin", html)
        self.assertIn('data-vibe-href="./config.cjs"', html)
        self.assertIn("CLI ENTRY", html)
        self.assertIn("cjs-exports-row", html)
        self.assertIn("cjs-export-pill", html)
        self.assertIn("flow-node-cjs", res["flowchartHtml"])

        # 无损写回验证
        target_seg = next(s for s in segs if "formatReceipt = function" in s["raw_text"])
        edited = update_segment_in_document(
            cjs_source,
            target_seg["start_line"],
            target_seg["end_line"],
            target_seg["raw_text"].replace("${orderId}:${total}", "${orderId}#${total}"),
        )
        self.assertIn("${orderId}#${total}", edited)
        self.assertIn("require('./config.cjs')", edited)
        self.assertIn("module.exports = {", edited)

        # 工作区跨文件 CommonJS 无后缀解析（./config -> config.cjs, ./utils -> utils/index.cjs, ./meta -> meta.json）
        with tempfile.TemporaryDirectory(prefix="vibedoc-cjs-ws-") as tmp:
            ws = Path(tmp)
            (ws / "utils").mkdir()
            (ws / "worker.cjs").write_text(
                "const cfg = require('./config');\nconst util = require('./utils');\nconst meta = require('./meta');\n",
                encoding="utf-8",
            )
            (ws / "config.cjs").write_text("module.exports = { rate: 1 };\n", encoding="utf-8")
            (ws / "utils" / "index.cjs").write_text("exports.createLogger = () => console;\n", encoding="utf-8")
            (ws / "meta.json").write_text('{"name": "demo"}\n', encoding="utf-8")
            files = scan_workspace_files(ws, ws / "__non_root__")
            idx = scan_workspace_collab_index(ws, files)
            targets = {e["to"] for e in idx["edges"] if e["from"] == "worker.cjs"}
            self.assertIn("config.cjs", targets)
            self.assertIn("utils/index.cjs", targets)
            self.assertIn("meta.json", targets)


if __name__ == "__main__":
    unittest.main()
