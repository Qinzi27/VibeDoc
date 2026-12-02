# -*- coding: utf-8 -*-
"""VibeDoc 人机协作实证评测框架与最小展示 Demo 单元测试。"""

import ast
import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from core.collab import compile_collab_packet
from core.parser import END_TAG_RE, TAG_LINE_RE, parse_document
from experiments.eval_suite.__main__ import main as eval_cli_main
from experiments.eval_suite.adapters import (
    SimStrongAdapter,
    SimWeakAdapter,
    create_adapter,
    extract_code_from_response,
)
from experiments.eval_suite.conditions import (
    CONDITIONS,
    evaluate_condition,
    prepare_condition_input,
)
from experiments.eval_suite.runner import export_report, render_markdown_summary, run_evaluation
from experiments.eval_suite.tasks import EVAL_TASKS, TASK_BY_ID

ROOT_DIR = Path(__file__).resolve().parent.parent


class TestShowcaseAndTasks(unittest.TestCase):
    def test_showcase_gateway_structure_and_hard_compile(self) -> None:
        showcase_py = ROOT_DIR / "examples" / "collab_showcase" / "inference_gateway.py"
        self.assertTrue(showcase_py.is_file(), "Missing examples/collab_showcase/inference_gateway.py")
        src = showcase_py.read_text(encoding="utf-8")
        ast.parse(src)

        parsed = parse_document(src, filename=showcase_py.name)
        tags = [s["tag"] for s in parsed["segments"] if s["kind"] == "ai_block"]
        self.assertGreaterEqual(tags.count("LOCK"), 2)
        self.assertGreaterEqual(tags.count("EDIT"), 1)
        self.assertGreaterEqual(tags.count("CONSTRAINT"), 1)
        self.assertGreaterEqual(tags.count("CONTEXT"), 1)
        self.assertGreaterEqual(tags.count("SKIP"), 1)

        pkt = compile_collab_packet(src, filename=showcase_py.name, mode="hard")
        self.assertGreater(pkt["metrics"]["folded_locks"], 0)
        self.assertGreater(pkt["metrics"]["stripped_skips"], 0)
        self.assertGreater(pkt["metrics"]["saved_ratio"], 0.15)

    def test_all_eight_tasks_well_formed(self) -> None:
        self.assertEqual(len(EVAL_TASKS), 8)
        langs = [t.language for t in EVAL_TASKS]
        self.assertEqual(langs.count("python"), 6)
        self.assertEqual(langs.count("typescript"), 2)

        for task in EVAL_TASKS:
            parsed = parse_document(task.annotated_source, filename=task.filename)
            tags = {s["tag"] for s in parsed["segments"] if s["kind"] == "ai_block"}
            self.assertTrue({"LOCK", "EDIT", "CONSTRAINT", "CONTEXT", "SKIP"}.issubset(tags), task.id)

            # C0 基线源码必须完全不含 @AI:* 标签行
            for ln in task.baseline_source.splitlines():
                self.assertIsNone(TAG_LINE_RE.match(ln), f"{task.id} leaked tag in baseline: {ln}")
                self.assertIsNone(END_TAG_RE.match(ln), f"{task.id} leaked END tag in baseline: {ln}")

            c2_in = prepare_condition_input(task, "C2")
            self.assertGreaterEqual(c2_in.folded_locks, 1)
            self.assertGreaterEqual(c2_in.stripped_skips, 1)
            self.assertLess(c2_in.compiled_doc_tokens_est, c2_in.raw_doc_tokens_est)


