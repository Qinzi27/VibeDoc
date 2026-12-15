# -*- coding: utf-8 -*-
"""
VibeDoc 软件内自动更新与后台自动下载引擎单元测试 (tests/test_updater.py)

覆盖：
1. SemVer 解析与预发布/正式版大小比较
2. macOS (arm64/x64) 与 Windows (x64) 发行资产精准匹配与 SHA256SUMS.txt 解析
3. URL 白名单与跳转劫持防护
4. 自动检查 / 自动下载开关持久化与状态切换联动
5. 端到端 Mock 下载流：
   - auto_download=True 时自动下载并完成 SHA-256 校验
   - auto_download=False 时仅通知，不自动下载；开启开关后自动补下
   - SHA-256 篡改拒绝并清理 .part 临时文件
   - 下载中途取消恢复为 available 并清理 .part
   - 无正式 Release (404) 优雅回退为 up_to_date
6. 安装包路径越界防护与打包清单完整性校验
"""

from __future__ import annotations

import hashlib
import io
import json
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import core.updater as updater


ROOT_DIR = Path(__file__).resolve().parent.parent


class _FakeHTTPResponse:
    """模拟 urllib.request.urlopen 返回的流式响应对象（无需真实网络或端口监听）。"""

    def __init__(self, body: bytes, headers: dict | None = None, chunk_delay: float = 0.0):
        self._buf = io.BytesIO(body)
        self.headers = headers or {"Content-Length": str(len(body))}
        self._chunk_delay = chunk_delay

    def read(self, size: int = -1) -> bytes:
        if self._chunk_delay > 0:
            time.sleep(self._chunk_delay)
        return self._buf.read(size)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class _FakeOpener:
    def __init__(self, routes: dict[str, object]):
        self._routes = routes

    def open(self, req, timeout=15):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if url not in self._routes:
            raise urllib.error.HTTPError(url, 404, "Not Found", hdrs=None, fp=None)
        handler = self._routes[url]
        if callable(handler):
            return handler(req, timeout)
        if isinstance(handler, Exception):
            raise handler
        if isinstance(handler, bytes):
            return _FakeHTTPResponse(handler)
        return handler


