# -*- coding: utf-8 -*-
"""
VibeDoc Remote-SSH（方案 A：远端轻代理 + SSH 隧道）与扩展 Web 语言端到端验收测试套件。
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import tarfile
import tempfile
import time
import unittest
from io import BytesIO
from pathlib import Path
from unittest import mock

import app as vibedoc_app
import core.remote_ssh as remote_ssh
from core.languages import get_language_by_filename, get_supported_extensions
from core.parser import parse_document, update_segment_in_document
from core.project import scan_workspace_files
from tests.http_transport import LocalHTTP, request
from tests.test_languages import _run_frontend_renderer_check

ROOT_DIR = Path(__file__).resolve().parent.parent


class RemoteSSHUnitTests(unittest.TestCase):
    def test_parse_ssh_config_with_include_and_wildcards(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-sshcfg-") as tmp:
            ssh_dir = Path(tmp)
            conf_d = ssh_dir / "config.d"
            conf_d.mkdir()
            (conf_d / "prod.conf").write_text(
                "\n".join([
                    "# Included production web server",
                    "Host prod-web prod-alias",
                    "  HostName 203.0.113.10",
                    "  User ubuntu",
                    "  Port 2222",
                    "  IdentityFile ~/.ssh/id_prod",
                    "  ProxyJump bastion",
                ]) + "\n",
                encoding="utf-8",
            )
            main_cfg = ssh_dir / "config"
            main_cfg.write_text(
                "\n".join([
                    "Include config.d/*.conf",
                    "",
                    "Host staging-web",
                    "  HostName=staging.example.com",
                    "",
                    "Host *.internal !ignored",
                    "  User internal_user",
                    "",
                    "Host *",
                    "  User default_ubuntu",
                    "  Port 22",
                    "  IdentityFile ~/.ssh/id_ed25519",
                ]) + "\n",
                encoding="utf-8",
            )

            hosts = remote_ssh.parse_ssh_config(main_cfg)
            by_alias = {h["alias"]: h for h in hosts}
            self.assertIn("prod-web", by_alias)
            self.assertIn("prod-alias", by_alias)
            self.assertIn("staging-web", by_alias)
            self.assertNotIn("*", by_alias)
            self.assertNotIn("*.internal", by_alias)
            self.assertNotIn("!ignored", by_alias)

            self.assertEqual(by_alias["prod-web"]["hostname"], "203.0.113.10")
            self.assertEqual(by_alias["prod-web"]["user"], "ubuntu")
            self.assertEqual(by_alias["prod-web"]["port"], 2222)
            self.assertEqual(by_alias["prod-web"]["proxy_jump"], "bastion")

            # staging-web inherits wildcard defaults
            self.assertEqual(by_alias["staging-web"]["hostname"], "staging.example.com")
            self.assertEqual(by_alias["staging-web"]["user"], "default_ubuntu")
            self.assertEqual(by_alias["staging-web"]["port"], 22)
            self.assertEqual(by_alias["staging-web"]["identity_file"], "~/.ssh/id_ed25519")

    def test_validation_rejects_option_injection_and_unsafe_urls(self):
        for bad_host in ("", "-oProxyCommand=id", "host with space", "a;rm -rf /", "a\nb"):
            with self.assertRaises(remote_ssh.RemoteSSHError, msg=f"host={bad_host!r}"):
                remote_ssh.validate_host(bad_host)

        for bad_user in ("-root", "bad user", "root;id"):
            with self.assertRaises(remote_ssh.RemoteSSHError):
                remote_ssh.validate_user(bad_user)

        for bad_port in (0, -1, 70000, True, "abc"):
            with self.assertRaises(remote_ssh.RemoteSSHError):
                remote_ssh.validate_port(bad_port)

        for bad_url in ("file:///etc/passwd", "javascript:alert(1)", "mailto:a@b.com", "ftp://x.com"):
            with self.assertRaises(remote_ssh.RemoteSSHError):
                remote_ssh.validate_preview_url(bad_url)

        self.assertEqual(remote_ssh.validate_host("ubuntu-web-01"), "ubuntu-web-01")
        self.assertEqual(remote_ssh.validate_preview_url("https://example.com/app"), "https://example.com/app")

    def test_build_agent_tarball_is_lightweight_and_deterministic(self):
        tar1, dig1, files1 = remote_ssh.build_agent_tarball(ROOT_DIR)
        tar2, dig2, files2 = remote_ssh.build_agent_tarball(ROOT_DIR)

        self.assertEqual(dig1, dig2)
        self.assertEqual(files1, files2)
        self.assertIn("app.py", files1)
        self.assertIn("VERSION", files1)
        self.assertIn("core/review_service.py", files1)
        # 严格排除前端 UI、测试与示例文件，保持轻代理极小体积
        self.assertFalse(any(f.startswith(("ui/", "tests/", "examples/", "macos/", "windows/")) for f in files1))
        self.assertLess(len(tar1), 400 * 1024, f"Agent tarball unexpectedly large: {len(tar1)} bytes")

        with tarfile.open(fileobj=BytesIO(tar1), mode="r:gz") as tf:
            names = tf.getnames()
            self.assertIn("app.py", names)
            self.assertIn("core/parser.py", names)

    def test_profiles_crud_and_known_hosts_append(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-rssh-prof-") as tmp:
            data_dir = Path(tmp) / "data"
            kh_file = Path(tmp) / ".ssh" / "known_hosts"
            with mock.patch.dict(os.environ, {"VIBEDOC_DATA_DIR": str(data_dir)}, clear=False):
                mgr = remote_ssh.RemoteSSHManager(ROOT_DIR)
                saved = mgr.save_profile({
                    "name": "Ubuntu Web",
                    "host": "ubuntu-web",
                    "user": "ubuntu",
                    "port": 22,
                    "remote_path": "/var/www/html",
                    "preview_url": "https://site.example.com",
                    "reload_cmd": "sudo -n nginx -t && sudo -n systemctl reload nginx",
                    "port_forwards": [{"remote_port": 3000, "label": "Next.js"}],
                })
                self.assertTrue(saved["ok"])
                pid = saved["profile"]["id"]
                self.assertEqual(len(mgr.load_profiles()), 1)
                self.assertEqual(saved["profile"]["preview_url"], "https://site.example.com")
                self.assertEqual(saved["profile"]["port_forwards"][0]["remote_port"], 3000)

                # Update same profile
                updated = mgr.save_profile({
                    "id": pid,
                    "name": "Ubuntu Prod",
                    "host": "ubuntu-web",
                    "remote_path": "/var/www/site",
                })
                self.assertEqual(len(updated["profiles"]), 1)
                self.assertEqual(updated["profile"]["name"], "Ubuntu Prod")

                # Delete profile
                deleted = mgr.delete_profile(pid)
                self.assertTrue(deleted["deleted"])
                self.assertEqual(mgr.load_profiles(), [])

            # Safe known_hosts append & deduplication
            sample_entries = [
                "203.0.113.10 ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAITestKeyMaterialForVibeDoc",
                "invalid line without key type",
            ]
            out1 = remote_ssh.trust_host_key("203.0.113.10", known_hosts_path=kh_file, raw_entries=sample_entries)
            self.assertTrue(out1["ok"])
            self.assertEqual(out1["added_count"], 1)
            out2 = remote_ssh.trust_host_key("203.0.113.10", known_hosts_path=kh_file, raw_entries=sample_entries)
            self.assertEqual(out2["added_count"], 0)
            self.assertEqual(len(kh_file.read_text(encoding="utf-8").splitlines()), 1)

    def test_ssh_error_classification(self):
        err_changed = remote_ssh._classify_ssh_failure(
            "WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!", "web01"
        )
        self.assertEqual(err_changed.code, "host_key_changed")
        self.assertEqual(err_changed.http_status, 409)

        err_auth = remote_ssh._classify_ssh_failure(
            "ubuntu@web01: Permission denied (publickey).", "web01"
        )
        self.assertEqual(err_auth.code, "ssh_auth_failed")
        self.assertEqual(err_auth.http_status, 401)

        err_dns = remote_ssh._classify_ssh_failure(
            "ssh: Could not resolve hostname ghost.invalid: nodename nor servname provided", "ghost.invalid"
        )
        self.assertEqual(err_dns.code, "ssh_dns_failed")

    def test_list_local_directories(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-dirs-") as tmp:
            root = Path(tmp).resolve()
            (root / "html").mkdir()
            (root / "assets").mkdir()
            (root / ".hidden").mkdir()
            res = remote_ssh.list_local_directories(str(root))
            self.assertTrue(res["ok"])
            self.assertTrue(res["writable"])
            names = [d["name"] for d in res["dirs"]]
            self.assertIn("html", names)
            self.assertIn("assets", names)
            self.assertNotIn(".hidden", names)


class WebAndServerLanguageExtensionTests(unittest.TestCase):
    def test_php_vue_svelte_xml_conf_languages_and_renderer_parity(self):
        exts = get_supported_extensions()
        for ext in (".php", ".phtml", ".vue", ".svelte", ".xml", ".svg", ".conf", ".ini", ".env"):
            self.assertIn(ext, exts, f"Missing extension: {ext}")

        php_src = """\
