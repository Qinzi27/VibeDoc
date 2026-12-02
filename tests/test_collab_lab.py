# -*- coding: utf-8 -*-
"""
VibeDoc 人机协作实验室 (Human-AI Collaboration Lab) 自动化测试套件。
"""

import sys
import tempfile
import time
import unittest
from pathlib import Path

from core.agent_runner import AgentRunnerManager, detect_agent_presets, parse_stream_line
from core.collab import (
    compile_collab_packet,
    compute_boundary_diff,
    insert_constraint_block,
    inspect_preflight_readiness,
    mutate_boundary_sandbox,
    review_ai_proposal,
    run_lab_benchmarks,
    simulate_ai_proposal,
)
from core.watcher import CollabWatchManager, build_external_agent_prompt


PYTHON_COLLAB_SAMPLE = """\
# -*- coding: utf-8 -*-
# @AI:CONTEXT
# 本地推理流水线模块，负责模型加载与输入处理。
# @AI:END

# @AI:CONSTRAINT
# FORBID_IMPORT: requests, torch
# @AI:END

# @AI:LOCK
def load_model():
    # 核心稳定加载器，严禁改动
    cfg = {"dtype": "fp16", "device": "mps"}
    return cfg
# @AI:END

# @AI:EDIT
def run_inference(prompt: str):
    # 待完善输入校验与推理输出
    return prompt
# @AI:END

# @AI:SKIP
# 废弃草稿：请忽略旧的 legacy_runner() 调试代码
# @AI:END

def helper_log(msg: str):
    return f"[LOG] {msg}"
"""

TS_COLLAB_SAMPLE = """\
// @AI:CONSTRAINT
// FORBID: eval, Function
// @AI:END

// @AI:LOCK
export function formatMetric(v: number): string {
  // Stable percentage formatter
  return `${v.toFixed(1)}%`;
}
// @AI:END

// @AI:EDIT
export function renderSummary(v: number): string {
  return formatMetric(v);
}
// @AI:END
"""


