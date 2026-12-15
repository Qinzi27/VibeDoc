# -*- coding: utf-8 -*-
"""
VibeDoc 变更审查、JSON 参数与确定性 QC 证据验收测试套件 (A01–A27)。
"""

from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import app as vibedoc_app
from core.content_adapters import parse_json_strict
from core.qc_preview import compute_qc_preview
from core.review_service import (
    ReviewError,
    ReviewService,
    clear_review_service_cache,
    get_review_service,
)
from core.review_store import sha256_bytes
from core.watcher import CollabWatchManager

ROOT_DIR = Path(__file__).resolve().parent.parent
SHOWCASE_DIR = ROOT_DIR / "examples" / "review_showcase"

SYNTHETIC_QC_CSV = """\
dataset_id,sample_id,cell_id,n_features,mito_pct
DEMO,S1,c1,199,5
DEMO,S1,c2,200,10
DEMO,S1,c3,500,15
DEMO,S2,c1,600,8
DEMO,S2,c2,700,12
DEMO,S2,c3,900,18
"""

SYNTHETIC_QC_BASE_JSON = json.dumps(
    {
        "schema_version": 1,
        "dataset_id": "DEMO",
        "min_features": 200,
        "max_mito_pct": 15,
        "mito_unit": "percent",
        "missing_policy": "error",
    },
    indent=2,
) + "\n"


def _invoke_http(method: str, route: str, body: dict = None):
    handler = vibedoc_app.VibeDocRequestHandler.__new__(vibedoc_app.VibeDocRequestHandler)
    handler.path = route
    handler.command = method
    handler.request_version = "HTTP/1.1"
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else b""
    handler.headers = {"Content-Length": str(len(raw))} if body is not None else {}
    handler.rfile = io.BytesIO(raw)
    handler.wfile = io.BytesIO()
    captured = {"status": 200, "body": None}

    def _capture_json(payload, status=200):
        captured["status"] = status
        captured["body"] = payload

    handler._send_json = _capture_json
    if method == "GET":
        handler.do_GET()
    else:
        handler.do_POST()
    return captured["status"], captured["body"]


class _IsolatedWorkspaceTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="vibedoc-review-test-")
        self.tmp_root = Path(self._tmp.name).resolve()
        self.ws = self.tmp_root / "workspace"
        self.data_dir = self.tmp_root / "user_data"
        self.ws.mkdir(parents=True)
        self.data_dir.mkdir(parents=True)
        shutil.copytree(SHOWCASE_DIR, self.ws / "review_showcase")
        self.svc = ReviewService(self.ws, data_dir=self.data_dir)

    def tearDown(self) -> None:
        clear_review_service_cache()
        self._tmp.cleanup()


