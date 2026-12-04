"""Run an explicitly configured, trusted project test against candidate bytes."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import signal
import stat
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional, Tuple


PROJECT_TEST_VERSION = "2.0.0"
# Exclude repository metadata, Python bytecode and conventional private environments.
_OMITTED = {".git", ".venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _inputs(root: Path, omitted: set, destination: Optional[Path] = None) -> dict:
    """Capture the copied bytes on staging, or fingerprint the live inputs on recheck."""
    manifest = {}

    def record(directory: Path) -> None:
        for entry in directory.iterdir():
            if entry in omitted or entry.name in _OMITTED or entry.suffix in {".pyc", ".pyo"}:
                continue
            relative = entry.relative_to(root)
            key = relative.as_posix()
            meta = entry.lstat()
            mode = meta.st_mode
            if stat.S_ISLNK(mode) or getattr(meta, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError(f"Unsupported linked project input: {key}")
            output = destination / relative if destination is not None else None
            if stat.S_ISDIR(mode):
                manifest[key] = ["directory"]
                if output is not None:
                    output.mkdir()
                record(entry)
            elif stat.S_ISREG(mode):
                if output is not None:
                    shutil.copy2(entry, output, follow_symlinks=False)
                    if output.is_symlink():
                        raise ValueError(f"Project input changed while copying: {key}")
                manifest[key] = ["file", stat.S_IMODE(mode), _file_digest(output or entry)]
            else:
                raise ValueError(f"Unsupported special project input: {key}")

    record(root)
    return manifest


def _in_copy(value: str, workspace: Path, stage: Path) -> str:
    # An absolute script path or PYTHONPATH within the project must see the staged tree.
    path = Path(value)
    if path.is_absolute():
        for absolute in (Path(os.path.normpath(value)), path.resolve()):
            try:
                return str(stage / absolute.relative_to(workspace))
            except ValueError:
                continue
    return value


def _candidate_input_digest(manifest: dict, key: str, candidate_digest: str) -> str:
    if key not in manifest or manifest[key][0] != "file":
        raise ValueError("Target is missing from project inputs")
    inputs = dict(manifest)
    inputs[key] = ["file", manifest[key][1], candidate_digest]
    serialized = json.dumps(inputs, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(serialized).hexdigest()


def project_inputs_match(workspace_dir: Path, filename: str, candidate_digest: str,
                         expected_input_digest: str, omit_paths: Tuple[Path, ...] = (),
                         manifest_cache: Optional[dict] = None) -> bool:
    """Compare today's inputs with the candidate tree used for an earlier test."""
    try:
        root = workspace_dir.resolve(strict=True)
        omitted = frozenset(path.resolve() for path in omit_paths)
        key = (root, omitted)
        if manifest_cache is None:
            manifest = _inputs(root, omitted)
        else:
            # Scoped to one list response; approve/apply must re-read the current files.
            if key not in manifest_cache:
                manifest_cache[key] = None
                manifest_cache[key] = _inputs(root, omitted)
            manifest = manifest_cache[key]
            if manifest is None:
                return False
        return _candidate_input_digest(manifest, Path(filename).as_posix(), candidate_digest) == expected_input_digest
    except (OSError, ValueError, RuntimeError):
        return False