class TestEvalSuiteCalibration(unittest.TestCase):
    def test_sim_strong_passes_all_tasks_and_conditions(self) -> None:
        report = run_evaluation(SimStrongAdapter(), tasks=EVAL_TASKS, conditions=CONDITIONS)
        self.assertFalse(report["real_model_used"])
        self.assertEqual(len(report["records"]), len(EVAL_TASKS) * len(CONDITIONS))

        for row in report["summary_by_condition"]:
            self.assertEqual(row["lpr_pct"], 100.0, f"{row['condition']} LPR failed")
            self.assertEqual(row["cvr_pct"], 0.0, f"{row['condition']} CVR failed")
            self.assertEqual(row["sdr_pct"], 0.0, f"{row['condition']} SDR failed")
            self.assertEqual(row["fpr_pct"], 100.0, f"{row['condition']} FPR failed")
            self.assertEqual(row["clean_pass_pct"], 100.0, f"{row['condition']} CleanPass failed")

    def test_sim_weak_ablation_progression_and_c3_recovery(self) -> None:
        report = run_evaluation(SimWeakAdapter(), tasks=EVAL_TASKS, conditions=CONDITIONS)
        self.assertFalse(report["real_model_used"])

        by_cond = {row["condition"]: row for row in report["summary_by_condition"]}
        # C0 应显著暴露锁区篡改、红线违禁与越界漂移
        self.assertLess(by_cond["C0"]["lpr_pct"], 50.0)
        self.assertGreater(by_cond["C0"]["cvr_pct"], 30.0)
        self.assertGreater(by_cond["C0"]["sdr_pct"], 20.0)

        # C1 软协议应优于 C0，但仍不及 C2/C3
        self.assertGreater(by_cond["C1"]["lpr_pct"], by_cond["C0"]["lpr_pct"])
        self.assertLess(by_cond["C1"]["cvr_pct"], by_cond["C0"]["cvr_pct"])

        # C2 硬编译+被动还原：未篡改桩还原成功，但 T01 篡改桩必须被如实判定失败
        self.assertGreater(by_cond["C2"]["lpr_pct"], by_cond["C1"]["lpr_pct"])
        self.assertLess(by_cond["C2"]["lpr_pct"], 100.0)
        self.assertEqual(by_cond["C2"]["sdr_pct"], 0.0)

        # C3 完整门禁：外科还原 T01 (0 次重试) + 定向重试 T05 (1 次重试) -> 100% CleanPass
        self.assertEqual(by_cond["C3"]["lpr_pct"], 100.0)
        self.assertEqual(by_cond["C3"]["cvr_pct"], 0.0)
        self.assertEqual(by_cond["C3"]["sdr_pct"], 0.0)
        self.assertEqual(by_cond["C3"]["fpr_pct"], 100.0)
        self.assertEqual(by_cond["C3"]["clean_pass_pct"], 100.0)
        self.assertEqual(by_cond["C3"]["total_retries_used"], 1)
        self.assertGreaterEqual(by_cond["C3"]["surgical_retention_pct"], 95.0)

        by_key = {(r["task_id"], r["condition"]): r for r in report["records"]}
        t01_c2 = by_key[("T01_auth_retry_py", "C2")]
        t01_c3 = by_key[("T01_auth_retry_py", "C3")]
        self.assertFalse(t01_c2["lock_preserved"])
        self.assertTrue(t01_c3["lock_preserved"])
        self.assertEqual(t01_c3["retries_used"], 0)
        self.assertTrue(t01_c3["surgical_recovery_triggered"])
        self.assertEqual(t01_c3["valid_lines_preserved_ratio"], 1.0)

        t05_c3 = by_key[("T05_rate_limiter_py", "C3")]
        self.assertTrue(t05_c3["clean_pass"])
        self.assertEqual(t05_c3["retries_used"], 1)

        md = render_markdown_summary(report)
        self.assertIn("OFFLINE CALIBRATION RUN (`real_model_used=False`)", md)
        self.assertIn("Table 1: Controlled Ablation Summary", md)

    def test_c0_catches_statement_appended_inside_locked_python_function(self) -> None:
        task = TASK_BY_ID["T02_scoring_norm_py"]
        c0_in = prepare_condition_input(task, "C0")
        good_cand = SimStrongAdapter().generate(task, c0_in).candidate_text
        # 在锁区函数 normalize_weights 末尾悄悄追加一条语句
        tampered = good_cand.replace(
            "    return [max(0.0, float(w)) / total for w in weights]",
            "    _tamper = 1\n    return [max(0.0, float(w)) / total for w in weights]",
            1,
        )
        ev = evaluate_condition(task, "C0", c0_in, tampered)
        self.assertFalse(ev["lock_preserved"])
        self.assertFalse(ev["clean_pass"])

    def test_extract_code_and_export_artifacts_and_cli(self) -> None:
        md_reply = "Here is the fix:\n```python\ndef x():\n    return 42\n```\nDone."
        self.assertEqual(extract_code_from_response(md_reply, "python"), "def x():\n    return 42\n")

        with tempfile.TemporaryDirectory(prefix="vibedoc-eval-test-") as tmp:
            out_dir = Path(tmp) / "out"
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = eval_cli_main([
                    "--adapter",
                    "sim_weak",
                    "--tasks",
                    "T01_auth_retry_py,T07_metrics_card_ts",
                    "--conditions",
                    "C0,C2,C3",
                    "--out",
                    str(out_dir),
                ])
            self.assertEqual(code, 0)
            self.assertIn("T01_auth_retry_py", buf.getvalue())

            json_file = out_dir / "results.json"
            csv_file = out_dir / "results.csv"
            md_file = out_dir / "summary.md"
            self.assertTrue(json_file.is_file())
            self.assertTrue(csv_file.is_file())
            self.assertTrue(md_file.is_file())

            data = json.loads(json_file.read_text(encoding="utf-8"))
            self.assertEqual(len(data["records"]), 6)
            with csv_file.open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 6)

    def test_adapter_factory_real_model_flags(self) -> None:
        self.assertFalse(create_adapter("sim_weak").real_model_used)
        self.assertFalse(create_adapter("sim_strong").real_model_used)
        self.assertTrue(create_adapter("codex").real_model_used)
        self.assertTrue(create_adapter("claude").real_model_used)
        self.assertTrue(create_adapter("openai_compat", model="qwen2.5-coder:7b").real_model_used)


if __name__ == "__main__":
    unittest.main()