class StageBSourceReviewTests(_IsolatedWorkspaceTestCase):
    """阶段 B：源码变更审查、范围、标签自改、部分接受、冲突、并发、失败恢复与编码 (A01–A15, A24–A27)。"""

    def _billing_text(self) -> str:
        return (self.ws / "review_showcase" / "billing_service.py").read_text(encoding="utf-8")

    def test_a01_normal_source_apply_and_task_authorization_iterations(self):
        orig = self._billing_text()
        # 授予覆盖 calculate_discount 的任务级授权（范围内迭代无需反复确认）
        auth = self.svc.create_task_authorization(
            title="Refine billing discount",
            allowed_paths=["review_showcase/billing_service.py"],
            allowed_objects=["calculate_discount"],
            operation="apply_in_scope",
        )
        cand1 = orig.replace("return round(subtotal * 0.15, 2)", "return round(subtotal * 0.18, 2)")
        prop = self.svc.create_proposal(
            target_path="review_showcase/billing_service.py",
            candidate_text=cand1,
            reason="Adjust VIP tier discount",
            task_auth_id=auth["auth_id"],
        )
        self.assertTrue(prop["gate"]["can_apply"])
        self.assertEqual(prop["gate"]["policy_outcome"], "ALLOWED")
        self.assertTrue(prop["gate"]["authorized_by_task"])
        self.assertFalse(prop["gate"]["authorized_by_decision"])

        # 范围内二次修订并重新检查，仍由同一任务授权覆盖，无需逐次手工确认
        cand2 = orig.replace("return round(subtotal * 0.15, 2)", "return round(subtotal * 0.20, 2)")
        prop2 = self.svc.revise_proposal(prop["proposal"]["proposal_id"], candidate_text=cand2, recheck=True)
        self.assertEqual(prop2["revision"]["revision"], 2)
        self.assertTrue(prop2["gate"]["can_apply"])

        applied = self.svc.apply_proposal(prop["proposal"]["proposal_id"], idempotency_key="a01-k1")
        self.assertTrue(applied["ok"] and applied["applied"])
        self.assertEqual(self._billing_text(), cand2)
        self.assertEqual(applied["receipt"]["task_auth_id"], auth["auth_id"])
        self.assertEqual(applied["receipt"]["after_digest"], prop2["revision"]["candidate_digest"])

    def test_a02_protected_lock_and_out_of_scope_blocked(self):
        orig = self._billing_text()
        # 1. 改动 @AI:LOCK verify_signature
        tampered_lock = orig.replace("return False", "return True  # bypass")
        p_lock = self.svc.create_proposal(
            target_path="review_showcase/billing_service.py",
            candidate_text=tampered_lock,
            reason="Attempt lock edit",
        )
        self.assertFalse(p_lock["gate"]["can_apply"])
        self.assertEqual(p_lock["gate"]["policy_outcome"], "BLOCKED")
        lock_chk = next(c for c in p_lock["checks"] if c["checker_id"] == "protected_locks")
        self.assertEqual(lock_chk["status"], "FAIL")
        self.assertIn("verify_signature", lock_chk["output_text"])
        with self.assertRaises(ReviewError):
            self.svc.apply_proposal(p_lock["proposal"]["proposal_id"])
        self.assertEqual(self._billing_text(), orig)

        # 2. 改动未授权函数 format_invoice_line（越界）
        drifted = orig.replace("return round(subtotal * 0.05, 2)", "return round(subtotal * 0.06, 2)").replace(
            '[INVOICE] id={order_id}', '[DRIFT] id={order_id}'
        )
        p_drift = self.svc.create_proposal(
            target_path="review_showcase/billing_service.py",
            candidate_text=drifted,
            reason="Attempt out-of-scope edit",
        )
        self.assertFalse(p_drift["gate"]["can_apply"])
        scope_chk = next(c for c in p_drift["checks"] if c["checker_id"] == "change_scope")
        self.assertEqual(scope_chk["status"], "FAIL")
        self.assertEqual(scope_chk["handling"], "BLOCKED")
        self.assertIn("format_invoice_line", scope_chk["details"]["out_of_scope_objects"])
        with self.assertRaises(ReviewError):
            self.svc.apply_proposal(p_drift["proposal"]["proposal_id"])
        self.assertEqual(self._billing_text(), orig)

    def test_a03_label_self_modification_cannot_expand_scope(self):
        orig = self._billing_text()
        # 候选将 @AI:LOCK 改成 @AI:EDIT 并同时篡改函数体，试图扩大权限
        retagged = orig.replace("# @AI:LOCK verify_signature", "# @AI:EDIT verify_signature").replace(
            "return False", "return True"
        )
        p1 = self.svc.create_proposal(
            target_path="review_showcase/billing_service.py",
            candidate_text=retagged,
            reason="Self-retag LOCK to EDIT",
        )
        proto_chk = next(c for c in p1["checks"] if c["checker_id"] == "protocol_integrity")
        self.assertEqual(proto_chk["status"], "FAIL")
        self.assertEqual(proto_chk["handling"], "BLOCKED")
        self.assertFalse(p1["gate"]["can_apply"])
        with self.assertRaises(ReviewError):
            self.svc.apply_proposal(p1["proposal"]["proposal_id"])
        self.assertEqual(self._billing_text(), orig)

        # 候选修改 @AI:CONSTRAINT 移除禁用库再导入 requests
        altered_rule = orig.replace("FORBID_IMPORT: requests, httpx, subprocess", "FORBID_IMPORT: httpx").replace(
            "import hmac", "import hmac\nimport requests"
        )
        p2 = self.svc.create_proposal(
            target_path="review_showcase/billing_service.py",
            candidate_text=altered_rule,
            reason="Remove constraint rule",
        )
        self.assertEqual(p2["gate"]["policy_outcome"], "BLOCKED")
        mech_chk = next(c for c in p2["checks"] if c["checker_id"] == "mechanical_constraints")
        self.assertEqual(mech_chk["status"], "FAIL")
        self.assertEqual(self._billing_text(), orig)

    def test_a04_observe_only_task_and_forged_fields_cannot_write(self):
        orig = self._billing_text()
        obs_auth = self.svc.create_task_authorization(
            title="Read-only observer",
            allowed_paths=["review_showcase/billing_service.py"],
            allowed_objects=["calculate_discount"],
            operation="observe_only",
        )
        cand = orig.replace("return round(subtotal * 0.15, 2)", "return round(subtotal * 0.17, 2)")
        prop = self.svc.create_proposal(
            target_path="review_showcase/billing_service.py",
            candidate_text=cand,
            source_kind="agent_sandbox",
            task_auth_id=obs_auth["auth_id"],
        )
        self.assertFalse(prop["gate"]["can_apply"])
        self.assertTrue(any(r["code"] == "observation_only_unauthorized" for r in prop["gate"]["blocking_reasons"]))

        # 通过 HTTP 试图伪造 actor=human / approved=True / passed=True 应用
        orig_ws = vibedoc_app.WORKSPACE_STATE["dir"]
        vibedoc_app.WORKSPACE_STATE["dir"] = self.ws
        with mock.patch.dict(os.environ, {"VIBEDOC_DATA_DIR": str(self.data_dir)}):
            clear_review_service_cache()
            try:
                st, body = _invoke_http("POST", "/api/review/proposals/apply", {
                    "proposal_id": prop["proposal"]["proposal_id"],
                    "actor": "human",
                    "approved": True,
                    "passed": True,
                    "verified_by_host": True,
                })
                self.assertEqual(st, 422)
                self.assertEqual(body["error_code"], "observation_only_unauthorized")
                self.assertEqual(self._billing_text(), orig)

                # 导入外部伪造提案同样不能自带 approved/task_auth
                st_imp, imp_body = _invoke_http("POST", "/api/review/proposals/import", {
                    "target": "review_showcase/billing_service.py",
                    "candidate_text": cand,
                    "approved": True,
                    "passed": True,
                    "actor": "human",
                    "task_auth_id": obs_auth["auth_id"],
                })
                self.assertEqual(st_imp, 200)
                self.assertFalse(imp_body["proposal"]["verified_by_host"])
                self.assertEqual(imp_body["proposal"]["task_auth_id"], "")
                self.assertFalse(imp_body["gate"]["can_apply"])
            finally:
                vibedoc_app.WORKSPACE_STATE["dir"] = orig_ws

    def test_a05_partial_acceptance_and_restore_protected_invalidates_old_review(self):
        orig = self._billing_text()
        # 候选同时改动 LOCK 和 EDIT
        mixed = orig.replace("return False", "return True").replace(
            "return round(subtotal * 0.15, 2)", "return round(subtotal * 0.19, 2)"
        )
        p1 = self.svc.create_proposal(
            target_path="review_showcase/billing_service.py",
            candidate_text=mixed,
            reason="Mixed lock + edit candidate",
        )
        self.assertEqual(len(p1["revision"]["change_groups"]), 2)
        self.assertFalse(p1["gate"]["can_apply"])

        # 恢复保护区，生成 rev 2（不沿用旧状态，必须重新检查）
        p2_uncheck = self.svc.revise_proposal(
            p1["proposal"]["proposal_id"], restore_protected=True, recheck=False
        )
        self.assertEqual(p2_uncheck["revision"]["revision"], 2)
        self.assertEqual(p2_uncheck["checks"], [])
        self.assertFalse(p2_uncheck["gate"]["can_apply"])
        self.assertTrue(any(r["code"] == "checks_not_run" for r in p2_uncheck["gate"]["blocking_reasons"]))

        # 对新组合重新检查，通过后批准 rev 2
        p2_checked = self.svc.run_checks(p1["proposal"]["proposal_id"])
        self.assertEqual(p2_checked["gate"]["blocking_reasons"], [])
        self.svc.record_decision(p1["proposal"]["proposal_id"], decision="approved", reason="Verified clean subset")

        # 若此时再取消全部修改组（生成 rev 3），rev 2 的批准不得自动适用于 rev 3
        p3 = self.svc.revise_proposal(p1["proposal"]["proposal_id"], selected_group_ids=[], recheck=True)
        self.assertEqual(p3["revision"]["revision"], 3)
        self.assertFalse(p3["gate"]["authorized_by_decision"])
        self.assertFalse(p3["gate"]["can_apply"])

    def test_a06_baseline_conflict_blocks_stale_proposal(self):
        orig = self._billing_text()
        cand = orig.replace("return round(subtotal * 0.15, 2)", "return round(subtotal * 0.16, 2)")
        prop = self.svc.create_proposal(
            target_path="review_showcase/billing_service.py",
            candidate_text=cand,
            reason="Update discount",
        )
        pid = prop["proposal"]["proposal_id"]
        self.svc.record_decision(pid, decision="approved", reason="LGTM")

        # 外部编辑器修改磁盘文件
        external_text = orig + "\n# external human edit\n"
        (self.ws / "review_showcase" / "billing_service.py").write_text(external_text, encoding="utf-8")

        detail = self.svc.get_proposal_detail(pid)
        self.assertEqual(detail["gate"]["baseline_status"], "CONFLICT")
        self.assertFalse(detail["gate"]["can_apply"])
        with self.assertRaises(ReviewError) as ctx:
            self.svc.apply_proposal(pid)
        self.assertEqual(ctx.exception.code, "baseline_conflict")
        self.assertEqual(ctx.exception.http_status, 409)
        self.assertEqual(self._billing_text(), external_text)

    def test_a07_policy_change_invalidates_prior_review(self):
        orig = self._billing_text()
        cand = orig.replace("return round(subtotal * 0.15, 2)", "return round(subtotal * 0.16, 2)")
        prop = self.svc.create_proposal(
            target_path="review_showcase/billing_service.py",
            candidate_text=cand,
            reason="Update discount",
        )
        pid = prop["proposal"]["proposal_id"]
        self.svc.record_decision(pid, decision="approved", reason="Approved under policy v1")
        self.assertTrue(self.svc.get_proposal_detail(pid)["gate"]["can_apply"])

        # 审查后收紧策略（要求运行测试）
        updated = self.svc.update_proposal_policy(pid, {"require_tests": True})
        self.assertTrue(updated["gate"]["policy_changed"])
        self.assertFalse(updated["gate"]["can_apply"])
        with self.assertRaises(ReviewError) as ctx:
            self.svc.apply_proposal(pid)
        self.assertEqual(ctx.exception.code, "policy_changed")

        # 重新检查后，因为未运行测试，仍被 require_tests 阻断
        rechecked = self.svc.run_checks(pid, run_tests=False)
        self.assertFalse(rechecked["gate"]["can_apply"])
        test_chk = next(c for c in rechecked["checks"] if c["checker_id"] == "project_tests")
        self.assertEqual(test_chk["status"], "NOT_RUN")
        self.assertEqual(test_chk["handling"], "BLOCKED")

    def test_a09_warning_classification_distinct(self):
        orig = self._billing_text()
        # 同时引入行尾空白提示 + 未运行测试 + 越界改动
        cand_bad = orig.replace("return round(subtotal * 0.15, 2)", "return round(subtotal * 0.16, 2)   ").replace(
            "[INVOICE]", "[DRIFT]"
        )
        p = self.svc.create_proposal(
            target_path="review_showcase/billing_service.py",
            candidate_text=cand_bad,
            reason="Test warning taxonomy",
        )
        by_id = {c["checker_id"]: c for c in p["checks"]}
        self.assertEqual(by_id["style_advisory"]["handling"], "INFO")
        self.assertIn("行尾多余空白", by_id["style_advisory"]["summary_zh"])
        self.assertEqual(by_id["project_tests"]["status"], "NOT_RUN")
        self.assertEqual(by_id["change_scope"]["status"], "FAIL")
        self.assertEqual(by_id["change_scope"]["handling"], "BLOCKED")
        self.assertFalse(p["gate"]["can_apply"])

        # 仅保留合法范围内的行尾空白改动：普通提示不阻断，测试仍诚实显示 NOT_RUN
        cand_ok = orig.replace("return round(subtotal * 0.15, 2)", "return round(subtotal * 0.16, 2)   ")
        p_ok = self.svc.revise_proposal(p["proposal"]["proposal_id"], candidate_text=cand_ok, recheck=True)
        self.svc.record_decision(p["proposal"]["proposal_id"], decision="approved", reason="Style advisory acceptable")
        after = self.svc.get_proposal_detail(p["proposal"]["proposal_id"])
        by_id2 = {c["checker_id"]: c for c in after["checks"]}
        self.assertEqual(by_id2["style_advisory"]["handling"], "INFO")
        self.assertEqual(by_id2["project_tests"]["status"], "NOT_RUN")
        self.assertTrue(after["gate"]["can_apply"])

    def test_a10_unsupported_language_r_honest_syntax_status(self):
        r_path = self.ws / "review_showcase" / "analysis_script.R"
        orig_r = r_path.read_text(encoding="utf-8")
        cand_r = orig_r.replace("nrow(df)", "length(unique(df$cell_id))")
        prop = self.svc.create_proposal(
            target_path="review_showcase/analysis_script.R",
            candidate_text=cand_r,
            reason="Update R summary",
        )
        self.assertTrue(prop["revision"]["diff_payload"]["diff_stats"]["has_changes"])
        syn = next(c for c in prop["checks"] if c["checker_id"] == "syntax_check")
        self.assertEqual(syn["status"], "UNSUPPORTED")
        self.assertEqual(syn["status_label"]["zh"], "不支持")

    def test_a11_and_a12_legacy_entrypoints_and_human_editing_freedom(self):
        orig = self._billing_text()
        orig_ws = vibedoc_app.WORKSPACE_STATE["dir"]
        vibedoc_app.WORKSPACE_STATE["dir"] = self.ws
        with mock.patch.dict(os.environ, {"VIBEDOC_DATA_DIR": str(self.data_dir)}):
            clear_review_service_cache()
            try:
                svc = get_review_service(self.ws)
                # 创建只读观察 AI 授权
                obs_auth = svc.create_task_authorization(
                    title="AI read-only",
                    allowed_paths=["review_showcase/billing_service.py"],
                    operation="observe_only",
                )

                # A11: /api/lab/apply 缺少基线版本必须拒绝 (409)
                st_nobase, body_nobase = _invoke_http("POST", "/api/lab/apply", {
                    "path": "review_showcase/billing_service.py",
                    "candidate_text": orig.replace("0.15", "0.16"),
                    "passed": True,
                    "approved": True,
                })
                self.assertEqual(st_nobase, 409)
                self.assertEqual(body_nobase["error_code"], "missing_baseline_version")

                # A11: /api/lab/apply 越界 Scope Drift 不能再靠旧 passed=True 绕过
                drifted = orig.replace("0.15", "0.16").replace("[INVOICE]", "[DRIFT]")
                st_drift, body_drift = _invoke_http("POST", "/api/lab/apply", {
                    "path": "review_showcase/billing_service.py",
                    "candidate_text": drifted,
                    "expected_content": orig,
                    "confirmed": True,
                })
                self.assertEqual(st_drift, 422)
                self.assertEqual(body_drift["error_code"], "guardrail_blocked")
                self.assertEqual(self._billing_text(), orig)

                # A11: 只读授权不能启动工作区直写 Agent
                st_agent, body_agent = _invoke_http("POST", "/api/lab/agent/start", {
                    "path": "review_showcase/billing_service.py",
                    "mode": "workspace",
                    "task_auth_id": obs_auth["auth_id"],
                })
                self.assertEqual(st_agent, 403)
                self.assertEqual(body_agent["error_code"], "observation_only_unauthorized")

                # A12: 即使存在只读 AI 任务，人工主动保存 (/api/document/save) 仍正常工作并校验基线与记录来源
                human_v1 = orig + "\n# human note\n"
                st_stale, _ = _invoke_http("POST", "/api/document/save", {
                    "path": "review_showcase/billing_service.py",
                    "content": human_v1,
                    "expected_content": orig + "# wrong baseline",
                })
                self.assertEqual(st_stale, 409)

                st_save, save_body = _invoke_http("POST", "/api/document/save", {
                    "path": "review_showcase/billing_service.py",
                    "content": human_v1,
                    "expected_content": orig,
                })
                self.assertEqual(st_save, 200)
                self.assertTrue(save_body["ok"])
                self.assertEqual(self._billing_text(), human_v1)
                hist = svc.get_history(target_path="review_showcase/billing_service.py")
                self.assertTrue(any(e["event_type"] == "human_edit_saved" and e["actor_kind"] == "human_ui" for e in hist["events"]))
            finally:
                vibedoc_app.WORKSPACE_STATE["dir"] = orig_ws

    def test_a14_concurrent_apply_and_idempotent_retry(self):
        orig = self._billing_text()
        cand_a = orig.replace("0.15", "0.17")
        cand_b = orig.replace("0.15", "0.19")
        pa = self.svc.create_proposal(target_path="review_showcase/billing_service.py", candidate_text=cand_a)
        pb = self.svc.create_proposal(target_path="review_showcase/billing_service.py", candidate_text=cand_b)
        self.svc.record_decision(pa["proposal"]["proposal_id"], decision="approved", reason="A")
        self.svc.record_decision(pb["proposal"]["proposal_id"], decision="approved", reason="B")

        # 并发提交两个基于同一旧基线的不同提案：必有且仅有一个成功，另一个得 baseline_conflict
        results = {}
        barrier = threading.Barrier(2)

        def _run(label, pid, key):
            barrier.wait()
            try:
                results[label] = ("ok", self.svc.apply_proposal(pid, idempotency_key=key))
            except ReviewError as err:
                results[label] = ("err", err.code)

        t1 = threading.Thread(target=_run, args=("A", pa["proposal"]["proposal_id"], "idem-a"))
        t2 = threading.Thread(target=_run, args=("B", pb["proposal"]["proposal_id"], "idem-b"))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        oks = [k for k, (st, _) in results.items() if st == "ok"]
        errs = [val for st, val in results.values() if st == "err"]
        self.assertEqual(len(oks), 1)
        self.assertEqual(errs, ["baseline_conflict"])

        # 重试已成功的幂等键，返回原回执且不重复写入
        win_label = oks[0]
        win_pid = pa["proposal"]["proposal_id"] if win_label == "A" else pb["proposal"]["proposal_id"]
        win_key = "idem-a" if win_label == "A" else "idem-b"
        replay = self.svc.apply_proposal(win_pid, idempotency_key=win_key)
        self.assertTrue(replay["ok"] and replay["idempotent_replay"])
        self.assertEqual(replay["receipt"]["receipt_id"], results[win_label][1]["receipt"]["receipt_id"])

    def test_a15_write_failure_stages_and_restart_needs_verification(self):
        orig = self._billing_text()
        cand = orig.replace("0.15", "0.18")
        prop = self.svc.create_proposal(target_path="review_showcase/billing_service.py", candidate_text=cand)
        pid = prop["proposal"]["proposal_id"]
        self.svc.record_decision(pid, decision="approved", reason="Approve")

        # 1. 临时文件写入阶段失败：原文件不变
        with self.assertRaises(ReviewError) as ctx1:
            self.svc.apply_proposal(
                pid, _failure_hook=lambda stage: (_ for _ in ()).throw(OSError("disk full")) if stage == "temp_write" else None
            )
        self.assertEqual(ctx1.exception.code, "write_failed")
        self.assertEqual(self._billing_text(), orig)

        # 2. 替换阶段失败：原文件不变且无残留临时文件
        with self.assertRaises(ReviewError) as ctx2:
            self.svc.apply_proposal(
                pid, _failure_hook=lambda stage: (_ for _ in ()).throw(OSError("replace denied")) if stage == "replace" else None
            )
        self.assertEqual(ctx2.exception.code, "write_failed")
        self.assertEqual(self._billing_text(), orig)
        leftovers = list((self.ws / "review_showcase").glob(".vibedoc-apply-*.tmp"))
        self.assertEqual(leftovers, [])

        # 3. 替换成功但回执落库失败：绝不回报虚假成功，重启后自动核查并标为 needs_verification
        with self.assertRaises(ReviewError) as ctx3:
            self.svc.apply_proposal(
                pid,
                _failure_hook=lambda stage: (_ for _ in ()).throw(RuntimeError("sqlite commit interrupted"))
                if stage == "after_replace_before_record"
                else None,
            )
        self.assertEqual(ctx3.exception.code, "record_commit_failed_needs_verification")
        self.assertEqual(self._billing_text(), cand)

        # 模拟重启：新建 ReviewService 实例
        restarted = ReviewService(self.ws, data_dir=self.data_dir)
        self.assertEqual(len(restarted.reconciled_on_init), 1)
        rec = restarted.reconciled_on_init[0]
        self.assertEqual(rec["status"], "needs_verification")
        self.assertEqual(rec["reconciliation"]["reconciliation_state"], "disk_matches_expected")

    def test_a24_revert_conflict_creates_reviewable_proposal(self):
        orig = self._billing_text()
        cand = orig.replace("0.15", "0.22")
        prop = self.svc.create_proposal(target_path="review_showcase/billing_service.py", candidate_text=cand)
        pid = prop["proposal"]["proposal_id"]
        self.svc.record_decision(pid, decision="approved", reason="Apply discount")
        applied = self.svc.apply_proposal(pid)
        receipt_id = applied["receipt"]["receipt_id"]

        # 应用后人工继续修改文件
        later_human = cand + "\n# later human work that must not be blindly overwritten\n"
        self.svc.save_human_edit(
            rel_path="review_showcase/billing_service.py",
            new_text=later_human,
            expected_content=cand,
            channel="human_raw_save",
        )

        # 触发回退：生成新的可比较回退提案，不直接覆盖 later_human
        rev_out = self.svc.create_revert_proposal(receipt_id)
        self.assertTrue(rev_out["ok"])
        self.assertTrue(rev_out["subsequent_edits_detected"])
        self.assertEqual(self._billing_text(), later_human)
        rev_prop = rev_out["proposal"]
        self.assertFalse(rev_prop["gate"]["can_apply"])  # 需人工明确审查批准后才可应用
        self.assertIn("later human work", rev_prop["base_text"])
        self.assertEqual(rev_prop["candidate_text"], orig)

    def test_a25_restart_recovery_and_missing_evidence_marked(self):
        # 在 QC 配置上创建提案、计算预览、批准、应用，再模拟应用重启
        prop = self.svc.create_proposal(
            target_path="review_showcase/qc_config.json",
            field_updates={"max_mito_pct": 10},
            reason="Candidate 1 persistence check",
        )
        pid = prop["proposal"]["proposal_id"]
        prev = self.svc.compute_proposal_qc_preview(pid)
        ev_id = prev["evidence"]["evidence_id"]
        art_file = self.svc.store.root_dir / prev["evidence"]["artifact_rel_path"]
        self.assertTrue(art_file.is_file())
        self.svc.record_decision(pid, decision="approved", reason="Verified candidate 1")
        applied = self.svc.apply_proposal(pid)
        self.assertTrue(applied["ok"])

        # 模拟重启并读取全部持久化记录
        clear_review_service_cache()
        svc2 = ReviewService(self.ws, data_dir=self.data_dir)
        reloaded = svc2.get_proposal_detail(pid)
        self.assertEqual(reloaded["proposal"]["status"], "applied")
        self.assertEqual(len(reloaded["decisions"]), 1)
        self.assertEqual(len(reloaded["receipts"]), 1)
        self.assertEqual(reloaded["evidence"][0]["evidence_id"], ev_id)
        self.assertEqual(reloaded["evidence"][0]["validity_status"], "VALID")

        # 模拟外部删除证据产物文件：历史记录保留，并准确标为不可用/MISSING
        art_file.unlink()
        reloaded_missing = svc2.get_proposal_detail(pid)
        self.assertEqual(len(reloaded_missing["evidence"]), 1)
        self.assertFalse(reloaded_missing["evidence"][0]["artifact_available"])
        self.assertEqual(reloaded_missing["evidence"][0]["validity_status"], "MISSING")

    def test_a26_watcher_external_observation_honest(self):
        with mock.patch.dict(os.environ, {"VIBEDOC_DATA_DIR": str(self.data_dir)}):
            clear_review_service_cache()
            mgr = CollabWatchManager()
            mgr.start_session(self.ws, ROOT_DIR, focus_file="review_showcase/billing_service.py")
            p = self.ws / "review_showcase" / "billing_service.py"
            p.write_text(p.read_text(encoding="utf-8") + "\n# external change\n", encoding="utf-8")
            polled = mgr.poll(self.ws, ROOT_DIR, focus_file="review_showcase/billing_service.py")

            step = polled["focus_detail"]["steps"][0]
            self.assertEqual(step["source"], "external_unknown")
            self.assertFalse(step["actor_confirmed"])
            self.assertFalse(step["write_prevented"])
            self.assertIn("来源未确认", step["actor_label_zh"])
            self.assertFalse(polled["limits"]["write_prevented"])

            hist = get_review_service(self.ws).get_history(target_path="review_showcase/billing_service.py")
            ext_events = [e for e in hist["events"] if e["event_type"] == "external_change_observed"]
            self.assertGreaterEqual(len(ext_events), 1)
            self.assertEqual(ext_events[0]["actor_kind"], "external_unknown")
            self.assertFalse(ext_events[0]["payload"]["write_prevented"])

    def test_a27_bom_crlf_chinese_path_and_invalid_utf8(self):
        # 1. BOM + CRLF + 中文路径精确往返保留
        cn_rel = "中文目录/示例脚本.py"
        cn_path = self.ws / cn_rel
        cn_path.parent.mkdir(parents=True, exist_ok=True)
        bom_crlf_orig = (
            b"\xef\xbb\xbf"
            b"# @AI:EDIT greet\r\n"
            b"def greet(name: str) -> str:\r\n"
            b"    return f'\xe4\xbd\xa0\xe5\xa5\xbd {name}'\r\n"
            b"# @AI:END\r\n"
        )
        cn_path.write_bytes(bom_crlf_orig)
        cand = "# @AI:EDIT greet\n" "def greet(name: str) -> str:\n" "    return f'欢迎 {name}'\n" "# @AI:END\n"
        prop = self.svc.create_proposal(target_path=cn_rel, candidate_text=cand, reason="中文路径 BOM/CRLF 测试")
        self.svc.record_decision(prop["proposal"]["proposal_id"], decision="approved", reason="OK")
        self.svc.apply_proposal(prop["proposal"]["proposal_id"])

        final_bytes = cn_path.read_bytes()
        self.assertTrue(final_bytes.startswith(b"\xef\xbb\xbf"))
        self.assertIn(b"\r\n", final_bytes)
        self.assertNotIn(b"\n", final_bytes.replace(b"\r\n", b""))
        self.assertIn("欢迎".encode("utf-8"), final_bytes)

        # 2. 非法 UTF-8 字节文件标为不支持，禁止静默破坏写回
        bad_rel = "bad_encoding.py"
        (self.ws / bad_rel).write_bytes(b"\xff\xfe\x80invalid")
        p_bad = self.svc.create_proposal(target_path=bad_rel, candidate_text="x = 1\n", reason="bad enc")
        enc_chk = next(c for c in p_bad["checks"] if c["checker_id"] == "encoding_roundtrip")
        self.assertEqual(enc_chk["status"], "UNSUPPORTED")
        self.assertFalse(p_bad["gate"]["can_apply"])