<?php
namespace App\\Web;

use App\\Auth\\TokenVerifier;

// @AI:LOCK
function verify_signature(string $token): bool {
    return strlen($token) > 10;
}
// @AI:END

// @AI:EDIT
function render_banner(string $title): string {
    return "<h1>" . htmlspecialchars($title) . "</h1>";
}
// @AI:END
"""
        vue_src = """\
<!-- @AI:EDIT -->
<template>
  <section class="hero"><h1>VibeDoc Remote</h1></section>
</template>
<!-- @AI:END -->
<script setup>
const title = "VibeDoc";
</script>
<style scoped>
.hero { padding: 16px; }
</style>
"""
        conf_src = """\
# @AI:LOCK
server {
    listen 443 ssl;
    server_name example.com;
    root /var/www/html;
}
# @AI:END
"""
        self.assertEqual(get_language_by_filename("index.php").id, "php")
        self.assertEqual(get_language_by_filename("App.vue").id, "vue")
        self.assertEqual(get_language_by_filename("Card.svelte").id, "svelte")
        self.assertEqual(get_language_by_filename("nginx.conf").id, "conf")
        self.assertEqual(get_language_by_filename("logo.svg").id, "xml")

        parsed_php = parse_document(php_src, filename="index.php")
        self.assertEqual(parsed_php["counts"]["LOCK"], 1)
        self.assertEqual(parsed_php["counts"]["EDIT"], 1)

        parsed_vue = parse_document(vue_src, filename="App.vue")
        self.assertEqual(parsed_vue["counts"]["EDIT"], 1)

        parsed_conf = parse_document(conf_src, filename="nginx.conf")
        self.assertEqual(parsed_conf["counts"]["LOCK"], 1)

        # Lossless edit on PHP
        edit_seg = next(s for s in parsed_php["segments"] if s.get("tag") == "EDIT")
        updated_php = update_segment_in_document(
            php_src,
            edit_seg["start_line"],
            edit_seg["end_line"],
            edit_seg["raw_text"].replace("<h1>", "<h1 class='hero'>"),
        )
        self.assertIn("<h1 class='hero'>", updated_php)
        self.assertIn("function verify_signature", updated_php)

        # Workspace scan discovers all web/server files
        with tempfile.TemporaryDirectory(prefix="vibedoc-web-ws-") as tmp:
            ws = Path(tmp)
            (ws / "index.php").write_text(php_src, encoding="utf-8")
            (ws / "App.vue").write_text(vue_src, encoding="utf-8")
            (ws / "nginx.conf").write_text(conf_src, encoding="utf-8")
            files = scan_workspace_files(ws, ws / "__other__")
            self.assertIn("index.php", files)
            self.assertIn("App.vue", files)
            self.assertIn("nginx.conf", files)

        # Frontend JS renderer parity check
        results = _run_frontend_renderer_check([
            {"filename": "index.php", "segments": parsed_php["segments"], "flowchart": parsed_php["flowchart"]},
            {"filename": "App.vue", "segments": parsed_vue["segments"], "flowchart": parsed_vue["flowchart"]},
            {"filename": "nginx.conf", "segments": parsed_conf["segments"], "flowchart": parsed_conf["flowchart"]},
        ])
        self.assertEqual([r["meta"]["tag"] for r in results], ["PHP", "VUE", "CONF"])
        for res in results:
            joined = "\n".join(res["rendered"])
            self.assertNotIn("<span <span", joined)
            self.assertNotIn("\x00", joined)
            self.assertTrue(len(joined.strip()) > 0)


class RemoteAgentSubprocessAndProxyIntegrationTests(unittest.TestCase):
    """
    真实子进程端到端验证：
    1. 启动 `app.py --remote-agent --workspace <tmp> --exit-on-stdin-eof` 并经 stdin 传入会话令牌
    2. 校验无令牌/错令牌返回 403，且远端代理禁止本机管理接口
    3. 经本地 VibeDoc HTTP 服务的透明反向代理读取远端网页、保存修改、切换远端目录
    4. 校验项目架构布局仅写入本机，绝不污染远端项目
    5. 断开连接关闭 stdin 后，远端代理立即优雅退出（零孤儿进程）
    """

    def test_real_remote_agent_token_guard_proxy_and_stdin_eof_shutdown(self):
        with tempfile.TemporaryDirectory(prefix="vibedoc-remote-e2e-") as tmp:
            remote_ws = Path(tmp) / "www_html"
            remote_sub = Path(tmp) / "nginx_conf"
            remote_data = Path(tmp) / "agent_data"
            remote_ws.mkdir()
            remote_sub.mkdir()
            (remote_ws / "index.html").write_text(
                "<!DOCTYPE html>\n<html>\n<body>\n<!-- @AI:EDIT -->\n<h1>Hello Ubuntu</h1>\n<!-- @AI:END -->\n</body>\n</html>\n",
                encoding="utf-8",
            )
            (remote_sub / "site.conf").write_text("server {\n    listen 80;\n}\n", encoding="utf-8")

            token = secrets.token_hex(32)
            env = os.environ.copy()
            env["VIBEDOC_DATA_DIR"] = str(remote_data)
            env.pop("VIBEDOC_REMOTE_TOKEN", None)  # Test the stdin handshake even on a configured host.

            http = LocalHTTP(self.addCleanup)
            local_port = http.port
            agent_proc = http.start_agent(
                [
                    "--remote-agent",
                    "--workspace",
                    str(remote_ws),
                    "--exit-on-stdin-eof",
                ],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                env=env,
            )
            try:
                assert agent_proc.stdin is not None and agent_proc.stdout is not None
                agent_proc.stdin.write(f"TOKEN={token}\n")
                agent_proc.stdin.flush()

                ready_line = agent_proc.stdout.readline().strip()
                if not ready_line:
                    code = agent_proc.wait(timeout=3)
                    detail = agent_proc.stderr.read().strip().replace(token, "[redacted]")
                    self.fail(f"Remote agent exited before ready (exit {code}): {detail[-1000:]}")
                ready = json.loads(ready_line)
                self.assertTrue(ready["vibedoc_agent_ready"])
                self.assertTrue(ready["writable"])
                self.assertEqual(Path(ready["workspace"]).resolve(), remote_ws.resolve())
                agent_port = int(ready["port"])

                # 1. 直连远端代理：缺少或错误令牌均拒绝 (403)
                st_no_tok, data_no_tok, _ = request(agent_port, "GET", "/api/health")
                self.assertEqual(st_no_tok, 403)
                self.assertEqual(data_no_tok["error_code"], "forbidden_agent_token")

                st_bad_tok, _, _ = request(
                    agent_port, "GET", "/api/health", headers={"X-VibeDoc-Agent-Token": "wrong"}
                )
                self.assertEqual(st_bad_tok, 403)

                # 2. 正确令牌可访问健康检查与目录列表，但不能调用本地管理接口
                tok_hdr = {"X-VibeDoc-Agent-Token": token}
                st_ok, h_data, _ = request(agent_port, "GET", "/api/health", headers=tok_hdr)
                self.assertEqual(st_ok, 200)
                self.assertTrue(h_data["remote_agent"])

                st_forb, f_data, _ = request(agent_port, "GET", "/api/remote/status", headers=tok_hdr)
                self.assertEqual(st_forb, 403)
                self.assertEqual(f_data["error_code"], "forbidden_in_remote_agent")
                layout_path = "/api/workspace/project-map/layout"
                self.assertEqual(request(agent_port, "GET", layout_path, headers=tok_hdr)[0], 403)

                # 3. 将远端代理绑定为本地服务的活跃 RemoteSession
                sess = remote_ssh.RemoteSession(
                    session_id="test-sess-1",
                    profile_id="",
                    host="ubuntu-web",
                    user="ubuntu",
                    port=22,
                    identity_file="",
                    remote_path=str(remote_ws),
                    resolved_remote_path=str(remote_ws.resolve()),
                    remote_hostname=ready["hostname"],
                    remote_python=ready["python"],
                    remote_writable=True,
                    agent_tag="v0.7.0-test",
                    local_port=agent_port,
                    remote_port=agent_port,
                    token=token,
                    preview_url="https://example.com",
                    reload_cmd="",
                    auto_refresh_preview=True,
                    latency_ms=3,
                    connected_at=time.time(),
                    agent_proc=agent_proc,
                    tunnel_proc=None,
                )
                with vibedoc_app.REMOTE_SSH_MANAGER._lock:
                    vibedoc_app.REMOTE_SSH_MANAGER._session = sess

                # 4. 经本地端口透明反代读取远端工作区与 HTML 文档
                st_ws, ws_data, _ = request(local_port, "GET", "/api/workspace")
                self.assertEqual(st_ws, 200)
                self.assertIn("index.html", ws_data["files"])
                self.assertIsNotNone(ws_data["remote"])
                self.assertEqual(ws_data["remote"]["host"], "ubuntu-web")

                desktop_data = Path(tmp) / "desktop_data"
                with mock.patch("core.map_layout.get_user_data_dir", return_value=desktop_data):
                    st, current, _ = request(local_port, "GET", layout_path)
                    self.assertEqual(st, 200)
                    self.assertEqual(current["workspace_path"], str(remote_ws.resolve()))
                    layout = {"zoom": 0.75, "x": 0, "y": 0, "nodes": [{"id": "web", "x": 0.4, "y": 0.2}]}
                    payload = {"layout_id": current["layout_id"], "scope": "workspace", "layout": layout}
                    st, saved, _ = request(local_port, "POST", layout_path, payload, {"Content-Type": "application/json"})
                    self.assertEqual(st, 200, saved)
                    self.assertEqual(request(local_port, "GET", layout_path)[1]["layouts"], {"workspace": layout})
                self.assertTrue((desktop_data / "map_layouts" / (current["layout_id"] + ".json")).is_file())
                self.assertFalse((remote_data / "map_layouts").exists())

                st_doc, doc_data, _ = request(local_port, "GET", "/api/document?path=index.html")
                self.assertEqual(st_doc, 200)
                self.assertIn("Hello Ubuntu", doc_data["raw_text"])

                # 5. 经本地端口保存远端网页，验证落盘成功且网站根目录不被 .vibedoc 污染
                new_html = doc_data["raw_text"].replace("Hello Ubuntu", "Hello VibeDoc Remote-SSH")
                st_save, save_data, _ = request(
                    local_port,
                    "POST",
                    "/api/document/save",
                    body={
                        "path": "index.html",
                        "content": new_html,
                        "expected_base_digest": doc_data["base_digest"],
                        "expected_workspace": ws_data["workspace"]["path"],
                    },
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(st_save, 200, save_data)
                self.assertIn("Hello VibeDoc Remote-SSH", (remote_ws / "index.html").read_text(encoding="utf-8"))
                self.assertFalse((remote_ws / ".vibedoc").exists(), "Review data must not pollute web root")

                # 6. 经本地端口调用远端目录浏览与在线切换目录
                st_br, br_data, _ = request(
                    local_port,
                    "POST",
                    "/api/remote/browse",
                    body={"path": tmp},
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(st_br, 200)
                dir_names = [d["name"] for d in br_data["dirs"]]
                self.assertIn("nginx_conf", dir_names)

                st_sw, sw_data, _ = request(
                    local_port,
                    "POST",
                    "/api/remote/switch_path",
                    body={"path": str(remote_sub)},
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(st_sw, 200)
                self.assertIn("site.conf", sw_data["files"])
                with mock.patch("core.map_layout.get_user_data_dir", return_value=desktop_data):
                    st, switched, _ = request(local_port, "GET", layout_path)
                    self.assertEqual(st, 200)
                    self.assertNotEqual(switched["layout_id"], current["layout_id"])
                    self.assertEqual(switched["layouts"], {})
                    st, stale, _ = request(local_port, "POST", layout_path, payload, {"Content-Type": "application/json"})
                    self.assertEqual(st, 409)
                    self.assertEqual(stale["error_code"], "layout_project_changed")

                # 7. 断开连接 -> 关闭 stdin -> 远端代理必须在 3 秒内自动退出（零孤儿进程）
                st_disc, disc_data, _ = request(
                    local_port,
                    "POST",
                    "/api/remote/disconnect",
                    body={},
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(st_disc, 200)
                self.assertTrue(disc_data["disconnected"])
                exit_code = agent_proc.wait(timeout=4)
                self.assertEqual(exit_code, 0, "Agent must exit normally on stdin EOF")
            finally:
                vibedoc_app.REMOTE_SSH_MANAGER.disconnect()
                if agent_proc.poll() is None:
                    agent_proc.terminate()
                    agent_proc.wait(timeout=3)
                for strm in (agent_proc.stdin, agent_proc.stdout, agent_proc.stderr):
                    if strm is not None:
                        try:
                            strm.close()
                        except OSError:
                            pass


if __name__ == "__main__":
    unittest.main()
