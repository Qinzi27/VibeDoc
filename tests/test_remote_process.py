"""Remote-SSH child lifecycle tests, using local pipes only."""

import io
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from core import remote_ssh


class RemoteProcessTests(unittest.TestCase):
    def test_exit_on_stdin_eof_is_graceful(self):
        with subprocess.Popen(
            [sys.executable, "-S", "-c", "import sys; sys.stdin.read()"],
            stdin=subprocess.PIPE,
        ) as proc:
            remote_ssh._terminate_proc(proc, close_stdin=True)
            self.assertEqual(proc.returncode, 0)

    def test_stubborn_agent_is_killed_and_reaped(self):
        proc = mock.Mock()
        proc.poll.return_value = None
        timeout = subprocess.TimeoutExpired("agent", 1)
        proc.wait.side_effect = [timeout, timeout, -9]
        remote_ssh._terminate_proc(proc, close_stdin=True)
        self.assertEqual(
            [call[0] for call in proc.mock_calls if call[0] != "poll"],
            ["stdin.close", "wait", "terminate", "wait", "kill", "wait", "stdout.close", "stderr.close"],
        )
        for call in proc.wait.call_args_list:
            self.assertGreater(call.kwargs["timeout"], 0)

    def test_tunnel_terminates_without_eof_wait(self):
        proc = mock.Mock(stdin=None)
        proc.poll.return_value = None
        remote_ssh._terminate_proc(proc)
        proc.terminate.assert_called_once()
        proc.wait.assert_called_once()
        proc.kill.assert_not_called()

    def _startup_error(self, proc, timeout=2):
        manager = remote_ssh.RemoteSSHManager(Path(__file__).resolve().parents[1])
        probe = dict(python_ok=True, path_exists=True, path_is_dir=True, agent_installed=True)
        with mock.patch.object(remote_ssh, "find_ssh_binary", return_value="ssh"), \
                mock.patch.object(remote_ssh, "build_agent_tarball", return_value=(b"", "test", [])), \
                mock.patch.object(manager, "_probe_remote_environment", return_value=probe), \
                mock.patch.object(remote_ssh, "AGENT_BOOT_TIMEOUT_SEC", timeout), \
                mock.patch.object(subprocess, "Popen", return_value=proc), \
                self.assertRaises(remote_ssh.RemoteSSHError) as raised:
            manager.connect(host="example.invalid")
        self.assertEqual(raised.exception.code, "remote_agent_start_failed")
        return raised.exception

    def test_early_exit_reports_exit_code_instead_of_timeout(self):
        proc = mock.Mock(stdout=io.StringIO(), stderr=io.StringIO())
        proc.poll.return_value = 23
        error = self._startup_error(proc)
        self.assertIn("23", error.message)
        self.assertNotIn("超时", error.message)

    def test_broken_stdin_reports_agent_stderr(self):
        proc = mock.Mock(stdout=io.StringIO(), stderr=io.StringIO("agent failed to start\n"))
        proc.stdin.write.side_effect = BrokenPipeError
        proc.poll.return_value = 1
        self.assertIn("agent failed to start", self._startup_error(proc).message)

    def test_stdout_can_close_before_stderr_is_drained(self):
        script = (
            "import os, sys, time\n"
            "token = sys.stdin.readline().strip()\n"
            "os.close(1)\n"
            "time.sleep(0.04)\n"
            "print(token, 'bind failed', file=sys.stderr)\n"
        )
        with subprocess.Popen(
            [sys.executable, "-S", "-u", "-c", script],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        ) as proc:
            error = self._startup_error(proc)
        self.assertIn("bind failed", error.message)
        self.assertEqual(error.details["stderr"], "TOKEN=[redacted] bind failed")

    def test_unresponsive_agent_reports_timeout(self):
        with subprocess.Popen(
            [sys.executable, "-S", "-c", "import sys; sys.stdin.read()"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        ) as proc:
            error = self._startup_error(proc, timeout=0.05)
        self.assertIn("启动超时", error.message)
        self.assertEqual(proc.returncode, 0)