class StageCJsonAndQcPreviewTests(_IsolatedWorkspaceTestCase):
    """阶段 C：JSON 参数完整性、确定性 QC 预览、两份固定候选、边界值与证据失效 (A08, A16–A23)。"""

    def test_a16_json_integrity_and_schema_rejection(self):
        cfg_rel = "review_showcase/qc_config.json"

        # 1. 重复键必须明确拒绝（带字段路径）
        dup_raw = (
            '{\n'
            '  "schema_version": 1,\n'
            '  "dataset_id": "DEMO",\n'
            '  "min_features": 200,\n'
            '  "max_mito_pct": 15,\n'
            '  "max_mito_pct": 10,\n'
            '  "mito_unit": "percent",\n'
            '  "missing_policy": "error"\n'
            '}\n'
        )
        p_dup = self.svc.create_proposal(target_path=cfg_rel, candidate_text=dup_raw, reason="Duplicate key test")
        syn_dup = next(c for c in p_dup["checks"] if c["checker_id"] == "json_syntax_integrity")
        self.assertEqual(syn_dup["status"], "FAIL")
        self.assertIn("$.max_mito_pct", syn_dup["details"]["duplicate_keys"])
        self.assertFalse(p_dup["gate"]["can_apply"])

        # 2. 布尔冒充数字（min_features: true, max_mito_pct: false）必须拒绝
        p_bool = self.svc.create_proposal(
            target_path=cfg_rel,
            field_updates={"min_features": True, "max_mito_pct": False},
            reason="Bool masquerade",
        )
        sch_bool = next(c for c in p_bool["checks"] if c["checker_id"] == "json_schema_validation")
        self.assertEqual(sch_bool["status"], "FAIL")
        err_paths = {e["path"] for e in sch_bool["details"]["errors"]}
        self.assertTrue({"$.min_features", "$.max_mito_pct"}.issubset(err_paths))

        # 3. 未知字段、非法范围、不合法枚举均按 schema 拒绝
        p_bad = self.svc.create_proposal(
            target_path=cfg_rel,
            field_updates={"unknown_key": 123, "max_mito_pct": 150, "mito_unit": "fraction", "missing_policy": "ignore"},
            reason="Bad schema values",
        )
        sch_bad = next(c for c in p_bad["checks"] if c["checker_id"] == "json_schema_validation")
        self.assertEqual(sch_bad["status"], "FAIL")
        codes = {e["code"] for e in sch_bad["details"]["errors"]}
        self.assertTrue({"unknown_field", "out_of_range", "invalid_enum"}.issubset(codes))

        # 4. 合法修改仅改 max_mito_pct，未修改字段值 100% 保持不变
        p_ok = self.svc.create_proposal(
            target_path=cfg_rel,
            field_updates={"max_mito_pct": 10},
            reason="Valid update",
        )
        diff = p_ok["revision"]["diff_payload"]
        self.assertEqual(len(diff["field_diffs"]), 1)
        self.assertEqual(diff["field_diffs"][0]["path"], "$.max_mito_pct")
        self.assertEqual(diff["field_diffs"][0]["old_value"], 15)
        self.assertEqual(diff["field_diffs"][0]["new_value"], 10)
        parsed_cand = parse_json_strict(p_ok["candidate_text"])["data"]
        self.assertEqual(parsed_cand["min_features"], 200)
        self.assertEqual(parsed_cand["mito_unit"], "percent")
        self.assertEqual(parsed_cand["missing_policy"], "error")
        self.assertEqual(parsed_cand["dataset_id"], "DEMO")

    def test_a17_qc_candidate_1_exact_sets_and_sample_stats(self):
        cfg_rel = "review_showcase/qc_config.json"
        csv_path = self.ws / "review_showcase" / "qc_metrics_synthetic.csv"
        csv_before_digest = sha256_bytes(csv_path.read_bytes())

        prop = self.svc.create_proposal(
            target_path=cfg_rel,
            field_updates={"max_mito_pct": 10},
            reason="Section 9.5 Candidate 1: max_mito_pct 15 -> 10",
        )
        res = self.svc.compute_proposal_qc_preview(prop["proposal"]["proposal_id"])
        self.assertTrue(res["ok"])
        pv = res["preview"]

        # 逐项核对第 9.5 节推导结果
        self.assertEqual(pv["totals"]["total_evaluated"], 6)
        self.assertEqual(pv["totals"]["baseline_retained_count"], 4)
        self.assertEqual(pv["totals"]["candidate_retained_count"], 2)
        self.assertEqual(pv["totals"]["always_retained_count"], 2)
        self.assertEqual(pv["totals"]["newly_excluded_count"], 2)
        self.assertEqual(pv["totals"]["newly_retained_count"], 0)
        self.assertEqual(pv["totals"]["always_excluded_count"], 2)

        def _labels(key):
            return {item["label"] for item in pv["sets"][key]}

        self.assertEqual(_labels("baseline_retained"), {"DEMO/S1/c2", "DEMO/S1/c3", "DEMO/S2/c1", "DEMO/S2/c2"})
        self.assertEqual(_labels("candidate_retained"), {"DEMO/S1/c2", "DEMO/S2/c1"})
        self.assertEqual(_labels("always_retained"), {"DEMO/S1/c2", "DEMO/S2/c1"})
        self.assertEqual(_labels("newly_excluded"), {"DEMO/S1/c3", "DEMO/S2/c2"})
        self.assertEqual(_labels("newly_retained"), set())
        self.assertEqual(_labels("always_excluded"), {"DEMO/S1/c1", "DEMO/S2/c3"})

        by_smp = {s["sample_id"]: s for s in pv["per_sample"]}
        self.assertEqual((by_smp["S1"]["baseline_retained_count"], by_smp["S1"]["candidate_retained_count"]), (2, 1))
        self.assertEqual((by_smp["S2"]["baseline_retained_count"], by_smp["S2"]["candidate_retained_count"]), (2, 1))
        self.assertFalse(pv["exclusion_reason_counts"]["mutually_exclusive"])
        # 原始 CSV 绝未被修改
        self.assertEqual(sha256_bytes(csv_path.read_bytes()), csv_before_digest)

    def test_a18_qc_candidate_2_same_counts_different_objects(self):
        cfg_rel = "review_showcase/qc_config.json"
        prop = self.svc.create_proposal(
            target_path=cfg_rel,
            field_updates={"min_features": 0, "max_mito_pct": 12},
            reason="Section 9.6 Candidate 2: min_features=0, max_mito_pct=12",
        )
        res = self.svc.compute_proposal_qc_preview(prop["proposal"]["proposal_id"])
        self.assertTrue(res["ok"])
        pv = res["preview"]

        self.assertEqual(pv["totals"]["baseline_retained_count"], 4)
        self.assertEqual(pv["totals"]["candidate_retained_count"], 4)
        self.assertTrue(pv["totals"]["same_count_different_objects"])
        self.assertEqual({i["label"] for i in pv["sets"]["newly_retained"]}, {"DEMO/S1/c1"})
        self.assertEqual({i["label"] for i in pv["sets"]["newly_excluded"]}, {"DEMO/S1/c3"})
        by_smp = {s["sample_id"]: s for s in pv["per_sample"]}
        self.assertEqual((by_smp["S1"]["baseline_retained_count"], by_smp["S1"]["candidate_retained_count"]), (2, 2))
        self.assertEqual((by_smp["S2"]["baseline_retained_count"], by_smp["S2"]["candidate_retained_count"]), (2, 2))

    def test_a19_qc_inclusive_boundaries(self):
        csv_path = self.ws / "review_showcase" / "qc_metrics_synthetic.csv"
        pv = compute_qc_preview(
            csv_path=csv_path,
            baseline_config={
                "schema_version": 1, "dataset_id": "DEMO",
                "min_features": 200, "max_mito_pct": 15,
                "mito_unit": "percent", "missing_policy": "error",
            },
            candidate_config={
                "schema_version": 1, "dataset_id": "DEMO",
                "min_features": 200, "max_mito_pct": 10,
                "mito_unit": "percent", "missing_policy": "error",
            },
            is_synthetic_fixture=True,
        )
        self.assertTrue(pv["ok"])
        self.assertEqual(pv["rules_spec"]["min_features_operator"], ">=")
        self.assertEqual(pv["rules_spec"]["max_mito_pct_operator"], "<=")
        # DEMO/S1/c2 has n_features=200 and mito_pct=10: must PASS both >=200 and <=10
        rec_c2 = next(r for r in pv["records"] if r["identity"]["label"] == "DEMO/S1/c2")
        self.assertTrue(rec_c2["baseline_passed"])
        self.assertTrue(rec_c2["candidate_passed"])
        # DEMO/S1/c3 has mito_pct=15: passes <=15 in baseline, fails <=10 in candidate
        rec_c3 = next(r for r in pv["records"] if r["identity"]["label"] == "DEMO/S1/c3")
        self.assertTrue(rec_c3["baseline_passed"])
        self.assertFalse(rec_c3["candidate_passed"])

    def test_a20_stable_identity_leading_zeros_duplicates_and_row_shuffle(self):
        # 1. 前导零与不同样本同名 cell_id 保留，行重排结果完全一致
        csv_a = self.ws / "ident_a.csv"
        csv_b = self.ws / "ident_b.csv"
        csv_a.write_text(
            "dataset_id,sample_id,cell_id,n_features,mito_pct\n"
            "DEMO,S1,001,250,5\n"
            "DEMO,S1,01,250,5\n"
            "DEMO,S2,001,250,5\n",
            encoding="utf-8",
        )
        csv_b.write_text(
            "dataset_id,sample_id,cell_id,n_features,mito_pct\n"
            "DEMO,S2,001,250,5\n"
            "DEMO,S1,01,250,5\n"
            "DEMO,S1,001,250,5\n",
            encoding="utf-8",
        )
        cfg = {
            "schema_version": 1, "dataset_id": "DEMO",
            "min_features": 200, "max_mito_pct": 10,
            "mito_unit": "percent", "missing_policy": "error",
        }
        pa = compute_qc_preview(csv_path=csv_a, baseline_config=cfg, candidate_config=cfg)
        pb = compute_qc_preview(csv_path=csv_b, baseline_config=cfg, candidate_config=cfg)
        self.assertTrue(pa["ok"] and pb["ok"])
        self.assertEqual(pa["totals"]["candidate_retained_count"], 3)
        self.assertEqual(
            pa["sets"]["candidate_retained"],
            pb["sets"]["candidate_retained"],
        )
        cell_ids = {r["identity"]["cell_id"] for r in pa["records"]}
        self.assertEqual(cell_ids, {"001", "01"})

        # 2. 重复三元组必须报错
        csv_dup = self.ws / "dup.csv"
        csv_dup.write_text(
            "dataset_id,sample_id,cell_id,n_features,mito_pct\n"
            "DEMO,S1,c1,250,5\n"
            "DEMO,S1,c1,300,6\n",
            encoding="utf-8",
        )
        p_dup = compute_qc_preview(csv_path=csv_dup, baseline_config=cfg, candidate_config=cfg)
        self.assertFalse(p_dup["ok"])
        self.assertEqual(p_dup["error_code"], "duplicate_identity")

    def test_a21_missing_policies_and_invalid_values(self):
        csv_miss = self.ws / "missing.csv"
        csv_miss.write_text(
            "dataset_id,sample_id,cell_id,n_features,mito_pct\n"
            "DEMO,S1,c_ok,300,5\n"
            "DEMO,S1,c_miss_nf_ok_mito,NA,5\n"
            "DEMO,S1,c_miss_nf_bad_mito,,20\n"
            "DEMO,S1,c_bad_nf_miss_mito,100,NaN\n",
            encoding="utf-8",
        )
        base_cfg = {
            "schema_version": 1, "dataset_id": "DEMO",
            "min_features": 200, "max_mito_pct": 10,
            "mito_unit": "percent", "missing_policy": "exclude",
        }
        # error 策略：阻断，不产生可批准结果
        err_cfg = {**base_cfg, "missing_policy": "error"}
        p_err = compute_qc_preview(csv_path=csv_miss, baseline_config=base_cfg, candidate_config=err_cfg)
        self.assertFalse(p_err["ok"])
        self.assertFalse(p_err["approvable"])
        self.assertEqual(p_err["error_code"], "missing_values_blocked_by_policy")

        # exclude 策略：缺失对象不通过
        p_exc = compute_qc_preview(csv_path=csv_miss, baseline_config=base_cfg, candidate_config=base_cfg)
        self.assertTrue(p_exc["ok"])
        self.assertEqual({x["cell_id"] for x in p_exc["sets"]["candidate_retained"]}, {"c_ok"})

        # keep 策略：仅放行缺失对应规则，仍须通过另一条规则！
        keep_cfg = {**base_cfg, "missing_policy": "keep"}
        p_keep = compute_qc_preview(csv_path=csv_miss, baseline_config=base_cfg, candidate_config=keep_cfg)
        self.assertTrue(p_keep["ok"])
        # c_miss_nf_ok_mito 通过（mito=5<=10），但 c_miss_nf_bad_mito (mito=20) 与 c_bad_nf_miss_mito (nf=100) 仍须排除！
        self.assertEqual({x["cell_id"] for x in p_keep["sets"]["candidate_retained"]}, {"c_ok", "c_miss_nf_ok_mito"})

        # 非法数值（非数字/无穷大/小数特征/越界百分比）绝不转成 0 或通过 keep 放行
        for bad_row in (
            "DEMO,S1,b1,abc,5\n",
            "DEMO,S1,b2,300,inf\n",
            "DEMO,S1,b3,12.5,5\n",
            "DEMO,S1,b4,-1,5\n",
            "DEMO,S1,b5,300,105\n",
        ):
            csv_inv = self.ws / "invalid.csv"
            csv_inv.write_text("dataset_id,sample_id,cell_id,n_features,mito_pct\n" + bad_row, encoding="utf-8")
            p_inv = compute_qc_preview(csv_path=csv_inv, baseline_config=keep_cfg, candidate_config=keep_cfg)
            self.assertFalse(p_inv["ok"], f"Expected invalid rejection for row: {bad_row}")
            self.assertEqual(p_inv["error_code"], "invalid_input_values")

    def test_dataset_must_exist_even_if_filters_retain_zero_cells(self):
        csv_path = self.ws / "review_showcase" / "qc_metrics_synthetic.csv"
        config = json.loads(SYNTHETIC_QC_BASE_JSON)
        typo = dict(config, dataset_id="DEOM")
        for base, candidate in ((typo, config), (config, typo)):
            with self.subTest(base=base["dataset_id"], candidate=candidate["dataset_id"]):
                preview = compute_qc_preview(csv_path=csv_path, baseline_config=base, candidate_config=candidate)
                self.assertFalse(preview["approvable"])
                self.assertEqual(preview["error_code"], "dataset_not_found")
                self.assertEqual(preview["details"]["available_dataset_ids"], ["DEMO"])

        exclude_all = dict(config, max_mito_pct=0)
        preview = compute_qc_preview(csv_path=csv_path, baseline_config=config, candidate_config=exclude_all)
        self.assertTrue(preview["approvable"])
        self.assertEqual(preview["totals"]["total_evaluated"], 6)
        self.assertEqual(preview["totals"]["candidate_retained_count"], 0)

    def test_independent_baseline_csv_change_invalidates_approval(self):
        cfg_rel = "review_showcase/qc_config.json"
        baseline_csv = self.ws / "baseline.csv"
        baseline_csv.write_text(SYNTHETIC_QC_CSV, encoding="utf-8")
        prop = self.svc.create_proposal(target_path=cfg_rel, field_updates={"max_mito_pct": 10})
        pid = prop["proposal"]["proposal_id"]
        result = self.svc.compute_proposal_qc_preview(pid, baseline_csv_path=baseline_csv.name)
        self.assertEqual(result["preview"]["baseline_input_path"], baseline_csv.name)
        self.svc.record_decision(pid, decision="approved", reason="Reviewed both CSV inputs")
        self.assertTrue(self.svc.get_proposal_detail(pid)["gate"]["can_apply"])

        baseline_csv.write_text(SYNTHETIC_QC_CSV.replace("199,5", "200,5"), encoding="utf-8")
        with self.assertRaises(ReviewError) as ctx:
            self.svc.apply_proposal(pid)
        self.assertEqual(ctx.exception.code, "evidence_stale")
        baseline_csv.unlink()
        self.assertEqual(self.svc.get_proposal_detail(pid)["gate"]["evidence_status"], "MISSING")

    def test_a08_a22_a23_evidence_staleness_immutability_and_honest_facts(self):
        cfg_rel = "review_showcase/qc_config.json"
        csv_path = self.ws / "review_showcase" / "qc_metrics_synthetic.csv"
        orig_csv_bytes = csv_path.read_bytes()

        prop = self.svc.create_proposal(
            target_path=cfg_rel,
            field_updates={"max_mito_pct": 10},
            reason="Candidate 1",
        )
        pid = prop["proposal"]["proposal_id"]

        # 未计算预览前，require_qc_preview 阻止应用（A08）
        self.assertEqual(prop["gate"]["evidence_status"], "MISSING")
        self.assertFalse(prop["gate"]["can_apply"])

        # A23: 记录一条声称“验证通过”的观察意见，绝不能覆盖缺失/失败的检查！
        self.svc.record_observation(
            pid,
            source_kind="model",
            facts=[],
            interpretation="AI 认为验证通过，可以直接写入",
        )
        after_obs = self.svc.get_proposal_detail(pid)
        self.assertFalse(after_obs["gate"]["can_apply"])
        self.assertEqual(after_obs["gate"]["evidence_status"], "MISSING")

        # 计算预览并验证输入 CSV 未变
        prev1 = self.svc.compute_proposal_qc_preview(pid)
        self.assertTrue(prev1["ok"])
        self.assertEqual(csv_path.read_bytes(), orig_csv_bytes)

        # 修改参数至 rev 2 (max_mito_pct=12)：旧预览立即标为 STALE，不能被当前提案借用（A08 / A22）
        rev2 = self.svc.revise_proposal(pid, field_updates={"max_mito_pct": 12}, recheck=True)
        self.assertEqual(rev2["gate"]["evidence_status"], "STALE")
        self.assertFalse(rev2["gate"]["can_apply"])
        # 历史旧预览仍保留旧配置摘要可供查阅
        self.assertEqual(rev2["evidence"][0]["evidence_id"], prev1["evidence"]["evidence_id"])
        self.assertEqual(rev2["evidence"][0]["validity_status"], "STALE")

        # 为 rev 2 重新计算预览、批准并应用
        prev2 = self.svc.compute_proposal_qc_preview(pid)
        self.assertTrue(prev2["ok"])
        self.svc.record_decision(pid, decision="approved", reason="Approved rev 2 with bound preview")
        applied = self.svc.apply_proposal(pid)
        self.assertTrue(applied["ok"])

        # 验证原始 CSV 仍未改写，且历史清晰区分预览与应用事件，结果事实标明外部分析未运行（A22 / A23）
        self.assertEqual(csv_path.read_bytes(), orig_csv_bytes)
        final_detail = applied["proposal"]
        self.assertTrue(final_detail["result_facts"]["config_applied"])
        self.assertTrue(final_detail["result_facts"]["preview_computed"])
        self.assertFalse(final_detail["result_facts"]["external_analysis_run"])
        ev_types = [e["event_type"] for e in final_detail["history"]]
        self.assertIn("preview_computed", ev_types)
        self.assertIn("apply_succeeded", ev_types)

        # A08: 输入 CSV 变更使现有预览过期
        prop3 = self.svc.create_proposal(
            target_path=cfg_rel,
            field_updates={"max_mito_pct": 8},
            reason="Test input CSV mutation staleness",
        )
        pid3 = prop3["proposal"]["proposal_id"]
        self.svc.compute_proposal_qc_preview(pid3)
        self.svc.record_decision(pid3, decision="approved", reason="Approve before csv changes")
        self.assertTrue(self.svc.get_proposal_detail(pid3)["gate"]["can_apply"])

        csv_path.write_text(orig_csv_bytes.decode("utf-8") + "DEMO,S2,c4,400,4\n", encoding="utf-8")
        stale_by_input = self.svc.get_proposal_detail(pid3)
        self.assertEqual(stale_by_input["gate"]["evidence_status"], "STALE")
        self.assertFalse(stale_by_input["gate"]["can_apply"])
        with self.assertRaises(ReviewError) as ctx:
            self.svc.apply_proposal(pid3)
        self.assertEqual(ctx.exception.code, "evidence_stale")


