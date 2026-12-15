# -*- coding: utf-8 -*-
"""
本地 HTTP 服务请求来源守卫回归测试（真实 socket 请求）：
- Host / Origin / Content-Type 守卫阻断 DNS 重绑定与跨站请求伪造 (CSRF)
- /api/open_external 只允许 http(s) / mailto
- /ui/ 静态资源不能越出 ui/ 目录
"""

from __future__ import annotations

import errno
import io
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import app as vibedoc_app
import core.platform_utils as platform_utils
from tests.http_transport import LocalHTTP, request


class ServerStartupTests(unittest.TestCase):
    def test_bind_failure_reaches_launcher_instead_of_claiming_success(self):
        for args, failure, service in (
            (["--no-window"], PermissionError(errno.EPERM, "not permitted"), "VibeDoc"),
            (["--no-window"], OSError(errno.EADDRINUSE, "address in use"), "VibeDoc"),
            (["--remote-agent"], PermissionError(errno.EACCES, "access denied"), "Remote-SSH"),
        ):
            out, err = io.StringIO(), io.StringIO()
            with self.subTest(args=args, failure=failure):
                with mock.patch.object(sys, "argv", ["app.py", *args]), \
                        mock.patch.object(vibedoc_app, "REMOTE_AGENT_MODE", False), \
                        mock.patch.object(vibedoc_app, "ReusableHTTPServer", side_effect=failure), \
                        mock.patch.object(vibedoc_app, "launch_desktop_window") as launch, \
                        redirect_stderr(err), redirect_stdout(out), self.assertRaises(SystemExit) as exit_result:
                    vibedoc_app.main()
                self.assertEqual(exit_result.exception.code, 1)
                self.assertIn(service, err.getvalue())
                self.assertIn(str(failure), err.getvalue())
                self.assertEqual(out.getvalue(), "")
                launch.assert_not_called()


class LocalServerTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = LocalHTTP(cls.addClassCleanup).port
        cls.origin = f"http://127.0.0.1:{cls.port}"

    def request(self, method, path, body=None, headers=None):
        return request(self.port, method, path, body, headers)

    def post_json(self, path, body, **extra_headers):
        headers = {"Content-Type": "application/json", "Origin": self.origin}
        headers.update(extra_headers)
        return self.request("POST", path, body, headers)


class RequestGuardTests(LocalServerTestCase):
    def test_same_origin_requests_still_work(self):
        status, data, _ = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        status, _, _ = self.request("GET", "/api/health", headers={"Host": f"localhost:{self.port}"})
        self.assertEqual(status, 200)
        # 同源 JSON POST 能通过守卫进入路由分发（未知端点返回路由层的 404，而不是守卫的 403/415）
        status, data, _ = self.post_json("/api/__no_such_endpoint__", {})
        self.assertEqual(status, 404)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error_code"], "not_found")
        self.assertEqual(data["error"], "Unknown POST endpoint")
        # 前端与 macOS 外壳发送的 "application/json; charset=utf-8" 同样放行
        status, _, _ = self.request("POST", "/api/__no_such_endpoint__", {},
                                    {"Content-Type": "application/json; charset=utf-8"})
        self.assertEqual(status, 404)

    def test_foreign_host_is_rejected_dns_rebinding(self):
        status, data, _ = self.request("GET", "/api/health", headers={"Host": f"attacker.example:{self.port}"})
        self.assertEqual(status, 403)
        self.assertEqual(data["error_code"], "forbidden_host")
        status, data, _ = self.request("GET", "/api/document?path=README.md", headers={"Host": "127.0.0.1:1"})
        self.assertEqual(status, 403)

    def test_cross_site_post_cannot_start_agent(self):
        attack = {"path": "README.md", "preset_id": "custom", "custom_cmd": "touch /tmp/should-not-run"}
        with mock.patch.object(vibedoc_app.AGENT_RUNNER, "start_run") as start_run:
            # 1) 简单请求形式的 CSRF：text/plain + 外站 Origin
            status, data, _ = self.request("POST", "/api/lab/agent/start", attack,
                                           {"Content-Type": "text/plain", "Origin": "https://evil.example"})
            self.assertEqual(status, 403)
            self.assertEqual(data["error_code"], "forbidden_origin")
            # 2) 即便没有 Origin（如部分非浏览器客户端），text/plain 也拒绝
            status, data, _ = self.request("POST", "/api/lab/agent/start", attack, {"Content-Type": "text/plain"})
            self.assertEqual(status, 415)
            self.assertEqual(data["error_code"], "unsupported_media_type")
            # 3) Origin 为 null（沙箱 iframe / file://）
            status, _, _ = self.request("POST", "/api/lab/agent/start", attack,
                                        {"Content-Type": "application/json", "Origin": "null"})
            self.assertEqual(status, 403)
            start_run.assert_not_called()

    def test_cross_site_post_cannot_switch_workspace_or_write(self):
        before = str(vibedoc_app.get_active_workspace())
        status, _, _ = self.request("POST", "/api/workspace/open", {"path": "/"},
                                    {"Content-Type": "application/json", "Origin": "https://evil.example"})
        self.assertEqual(status, 403)
        self.assertEqual(str(vibedoc_app.get_active_workspace()), before)
        status, _, _ = self.request("POST", "/api/document/save", {"path": "pwned.txt", "content": "x"},
                                    {"Content-Type": "text/plain"})
        self.assertEqual(status, 415)
        self.assertFalse((vibedoc_app.get_active_workspace() / "pwned.txt").exists())