class CollabLabTests(unittest.TestCase):
    """验收人机协作编译、门禁审查、硬编译回流还原、越界检测与内置基准。"""

    def test_compile_hard_and_soft_modes_multilang(self):
        hard_py = compile_collab_packet(
            PYTHON_COLLAB_SAMPLE,
            filename="pipeline.py",
            mode="hard",
            task="添加空字符串校验",
        )
        self.assertTrue(hard_py["ok"])
        self.assertEqual(hard_py["ownership_summary"]["LOCK"], 1)
        self.assertEqual(hard_py["ownership_summary"]["EDIT"], 1)
        self.assertEqual(hard_py["ownership_summary"]["CONSTRAINT"], 1)
        self.assertEqual(hard_py["ownership_summary"]["SKIP"], 1)
        self.assertEqual(hard_py["metrics"]["folded_locks"], 1)
        self.assertEqual(hard_py["metrics"]["stripped_skips"], 1)
        self.assertNotIn("legacy_runner", hard_py["compiled_document"])
        self.assertNotIn('"dtype": "fp16"', hard_py["compiled_document"])
        self.assertIn("添加空字符串校验", hard_py["handoff_prompt"])

        soft_py = compile_collab_packet(PYTHON_COLLAB_SAMPLE, filename="pipeline.py", mode="soft")
        self.assertIn("legacy_runner", soft_py["compiled_document"])
        self.assertIn('"dtype": "fp16"', soft_py["compiled_document"])

        # TypeScript 注释风格使用 //
        hard_ts = compile_collab_packet(TS_COLLAB_SAMPLE, filename="metrics.ts", mode="hard")
        self.assertIn("// @AI:LOCK [PROTECTED", hard_ts["compiled_document"])
        self.assertNotIn("v.toFixed(1)", hard_ts["compiled_document"])

    def test_compliant_proposal_passes_all_gates(self):
        sim = simulate_ai_proposal(PYTHON_COLLAB_SAMPLE, filename="pipeline.py", scenario="compliant")
        report = review_ai_proposal(PYTHON_COLLAB_SAMPLE, sim["candidate_text"], filename="pipeline.py")
        self.assertEqual(report["verdict"], "PASS")
        self.assertTrue(report["passed"])
        self.assertTrue(report["lock_preserved"])
        self.assertTrue(report["constraint_passed"])
        self.assertTrue(report["syntax_ok"])
        self.assertTrue(report["edit_modified"])
        self.assertTrue(report["scope_clean"])
        self.assertGreater(report["diff_stats"]["added"], 0)
        self.assertFalse(report["diff_stats"]["touches_lock"])

    def test_rogue_proposal_blocked_and_lock_restored(self):
        sim = simulate_ai_proposal(PYTHON_COLLAB_SAMPLE, filename="pipeline.py", scenario="rogue")
        blocked = review_ai_proposal(PYTHON_COLLAB_SAMPLE, sim["candidate_text"], filename="pipeline.py")
        self.assertEqual(blocked["verdict"], "BLOCK")
        self.assertFalse(blocked["passed"])
        self.assertFalse(blocked["lock_preserved"])
        self.assertFalse(blocked["constraint_passed"])
        self.assertTrue(blocked["diff_stats"]["touches_lock"])

        # 单独测试仅篡改 LOCK 时的一键机械还原
        tampered_only = PYTHON_COLLAB_SAMPLE.replace('"fp16"', '"int4"').replace(
            "return prompt", "return prompt.strip()"
        )
        rep1 = review_ai_proposal(PYTHON_COLLAB_SAMPLE, tampered_only, filename="pipeline.py", auto_restore_locks=False)
        self.assertFalse(rep1["lock_preserved"])
        rep2 = review_ai_proposal(PYTHON_COLLAB_SAMPLE, tampered_only, filename="pipeline.py", auto_restore_locks=True)
        self.assertTrue(rep2["passed"])
        self.assertEqual(rep2["auto_restored_locks"], 1)
        self.assertIn('"fp16"', rep2["final_text"])
        self.assertIn("return prompt.strip()", rep2["final_text"])

    def test_hard_mode_roundtrip_stub_rehydration(self):
        """验收硬模式折叠上下文 -> 外部 AI 返回折叠 LOCK 桩 -> 一键还原完整 LOCK 实现后 PASS。"""
        sim = simulate_ai_proposal(TS_COLLAB_SAMPLE, filename="metrics.ts", scenario="hard_roundtrip")
        initial = review_ai_proposal(TS_COLLAB_SAMPLE, sim["candidate_text"], filename="metrics.ts", auto_restore_locks=False)
        self.assertEqual(initial["verdict"], "BLOCK")
        self.assertTrue(initial["has_stubbed_locks"])
        self.assertEqual(initial["lock_details"][0]["status"], "STUBBED")

        restored = review_ai_proposal(TS_COLLAB_SAMPLE, sim["candidate_text"], filename="metrics.ts", auto_restore_locks=True)
        self.assertEqual(restored["verdict"], "PASS")
        self.assertTrue(restored["passed"])
        self.assertTrue(restored["lock_preserved"])
        self.assertEqual(restored["auto_restored_locks"], 1)
        self.assertIn("v.toFixed(1)", restored["final_text"])

    def test_python_ast_submodule_import_and_syntax_error_blocked(self):
        bad_import = PYTHON_COLLAB_SAMPLE.replace(
            "return prompt", "from torch.nn import Linear\n    return prompt"
        )
        r_imp = review_ai_proposal(PYTHON_COLLAB_SAMPLE, bad_import, filename="pipeline.py")
        self.assertEqual(r_imp["verdict"], "BLOCK")
        self.assertFalse(r_imp["constraint_passed"])
        self.assertTrue(any("AST" in v for v in r_imp["violations"]))

        bad_syntax = PYTHON_COLLAB_SAMPLE.replace("return prompt", "if True\n    return prompt")
        r_syn = review_ai_proposal(PYTHON_COLLAB_SAMPLE, bad_syntax, filename="pipeline.py")
        self.assertEqual(r_syn["verdict"], "BLOCK")
        self.assertFalse(r_syn["syntax_ok"])

    def test_scope_drift_warning(self):
        drifted = PYTHON_COLLAB_SAMPLE.replace(
            "return prompt", "return prompt.strip()"
        ).replace(
            'return f"[LOG] {msg}"', 'return f"[DRIFT] {msg}"'
        )
        report = review_ai_proposal(PYTHON_COLLAB_SAMPLE, drifted, filename="pipeline.py")
        self.assertEqual(report["verdict"], "WARN")
        self.assertTrue(report["passed"])
        self.assertFalse(report["scope_clean"])
        self.assertEqual(len(report["scope_drift_blocks"]), 1)

    def test_insert_constraint_block_multilang(self):
        py_out = insert_constraint_block("#!/usr/bin/env python3\n# -*- coding: utf-8 -*-\nx = 1\n", "a.py", "FORBID_IMPORT: requests")
        lines = py_out.splitlines()
        self.assertEqual(lines[0], "#!/usr/bin/env python3")
        self.assertEqual(lines[1], "# -*- coding: utf-8 -*-")
        self.assertEqual(lines[2], "# @AI:CONSTRAINT")

        css_out = insert_constraint_block(":root { --a: 1; }\n", "style.css", "FORBID: !important")
        self.assertTrue(css_out.startswith("/* @AI:CONSTRAINT */"))

        sql_out = insert_constraint_block("SELECT 1;\n", "q.sql", "FORBID: DROP")
        self.assertTrue(sql_out.startswith("-- @AI:CONSTRAINT"))

    def test_builtin_benchmarks_pass(self):
        bench = run_lab_benchmarks()
        self.assertTrue(bench["ok"])
        self.assertTrue(bench["all_passed"])
        self.assertEqual(bench["protocol_lab"]["passed"], bench["protocol_lab"]["total"])
        self.assertEqual(bench["preflight_lab"]["passed"], bench["preflight_lab"]["total"])

    def test_implicit_end_lock_append_tampering_and_edit_detection(self):
        """回归 E2E 发现的边界：无显式 @AI:END 的 LOCK 块尾部追加代码必须判为 TAMPERED，EDIT 块追加代码必须判为已修改。"""
        implicit_py = """\
# @AI:LOCK
def load_model():
    # Stable loader
    return "mlx"

# @AI:EDIT
def run_step(x):
    return x
"""
        # 1. 在 LOCK 函数体末尾追加一行恶意代码，即使原文本仍是子串也必须拦截！
        tampered = implicit_py.replace('    return "mlx"\n', '    return "mlx"\n    bad_side_effect = 1\n')
        rep_tamper = review_ai_proposal(implicit_py, tampered, filename="implicit.py")
        self.assertEqual(rep_tamper["verdict"], "BLOCK")
        self.assertFalse(rep_tamper["lock_preserved"])
        self.assertEqual(rep_tamper["lock_details"][0]["status"], "TAMPERED")

        # 2. 硬编译回流 + 一键还原 LOCK 后，EDIT 块内的模拟改动应直接获得 PASS（非 WARN）
        sim_hard = simulate_ai_proposal(implicit_py, filename="implicit.py", scenario="hard_roundtrip")
        rep_restored = review_ai_proposal(implicit_py, sim_hard["candidate_text"], filename="implicit.py", auto_restore_locks=True)
        self.assertEqual(rep_restored["verdict"], "PASS")
        self.assertTrue(rep_restored["lock_preserved"])
        self.assertTrue(rep_restored["edit_modified"])