def _execute(command: list, workspace: Path, stage: Path, timeout: int, log) -> int:
    args = [_in_copy(arg, workspace, stage) for arg in command]
    env = os.environ.copy()
    for name in ("PATH", "PYTHONPATH"):
        if name in env:
            env[name] = os.pathsep.join(_in_copy(p, workspace, stage) for p in env[name].split(os.pathsep))
    env.update(PWD=str(stage), PYTHONDONTWRITEBYTECODE="1")
    with subprocess.Popen(args, cwd=stage, env=env, stdin=subprocess.DEVNULL, stdout=log,
                          stderr=subprocess.STDOUT, start_new_session=os.name == "posix") as proc:
        try:
            return proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            # Test runners frequently start workers. Stop their process tree before removing the copy.
            try:
                if os.name == "posix":
                    os.killpg(proc.pid, signal.SIGKILL)
                elif os.name == "nt":
                    taskkill = Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"
                    subprocess.run([str(taskkill), "/T", "/F", "/PID", str(proc.pid)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
            finally:
                proc.kill()
            raise


def run_candidate_tests(
    *, workspace_dir: Optional[Path], filename: str, candidate_bytes: Optional[bytes],
    candidate_digest: str, policy: Dict[str, Any], run_tests: bool,
    omit_paths: Tuple[Path, ...] = (),
) -> Dict[str, Any]:
    command = policy.get("test_command")
    required = bool(policy.get("require_tests", False))
    configured = isinstance(command, list) and bool(command)
    result = {
        "checker_id": "project_tests", "checker_version": PROJECT_TEST_VERSION,
        "category": "tests", "status": "NOT_RUN", "handling": "BLOCKED" if required else "INFO",
        "waivable": not required, "scope_desc": "项目测试套件", "checked_digest": candidate_digest,
        "summary_zh": "本次修订尚未执行项目测试" if configured else "未配置项目测试命令",
        "summary_en": "Project tests have not run on this revision" if configured else "No project test command configured",
        "details": {"configured_command": command or [], "require_tests": required},
        "output_text": "", "exit_code": None,
    }
    if not run_tests or not configured:
        return result

    details = result["details"]
    details.update(command=command, execution_mode="candidate_snapshot", platform=platform.system())
    result.update(scope_desc=" ".join(str(arg) for arg in command),
                  handling="BLOCKED" if required else "NEEDS_REVIEW")
    try:
        if workspace_dir is None or candidate_bytes is None:
            raise ValueError("Workspace and revision bytes are required")
        if hashlib.sha256(candidate_bytes).hexdigest() != candidate_digest:
            raise ValueError("Stored candidate bytes differ from the revision digest")
        relative = Path(filename)
        if relative.is_absolute() or relative.drive or ".." in relative.parts:
            raise ValueError("Expected a workspace-relative target")
        if any(not isinstance(arg, str) for arg in command):
            raise ValueError("Test command arguments must be strings")
        timeout = int(policy.get("test_timeout_sec", 60))
        if timeout <= 0:
            raise ValueError("Test timeout must be positive")
        workspace = workspace_dir.resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix="vibedoc-candidate-") as tmp:
            scratch = Path(tmp).resolve()
            stage = scratch / "project"
            stage.mkdir()
            omitted = {path.resolve() for path in omit_paths} | {scratch}
            original = _inputs(workspace, omitted, stage)
            key = relative.as_posix()
            if key not in original or original[key][0] != "file":
                raise ValueError("Target is missing from project inputs")
            target = stage / relative
            # Replace even a read-only source without modifying its recorded permissions.
            candidate_file = scratch / "candidate"
            candidate_file.write_bytes(candidate_bytes)
            candidate_file.chmod(original[key][1])
            if os.name == "nt":
                target.chmod(stat.S_IREAD | stat.S_IWRITE)
            os.replace(candidate_file, target)
            tested = _file_digest(target)
            if tested != candidate_digest:
                raise ValueError("Staged candidate differs from the revision digest")
            details.update(tested_candidate_digest=tested,
                           input_tree_digest=_candidate_input_digest(original, key, tested),
                           timeout_sec=timeout)

            with tempfile.TemporaryFile() as log:
                try:
                    code = _execute(command, workspace, stage, timeout, log)
                finally:
                    end = log.seek(0, os.SEEK_END)
                    log.seek(max(end - 16000, 0))
                    result["output_text"] = log.read().decode("utf-8", errors="replace").strip()[-4000:]
            details["returncode"] = code
            if target.is_symlink() or not target.is_file() or _file_digest(target) != tested:
                raise ValueError("Test command changed the staged candidate")
            if original != _inputs(workspace, omitted):
                raise ValueError("Project inputs changed during the check")
            result["exit_code"] = code
            if code == 0:
                result.update(status="PASS", handling="ALLOWED", summary_zh="候选稿通过项目测试",
                              summary_en="Project tests passed on the candidate")
            else:
                result.update(status="FAIL", summary_zh=f"候选稿项目测试失败 ({code})",
                              summary_en=f"Candidate project tests failed (exit={code})")
    except (OSError, ValueError, TypeError, OverflowError, RuntimeError, subprocess.TimeoutExpired) as exc:
        message = "Test command timed out" if isinstance(exc, subprocess.TimeoutExpired) else str(exc)
        result.update(status="ERROR", summary_zh=f"无法确认候选稿的项目测试结果 ({message})",
                      summary_en=f"Candidate test result unavailable ({message})",
                      exit_code=None, handling="BLOCKED" if required else "NEEDS_REVIEW")
        details["error"] = message
    return result