class OpenExternalTests(LocalServerTestCase):
    def test_only_web_and_mail_links_are_opened(self):
        with mock.patch.object(vibedoc_app, "open_external_url") as opener:
            for bad in ("/System/Applications/Calculator.app", "file:///etc/passwd", "\\\\host\\share\\x.exe",
                        "C:\\Windows\\System32\\calc.exe", "javascript:alert(1)", "vscode://file/x", "-a"):
                status, data, _ = self.post_json("/api/open_external", {"url": bad})
                self.assertEqual(status, 400, bad)
                self.assertEqual(data["error_code"], "unsupported_url_scheme", bad)
            opener.assert_not_called()

            status, data, _ = self.post_json("/api/open_external", {"url": "https://github.com/Qinzi27/VibeDoc"})
            self.assertEqual(status, 200)
            opener.assert_called_once_with("https://github.com/Qinzi27/VibeDoc")

    def test_is_safe_external_url(self):
        ok = ["https://example.com", "http://example.com/a?b=c#d", "mailto:someone@example.com", "HTTPS://EXAMPLE.COM"]
        bad = ["", " https://example.com", "https://", "http:///path", "file:///tmp/x", "/Applications/X.app",
               "ftp://example.com", "mailto:", "https://example.com/\nx", "\\\\server\\share", "data:text/html,x", None]
        for url in ok:
            self.assertTrue(platform_utils.is_safe_external_url(url), url)
        for url in bad:
            self.assertFalse(platform_utils.is_safe_external_url(url), url)
        with self.assertRaises(ValueError):
            platform_utils.open_external_url("file:///etc/passwd")


class StaticUiPathTests(LocalServerTestCase):
    def test_ui_assets_are_served(self):
        status, _, raw = self.request("GET", "/ui/main.js")
        self.assertEqual(status, 200)
        self.assertTrue(raw)

    def test_paths_outside_ui_are_not_served(self):
        for path in ("/ui/../app.py", "/ui/../VERSION", "/ui/../core/parser.py", "/ui/../../etc/passwd", "/ui/"):
            status, _, raw = self.request("GET", path)
            self.assertEqual(status, 404, path)
            self.assertNotIn(b"import", raw, path)


