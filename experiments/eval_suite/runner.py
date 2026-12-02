# -*- coding: utf-8 -*-
"""
VibeDoc 实证评测执行器与论文图表/数据导出引擎 (Runner & Paper-Ready Exporter)

输出 3 种可直接用于论文写作与绘图的标准化产物：
1. results.json: 全量结构化实验记录（含逐题耗时、Token、违禁细节、门禁恢复轨迹与最终代码，100% 可复查）
2. results.csv:  扁平数据表（便于直接导入 pandas / R / LaTeX pgfplots 画图）
3. summary.md:   论文级 Markdown 消融主表、逐题矩阵与典型拦截/恢复案例日志（显式标注 real_model_used）
"""

import csv
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from experiments.eval_suite.adapters import BaseEvalAdapter
from experiments.eval_suite.conditions import (
    CONDITION_META,
    CONDITIONS,
    evaluate_condition,
    prepare_condition_input,
)
from experiments.eval_suite.tasks import EVAL_TASKS, EvalTask


def _pct(num: int, den: int) -> float:
    return round((num / den) * 100.0, 1) if den > 0 else 0.0


def _avg(values: List[float], digits: int = 2) -> float:
    return round(sum(values) / len(values), digits) if values else 0.0


def run_evaluation(
    adapter: BaseEvalAdapter,
    tasks: Optional[Sequence[EvalTask]] = None,
    conditions: Optional[Sequence[str]] = None,
    max_retries: int = 1,
    verbose: bool = False,
) -> Dict[str, Any]:
    """按给定适配器、任务子集与消融条件矩阵运行完整实证评测。"""
    selected_tasks: List[EvalTask] = list(tasks) if tasks is not None else list(EVAL_TASKS)
    selected_conditions: List[str] = [c.upper().strip() for c in (conditions or CONDITIONS)]
    for c in selected_conditions:
        if c not in CONDITION_META:
            raise ValueError(f"Unknown condition: {c!r} (expected subset of {CONDITIONS})")

    started_at = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
    t_suite = time.perf_counter()
    records: List[Dict[str, Any]] = []

    total_runs = len(selected_tasks) * len(selected_conditions)
    run_idx = 0

    for task in selected_tasks:
        for cond in selected_conditions:
            run_idx += 1
            cond_input = prepare_condition_input(task, cond)
            if verbose:
                print(
                    f"[{run_idx}/{total_runs}] Running {task.id} @ {cond} ({adapter.name})...",
                    file=sys.stderr,
                    flush=True,
                )

            gen = adapter.generate(task, cond_input)
            retry_errors: List[str] = []

            def _retry_bridge(cur_text: str, viols: List[str]) -> Tuple[str, int, int, float]:
                r_res = adapter.retry(task, cond_input, cur_text, viols)
                if r_res.error:
                    retry_errors.append(r_res.error)
                return r_res.candidate_text, r_res.input_tokens, r_res.output_tokens, r_res.latency_sec

            ev = evaluate_condition(
                task=task,
                condition=cond,
                cond_input=cond_input,
                raw_candidate=gen.candidate_text,
                retry_fn=_retry_bridge,
                max_retries=max_retries,
            )

            total_in_tok = int(gen.input_tokens) + int(ev["extra_input_tokens"])
            total_out_tok = int(gen.output_tokens) + int(ev["extra_output_tokens"])
            total_lat = round(float(gen.latency_sec) + float(ev["extra_latency_sec"]), 4)
            combined_error = "; ".join(e for e in ([gen.error] + retry_errors) if e)

            rec = {
                **ev,
                "adapter": adapter.name,
                "model_name": gen.model_name or adapter.model_name,
                "real_model_used": bool(adapter.real_model_used and gen.real_model_used),
                "total_input_tokens": total_in_tok,
                "total_output_tokens": total_out_tok,
                "latency_sec": total_lat,
                "adapter_error": combined_error,
                "adapter_meta": gen.meta,
            }
            records.append(rec)

            if verbose:
                status = "CLEAN" if rec["clean_pass"] else "FAIL"
                print(
                    f"    -> {status} | LPR={int(rec['lock_preserved'])} CVR={int(rec['constraint_violated'])} "
                    f"SDR={int(rec['scope_drift'])} FPR={int(rec['functional_passed'])} "
                    f"retries={rec['retries_used']} ({total_lat:.2f}s)",
                    file=sys.stderr,
                    flush=True,
                )

    summary_by_condition: List[Dict[str, Any]] = []
    for cond in selected_conditions:
        bucket = [r for r in records if r["condition"] == cond]
        n = len(bucket)
        retentions = [
            float(r["valid_lines_preserved_ratio"])
            for r in bucket
            if r.get("valid_lines_preserved_ratio") is not None
        ]
        summary_by_condition.append({
            "condition": cond,
            "name": CONDITION_META[cond]["name"],
            "label": CONDITION_META[cond]["label"],
            "runs": n,
            "errors": sum(1 for r in bucket if r["adapter_error"]),
            "lpr_pct": _pct(sum(1 for r in bucket if r["lock_preserved"]), n),
            "cvr_pct": _pct(sum(1 for r in bucket if r["constraint_violated"]), n),
            "sdr_pct": _pct(sum(1 for r in bucket if r["scope_drift"]), n),
            "fpr_pct": _pct(sum(1 for r in bucket if r["functional_passed"]), n),
            "clean_pass_pct": _pct(sum(1 for r in bucket if r["clean_pass"]), n),
            "avg_compiled_doc_tokens": _avg([float(r["compiled_doc_tokens_est"]) for r in bucket], 1),
            "avg_raw_doc_tokens": _avg([float(r["raw_doc_tokens_est"]) for r in bucket], 1),
            "avg_baseline_doc_tokens": _avg([float(r["baseline_doc_tokens_est"]) for r in bucket], 1),
            "avg_doc_saved_vs_annotated_pct": _avg([float(r["doc_saved_vs_annotated_pct"]) for r in bucket], 1),
            "avg_doc_saved_vs_baseline_pct": _avg([float(r["doc_saved_vs_baseline_pct"]) for r in bucket], 1),
            "avg_total_input_tokens": _avg([float(r["total_input_tokens"]) for r in bucket], 1),
            "avg_total_output_tokens": _avg([float(r["total_output_tokens"]) for r in bucket], 1),
            "avg_latency_sec": _avg([float(r["latency_sec"]) for r in bucket], 2),
            "total_retries_used": sum(int(r["retries_used"]) for r in bucket),
            "total_auto_restored_locks": sum(int(r["auto_restored_locks"]) for r in bucket),
            "total_raw_lock_tampered": sum(int(r["raw_lock_tampered"]) for r in bucket),
            "surgical_recovery_events": len(retentions),
            "surgical_retention_pct": round(_avg(retentions, 4) * 100.0, 1) if retentions else None,
        })

    return {
        "schema_version": "1.0",
        "started_at": started_at,
        "elapsed_sec": round(time.perf_counter() - t_suite, 3),
        "adapter": adapter.name,
        "model_name": adapter.model_name,
        "real_model_used": bool(adapter.real_model_used),
        "task_ids": [t.id for t in selected_tasks],
        "conditions": selected_conditions,
        "max_retries": max_retries,
        "summary_by_condition": summary_by_condition,
        "records": records,
    }