class TestUpdaterCore(unittest.TestCase):
    def test_semver_parsing_and_comparison(self):
        self.assertTrue(updater.is_newer_version("0.7.0", "0.6.0"))
        self.assertTrue(updater.is_newer_version("v0.7.0", "0.6.9"))
        self.assertTrue(updater.is_newer_version("1.0.0", "0.99.99"))
        self.assertFalse(updater.is_newer_version("0.6.0", "0.6.0"))
        self.assertFalse(updater.is_newer_version("0.5.9", "0.6.0"))
        # 正式版高于同版本号预发布版
        self.assertTrue(updater.is_newer_version("0.7.0", "0.7.0-rc.1"))
        self.assertFalse(updater.is_newer_version("0.7.0-rc.1", "0.7.0"))
        self.assertTrue(updater.is_newer_version("0.7.0-rc.2", "0.7.0-rc.1"))
        self.assertTrue(updater.is_newer_version("0.7.0-rc.1", "0.6.0"))
        self.assertTrue(updater.is_newer_version("v0.9.0-preview.10", "0.9.0-preview.2"))
        self.assertTrue(updater.is_newer_version("v0.9.0", "0.9.0-preview.2"))
        self.assertFalse(updater.is_newer_version("v0.9.0-preview.2", "0.9.0"))

    def test_preview_tag_requires_opt_in_even_without_feed_flag(self):
        preview = {"tag_name": "v0.9.0-preview.2", "prerelease": False}
        stable = {"tag_name": "v0.8.0+build-1"}
        with tempfile.TemporaryDirectory() as tmp:
            mgr = updater.UpdateManager("0.9.0-preview.1", data_dir=Path(tmp))
            for feed in (preview, [preview, stable]):
                with mock.patch.object(mgr, "_http_get_bytes", return_value=json.dumps(feed).encode()):
                    status = mgr.check_for_updates(force=True)
                self.assertFalse(status["has_update"])
                self.assertEqual(status["status"], "up_to_date")
                self.assertEqual(status["latest_version"], "" if feed is preview else "0.8.0+build-1")
            mgr.update_settings({"include_prerelease": True})
            with mock.patch.object(mgr, "_http_get_bytes", return_value=json.dumps([stable, preview]).encode()):
                status = mgr.check_for_updates(force=True)
            self.assertEqual(status["latest_version"], "0.9.0-preview.2")
            self.assertTrue(status["release"]["prerelease"])
            self.assertTrue(status["has_update"])
            disabled = mgr.update_settings({"include_prerelease": False})
            self.assertEqual(disabled["status"], "idle")
            self.assertFalse(disabled["has_update"])
            self.assertIsNone(disabled["release"])

    def test_opt_out_during_check_does_not_offer_a_stale_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = updater.UpdateManager("0.9.0-preview.1", data_dir=Path(tmp))
            mgr.update_settings({"include_prerelease": True})

            def finish_check(*args, **kwargs):
                mgr.update_settings({"include_prerelease": False})
                return b'[{"tag_name":"v0.9.0-preview.2","prerelease":true}]'

            with mock.patch.object(mgr, "_http_get_bytes", side_effect=finish_check):
                status = mgr.check_for_updates(force=True)
            self.assertEqual(status["status"], "idle")
            self.assertFalse(status["has_update"])
            self.assertIsNone(status["release"])

    def test_empty_feed_forgets_previous_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = updater.UpdateManager("0.9.0-preview.2", data_dir=Path(tmp))
            with mock.patch.object(mgr, "_http_get_bytes", side_effect=[b'{"tag_name":"v0.9.0"}', b'[]']):
                self.assertTrue(mgr.check_for_updates(force=True)["has_update"])
                status = mgr.check_for_updates(force=True)
            self.assertEqual(status["status"], "up_to_date")
            self.assertFalse(status["has_update"])
            self.assertEqual(status["latest_version"], "")

    def test_asset_selection_across_platforms(self):
        assets = [
            {"name": "VibeDoc-0.7.0-macOS-arm64.dmg", "size": 50000, "browser_download_url": "https://github.com/Qinzi27/VibeDoc/releases/download/v0.7.0/VibeDoc-0.7.0-macOS-arm64.dmg"},
            {"name": "VibeDoc-0.7.0-macOS-arm64.zip", "size": 49000, "browser_download_url": "https://github.com/Qinzi27/VibeDoc/releases/download/v0.7.0/VibeDoc-0.7.0-macOS-arm64.zip"},
            {"name": "VibeDoc-0.7.0-macOS-x64.dmg", "size": 51000, "browser_download_url": "https://github.com/Qinzi27/VibeDoc/releases/download/v0.7.0/VibeDoc-0.7.0-macOS-x64.dmg"},
            {"name": "VibeDoc-0.7.0-Windows-x64-setup.exe", "size": 52000, "browser_download_url": "https://github.com/Qinzi27/VibeDoc/releases/download/v0.7.0/VibeDoc-0.7.0-Windows-x64-setup.exe"},
            {"name": "VibeDoc-0.7.0-Windows-x64-portable.zip", "size": 53000, "browser_download_url": "https://github.com/Qinzi27/VibeDoc/releases/download/v0.7.0/VibeDoc-0.7.0-Windows-x64-portable.zip"},
            {"name": "SHA256SUMS.txt", "size": 512, "browser_download_url": "https://github.com/Qinzi27/VibeDoc/releases/download/v0.7.0/SHA256SUMS.txt"},
        ]

        mac_arm = updater.detect_platform_info("darwin", "arm64")
        a1, c1 = updater.select_release_asset(assets, mac_arm)
        self.assertIsNotNone(a1)
        self.assertEqual(a1["name"], "VibeDoc-0.7.0-macOS-arm64.dmg")
        self.assertIsNotNone(c1)
        self.assertEqual(c1["name"], "SHA256SUMS.txt")

        mac_x64 = updater.detect_platform_info("darwin", "x86_64")
        a2, _ = updater.select_release_asset(assets, mac_x64)
        self.assertEqual(a2["name"], "VibeDoc-0.7.0-macOS-x64.dmg")

        win_x64 = updater.detect_platform_info("win32", "AMD64")
        a3, _ = updater.select_release_asset(assets, win_x64)
        self.assertEqual(a3["name"], "VibeDoc-0.7.0-Windows-x64-setup.exe")

        # 仅有便携 zip 时也能正确回退
        win_only_zip = [x for x in assets if not x["name"].endswith(".exe")]
        a4, _ = updater.select_release_asset(win_only_zip, win_x64)
        self.assertEqual(a4["name"], "VibeDoc-0.7.0-Windows-x64-portable.zip")

    def test_url_allowlist_security(self):
        self.assertTrue(updater.is_allowed_update_url("https://api.github.com/repos/Qinzi27/VibeDoc/releases/latest"))
        self.assertTrue(updater.is_allowed_update_url("https://objects.githubusercontent.com/github-production-release-asset/123"))
        self.assertTrue(updater.is_allowed_update_url("https://github.com/Qinzi27/VibeDoc/releases/download/v0.7.0/app.dmg"))

        self.assertFalse(updater.is_allowed_update_url("http://github.com/Qinzi27/VibeDoc/releases/latest"))
        self.assertFalse(updater.is_allowed_update_url("https://evil.example.com/VibeDoc.dmg"))
        self.assertFalse(updater.is_allowed_update_url("file:///etc/passwd"))
        self.assertFalse(updater.is_allowed_update_url("http://127.0.0.1:9999/release.json"))
        self.assertTrue(
            updater.is_allowed_update_url(
                "http://127.0.0.1:9999/release.json",
                allowed_loopback_origin="http://127.0.0.1:9999",
            )
        )
        self.assertFalse(
            updater.is_allowed_update_url(
                "http://127.0.0.1:8888/release.json",
                allowed_loopback_origin="http://127.0.0.1:9999",
            )
        )

    def test_settings_persistence_and_toggles(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            mgr1 = updater.UpdateManager("0.6.0", data_dir=data_dir)
            st = mgr1.get_status()
            self.assertTrue(st["settings"]["auto_check"])
            self.assertTrue(st["settings"]["auto_download"])
            self.assertFalse(st["settings"]["include_prerelease"])

            mgr1.update_settings({
                "auto_check": False,
                "auto_download": False,
                "include_prerelease": True,
                "check_interval_hours": 12,
                "skipped_version": "v0.7.0",
            })

            # 重新实例化后必须读取同一份持久化开关
            mgr2 = updater.UpdateManager("0.6.0", data_dir=data_dir)
            st2 = mgr2.get_status()
            self.assertFalse(st2["settings"]["auto_check"])
            self.assertFalse(st2["settings"]["auto_download"])
            self.assertTrue(st2["settings"]["include_prerelease"])
            self.assertEqual(st2["settings"]["check_interval_hours"], 12)
            self.assertEqual(st2["settings"]["skipped_version"], "0.7.0")

    def _build_mock_release(self, payload: bytes, sha_override: str | None = None):
        asset_name = "VibeDoc-0.7.0-macOS-arm64.dmg"
        asset_url = f"https://github.com/Qinzi27/VibeDoc/releases/download/v0.7.0/{asset_name}"
        sum_url = "https://github.com/Qinzi27/VibeDoc/releases/download/v0.7.0/SHA256SUMS.txt"
        actual_sha = hashlib.sha256(payload).hexdigest()
        sum_body = f"{sha_override or actual_sha}  {asset_name}\n".encode("utf-8")
        release_json = json.dumps({
            "tag_name": "v0.7.0",
            "name": "VibeDoc v0.7.0",
            "body": "- Improved UI\n- Auto-update support",
            "published_at": "2026-12-01T10:00:00Z",
            "prerelease": False,
            "draft": False,
            "html_url": "https://github.com/Qinzi27/VibeDoc/releases/tag/v0.7.0",
            "assets": [
                {
                    "name": asset_name,
                    "size": len(payload),
                    "browser_download_url": asset_url,
                    "content_type": "application/x-apple-diskimage",
                },
                {
                    "name": "SHA256SUMS.txt",
                    "size": len(sum_body),
                    "browser_download_url": sum_url,
                    "content_type": "text/plain",
                },
            ],
        }).encode("utf-8")
        return {
            "feed_url": "https://api.github.com/repos/Qinzi27/VibeDoc/releases/latest",
            "asset_url": asset_url,
            "sum_url": sum_url,
            "release_json": release_json,
            "sum_body": sum_body,
            "actual_sha": actual_sha,
        }

    def test_auto_download_enabled_downloads_and_verifies_sha256(self):
        payload = b"VIBEDOC_FAKE_DMG_IMAGE_" * 1024
        fx = self._build_mock_release(payload)
        routes = {
            fx["feed_url"]: lambda req, timeout: _FakeHTTPResponse(fx["release_json"]),
            fx["sum_url"]: lambda req, timeout: _FakeHTTPResponse(fx["sum_body"]),
            fx["asset_url"]: lambda req, timeout: _FakeHTTPResponse(payload),
        }

        with tempfile.TemporaryDirectory() as tmp:
            mgr = updater.UpdateManager(
                "0.6.0",
                data_dir=Path(tmp),
                platform_info=updater.detect_platform_info("darwin", "arm64"),
            )
            with mock.patch.object(mgr, "_build_opener", return_value=_FakeOpener(routes)):
                mgr.check_for_updates(force=True, async_mode=False, trigger_auto_download=True)
                mgr.wait_for_background_tasks(timeout=5.0)

            st = mgr.get_status()
            self.assertEqual(st["status"], "downloaded")
            self.assertTrue(st["has_update"])
            self.assertEqual(st["latest_version"], "0.7.0")
            self.assertTrue(st["download"]["sha256_verified"])
            self.assertEqual(st["download"]["sha256_actual"], fx["actual_sha"])
            dl_path = Path(st["download"]["path"])
            self.assertTrue(dl_path.is_file())
            self.assertEqual(dl_path.read_bytes(), payload)

            # 测试打开安装包路径校验与回调
            launched = []
            res_open = mgr.open_downloaded_installer(
                reveal_only=False,
                launcher=lambda p, rev: launched.append((p, rev)),
            )
            self.assertTrue(res_open["ok"])
            self.assertEqual(launched, [(dl_path.resolve(), False)])

            res_reveal = mgr.open_downloaded_installer(
                reveal_only=True,
                launcher=lambda p, rev: launched.append((p, rev)),
            )
            self.assertTrue(res_reveal["ok"])
            self.assertEqual(launched[-1], (dl_path.resolve(), True))

    def test_auto_download_toggle_off_blocks_download_until_switched_on(self):
        payload = b"VIBEDOC_TOGGLE_TEST_" * 512
        fx = self._build_mock_release(payload)
        download_calls = []

        def _asset_handler(req, timeout):
            download_calls.append(1)
            return _FakeHTTPResponse(payload)

        routes = {
            fx["feed_url"]: lambda req, timeout: _FakeHTTPResponse(fx["release_json"]),
            fx["sum_url"]: lambda req, timeout: _FakeHTTPResponse(fx["sum_body"]),
            fx["asset_url"]: _asset_handler,
        }

        with tempfile.TemporaryDirectory() as tmp:
            mgr = updater.UpdateManager(
                "0.6.0",
                data_dir=Path(tmp),
                platform_info=updater.detect_platform_info("darwin", "arm64"),
            )
            mgr.update_settings({"auto_download": False})

            with mock.patch.object(mgr, "_build_opener", return_value=_FakeOpener(routes)):
                mgr.check_for_updates(force=True, async_mode=False, trigger_auto_download=True)
                mgr.wait_for_background_tasks(timeout=3.0)

                st = mgr.get_status()
                self.assertEqual(st["status"], "available")
                self.assertEqual(len(download_calls), 0)
                self.assertEqual(st["download"]["path"], "")

                # 将“自动下载更新”开关切回开启，应自动触发后台下载
                mgr.update_settings({"auto_download": True})
                mgr.wait_for_background_tasks(timeout=5.0)

            st2 = mgr.get_status()
            self.assertEqual(st2["status"], "downloaded")
            self.assertEqual(len(download_calls), 1)
            self.assertTrue(st2["download"]["sha256_verified"])

    def test_sha256_mismatch_fails_closed_and_deletes_part(self):
        payload = b"CORRUPTED_BINARY_DATA" * 128
        fx = self._build_mock_release(payload, sha_override="0" * 64)
        routes = {
            fx["feed_url"]: lambda req, timeout: _FakeHTTPResponse(fx["release_json"]),
            fx["sum_url"]: lambda req, timeout: _FakeHTTPResponse(fx["sum_body"]),
            fx["asset_url"]: lambda req, timeout: _FakeHTTPResponse(payload),
        }

        with tempfile.TemporaryDirectory() as tmp:
            mgr = updater.UpdateManager(
                "0.6.0",
                data_dir=Path(tmp),
                platform_info=updater.detect_platform_info("darwin", "arm64"),
            )
            with mock.patch.object(mgr, "_build_opener", return_value=_FakeOpener(routes)):
                mgr.check_for_updates(force=True, async_mode=False, trigger_auto_download=True)
                mgr.wait_for_background_tasks(timeout=5.0)

            st = mgr.get_status()
            self.assertEqual(st["status"], "error")
            self.assertIn("SHA-256", st["error"])
            self.assertEqual(st["download"]["path"], "")
            ver_dir = Path(tmp) / "updates" / "0.7.0"
            if ver_dir.exists():
                self.assertEqual(list(ver_dir.iterdir()), [])

    def test_cancel_download_restores_available_and_removes_part(self):
        # 5 chunks x 64KB, slow delay so we can cancel mid-flight deterministically
        payload = b"X" * (64 * 1024 * 6)
        fx = self._build_mock_release(payload)
        started_evt = threading.Event()

        def _slow_asset(req, timeout):
            started_evt.set()
            return _FakeHTTPResponse(payload, chunk_delay=0.06)

        routes = {
            fx["feed_url"]: lambda req, timeout: _FakeHTTPResponse(fx["release_json"]),
            fx["sum_url"]: lambda req, timeout: _FakeHTTPResponse(fx["sum_body"]),
            fx["asset_url"]: _slow_asset,
        }

        with tempfile.TemporaryDirectory() as tmp:
            mgr = updater.UpdateManager(
                "0.6.0",
                data_dir=Path(tmp),
                platform_info=updater.detect_platform_info("darwin", "arm64"),
            )
            with mock.patch.object(mgr, "_build_opener", return_value=_FakeOpener(routes)):
                mgr.check_for_updates(force=True, async_mode=False, trigger_auto_download=True)
                self.assertTrue(started_evt.wait(timeout=3.0))
                st_cancel = mgr.cancel_download()

            self.assertEqual(st_cancel["status"], "available")
            self.assertEqual(st_cancel["download"]["path"], "")
            ver_dir = Path(tmp) / "updates" / "0.7.0"
            if ver_dir.exists():
                self.assertEqual(list(ver_dir.iterdir()), [])

    def test_no_releases_yet_404_is_graceful(self):
        feed_url = "https://api.github.com/repos/Qinzi27/VibeDoc/releases/latest"
        routes = {
            feed_url: urllib.error.HTTPError(feed_url, 404, "Not Found", hdrs=None, fp=None),
        }
        with tempfile.TemporaryDirectory() as tmp:
            mgr = updater.UpdateManager("0.6.0", data_dir=Path(tmp))
            with mock.patch.object(mgr, "_build_opener", return_value=_FakeOpener(routes)):
                st = mgr.check_for_updates(force=True, async_mode=False)
            self.assertEqual(st["status"], "up_to_date")
            self.assertTrue(st["no_releases_yet"])
            self.assertEqual(st["error"], "")

    def test_offline_silent_check_stays_idle_and_manual_check_shows_friendly_error(self):
        feed_url = "https://api.github.com/repos/Qinzi27/VibeDoc/releases/latest"
        routes = {
            feed_url: urllib.error.URLError("nodename nor servname provided, or not known"),
        }
        with tempfile.TemporaryDirectory() as tmp:
            mgr = updater.UpdateManager("0.6.0", data_dir=Path(tmp))
            with mock.patch.object(mgr, "_build_opener", return_value=_FakeOpener(routes)):
                st_bg = mgr.check_for_updates(force=False, async_mode=False)
                self.assertEqual(st_bg["status"], "idle")
                self.assertEqual(st_bg["error"], "")

                st_manual = mgr.check_for_updates(force=True, async_mode=False)
                self.assertEqual(st_manual["status"], "error")
                self.assertIn("无法连接 GitHub Releases", st_manual["error"])

    def test_open_installer_blocks_path_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "appdata"
            outside_file = Path(tmp) / "outside.dmg"
            outside_file.write_bytes(b"outside")
            mgr = updater.UpdateManager("0.6.0", data_dir=data_dir)
            mgr._downloaded_path = str(outside_file)
            res = mgr.open_downloaded_installer(launcher=lambda p, r: None)
            self.assertFalse(res["ok"])
            self.assertIn("拒绝打开", res["error"])

    def test_packaging_manifest_contains_updater_and_command_palette(self):
        manifest = (ROOT_DIR / "packaging" / "app-files.txt").read_text(encoding="utf-8").splitlines()
        manifest_set = {line.strip() for line in manifest if line.strip() and not line.strip().startswith("#")}
        for required in ("core/updater.py", "ui/updater.js", "ui/command-palette.js", "ui/settings-menu.js", "ui/desktop-ux.js"):
            self.assertIn(required, manifest_set)
            self.assertTrue((ROOT_DIR / required).is_file(), f"Missing file: {required}")


class TestUpdaterHttpApi(unittest.TestCase):
    def _invoke(self, method: str, path: str, body: dict | None = None):
        import app as vibedoc_app

        raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
        handler = vibedoc_app.VibeDocRequestHandler.__new__(vibedoc_app.VibeDocRequestHandler)
        handler.path = path
        handler.command = method
        handler.request_version = "HTTP/1.1"
        handler.headers = {"Content-Length": str(len(raw_body))} if method == "POST" else {}
        handler.rfile = io.BytesIO(raw_body)
        handler.wfile = io.BytesIO()
        status_holder = {"code": 200}
        headers_holder = {}

        handler.send_response = lambda code, message=None: status_holder.__setitem__("code", code)
        handler.send_header = lambda k, v: headers_holder.__setitem__(k.lower(), v)
        handler.end_headers = lambda: None
        handler.send_error = lambda code, message=None: status_holder.__setitem__("code", code)

        if method == "GET":
            handler.do_GET()
        else:
            handler.do_POST()
        return status_holder["code"], headers_holder, handler.wfile.getvalue()

    def test_update_http_endpoints_and_static_assets(self):
        import app as vibedoc_app

        with tempfile.TemporaryDirectory() as tmp:
            mgr = updater.UpdateManager(
                "0.6.0",
                data_dir=Path(tmp),
                platform_info=updater.detect_platform_info("darwin", "arm64"),
            )
            with mock.patch.object(vibedoc_app, "UPDATE_MANAGER", mgr):
                # 1. GET /api/update/status
                code, _, raw = self._invoke("GET", "/api/update/status")
                self.assertEqual(code, 200)
                st = json.loads(raw.decode("utf-8"))
                self.assertTrue(st["ok"])
                self.assertEqual(st["current_version"], "0.6.0")
                self.assertTrue(st["settings"]["auto_download"])

                # 2. POST /api/update/settings — 关闭自动下载开关
                code2, _, raw2 = self._invoke("POST", "/api/update/settings", {"auto_download": False, "auto_check": False})
                self.assertEqual(code2, 200)
                st2 = json.loads(raw2.decode("utf-8"))
                self.assertFalse(st2["settings"]["auto_download"])
                self.assertFalse(st2["settings"]["auto_check"])

                # 3. POST /api/update/check (force=False with auto_check=False -> skipped cleanly)
                code3, _, raw3 = self._invoke("POST", "/api/update/check", {"force": False})
                self.assertEqual(code3, 200)
                st3 = json.loads(raw3.decode("utf-8"))
                self.assertEqual(st3.get("skipped_reason"), "auto_check_disabled")

                # 4. POST /api/update/open without downloaded file -> 400
                code4, _, raw4 = self._invoke("POST", "/api/update/open", {"reveal": False})
                self.assertEqual(code4, 400)
                self.assertFalse(json.loads(raw4.decode("utf-8"))["ok"])

                # 5. Static frontend scripts served with application/javascript
                for asset in ("/ui/updater.js", "/ui/command-palette.js"):
                    c_js, h_js, body_js = self._invoke("GET", asset)
                    self.assertEqual(c_js, 200)
                    self.assertIn("javascript", h_js.get("content-type", ""))
                    self.assertGreater(len(body_js), 100)


if __name__ == "__main__":
    unittest.main()