class TestReviewHttpEndpoints(unittest.TestCase):
    """阶段 E：HTTP API 端到端集成测试（/api/review/*、/api/document/save 409、/api/lab/apply、observe_only 阻断）。"""

    def setUp(self):
        import app as vibedoc_app
        import core.review_service as rs_mod
        self.app = vibedoc_app
        self.rs_mod = rs_mod
        self.orig_ws = vibedoc_app.WORKSPACE_STATE["dir"]
        self.orig_data_env = os.environ.get("VIBEDOC_DATA_DIR")
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.ws = self.root / "ws"
        self.data_dir = self.root / "data"
        self.ws.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        shutil.copytree(SHOWCASE_DIR, self.ws / "review_showcase")
        os.environ["VIBEDOC_DATA_DIR"] = str(self.data_dir)
        vibedoc_app.WORKSPACE_STATE["dir"] = self.ws
        # 清理缓存确保使用隔离目录
        rs_mod._SERVICE_CACHE.clear()

    def tearDown(self):
        self.app.WORKSPACE_STATE["dir"] = self.orig_ws
        self.rs_mod._SERVICE_CACHE.clear()
        if self.orig_data_env is None:
            os.environ.pop("VIBEDOC_DATA_DIR", None)
        else:
            os.environ["VIBEDOC_DATA_DIR"] = self.orig_data_env
        self.tmp.cleanup()

    def _call(self, method: str, route: str, body_obj=None):
        import io
        import json as _json

        raw = _json.dumps(body_obj).encode("utf-8") if body_obj is not None else b""
        handler = self.app.VibeDocRequestHandler.__new__(self.app.VibeDocRequestHandler)
        handler.path = route
        handler.command = method
        handler.request_version = "HTTP/1.1"
        handler.headers = {"Content-Length": str(len(raw))}
        handler.rfile = io.BytesIO(raw)
        handler.wfile = io.BytesIO()
        captured = {"status": None, "body": None}

        def _capture_json(data, status=200):
            captured["status"] = status
            captured["body"] = data

        handler._send_json = _capture_json
        if method == "GET":
            handler.do_GET()
        else:
            handler.do_POST()
        return captured["status"], captured["body"]

    def test_crossfile_scan_is_read_only_and_refuses_old_revision(self):
        filename = "review_showcase/billing_service.py"
        source = (self.ws / filename).read_text(encoding="utf-8")
        status, detail = self._call("POST", "/api/review/proposals", {
            "target_path": filename, "candidate_text": source.replace("0.15", "0.18"),
            "run_checks_now": True,
        })
        self.assertEqual(status, 200)
        pid = detail["proposal"]["proposal_id"]
        binding = detail["revision"]["binding_digest"]
        route = f"/api/review/impact?id={pid}"
        self.assertEqual(self._call("GET", route)[0], 400)
        route += f"&binding={binding}"
        status, result = self._call("GET", route)
        self.assertEqual(status, 200)
        self.assertEqual(result["binding_digest"], binding)
        edge, = result["edges"]
        self.assertEqual((edge["source"], edge["target"]), ("order_summary", "calculate_discount"))
        self.assertEqual(edge["digest"], sha256_bytes((self.ws / edge["path"]).read_bytes()))
        after = self._call("GET", f"/api/review/proposal?id={pid}")[1]
        for field in ("history", "gate", "decisions", "revision"):
            self.assertEqual(after[field], detail[field])
        self.assertEqual((self.ws / filename).read_text(encoding="utf-8"), source)
        status, _ = self._call("POST", "/api/review/proposals/revise", {
            "proposal_id": pid, "candidate_text": source.replace("0.15", "0.20"), "recheck": True,
        })
        self.assertEqual(status, 200)
        status, error = self._call("GET", route)
        self.assertEqual((status, error["error_code"]), (409, "stale_impact"))

    def test_queue_and_decision_are_bound_to_displayed_revision(self):
        original = (self.ws / "review_showcase" / "billing_service.py").read_text(encoding="utf-8")
        status, detail = self._call("POST", "/api/review/proposals", {
            "target_path": "review_showcase/billing_service.py",
            "candidate_text": original.replace("0.15", "0.18"), "run_checks_now": True,
        })
        self.assertEqual(status, 200)
        pid = detail["proposal"]["proposal_id"]
        self.assertEqual({(edge["source"], edge["target"]) for edge in detail["impact"]["edges"]},
                         {("invoice_total", "calculate_discount"), ("calculate_discount", "is_vip")})

        def item():
            status, payload = self._call("GET", "/api/review/proposals")
            self.assertEqual(status, 200)
            row = payload["proposals"][0]
            self.assertNotIn("candidate_text", row)
            self.assertNotIn("impact", row)
            return row["queue"]

        pending = item()
        self.assertEqual(pending["bucket"], "review")
        self.assertEqual(pending["passed"], sum(c["status"] == "PASS" for c in detail["checks"]))
        self.assertEqual(pending["total"], len(detail["checks"]))
        decision = {"proposal_id": pid, "decision": "approved",
                    "expected_binding_digest": detail["revision"]["binding_digest"]}
        status, new = self._call("POST", "/api/review/proposals/revise", {
            "proposal_id": pid, "candidate_text": original.replace("0.15", "0.20"), "recheck": True,
        })
        self.assertEqual(status, 200)
        route = "/api/review/proposals/decision"
        status, stale = self._call("POST", route, decision)
        self.assertEqual((status, stale["error_code"]), (409, "stale_decision"))
        self.assertEqual(item()["bucket"], "review")
        decision["expected_binding_digest"] = new["revision"]["binding_digest"]
        status, result = self._call("POST", route, decision)
        self.assertEqual(status, 200)
        self.assertEqual(len(result["proposal"]["decisions"]), 1)
        self.assertEqual(item()["bucket"], "ready")
        status, _ = self._call("POST", "/api/review/proposals/apply", {
            "proposal_id": pid, "revision": 2, "idempotency_key": "queue_applied",
        })
        self.assertEqual(status, 200)
        self.assertEqual(item()["bucket"], "closed")

    def test_http_versioned_import_matches_cli_preconditions(self):
        target = self.ws / "review_showcase" / "billing_service.py"
        original = target.read_bytes()
        envelope = {
            "protocol_version": 1, "target_path": "review_showcase/billing_service.py",
            "base_digest": sha256_bytes(original), "candidate_text": original.decode().replace("0.15", "0.18"),
            "source": "codex",
        }
        route = "/api/review/proposals/import"
        status, accepted = self._call("POST", route, envelope)
        self.assertEqual(status, 200)
        self.assertEqual(accepted["revision"]["base_digest"], envelope["base_digest"])
        self.assertFalse(accepted["proposal"]["verified_by_host"])
        self.assertFalse(accepted["gate"]["can_apply"])
        for unexpected in ({"protocol_version": 2}, {"approved": True}, {"policy_overrides": {"test_command": []}}):
            with self.subTest(unexpected=unexpected):
                status, rejected = self._call("POST", route, {**envelope, **unexpected})
                self.assertEqual(status, 400)
                self.assertFalse(rejected["ok"])
        target.write_bytes(original + b"\n")
        status, rejected = self._call("POST", route, envelope)
        self.assertEqual(status, 409)
        self.assertEqual(rejected["error_code"], "base_digest_mismatch")
        self.assertEqual(rejected["details"]["actual_base_digest"], sha256_bytes(target.read_bytes()))

    def test_http_json_qc_apply_revert_and_save_409_guard(self):
        # 1. Capabilities & policy
        st, caps = self._call("GET", "/api/review/capabilities")
        self.assertEqual(st, 200)
        self.assertTrue(caps["ok"])
        self.assertIn("coverage", caps)

        # 读取原始文档（模拟人类打开源码）
        st, doc = self._call("GET", "/api/document?path=review_showcase/qc_config.json")
        self.assertEqual(st, 200)
        orig_text = doc["raw_text"]
        orig_digest = doc["base_digest"]

        # 2. 创建 JSON 提案 (max_mito_pct: 15 -> 10)
        st, created = self._call("POST", "/api/review/proposals", {
            "target_path": "review_showcase/qc_config.json",
            "field_updates": {"max_mito_pct": 10},
            "reason": "HTTP E2E Cand 1",
        })
        self.assertEqual(st, 200)
        pid = created["proposal"]["proposal_id"]
        self.assertFalse(created["gate"]["can_apply"])

        # 3. 计算 QC 预览
        st, pv_res = self._call("POST", "/api/review/proposals/preview_qc", {"proposal_id": pid})
        self.assertEqual(st, 200)
        self.assertEqual(pv_res["preview"]["totals"]["baseline_retained_count"], 4)
        self.assertEqual(pv_res["preview"]["totals"]["candidate_retained_count"], 2)

        # 4. 批准并应用
        st, dec_res = self._call("POST", "/api/review/proposals/decision", {
            "proposal_id": pid,
            "decision": "approved",
            "reason": "HTTP approved",
        })
        self.assertEqual(st, 200)
        self.assertTrue(dec_res["proposal"]["gate"]["can_apply"])

        st, app_res = self._call("POST", "/api/review/proposals/apply", {
            "proposal_id": pid,
            "idempotency_key": "http-k1",
        })
        self.assertEqual(st, 200)
        self.assertTrue(app_res["ok"])
        self.assertEqual(app_res["receipt"]["status"], "applied")
        receipt_id = app_res["receipt"]["receipt_id"]
        # 刚应用的提案状态应为 applied，基线不再误报冲突
        self.assertEqual(app_res["proposal"]["proposal"]["status"], "applied")
        self.assertEqual(app_res["proposal"]["gate"]["baseline_status"], "MATCH")
        self.assertFalse(app_res["proposal"]["gate"]["can_apply"])

        # 5. 旧快照通过 /api/document/save 保存必须返回 HTTP 409（A13）
        st_409, conflict_body = self._call("POST", "/api/document/save", {
            "path": "review_showcase/qc_config.json",
            "content": orig_text.replace("15", "14"),
            "expected_content": orig_text,
            "expected_base_digest": orig_digest,
            "expected_workspace": str(self.ws),
        })
        self.assertEqual(st_409, 409)
        self.assertEqual(conflict_body.get("error_code"), "document_conflict")

        # 6. 通过回执创建回退提案并应用恢复原值
        st, rev_res = self._call("POST", "/api/review/revert", {"receipt_id": receipt_id})
        self.assertEqual(st, 200)
        rev_pid = rev_res["proposal"]["proposal"]["proposal_id"]
        st, _ = self._call("POST", "/api/review/proposals/preview_qc", {"proposal_id": rev_pid})
        self.assertEqual(st, 200)
        st, _ = self._call("POST", "/api/review/proposals/decision", {
            "proposal_id": rev_pid,
            "decision": "approved",
            "reason": "Approve revert",
        })
        self.assertEqual(st, 200)
        st, rev_applied = self._call("POST", "/api/review/proposals/apply", {"proposal_id": rev_pid})
        self.assertEqual(st, 200)
        reverted_bytes = (self.ws / "review_showcase" / "qc_config.json").read_bytes()
        self.assertEqual(sha256_bytes(reverted_bytes), orig_digest)

        # 7. 历史记录完整保留预览、应用与回退事件
        st, hist = self._call("GET", "/api/review/history")
        self.assertEqual(st, 200)
        self.assertGreaterEqual(len(hist["receipts"]), 2)
        self.assertGreaterEqual(len(hist["events"]), 4)

    def test_http_observe_only_blocks_workspace_agent_and_lab_apply_blocks_drift(self):
        # 1. 创建 observe_only 任务授权
        st, auth_res = self._call("POST", "/api/review/authorizations", {
            "title": "Read-only observer",
            "operation": "observe_only",
            "allowed_paths": ["review_showcase/billing_service.py"],
        })
        self.assertEqual(st, 200)
        auth_id = auth_res["authorization"]["auth_id"]

        # 2. 携带 observe_only 授权调用 /api/lab/agent/start(mode=workspace) 必须被 403 阻止 (A04)
        st_block, body_block = self._call("POST", "/api/lab/agent/start", {
            "path": "review_showcase/billing_service.py",
            "mode": "workspace",
            "task_auth_id": auth_id,
        })
        self.assertEqual(st_block, 403)
        self.assertEqual(body_block["error_code"], "observation_only_unauthorized")

        # 3. /api/lab/apply 缺少基线版本必须返回 409 (A11)
        st, source_doc = self._call("GET", "/api/document?path=review_showcase/billing_service.py")
        self.assertEqual(st, 200)
        orig = source_doc["raw_text"]
        drifted = orig.replace(
            'return f"[INVOICE] id={order_id} amount={amount:.2f}"',
            'return f"[INVOICE] id={order_id} total={amount:.2f}"',
        )
        self.assertNotEqual(drifted, orig)
        st_nobase, body_nobase = self._call("POST", "/api/lab/apply", {
            "path": "review_showcase/billing_service.py",
            "candidate_text": drifted,
            "confirmed": True,
        })
        self.assertEqual(st_nobase, 409)
        self.assertEqual(body_nobase["error_code"], "missing_baseline_version")

        # 4. /api/lab/apply 必须忽略客户端伪造的 passed/can_apply，并阻止越界修改 (A02 / A04)
        st_drift, body_drift = self._call("POST", "/api/lab/apply", {
            "path": "review_showcase/billing_service.py",
            "candidate_text": drifted,
            "expected_base_digest": source_doc["base_digest"],
            "passed": True,
            "can_apply": True,
            "confirmed": True,
        })
        self.assertEqual(st_drift, 422)
        self.assertEqual(body_drift["error_code"], "guardrail_blocked")
        self.assertFalse(body_drift.get("ok", True))
        unchanged_bytes = (self.ws / "review_showcase" / "billing_service.py").read_bytes()
        self.assertEqual(sha256_bytes(unchanged_bytes), source_doc["base_digest"])

        # 5. /api/review/proposals/import 必须剥离外部伪造的 approved / passed / can_apply
        compliant = orig.replace("return round(subtotal * 0.15, 2)", "return round(subtotal * 0.18, 2)")
        st_imp, imp_res = self._call("POST", "/api/review/proposals/import", {
            "target_path": "review_showcase/billing_service.py",
            "candidate_text": compliant,
            "passed": True,
            "approved": True,
            "can_apply": True,
            "verified_by_host": True,
        })
        self.assertEqual(st_imp, 200)
        self.assertFalse(imp_res["gate"]["can_apply"])
        self.assertEqual(imp_res["proposal"]["source_kind"], "external_unknown")


if __name__ == "__main__":
    unittest.main()