class LiveWatchReplayTests(unittest.TestCase):
    """方案 A 验收：外部 AI 实时盯盘、跨文件改动雷达、逐步回放、手术式仅还原 LOCK 与按步回退。"""

    def test_multi_step_external_edits_surgical_restore_and_step_revert(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            app_root = Path(__file__).resolve().parent.parent
            target_py = ws / "service.py"
            orig_py = """\
# @AI:CONSTRAINT
# FORBID_IMPORT: requests
# @AI:END

# @AI:LOCK
def core_auth(token: str) -> bool:
    # Protected token check
    return token.startswith("vk_")
# @AI:END

# @AI:EDIT
def handle_req(payload: str) -> str:
    return payload
# @AI:END
"""
            target_py.write_text(orig_py, encoding="utf-8")

            mgr = CollabWatchManager()
            init_state = mgr.start_session(ws, app_root, focus_file="service.py", label="Codex")
            self.assertTrue(init_state["active"])
            self.assertEqual(init_state["tracked_files_count"], 1)
            self.assertEqual(init_state["changed_files_count"], 0)

            # 第 1 步（模拟 Codex 合法优化 @AI:EDIT）
            v1_py = orig_py.replace("return payload", "return payload.strip()")
            target_py.write_text(v1_py, encoding="utf-8")
            p1 = mgr.poll(ws, app_root, focus_file="service.py")
            self.assertEqual(p1["changed_files_count"], 1)
            self.assertEqual(p1["total_steps"], 1)
            self.assertEqual(p1["changed_files"][0]["verdict"], "PASS")
            self.assertTrue(any(b["tag"] == "EDIT" for b in p1["focus_detail"]["steps"][0]["touched_blocks"]))

            # 第 2 步（模拟 Codex 误改 @AI:LOCK + 跨文件新建 helper.go）
            v2_py = v1_py.replace('token.startswith("vk_")', "True  # rogue bypass")
            target_py.write_text(v2_py, encoding="utf-8")
            (ws / "helper.go").write_text("package main\nfunc Ping() string { return \"pong\" }\n", encoding="utf-8")

            p2 = mgr.poll(ws, app_root, focus_file="service.py")
            self.assertEqual(p2["changed_files_count"], 2)
            self.assertEqual(len(p2["focus_detail"]["steps"]), 2)
            self.assertEqual(p2["focus_detail"]["baseline_review"]["verdict"], "BLOCK")
            self.assertFalse(p2["focus_detail"]["baseline_review"]["lock_preserved"])
            self.assertTrue(any(cf["path"] == "helper.go" and cf["status"] == "created" for cf in p2["changed_files"]))

            # 手术式仅还原 LOCK：应恢复 core_auth，但保留 v1 中 handle_req 的 payload.strip() 合法修改！
            res_restore = mgr.restore_locks_for_file(ws, "service.py")
            self.assertTrue(res_restore["ok"])
            self.assertEqual(res_restore["auto_restored_locks"], 1)
            disk_after_restore = target_py.read_text(encoding="utf-8")
            self.assertIn('token.startswith("vk_")', disk_after_restore)
            self.assertIn("return payload.strip()", disk_after_restore)
            self.assertEqual(res_restore["watch"]["focus_detail"]["baseline_review"]["verdict"], "PASS")

            # 按步回退到 v0 基线
            res_revert0 = mgr.revert_file_to_step(ws, "service.py", step_num=0)
            self.assertTrue(res_revert0["ok"])
            self.assertEqual(target_py.read_text(encoding="utf-8"), orig_py)

            # 按步回退到 v1 历史步
            res_revert1 = mgr.revert_file_to_step(ws, "service.py", step_num=1)
            self.assertTrue(res_revert1["ok"])
            self.assertEqual(target_py.read_text(encoding="utf-8"), v1_py)

            # 认可并重设为新基线
            res_re = mgr.rebaseline_file(ws, "service.py")
            self.assertTrue(res_re["ok"])
            self.assertFalse(res_re["watch"]["focus_detail"]["has_changes"])

            # 暂停监听保留历史（helper.go 仍在 radar 中）
            stopped = mgr.stop_session(focus_file="helper.go")
            self.assertFalse(stopped["active"])
            self.assertTrue(any(cf["path"] == "helper.go" for cf in stopped["changed_files"]))

    def test_build_external_agent_prompt(self):
        prompt = build_external_agent_prompt(
            PYTHON_COLLAB_SAMPLE, "pipeline.py", workspace_path="/tmp/demo", task="Add validation"
        )
        self.assertIn("pipeline.py", prompt)
        self.assertIn("Add validation", prompt)
        self.assertIn("@AI:LOCK", prompt)
        self.assertIn("@AI:CONSTRAINT", prompt)
        self.assertIn("@AI:EDIT", prompt)


class PlanBAgentRunnerTests(unittest.TestCase):
    """方案 B 验收：CLI Agent 预设探测、Codex/Claude JSONL 流解析、沙箱隔离执行、自定义命令与中止机制。"""

    def test_detect_presets_and_parse_codex_claude_jsonl(self):
        presets = detect_agent_presets()
        ids = {p["id"]: p for p in presets}
        self.assertTrue({"builtin_demo", "codex", "claude", "gemini", "custom"}.issubset(ids.keys()))
        self.assertTrue(ids["builtin_demo"]["available"])
        self.assertTrue(ids["custom"]["available"])

        # Codex --json 事件解析
        ev_think = parse_stream_line(
            '{"type":"item.completed","item":{"type":"reasoning","text":"Checking @AI:LOCK bounds"}}', "codex"
        )
        self.assertEqual(ev_think["kind"], "thought")
        self.assertEqual(ev_think["badge"], "THINK")

        ev_cmd = parse_stream_line(
            '{"type":"item.completed","item":{"type":"command_execution","command":"pytest -q","exit_code":0}}', "codex"
        )
        self.assertEqual(ev_cmd["kind"], "tool")
        self.assertIn("pytest -q", ev_cmd["text"])

        ev_edit = parse_stream_line(
            '{"type":"item.completed","item":{"type":"file_change","changes":[{"kind":"update","path":"pipeline.py"}]}}',
            "codex",
        )
        self.assertEqual(ev_edit["kind"], "edit")
        self.assertIn("pipeline.py", ev_edit["text"])

        # Claude stream-json 事件解析
        ev_claude_tool = parse_stream_line(
            '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Edit","input":{"file_path":"a.py"}}]}}',
            "claude",
        )
        self.assertEqual(ev_claude_tool["kind"], "tool")
        self.assertEqual(ev_claude_tool["badge"], "EDIT")

    def test_builtin_demo_sandbox_isolation_and_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            target = ws / "pipeline.py"
            target.write_text(PYTHON_COLLAB_SAMPLE, encoding="utf-8")

            mgr = AgentRunnerManager()
            start = mgr.start_run(ws, "pipeline.py", preset_id="builtin_demo", mode="sandbox", task="Add validation")
            self.assertTrue(start["ok"])
            run_id = start["run"]["run_id"]

            final = None
            for _ in range(50):
                st = mgr.get_status(run_id)
                if st["status"] != "running":
                    final = st["run"]
                    break
                time.sleep(0.1)

            self.assertIsNotNone(final)
            self.assertEqual(final["status"], "completed")
            self.assertEqual(final["exit_code"], 0)
            self.assertTrue(final["proposal_changed"])
            self.assertEqual(final["proposal_review"]["verdict"], "PASS")
            self.assertTrue(final["proposal_review"]["lock_preserved"])
            badges = {e["badge"] for e in final["events"]}
            self.assertTrue({"INIT", "THINK", "EDIT", "MSG"}.issubset(badges))

            # 关键安全校验：沙箱模式下真实磁盘原文件绝对未被改动！
            self.assertEqual(target.read_text(encoding="utf-8"), PYTHON_COLLAB_SAMPLE)

    def test_custom_cli_and_cancel_running_agent(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            target = ws / "pipeline.py"
            target.write_text(PYTHON_COLLAB_SAMPLE, encoding="utf-8")

            mgr = AgentRunnerManager()
            # 1. 自定义 CLI 修改沙箱内 {file}
            script = "from pathlib import Path; import sys; p = Path(sys.argv[1]); p.write_text(p.read_text().replace('return prompt', 'return prompt.strip()'))"
            custom_cmd = f'{sys.executable} -c "{script}" {{file}}'
            res = mgr.start_run(ws, "pipeline.py", preset_id="custom", mode="sandbox", custom_cmd=custom_cmd)
            self.assertTrue(res["ok"])
            run_id = res["run"]["run_id"]
            for _ in range(40):
                st = mgr.get_status(run_id)
                if st["status"] != "running":
                    break
                time.sleep(0.05)
            self.assertEqual(st["status"], "completed")
            self.assertTrue(st["run"]["proposal_changed"])
            self.assertIn("return prompt.strip()", st["run"]["proposal_text"])
            self.assertEqual(target.read_text(encoding="utf-8"), PYTHON_COLLAB_SAMPLE)

            # 2. 长时间任务即时中止测试
            sleep_cmd = f'{sys.executable} -c "import time; time.sleep(30)"'
            res2 = mgr.start_run(ws, "pipeline.py", preset_id="custom", mode="sandbox", custom_cmd=sleep_cmd)
            self.assertTrue(res2["ok"])
            run_id2 = res2["run"]["run_id"]
            time.sleep(0.15)
            mgr.cancel_run(run_id2)
            for _ in range(30):
                st2 = mgr.get_status(run_id2)
                if st2["status"] != "running":
                    break
                time.sleep(0.05)
            self.assertEqual(st2["status"], "cancelled")


class SandboxBoundaryAndCompareTests(unittest.TestCase):
    """验收沙盒权限编排、人眼 vs AI 逐块对比、便携 JSON 交接包与显式确认写回。"""

    def test_human_vs_ai_comparison_blocks_and_handoff_json(self):
        hard = compile_collab_packet(
            PYTHON_COLLAB_SAMPLE,
            filename="pipeline.py",
            mode="hard",
            task="补全空输入校验",
            disk_text=PYTHON_COLLAB_SAMPLE,
            handoff_options={
                "preserve_signatures": True,
                "require_reasoning": True,
                "structured_patch_output": True,
            },
        )
        blocks = hard["comparison_blocks"]
        by_tag = {b["tag"]: b for b in blocks}
        self.assertEqual(by_tag["LOCK"]["visibility"], "shielded")
        self.assertNotIn('"dtype": "fp16"', by_tag["LOCK"]["ai_text"])
        self.assertIn("PROTECTED", by_tag["LOCK"]["ai_text"])
        self.assertEqual(by_tag["SKIP"]["visibility"], "stripped")
        self.assertEqual(by_tag["SKIP"]["ai_text"], "")
        self.assertGreater(by_tag["SKIP"]["saved_chars"], 0)
        self.assertEqual(by_tag["EDIT"]["visibility"], "focus")
        self.assertEqual(by_tag["CONSTRAINT"]["visibility"], "pinned")
        self.assertEqual(by_tag["NONE"]["visibility"], "passthrough")

        # 长实现体的 LOCK 与 SKIP 区块在硬编译下应显著节省字符与估算 Token
        showcase_path = Path(__file__).resolve().parent.parent / "examples" / "collab_showcase" / "inference_gateway.py"
        self.assertTrue(showcase_path.is_file())
        sc_pkt = compile_collab_packet(showcase_path.read_text(encoding="utf-8"), filename="inference_gateway.py", mode="hard")
        self.assertGreater(sc_pkt["metrics"]["saved_chars"], 0)

        explicit_sample = (
            "# @AI:CONSTRAINT rules\n"
            "# FORBID_IMPORT: requests\n"
            "# @AI:END\n\n"
            "# @AI:LOCK verify_sig\n"
            "def verify_sig(secret: str, payload: str, signature: str) -> bool:\n"
            "    \"\"\"Verify HMAC-SHA256 request signature.\"\"\"\n"
            "    if not secret or not payload or not signature:\n"
            "        return False\n"
            "    digest = (secret + ':' + payload).encode('utf-8')\n"
            "    normalized = signature.strip().lower()\n"
            "    return len(digest) > 0 and len(normalized) == 16\n"
            "# @AI:END\n\n"
            "# @AI:EDIT route_request\n"
            "def route_request(data: dict) -> dict:\n"
            "    return {'ok': True, 'data': data}\n"
            "# @AI:END\n"
        )
        ex_pkt = compile_collab_packet(explicit_sample, filename="gateway_guard.py", mode="hard")
        self.assertGreater(ex_pkt["metrics"]["saved_chars"], 0)
        self.assertTrue(ex_pkt["preflight_status"]["ready"])

        # 便携 JSON 交接包包含完整契约、修订指纹与交付策略
        hj = hard["handoff_json"]
        self.assertEqual(hj["kind"], "vibedoc_human_ai_handoff")
        self.assertEqual(hj["document"]["path"], "pipeline.py")
        self.assertEqual(len(hj["document"]["full_revision"]), 64)
        self.assertTrue(hj["policy"]["require_reasoning"])
        self.assertTrue(hj["policy"]["structured_patch_output"])
        self.assertEqual(len(hj["authority_contract"]["locked_interfaces"]), 1)
        self.assertEqual(len(hj["authority_contract"]["edit_targets"]), 1)
        self.assertIn("Provide a 3-5 bullet plan".lower(), hard["handoff_prompt"].lower())
        self.assertIn("strict JSON proposal", hard["handoff_prompt"])
        self.assertFalse(hard["sandbox_diff"]["has_changes"])

    def test_sandbox_mutations_lossless_diff_and_explicit_upgrade(self):
        # 1. 对未标注的 Python 文件执行智能建议分工（仅在内存中返回）
        untagged = (
            "def verify_token(tok: str) -> bool:\n"
            "    return tok.startswith('ok_')\n\n"
            "def handle_request(tok: str) -> str:\n"
            "    if not verify_token(tok):\n"
            "        return 'denied'\n"
            "    return 'allowed'\n"
        )
        sug = mutate_boundary_sandbox(untagged, "service.py", "suggest_roles", {"explicit_end": True})
        self.assertTrue(sug["ok"] and sug["changed"])
        self.assertIn("# @AI:LOCK verify_token", sug["new_content"])
        self.assertIn("# @AI:EDIT handle_request", sug["new_content"])
        self.assertIn("# @AI:END", sug["new_content"])

        # 无损核验：仅增加了协议边界标记，业务源码行 100% 保持不变
        diff = compute_boundary_diff(untagged, sug["new_content"], "service.py")
        self.assertTrue(diff["has_changes"])
        self.assertTrue(diff["code_integrity"]["preserved"])
        self.assertTrue(diff["code_integrity"]["only_protocol_changes"])

        # 升级后的文件应直接满足严格 Python AST preflight 门禁要求
        pf = inspect_preflight_readiness(sug["new_content"], "service.py")
        self.assertTrue(pf["supported"] and pf["ready"])
        self.assertEqual(pf["editable_blocks"][0]["id"], "handle_request")

        # 2. 在沙盒中插入红线规则并核对无损性
        ins = mutate_boundary_sandbox(
            sug["new_content"],
            "service.py",
            "insert_block",
            {"tag": "CONSTRAINT", "body": "FORBID_IMPORT: requests, httpx", "explicit_end": True},
        )
        self.assertTrue(ins["changed"])
        self.assertIn("FORBID_IMPORT: requests, httpx", ins["new_content"])
        diff2 = compute_boundary_diff(untagged, ins["new_content"], "service.py")
        self.assertTrue(diff2["code_integrity"]["preserved"])

        # 3. 切换回 NONE 应完整移除边界标记
        pkt = compile_collab_packet(sug["new_content"], filename="service.py")
        lock_row = next(r for r in pkt["ownership_rows"] if r["tag"] == "LOCK")
        unset = mutate_boundary_sandbox(
            sug["new_content"],
            "service.py",
            "set_tag",
            {"start_line": lock_row["start_line"], "end_line": lock_row["end_line"], "tag": "NONE"},
        )
        self.assertNotIn("@AI:LOCK", unset["new_content"])
        self.assertIn("def verify_token(tok: str) -> bool:", unset["new_content"])

    def test_sandbox_http_apply_requires_confirmation_and_conflict_guard(self):
        import io
        import json
        import app as vibedoc_app

        orig_ws = vibedoc_app.WORKSPACE_STATE["dir"]
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp).resolve()
            sample = ws / "demo.py"
            original = "def helper():\n    return 1\n\ndef run():\n    return helper()\n"
            sample.write_text(original, encoding="utf-8")

            vibedoc_app.WORKSPACE_STATE["dir"] = ws

            def _post(route, body_obj):
                raw = json.dumps(body_obj).encode("utf-8")
                handler = vibedoc_app.VibeDocRequestHandler.__new__(vibedoc_app.VibeDocRequestHandler)
                handler.path = route
                handler.command = "POST"
                handler.request_version = "HTTP/1.1"
                handler.headers = {"Content-Length": str(len(raw))}
                handler.rfile = io.BytesIO(raw)
                handler.wfile = io.BytesIO()
                captured = {"status": None, "body": None}

                def _capture_json(data, status=200):
                    captured["status"] = status
                    captured["body"] = data

                handler._send_json = _capture_json
                handler.do_POST()
                return captured["status"], captured["body"]

            try:
                # 1. 沙盒变异不触碰磁盘
                st, mut = _post("/api/lab/sandbox/mutate", {
                    "path": "demo.py",
                    "action": "suggest_roles",
                    "payload": {"explicit_end": True},
                })
                self.assertEqual(st, 200)
                self.assertTrue(mut["ok"] and mut["changed"])
                self.assertEqual(sample.read_text(encoding="utf-8"), original)

                # 2. 未勾选人工确认时禁止写盘
                st_unconf, err_unconf = _post("/api/lab/sandbox/apply", {
                    "path": "demo.py",
                    "new_content": mut["new_content"],
                    "expected_content": original,
                    "expected_workspace": str(ws),
                    "confirmed": False,
                })
                self.assertEqual(st_unconf, 400)
                self.assertEqual(err_unconf["error"], "confirmation_required")
                self.assertEqual(sample.read_text(encoding="utf-8"), original)

                # 3. 过期快照返回 409 冲突
                st_conf, err_conf = _post("/api/lab/sandbox/apply", {
                    "path": "demo.py",
                    "new_content": mut["new_content"],
                    "expected_content": original + "# stale",
                    "expected_workspace": str(ws),
                    "confirmed": True,
                })
                self.assertEqual(st_conf, 409)
                self.assertEqual(err_conf["error"], "document_conflict")

                # 4. 人工确认 + 快照匹配时安全写回原文件
                st_ok, applied = _post("/api/lab/sandbox/apply", {
                    "path": "demo.py",
                    "new_content": mut["new_content"],
                    "expected_content": original,
                    "expected_workspace": str(ws),
                    "confirmed": True,
                })
                self.assertEqual(st_ok, 200)
                self.assertTrue(applied["ok"])
                self.assertEqual(sample.read_text(encoding="utf-8"), mut["new_content"])
                self.assertFalse(applied["packet"]["sandbox_diff"]["has_changes"])
            finally:
                vibedoc_app.WORKSPACE_STATE["dir"] = orig_ws


if __name__ == "__main__":
    unittest.main()