class ErrorHandlingAndHardeningTests(LocalServerTestCase):
    def test_invalid_integer_fields_return_400_with_error_code(self):
        cases = [
            ("/api/lab/agent/start", {"path": "README.md", "timeout_sec": "abc"}),
            ("/api/lab/agent/start", {"path": "README.md", "timeout_sec": True}),
            ("/api/lab/agent/start", {"path": "README.md", "timeout_sec": 0}),
            ("/api/lab/multifile/suggest", {"seed_path": "README.md", "limit": "not-an-int"}),
            ("/api/lab/multifile/suggest", {"seed_path": "README.md", "limit": 999}),
            ("/api/lab/watch/revert", {"path": "README.md", "step_num": "bad"}),
            ("/api/lab/watch/revert", {"path": "README.md", "step_num": -1}),
        ]
        for path, body in cases:
            with self.subTest(path=path, body=body):
                status, data, _ = self.post_json(path, body)
                self.assertEqual(status, 400)
                self.assertIsInstance(data, dict)
                self.assertFalse(data["ok"])
                self.assertEqual(data["error_code"], "invalid_request")

    def test_unhandled_route_exception_returns_500_json_instead_of_dropping_connection(self):
        errors = io.StringIO()
        with redirect_stderr(errors), \
                mock.patch.object(vibedoc_app, "get_workspace_payload", side_effect=RuntimeError("synthetic boom")):
            status, data, _ = self.request("GET", "/api/workspace")
        self.assertIn("synthetic boom", errors.getvalue())
        self.assertEqual(status, 500)
        self.assertIsInstance(data, dict)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error_code"], "internal_error")

    def test_payload_size_limit_returns_413(self):
        with mock.patch.object(vibedoc_app, "MAX_JSON_BODY_BYTES", 32):
            status, data, _ = self.post_json("/api/open_external", {"url": "https://example.com/" + "a" * 80})
        self.assertEqual(status, 413)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error_code"], "payload_too_large")

    def test_unified_json_error_responses_for_asset_document_and_not_found(self):
        st, data, _ = self.request("GET", "/api/asset")
        self.assertEqual(st, 400)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error_code"], "missing_asset_path")

        st, data, _ = self.request("GET", "/api/asset?path=__definitely_missing__.png")
        self.assertEqual(st, 404)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error_code"], "asset_not_found")

        st, data, _ = self.request("GET", "/api/document?path=__definitely_missing__.md")
        self.assertEqual(st, 404)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error_code"], "file_not_found")

        st, data, _ = self.request("GET", "/api/__no_such_get_route__")
        self.assertEqual(st, 404)
        self.assertFalse(data["ok"])
        self.assertEqual(data["error_code"], "not_found")

    def test_document_save_default_disallows_accidental_create(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory(prefix="vibedoc-save-guard-") as tmp:
            ws = Path(tmp).resolve()
            with mock.patch.object(vibedoc_app, "get_active_workspace", return_value=ws):
                st, data, _ = self.post_json("/api/document/save", {"path": "ghost.txt", "content": "hi"})
                self.assertEqual(st, 404)
                self.assertFalse(data["ok"])
                self.assertFalse((ws / "ghost.txt").exists())

                st2, data2, _ = self.post_json(
                    "/api/document/save",
                    {"path": "created.txt", "content": "hello", "allow_create": True, "expected_workspace": str(ws)},
                )
                self.assertEqual(st2, 200)
                self.assertTrue(data2["ok"])
                self.assertEqual((ws / "created.txt").read_text(encoding="utf-8"), "hello")


class ReviewSourceAndActorHonestyTests(LocalServerTestCase):
    def test_http_proposal_cannot_forge_human_source_and_records_local_api_actor(self):
        import shutil
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory(prefix="vibedoc-review-honest-") as tmp:
            ws = Path(tmp).resolve()
            src_dir = Path(__file__).resolve().parent.parent / "examples" / "review_showcase"
            dst_dir = ws / "examples" / "review_showcase"
            shutil.copytree(src_dir, dst_dir)

            with mock.patch.object(vibedoc_app, "get_active_workspace", return_value=ws):
                py_path = "examples/review_showcase/billing_service.py"
                orig = (ws / py_path).read_text(encoding="utf-8")
                cand = orig.replace("return round(subtotal * 0.15, 2)", "return round(subtotal * 0.18, 2)")

                # 1. HTTP 自报 source_kind="human" 绝不可信，必须记录为 external_unknown + verified_by_host=False
                st, created, _ = self.post_json(
                    "/api/review/proposals",
                    {"target_path": py_path, "candidate_text": cand, "source_kind": "human"},
                )
                self.assertEqual(st, 200)
                self.assertEqual(created["proposal"]["source_kind"], "external_unknown")
                self.assertFalse(created["proposal"]["verified_by_host"])
                pid = created["proposal"]["proposal_id"]

                # 2. HTTP 不能伪造 source_kind="rule" 的确定性观察
                st_obs, obs_err, _ = self.post_json(
                    "/api/review/proposals/observation",
                    {"proposal_id": pid, "source_kind": "rule", "interpretation": "forged rule"},
                )
                self.assertEqual(st_obs, 400)
                self.assertEqual(obs_err["error_code"], "forbidden_observation_source")

                # 3. 经 HTTP 批准、应用、创建与撤销授权，操作主体均如实记录为 local_api（不再伪标为 human_ui）
                st_dec, dec_out, _ = self.post_json(
                    "/api/review/proposals/decision",
                    {"proposal_id": pid, "decision": "approved", "reason": "local test"},
                )
                self.assertEqual(st_dec, 200)
                self.assertEqual(dec_out["decision"]["actor_kind"], "local_api")

                st_app, app_out, _ = self.post_json(
                    "/api/review/proposals/apply",
                    {"proposal_id": pid, "idempotency_key": "honest-apply-1"},
                )
                self.assertEqual(st_app, 200)
                self.assertEqual(app_out["receipt"]["actor_kind"], "local_api")

                st_auth, auth_out, _ = self.post_json(
                    "/api/review/authorizations",
                    {"title": "test auth", "operation": "observe_only", "allowed_paths": [py_path]},
                )
                self.assertEqual(st_auth, 200)
                aid = auth_out["authorization"]["auth_id"]
                st_rev, _rev_out, _ = self.post_json("/api/review/authorizations/revoke", {"auth_id": aid})
                self.assertEqual(st_rev, 200)

                st_hist, hist, _ = self.request("GET", "/api/review/history")
                self.assertEqual(st_hist, 200)
                auth_events = [e for e in hist["events"] if e["event_type"] in ("authorization_granted", "authorization_revoked")]
                self.assertEqual(len(auth_events), 2)
                self.assertTrue(all(e["actor_kind"] == "local_api" for e in auth_events))
                self.assertTrue(all(e["source_kind"] == "local_api" for e in auth_events))

                # 4. 服务端内置夹具端点 /api/review/fixtures 由宿主直接生成，标记为 demo_simulator + verified_by_host=True
                st_fix, fix_out, _ = self.post_json("/api/review/fixtures", {"kind": "py_violation"})
                self.assertEqual(st_fix, 200)
                self.assertEqual(fix_out["proposal"]["source_kind"], "demo_simulator")
                self.assertTrue(fix_out["proposal"]["verified_by_host"])
                self.assertTrue(fix_out["proposal"]["is_demo"])


if __name__ == "__main__":
    unittest.main()