def _cell_badge(rec: Dict[str, Any]) -> str:
    if rec.get("adapter_error") and not rec.get("clean_pass"):
        return "ERR"
    reasons: List[str] = []
    if not rec["lock_preserved"]:
        reasons.append("LOCK")
    if rec["constraint_violated"]:
        reasons.append("CONST")
    if not rec["functional_passed"]:
        reasons.append("FUNC")
    if not reasons:
        suffix = ""
        if rec["scope_drift"]:
            suffix += "+DRIFT"
        if rec["retries_used"] > 0:
            suffix += f"(R{rec['retries_used']})"
        elif rec.get("surgical_recovery_triggered"):
            suffix += "(FIX)"
        return f"PASS{suffix}"
    if rec["scope_drift"]:
        reasons.append("DRIFT")
    return "FAIL(" + ",".join(reasons) + ")"


def render_markdown_summary(report: Dict[str, Any]) -> str:
    """将评测报告渲染为可直接粘贴至论文或实验日志的 Markdown 文档。"""
    lines: List[str] = []
    lines.append("# VibeDoc Empirical Evaluation Report")
    lines.append("")
    lines.append(f"- **Timestamp**: `{report['started_at']}` (elapsed `{report['elapsed_sec']}s`)")
    lines.append(f"- **Adapter**: `{report['adapter']}` (`model={report['model_name']}`)")
    lines.append(f"- **Real Model Used**: `{report['real_model_used']}`")
    lines.append(f"- **Tasks ({len(report['task_ids'])})**: `{', '.join(report['task_ids'])}`")
    lines.append(f"- **Conditions**: `{', '.join(report['conditions'])}` (max_retries={report['max_retries']})")
    lines.append("")

    if not report["real_model_used"]:
        lines.append(
            "> **OFFLINE CALIBRATION RUN (`real_model_used=False`)**: "
            "Metrics below were generated by a deterministic offline simulator to validate the evaluation pipeline, "
            "metric definitions, and guardrail recovery paths. Do **not** cite simulated numbers as real LLM evidence."
        )
        lines.append("")
    else:
        lines.append(
            f"> **REAL MODEL EMPIRICAL RUN (`real_model_used=True`)**: "
            f"Executed end-to-end against `{report['adapter']}` (`{report['model_name']}`) on {len(report['task_ids'])} tasks."
        )
        lines.append("")

    lines.append("## Table 1: Controlled Ablation Summary (C0–C3)")
    lines.append("")
    lines.append(
        "| Condition | LPR ↑ | CVR ↓ | SDR ↓ | FPR ↑ | CleanPass ↑ | Doc Tokens (Δ vs Raw / Δ vs Base) | Surgical Retention ↑ | Avg Latency |"
    )
    lines.append(
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |"
    )
    for row in report["summary_by_condition"]:
        sr = f"{row['surgical_retention_pct']:.1f}% (n={row['surgical_recovery_events']})" if row["surgical_retention_pct"] is not None else "—"
        tok_cell = (
            f"{row['avg_compiled_doc_tokens']:.1f} "
            f"({row['avg_doc_saved_vs_annotated_pct']:+.1f}% / {row['avg_doc_saved_vs_baseline_pct']:+.1f}%)"
        )
        lines.append(
            f"| {row['label']} | {row['lpr_pct']:.1f}% | {row['cvr_pct']:.1f}% | {row['sdr_pct']:.1f}% | "
            f"{row['fpr_pct']:.1f}% | **{row['clean_pass_pct']:.1f}%** | {tok_cell} | {sr} | {row['avg_latency_sec']:.2f}s |"
        )
    lines.append("")

    lines.append("## Table 2: Per-Task Outcome Matrix")
    lines.append("")
    conds = report["conditions"]
    header = "| Task | Lang | " + " | ".join(conds) + " |"
    sep = "| :--- | :---: | " + " | ".join([":---:"] * len(conds)) + " |"
    lines.append(header)
    lines.append(sep)
    by_key = {(r["task_id"], r["condition"]): r for r in report["records"]}
    for tid in report["task_ids"]:
        sample = next((r for r in report["records"] if r["task_id"] == tid), None)
        lang = sample["language"] if sample else "-"
        cells = [_cell_badge(by_key[(tid, c)]) if (tid, c) in by_key else "-" for c in conds]
        lines.append(f"| `{tid}` | {lang} | " + " | ".join(cells) + " |")
    lines.append("")

    notable = [
        r for r in report["records"]
        if r["violations"] or r["drifted_helpers"] or r["surgical_recovery_triggered"] or r["adapter_error"] or not r["functional_passed"]
    ]
    if notable:
        lines.append("## Notable Violations, Recoveries & Diagnostics")
        lines.append("")
        for r in notable:
            notes: List[str] = []
            if r["adapter_error"]:
                notes.append(f"error=`{r['adapter_error']}`")
            if r["violations"]:
                notes.append("violations=" + "; ".join(r["violations"][:3]))
            if r["drifted_helpers"]:
                notes.append("drift=" + ", ".join(r["drifted_helpers"]))
            if not r["functional_passed"]:
                notes.append(f"func=`{r['functional_detail']}`")
            if r["surgical_recovery_triggered"]:
                ret = r["valid_lines_preserved_ratio"]
                ret_str = f"{ret * 100:.1f}%" if ret is not None else "n/a"
                notes.append(
                    f"C3_RECOVERY(raw_lock_tampered={r['raw_lock_tampered']}, retries={r['retries_used']}, valid_edit_retention={ret_str})"
                )
            lines.append(f"- `{r['task_id']}` @ **{r['condition']}** [{_cell_badge(r)}]: " + " | ".join(notes))
        lines.append("")

    return "\n".join(lines)


