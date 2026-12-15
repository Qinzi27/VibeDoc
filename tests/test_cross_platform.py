# -*- coding: utf-8 -*-
"""
VibeDoc 跨平台兼容与双端桌面打包验收测试套件 (macOS & Windows)。
"""

from __future__ import annotations

import io
import json
import os
import plistlib
import re
import struct
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import app as vibedoc_app
import core.agent_runner as agent_runner
import core.platform_utils as platform_utils

ROOT_DIR = Path(__file__).resolve().parent.parent


class CrossPlatformRuntimeTests(unittest.TestCase):
    def test_version_consistency_across_manifests(self):
        version = (ROOT_DIR / "VERSION").read_text(encoding="utf-8").strip()
        self.assertRegex(version, r"^\d+\.\d+\.\d+(?:-preview\.[1-9]\d*)?$")
        numeric = version.split("-", 1)[0]
        self.assertEqual(platform_utils.DEFAULT_VERSION, version)
        self.assertEqual(vibedoc_app.APP_VERSION, version)

        plist_path = ROOT_DIR / "VibeDoc.app" / "Contents" / "Info.plist"
        with plist_path.open("rb") as fh:
            plist_data = plistlib.load(fh)
        # Finder and Windows assembly identities use numeric versions. The
        # updater needs the full prerelease suffix to recognize the stable build.
        self.assertEqual(plist_data["CFBundleShortVersionString"], numeric)
        self.assertEqual(plist_data["VibeDocVersion"], version)
        self.assertTrue(plist_data["NSAppTransportSecurity"]["NSAllowsLocalNetworking"])

        csproj_tree = ET.parse(ROOT_DIR / "windows" / "VibeDocLauncher" / "VibeDocLauncher.csproj")
        csproj_ver = csproj_tree.findtext(".//Version")
        self.assertEqual(csproj_ver, version)
        self.assertEqual(csproj_tree.findtext(".//AssemblyVersion"), numeric + ".0")
        self.assertEqual(csproj_tree.findtext(".//FileVersion"), numeric + ".0")

        manifest_tree = ET.parse(ROOT_DIR / "windows" / "VibeDocLauncher" / "app.manifest")
        identity = manifest_tree.find(".//{*}assemblyIdentity")
        self.assertIsNotNone(identity)
        self.assertEqual(identity.get("version"), numeric + ".0")

    def test_is_path_within_prevents_sibling_prefix_escape(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-path-") as tmp:
            root = Path(tmp).resolve()
            ws = root / "workspace"
            sibling = root / "workspace2"
            ws.mkdir()
            sibling.mkdir()
            inside = ws / "sub" / "demo.py"
            inside.parent.mkdir()
            inside.write_text("print(1)\n", encoding="utf-8")
            outside = sibling / "secret.py"
            outside.write_text("print(2)\n", encoding="utf-8")

            self.assertTrue(platform_utils.is_path_within(ws, ws))
            self.assertTrue(platform_utils.is_path_within(inside, ws))
            self.assertFalse(platform_utils.is_path_within(outside, ws))
            self.assertFalse(platform_utils.is_path_within(ws / ".." / "workspace2" / "secret.py", ws))

    def test_packaged_mode_bootstraps_writable_workspace_without_overwriting_edits(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-pkg-") as tmp:
            data_dir = Path(tmp) / "user_data"
            env_patch = {
                "VIBEDOC_PACKAGED": "1",
                "VIBEDOC_DATA_DIR": str(data_dir),
            }
            with mock.patch.dict(os.environ, env_patch, clear=False):
                self.assertTrue(platform_utils.is_packaged_runtime())
                state_file = platform_utils.get_state_file_path()
                self.assertTrue(platform_utils.is_path_within(state_file, data_dir))

                ws_dir = platform_utils.ensure_default_workspace(ROOT_DIR)
                self.assertEqual(ws_dir, (data_dir / "workspace").resolve())
                self.assertTrue((ws_dir / "examples").is_dir())
                self.assertTrue((ws_dir / "README.md").is_file())

                # Simulate user editing a bundled example and ensure subsequent launch preserves it
                marker = ws_dir / "examples" / "user_note.txt"
                marker.write_text("kept across restart", encoding="utf-8")
                ws_dir_second = platform_utils.ensure_default_workspace(ROOT_DIR)
                self.assertEqual(ws_dir_second, ws_dir)
                self.assertEqual(marker.read_text(encoding="utf-8"), "kept across restart")

    def test_upgrade_seeds_new_example_projects_without_overwriting_user_projects(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = root / "app"
            workspace = root / "workspace"
            for location, contents in ((bundle, "bundled"), (workspace, "edited locally")):
                example = location / "examples" / "collab_showcase" / "inference_gateway.py"
                example.parent.mkdir(parents=True)
                example.write_text(contents, encoding="utf-8")
            review = bundle / "examples" / "review_showcase" / "qc_config.json"
            review.parent.mkdir()
            review.write_text("{}", encoding="utf-8")
            installed = workspace / "examples" / "review_showcase" / "qc_config.json"

            env = {"VIBEDOC_PACKAGED": "1", "VIBEDOC_WORKSPACE_DIR": str(workspace)}
            with mock.patch.dict(os.environ, env):
                platform_utils.ensure_default_workspace(bundle)
                self.assertEqual(installed.read_text(encoding="utf-8"), "{}")
                installed.write_text('{"custom": true}', encoding="utf-8")
                pbmc_config = review.parent / "pbmc3k" / "qc_config.json"
                pbmc_config.parent.mkdir()
                pbmc_config.write_text('{"dataset_id": "PBMC3K"}', encoding="utf-8")
                pbmc_metrics = pbmc_config.with_name("qc_metrics.csv")
                pbmc_metrics.write_text("cell_id,mito_pct\nc001,5\n", encoding="utf-8")
                platform_utils.ensure_default_workspace(bundle)
                installed_pbmc = installed.parent / "pbmc3k" / "qc_config.json"
                self.assertEqual(installed_pbmc.read_bytes(), pbmc_config.read_bytes())
                self.assertEqual(installed_pbmc.with_name("qc_metrics.csv").read_bytes(), pbmc_metrics.read_bytes())
                installed_pbmc.write_text('{"my": "analysis"}', encoding="utf-8")
                platform_utils.ensure_default_workspace(bundle)
            self.assertEqual(installed.read_text(encoding="utf-8"), '{"custom": true}')
            self.assertEqual(installed_pbmc.read_text(encoding="utf-8"), '{"my": "analysis"}')
            old_example = workspace / "examples" / "collab_showcase" / "inference_gateway.py"
            self.assertEqual(old_example.read_text(encoding="utf-8"), "edited locally")

    def test_upgrade_skips_nested_link_to_user_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            case = root / "app" / "examples" / "review_showcase" / "pbmc3k"
            case.mkdir(parents=True)
            (case / "qc_config.json").write_text("{}", encoding="utf-8")
            outside = root / "my_project"
            outside.mkdir()
            workspace = root / "workspace"
            examples = workspace / "examples"
            examples.mkdir(parents=True)
            try:
                (examples / "review_showcase").symlink_to(outside, target_is_directory=True)
            except OSError as err:
                self.skipTest(f"Directory symlinks unavailable: {err}")
            env = {"VIBEDOC_PACKAGED": "1", "VIBEDOC_WORKSPACE_DIR": str(workspace)}
            with mock.patch.dict(os.environ, env):
                self.assertEqual(platform_utils.ensure_default_workspace(root / "app"), workspace.resolve())
            self.assertFalse((outside / "pbmc3k").exists())

    def test_windows_env_enrichment_and_browser_detection(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-win-env-") as tmp:
            root = Path(tmp)
            npm_dir = root / "Roaming" / "npm"
            edge_exe = root / "ProgFilesX86" / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            npm_dir.mkdir(parents=True)
            edge_exe.parent.mkdir(parents=True)
            edge_exe.write_bytes(b"MZ")

            fake_env = {
                "PATH": str(root),
                "HOME": str(root),
                "USERPROFILE": str(root),
                "APPDATA": str(root / "Roaming"),
                "LOCALAPPDATA": str(root / "Local"),
                "PROGRAMFILES": str(root / "ProgFiles"),
                "PROGRAMFILES(X86)": str(root / "ProgFilesX86"),
            }
            with mock.patch.object(sys, "platform", "win32"), mock.patch.dict(os.environ, fake_env, clear=True):
                enriched = agent_runner._build_enriched_env()
                self.assertIn(str(npm_dir), enriched["PATH"].split(os.pathsep))
                self.assertEqual(enriched["PYTHONUTF8"], "1")
                self.assertEqual(enriched["PYTHONIOENCODING"], "utf-8")

                browser_cmd = platform_utils.find_desktop_browser_command("http://127.0.0.1:8765")
                self.assertIsNotNone(browser_cmd)
                self.assertEqual(browser_cmd[0], str(edge_exe))
                self.assertIn("--app=http://127.0.0.1:8765", browser_cmd)

    def test_ui_assets_in_package_and_desktop_watch_lists(self):
        html = (ROOT_DIR / "ui/index.html").read_text(encoding="utf-8")
        assets = re.findall(r'(?:src|href)="/(ui/[^"]+\.(?:js|css))"', html)
        self.assertIn("ui/map-regression.css", assets)
        self.assertLess(assets.index("ui/map-health-trend.js"), assets.index("ui/map-regressions.js"))
        self.assertLess(assets.index("ui/map-regressions.js"), assets.index("ui/map-regression-view.js"))
        self.assertLess(assets.index("ui/map-regression-view.js"), assets.index("ui/map-health-trend-view.js"))
        manifest = (ROOT_DIR / "packaging/app-files.txt").read_text(encoding="utf-8").splitlines()
        launchers = ("macos/VibeDocLauncher.m", "macos/VibeDocSwiftUI/BackendManager.swift")
        watchers = [(ROOT_DIR / path).read_text(encoding="utf-8") for path in launchers]
        for asset in assets:
            with self.subTest(asset=asset):
                self.assertTrue((ROOT_DIR / asset).is_file())
                self.assertEqual(manifest.count(asset), 1)
                for source in watchers:
                    self.assertIn(f'"{asset}"', source)

    def test_windows_ico_asset_and_packaging_files_exist(self):
        ico_path = ROOT_DIR / "windows" / "AppIcon.ico"
        self.assertTrue(ico_path.is_file())
        raw = ico_path.read_bytes()
        reserved, ico_type, count = struct.unpack("<HHH", raw[:6])
        self.assertEqual(reserved, 0)
        self.assertEqual(ico_type, 1)
        self.assertEqual(count, 7)

        for rel in (
            "packaging/build_macos.sh",
            "packaging/build_windows.ps1",
            "packaging/generate_icons.py",
            "macos/VibeDocLauncher.m",
            "macos/VibeDocSwiftUI/AppState.swift",
            "macos/VibeDocSwiftUI/BackendManager.swift",
            "macos/VibeDocSwiftUI/WebViewContainer.swift",
            "macos/VibeDocSwiftUI/SettingsView.swift",
            "macos/VibeDocSwiftUI/VibeDocApp.swift",
            "macos/BUILD.md",
            "windows/BUILD.md",
            "windows/installer.iss",
            "windows/VibeDocLauncher/MainForm.cs",
            "windows/VibeDocLauncher/FolderPicker.cs",
            "windows/VibeDocLauncher/JobObject.cs",
            "windows/VibeDocLauncher/PromptDialog.cs",
            "windows/VibeDocLauncher/Program.cs",
            ".github/workflows/build-release.yml",
        ):
            self.assertTrue((ROOT_DIR / rel).is_file(), f"Missing packaging asset: {rel}")


class CrossPlatformHttpApiTests(unittest.TestCase):
    def _invoke_get(self, path: str):
        handler = vibedoc_app.VibeDocRequestHandler.__new__(vibedoc_app.VibeDocRequestHandler)
        handler.path = path
        handler.command = "GET"
        handler.request_version = "HTTP/1.1"
        handler.headers = {}
        handler.rfile = io.BytesIO(b"")
        handler.wfile = io.BytesIO()
        status_holder = {"code": 200}
        headers_holder = {}

        def _send_response(code, message=None):
            status_holder["code"] = code

        def _send_header(key, val):
            headers_holder[key.lower()] = val

        def _end_headers():
            pass

        handler.send_response = _send_response
        handler.send_header = _send_header
        handler.end_headers = _end_headers
        handler.do_GET()
        return status_holder["code"], headers_holder, handler.wfile.getvalue()

    def test_health_endpoint_and_static_content_types(self):
        code, headers, body = self._invoke_get("/api/health")
        self.assertEqual(code, 200)
        payload = json.loads(body.decode("utf-8"))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["version"], (ROOT_DIR / "VERSION").read_text(encoding="utf-8").strip())
        self.assertEqual(payload["platform"], sys.platform)

        js_code, js_headers, _ = self._invoke_get("/ui/main.js")
        self.assertEqual(js_code, 200)
        self.assertIn("javascript", js_headers.get("content-type", ""))
        self.assertIn("charset=utf-8", js_headers.get("content-type", ""))

        png_code, png_headers, png_body = self._invoke_get("/ui/icon.png")
        self.assertEqual(png_code, 200)
        self.assertEqual(png_headers.get("content-type"), "image/png")
        self.assertTrue(png_body.startswith(b"\x89PNG\r\n\x1a\n"))


if __name__ == "__main__":
    unittest.main()
