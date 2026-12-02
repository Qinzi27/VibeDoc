# -*- coding: utf-8 -*-
"""
VibeDoc 实证评测命令行入口

用法示例：
  # 1. 列出全部 8 道任务
  python3 -m experiments.eval_suite --list-tasks

  # 2. 离线流程校准 (real_model_used=False)
  python3 -m experiments.eval_suite --adapter sim_weak --out /tmp/vibedoc_offline

  # 3. 本机 Codex CLI 真实实证评测 (real_model_used=True)
  python3 -m experiments.eval_suite --adapter codex --tasks T01_auth_retry_py,T02_scoring_norm_py --out experiments/eval_suite/results/codex_pilot --verbose

  # 4. 本地 Ollama / MLX / vLLM 或任意 OpenAI-Compatible 模型
  python3 -m experiments.eval_suite --adapter openai_compat --base-url http://127.0.0.1:11434/v1 --model qwen2.5-coder:7b --out experiments/eval_suite/results/qwen7b --verbose
"""

import argparse
import sys
from pathlib import Path
from typing import List, Optional

from experiments.eval_suite.adapters import create_adapter
from experiments.eval_suite.conditions import CONDITIONS
from experiments.eval_suite.runner import export_report, render_markdown_summary, run_evaluation
from experiments.eval_suite.tasks import EVAL_TASKS, TASK_BY_ID


def _parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python3 -m experiments.eval_suite",
        description="VibeDoc Human-AI Collaboration Empirical Evaluation Suite (C0–C3 Ablation)",
    )
    parser.add_argument(
        "--adapter",
        default="sim_weak",
        choices=["sim_weak", "sim_strong", "codex", "claude", "openai_compat"],
        help="Model or offline calibration adapter (default: sim_weak)",
    )
    parser.add_argument("--model", default="", help="Model name passed to codex / claude / openai_compat")
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:11434/v1",
        help="Base URL for openai_compat adapter (default: http://127.0.0.1:11434/v1)",
    )
    parser.add_argument(
        "--api-key-env",
        default="OPENAI_API_KEY",
        help="Environment variable holding API key for openai_compat (default: OPENAI_API_KEY)",
    )
    parser.add_argument(
        "--tasks",
        default="all",
        help="Comma-separated task IDs or 'all' (default: all)",
    )
    parser.add_argument(
        "--conditions",
        default=",".join(CONDITIONS),
        help="Comma-separated ablation conditions from C0,C1,C2,C3 (default: C0,C1,C2,C3)",
    )
    parser.add_argument("--max-retries", type=int, default=1, help="Max guardrail retries in C3 (default: 1)")
    parser.add_argument("--timeout", type=int, default=180, help="Per-call timeout in seconds (default: 180)")
    parser.add_argument(
        "--codex-sandbox",
        default="workspace-write",
        help="Sandbox flag for codex exec -s (default: workspace-write)",
    )
    parser.add_argument("--out", default="", help="Directory to write results.json, results.csv, and summary.md")
    parser.add_argument("--list-tasks", action="store_true", help="List available evaluation tasks and exit")
    parser.add_argument("--verbose", action="store_true", help="Stream progress per task/condition to stderr")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = _parse_args(argv)

    if args.list_tasks:
        for t in EVAL_TASKS:
            print(f"{t.id:24s} | {t.language:10s} | {t.category:18s} | {t.title}")
        return 0

    if args.tasks.strip().lower() == "all":
        selected_tasks = list(EVAL_TASKS)
    else:
        selected_tasks = []
        for raw_id in args.tasks.split(","):
            tid = raw_id.strip()
            if not tid:
                continue
            if tid not in TASK_BY_ID:
                print(f"Error: unknown task ID {tid!r}. Run --list-tasks to inspect valid IDs.", file=sys.stderr)
                return 2
            selected_tasks.append(TASK_BY_ID[tid])
        if not selected_tasks:
            print("Error: no tasks selected.", file=sys.stderr)
            return 2

    selected_conds = [c.strip().upper() for c in args.conditions.split(",") if c.strip()]
    adapter = create_adapter(
        adapter_name=args.adapter,
        model=args.model,
        base_url=args.base_url,
        api_key_env=args.api_key_env,
        timeout_sec=args.timeout,
        codex_sandbox=args.codex_sandbox,
    )

    report = run_evaluation(
        adapter=adapter,
        tasks=selected_tasks,
        conditions=selected_conds,
        max_retries=max(0, int(args.max_retries)),
        verbose=bool(args.verbose),
    )

    md_text = render_markdown_summary(report)
    if args.out:
        paths = export_report(report, Path(args.out))
        print(md_text)
        print(f"\nExported artifacts:\n- JSON: {paths['json']}\n- CSV:  {paths['csv']}\n- MD:   {paths['markdown']}", file=sys.stderr)
    else:
        print(md_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