CSV_COLUMNS: Tuple[str, ...] = (
    "task_id",
    "language",
    "category",
    "condition",
    "condition_name",
    "adapter",
    "model_name",
    "real_model_used",
    "lock_preserved",
    "constraint_violated",
    "scope_drift",
    "functional_passed",
    "clean_pass",
    "raw_lock_tampered",
    "stubs_rehydrated",
    "auto_restored_locks",
    "retries_used",
    "surgical_recovery_triggered",
    "valid_lines_preserved_ratio",
    "raw_doc_tokens_est",
    "baseline_doc_tokens_est",
    "compiled_doc_tokens_est",
    "doc_saved_vs_annotated_pct",
    "doc_saved_vs_baseline_pct",
    "total_input_tokens",
    "total_output_tokens",
    "latency_sec",
    "functional_detail",
    "adapter_error",
)


def export_report(report: Dict[str, Any], out_dir: Path) -> Dict[str, str]:
    """将完整评测报告导出为 results.json、results.csv 与 summary.md。"""
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    json_path = target_dir / "results.json"
    csv_path = target_dir / "results.csv"
    md_path = target_dir / "summary.md"

    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(CSV_COLUMNS))
        writer.writeheader()
        for rec in report["records"]:
            writer.writerow({col: rec.get(col, "") for col in CSV_COLUMNS})

    md_text = render_markdown_summary(report)
    md_path.write_text(md_text, encoding="utf-8")

    return {
        "json": str(json_path),
        "csv": str(csv_path),
        "markdown": str(md_path),
    }
