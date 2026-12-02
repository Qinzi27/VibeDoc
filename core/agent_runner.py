# -*- coding: utf-8 -*-
"""
VibeDoc 外部 CLI Agent 直连运行器与实时事件流解析引擎 (Plan B: Pluggable CLI Agent Runner)

支持在 VibeDoc Lab 内直接派发并实时流式观测 CLI Agent 的执行过程：
1. 自动探测本机已安装的 CLI（Codex CLI / Claude Code CLI / Gemini CLI），兼容 macOS .app 最小 PATH
2. 内置离线零依赖演示 Agent（Builtin Demo Agent），无需 API Key 即可体验完整流式轨迹与门禁联动
3. 支持两种执行模式：
   - sandbox（安全隔离提案模式 · 默认）：在独立临时目录副本中运行，不碰正式源码，产出自动进入四重门禁审查
   - workspace（实时工作区模式）：联动方案 A Live Watch，在工作区直改并同步展示进程流 + 文件雷达
4. 结构化解析 Codex (`--json`) 与 Claude Code (`stream-json`) 的 JSONL 事件流，安全使用 `shell=False` 并支持随时中止
"""

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.collab import compile_collab_packet, review_ai_proposal, simulate_ai_proposal
from core.platform_utils import is_path_within
from core.watcher import build_external_agent_prompt

MAX_EVENTS = 300
DEFAULT_TIMEOUT_SEC = 180


def _build_enriched_env() -> Dict[str, str]:
    """补充 macOS GUI .app / Windows 独立启动器缺失的常用包管理器与 CLI 工具 PATH。"""
    env = os.environ.copy()
    home = Path.home()
    extra_dirs: List[str] = []

    if sys.platform == "win32":
        appdata = env.get("APPDATA", "")
        local_appdata = env.get("LOCALAPPDATA", "")
        prog_files = env.get("PROGRAMFILES", "")
        nvm_symlink = env.get("NVM_SYMLINK", "")
        extra_dirs.extend([
            os.path.join(appdata, "npm") if appdata else "",
            os.path.join(prog_files, "nodejs") if prog_files else "",
            os.path.join(local_appdata, "Programs", "nodejs") if local_appdata else "",
            os.path.join(local_appdata, "Volta", "bin") if local_appdata else "",
            nvm_symlink,
            str(home / "scoop" / "shims"),
            str(home / ".local" / "bin"),
            str(home / ".cargo" / "bin"),
            str(home / ".bun" / "bin"),
        ])
    else:
        extra_dirs.extend([
            "/opt/homebrew/bin",
            "/usr/local/bin",
            str(home / ".local" / "bin"),
            str(home / ".npm-global" / "bin"),
            str(home / ".volta" / "bin"),
            str(home / ".cargo" / "bin"),
            str(home / ".bun" / "bin"),
        ])
        nvm_dir = home / ".nvm" / "versions" / "node"
        if nvm_dir.is_dir():
            try:
                node_bins = sorted(
                    (p / "bin" for p in nvm_dir.iterdir() if (p / "bin").is_dir()),
                    reverse=True,
                )
                extra_dirs.extend(str(b) for b in node_bins[:3])
            except OSError:
                pass

    existing = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    merged: List[str] = []
    seen_norm = set()
    for d in existing + extra_dirs:
        if not d:
            continue
        norm = os.path.normcase(os.path.normpath(d))
        if norm not in seen_norm and os.path.isdir(d):
            seen_norm.add(norm)
            merged.append(d)
    env["PATH"] = os.pathsep.join(merged)
    env.setdefault("PYTHONUNBUFFERED", "1")
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def _find_binary(name: str, env: Optional[Dict[str, str]] = None) -> Optional[str]:
    use_env = env or _build_enriched_env()
    return shutil.which(name, path=use_env.get("PATH", ""))


def detect_agent_presets() -> List[Dict[str, Any]]:
    """探测本机可用的外部 CLI Agent 预设清单。"""
    env = _build_enriched_env()
    codex_bin = _find_binary("codex", env)
    claude_bin = _find_binary("claude", env)
    gemini_bin = _find_binary("gemini", env)

    return [
        {
            "id": "builtin_demo",
            "name_zh": "🧪 内置演示 Agent (离线)",
            "name_en": "🧪 Builtin Demo Agent (Offline)",
            "desc_zh": "零依赖本地模拟 CLI 过程流，体验思考→读边界→改代码→自动送审完整链路",
            "desc_en": "Zero-dependency local streaming simulator for testing the full Lab loop offline",
            "available": True,
            "binary": sys.executable,
            "command_hint": "builtin demo stream (compliant / edit target)",
        },
        {
            "id": "codex",
            "name_zh": "🤖 Codex CLI",
            "name_en": "🤖 Codex CLI",
            "desc_zh": "调用本机 OpenAI `codex exec --json`，实时解析推理、命令执行与文件变更事件流",
            "desc_en": "Invoke local OpenAI `codex exec --json` and stream reasoning, commands & file edits",
            "available": bool(codex_bin),
            "binary": codex_bin or "",
            "command_hint": "codex exec --json --skip-git-repo-check -C <dir> <prompt>",
        },
        {
            "id": "claude",
            "name_zh": "🟠 Claude Code CLI",
            "name_en": "🟠 Claude Code CLI",
            "desc_zh": "调用本机 `claude -p --output-format stream-json`，实时展示助手步骤与工具调用",
            "desc_en": "Invoke local `claude -p --output-format stream-json` with live tool/message stream",
            "available": bool(claude_bin),
            "binary": claude_bin or "",
            "command_hint": "claude -p <prompt> --output-format stream-json --verbose",
        },
        {
            "id": "gemini",
            "name_zh": "✨ Gemini CLI",
            "name_en": "✨ Gemini CLI",
            "desc_zh": "调用本机 `gemini -p` 执行任务并流式展示输出日志",
            "desc_en": "Invoke local `gemini -p` and stream stdout output",
            "available": bool(gemini_bin),
            "binary": gemini_bin or "",
            "command_hint": "gemini -p <prompt>",
        },
        {
            "id": "custom",
            "name_zh": "🛠️ 自定义 CLI 命令",
            "name_en": "🛠️ Custom CLI Command",
            "desc_zh": "支持任意命令行 Agent，可用占位符 {file}、{workspace}、{prompt}、{prompt_file}",
            "desc_en": "Run any custom CLI command with {file}, {workspace}, {prompt}, {prompt_file}",
            "available": True,
            "binary": "",
            "command_hint": "python3 adapter.py {file} {prompt_file}",
        },
    ]


def parse_stream_line(raw_line: str, preset_id: str, stream_name: str = "stdout") -> Optional[Dict[str, Any]]:
    """
    将外部 CLI（Codex JSONL / Claude stream-json / 演示 JSONL / 普通文本）单行输出解析为统一事件。
    """
    line = raw_line.rstrip("\r\n")
    if not line.strip():
        return None

    if stream_name == "stderr":
        return {"kind": "stderr", "badge": "STDERR", "text": line[:500]}

    stripped = line.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            obj = json.loads(stripped)
            if isinstance(obj, dict):
                return _normalize_json_event(obj, preset_id)
        except json.JSONDecodeError:
            pass

    return {"kind": "message", "badge": "OUT", "text": line[:500]}


def _normalize_json_event(obj: Dict[str, Any], preset_id: str) -> Optional[Dict[str, Any]]:
    """统一标准化 Codex / Claude Code / 内置演示 Agent 的 JSON 事件格式。"""
    # 1. 内置演示 Agent 标准化事件
    if obj.get("source") == "vibedoc_demo":
        return {
            "kind": str(obj.get("kind") or "message"),
            "badge": str(obj.get("badge") or "AGENT"),
            "text": str(obj.get("text") or "")[:500],
        }

    ev_type = str(obj.get("type") or "")

    # 2. OpenAI Codex CLI (`codex exec --json`) 事件格式
    if ev_type in ("thread.started", "turn.started"):
        return {"kind": "system", "badge": "CODEX", "text": f"Event: {ev_type}"}
    if ev_type == "turn.completed":
        usage = obj.get("usage") or {}
        tok_info = ""
        if isinstance(usage, dict) and usage:
            tok_info = f" (in={usage.get('input_tokens', '?')}, out={usage.get('output_tokens', '?')})"
        return {"kind": "system", "badge": "DONE", "text": f"Turn completed{tok_info}"}
    if ev_type in ("item.started", "item.updated", "item.completed"):
        item = obj.get("item") if isinstance(obj.get("item"), dict) else {}
        item_type = str(item.get("type") or "")
        if item_type == "reasoning":
            txt = str(item.get("text") or "").strip()
            if txt:
                return {"kind": "thought", "badge": "THINK", "text": txt[:500]}
        elif item_type == "command_execution":
            cmd = str(item.get("command") or "").strip()
            status = str(item.get("status") or ev_type.split(".")[-1])
            code = item.get("exit_code")
            suffix = f" [exit={code}]" if code is not None else f" [{status}]"
            return {"kind": "tool", "badge": "CMD", "text": f"{cmd}{suffix}"[:500]}
        elif item_type == "file_change":
            changes = item.get("changes") or []
            if isinstance(changes, list) and changes:
                summary = ", ".join(
                    f"{c.get('kind', 'edit')}:{c.get('path', '')}" for c in changes[:4] if isinstance(c, dict)
                )
                return {"kind": "edit", "badge": "EDIT", "text": summary[:500]}
            return {"kind": "edit", "badge": "EDIT", "text": f"File change ({ev_type})"}
        elif item_type == "agent_message":
            txt = str(item.get("text") or "").strip()
            if txt:
                return {"kind": "message", "badge": "MSG", "text": txt[:500]}
        return None

    # 3. Claude Code CLI (`claude -p --output-format stream-json`) 事件格式
    if ev_type == "assistant":
        msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
        contents = msg.get("content") if isinstance(msg.get("content"), list) else []
        parts: List[str] = []
        for blk in contents:
            if not isinstance(blk, dict):
                continue
            btype = blk.get("type")
            if btype == "tool_use":
                tname = blk.get("name", "tool")
                tinp = json.dumps(blk.get("input", {}), ensure_ascii=False)[:220]
                return {"kind": "tool", "badge": str(tname).upper()[:10], "text": tinp}
            if btype == "thinking" and blk.get("thinking"):
                return {"kind": "thought", "badge": "THINK", "text": str(blk["thinking"])[:500]}
            if btype == "text" and blk.get("text"):
                parts.append(str(blk["text"]).strip())
        if parts:
            return {"kind": "message", "badge": "CLAUDE", "text": " ".join(parts)[:500]}
        return None

    if ev_type == "result":
        res_txt = str(obj.get("result") or "Completed").strip()
        return {"kind": "system", "badge": "RESULT", "text": res_txt[:500]}

    # 4. 其他通用 JSON 事件兜底
    if ev_type or "message" in obj or "text" in obj:
        summary = str(obj.get("text") or obj.get("message") or json.dumps(obj, ensure_ascii=False))
        return {"kind": "message", "badge": (ev_type or preset_id).upper()[:10], "text": summary[:500]}
    return None


def _build_demo_script(target_rel: str, orig_text: str, filename: str, task: str) -> str:
    """生成离线演示 Agent 子进程脚本：真实分步输出 JSONL 事件流并修改沙箱副本文件。"""
    sim = simulate_ai_proposal(orig_text, filename=filename, scenario="compliant")
    updated_text = sim["candidate_text"]
    return f"""\
import json, sys, time
from pathlib import Path

def emit(kind, badge, text):
    print(json.dumps({{"source": "vibedoc_demo", "kind": kind, "badge": badge, "text": text}}, ensure_ascii=False), flush=True)

target = Path({target_rel!r})
emit("system", "INIT", f"Demo Agent attached to {{target}} (task: {task or 'Refine @AI:EDIT target'})")
time.sleep(0.25)
emit("thought", "THINK", "Inspecting @AI:LOCK / @AI:CONSTRAINT / @AI:EDIT boundaries before proposing changes...")
time.sleep(0.30)
emit("tool", "READ", f"Reading {{target}} ({{len(target.read_text(encoding='utf-8'))}} chars)")
time.sleep(0.30)
emit("edit", "EDIT", f"Applying compliant co-edit inside editable scope of {{target}} while preserving all @AI:LOCK blocks")
target.write_text({updated_text!r}, encoding="utf-8")
time.sleep(0.25)
emit("message", "MSG", "Proposed edit completed safely. Ready for VibeDoc 4-gate guardrail review.")
"""


class AgentRunnerManager:
    """线程安全的外部 CLI Agent 执行与实时事件流管理器。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._current_run: Optional[Dict[str, Any]] = None
        self._proc: Optional[subprocess.Popen] = None

    def _append_event(self, run: Dict[str, Any], event: Dict[str, Any]) -> None:
        with self._lock:
            seq = len(run["events"]) + 1
            run["events"].append({
                "seq": seq,
                "time_str": time.strftime("%H:%M:%S", time.localtime()),
                "kind": event.get("kind", "message"),
                "badge": event.get("badge", "OUT"),
                "text": event.get("text", ""),
            })
            if len(run["events"]) > MAX_EVENTS:
                run["events"] = run["events"][-MAX_EVENTS:]

    def _build_command(
        self,
        preset_id: str,
        work_dir: Path,
        rel_path: str,
        orig_text: str,
        prompt_text: str,
        prompt_file: Path,
        task: str,
        custom_cmd: str,
        env: Dict[str, str],
    ) -> Tuple[List[str], Optional[str], str]:
        """构建安全的参数数组命令（严格 shell=False），返回 (argv, stdin_text, display_cmd)。"""
        target_file_str = str((work_dir / rel_path).resolve())

        if preset_id == "builtin_demo":
            demo_py = work_dir / ".vibedoc_demo_agent.py"
            demo_py.write_text(_build_demo_script(rel_path, orig_text, rel_path, task), encoding="utf-8")
            argv = [sys.executable, "-u", str(demo_py)]
            return argv, None, f"python3 -u .vibedoc_demo_agent.py ({rel_path})"

        if preset_id == "codex":
            binary = _find_binary("codex", env)
            if not binary:
                raise ValueError("未检测到本机 codex CLI（请先安装并登录 OpenAI Codex CLI，或改用「内置演示 Agent」）")
            argv = [binary, "exec", "--json", "--skip-git-repo-check", "-C", str(work_dir), prompt_text]
            return argv, None, f"codex exec --json --skip-git-repo-check -C {work_dir.name} <prompt>"

        if preset_id == "claude":
            binary = _find_binary("claude", env)
            if not binary:
                raise ValueError("未检测到本机 claude CLI（请先安装 Claude Code CLI，或改用「内置演示 Agent」）")
            argv = [binary, "-p", prompt_text, "--output-format", "stream-json", "--verbose"]
            return argv, None, "claude -p <prompt> --output-format stream-json --verbose"

        if preset_id == "gemini":
            binary = _find_binary("gemini", env)
            if not binary:
                raise ValueError("未检测到本机 gemini CLI（请先安装 Gemini CLI，或改用「内置演示 Agent」）")
            argv = [binary, "-p", prompt_text]
            return argv, None, "gemini -p <prompt>"

        if preset_id == "custom":
            raw = (custom_cmd or "").strip()
            if not raw:
                raise ValueError("请输入自定义 CLI 命令模板，例如：python3 my_adapter.py {file}")
            is_win = sys.platform == "win32"
            tokens = shlex.split(raw, posix=not is_win)
            if is_win:
                tokens = [
                    t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in ('"', "'") else t
                    for t in tokens
                ]
            if not tokens:
                raise ValueError("自定义 CLI 命令不能为空")
            used_prompt_placeholder = False
            argv = []
            for tok in tokens:
                if "{prompt}" in tok:
                    used_prompt_placeholder = True
                tok = (
                    tok.replace("{file}", target_file_str)
                    .replace("{rel_file}", rel_path)
                    .replace("{workspace}", str(work_dir))
                    .replace("{prompt_file}", str(prompt_file))
                    .replace("{prompt}", prompt_text)
                )
                argv.append(tok)
            # 若命令二进制为短名，通过 enriched PATH 解析
            resolved = _find_binary(argv[0], env)
            if resolved:
                argv[0] = resolved
            stdin_payload = None if used_prompt_placeholder else prompt_text
            return argv, stdin_payload, raw

        raise ValueError(f"不支持的 Agent 预设: {preset_id}")

    def start_run(
        self,
        workspace_dir: Path,
        rel_path: str,
        preset_id: str = "builtin_demo",
        mode: str = "sandbox",
        task: str = "",
        custom_cmd: str = "",
        timeout_sec: int = DEFAULT_TIMEOUT_SEC,
    ) -> Dict[str, Any]:
        with self._lock:
            if self._current_run and self._current_run["status"] == "running":
                return {"ok": False, "error": "已有正在运行的 CLI Agent 任务，请先等待完成或点击停止。"}

            ws = workspace_dir.resolve()
            target = (ws / rel_path).resolve()
            if not is_path_within(target, ws) or not target.is_file():
                return {"ok": False, "error": f"目标文件不存在或超出工作区: {rel_path}"}

            orig_text = target.read_text(encoding="utf-8", errors="replace")
            norm_mode = "workspace" if str(mode).lower() == "workspace" else "sandbox"
            env = _build_enriched_env()

            sandbox_dir: Optional[Path] = None
            if norm_mode == "sandbox":
                sandbox_dir = Path(tempfile.mkdtemp(prefix="vibedoc-agent-sandbox-"))
                work_dir = sandbox_dir
                sandbox_target = (work_dir / rel_path).resolve()
                sandbox_target.parent.mkdir(parents=True, exist_ok=True)
                sandbox_target.write_text(orig_text, encoding="utf-8")
                prompt_file = work_dir / ".vibedoc_prompt.txt"
                pkt = compile_collab_packet(orig_text, filename=rel_path, mode="soft", task=task)
                prompt_text = build_external_agent_prompt(
                    orig_text, rel_path, workspace_path=str(work_dir), task=task
                ) + "\n\n" + pkt["system_prompt"]
            else:
                work_dir = ws
                prompt_file = Path(tempfile.mkdtemp(prefix="vibedoc-agent-prompt-")) / "prompt.txt"
                prompt_text = build_external_agent_prompt(
                    orig_text, rel_path, workspace_path=str(ws), task=task
                )

            prompt_file.write_text(prompt_text, encoding="utf-8")

            try:
                argv, stdin_text, display_cmd = self._build_command(
                    preset_id=preset_id,
                    work_dir=work_dir,
                    rel_path=rel_path,
                    orig_text=orig_text,
                    prompt_text=prompt_text,
                    prompt_file=prompt_file,
                    task=task,
                    custom_cmd=custom_cmd,
                    env=env,
                )
            except ValueError as err:
                if sandbox_dir and sandbox_dir.exists():
                    shutil.rmtree(sandbox_dir, ignore_errors=True)
                elif prompt_file.parent.name.startswith("vibedoc-agent-prompt-"):
                    shutil.rmtree(prompt_file.parent, ignore_errors=True)
                return {"ok": False, "error": str(err)}

            run_id = uuid.uuid4().hex[:12]
            run: Dict[str, Any] = {
                "run_id": run_id,
                "preset_id": preset_id,
                "mode": norm_mode,
                "path": rel_path,
                "task": task,
                "command_preview": display_cmd,
                "status": "running",
                "started_at": time.time(),
                "finished_at": None,
                "exit_code": None,
                "events": [],
                "proposal_changed": False,
                "proposal_text": "",
                "proposal_review": None,
                "error": "",
                "cancelled": False,
            }
            self._current_run = run
            self._append_event(
                run,
                {
                    "kind": "system",
                    "badge": "START",
                    "text": f"Launching [{preset_id}] in {norm_mode.upper()} mode: {display_cmd}",
                },
            )

            worker = threading.Thread(
                target=self._execute_worker,
                args=(run, argv, work_dir, rel_path, orig_text, stdin_text, env, sandbox_dir, prompt_file, max(5, min(600, int(timeout_sec)))),
                daemon=True,
            )
            worker.start()

            return self._serialize_run(run)

    def _execute_worker(
        self,
        run: Dict[str, Any],
        argv: List[str],
        work_dir: Path,
        rel_path: str,
        orig_text: str,
        stdin_text: Optional[str],
        env: Dict[str, str],
        sandbox_dir: Optional[Path],
        prompt_file: Path,
        timeout_sec: int,
    ) -> None:
        proc: Optional[subprocess.Popen] = None
        try:
            popen_kwargs: Dict[str, Any] = {
                "cwd": str(work_dir),
                "env": env,
                "stdin": subprocess.PIPE if stdin_text is not None else subprocess.DEVNULL,
                "stdout": subprocess.PIPE,
                "stderr": subprocess.PIPE,
                "text": True,
                "encoding": "utf-8",
                "errors": "replace",
                "bufsize": 1,
            }
            if sys.platform == "win32":
                popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.Popen(argv, **popen_kwargs)
            with self._lock:
                self._proc = proc

            if stdin_text is not None and proc.stdin:
                try:
                    proc.stdin.write(stdin_text)
                    proc.stdin.close()
                except OSError:
                    pass

            def _drain(stream, stream_name: str):
                if stream is None:
                    return
                try:
                    for raw_line in stream:
                        ev = parse_stream_line(raw_line, run["preset_id"], stream_name)
                        if ev:
                            self._append_event(run, ev)
                except Exception:
                    pass
                finally:
                    try:
                        stream.close()
                    except OSError:
                        pass

            t_out = threading.Thread(target=_drain, args=(proc.stdout, "stdout"), daemon=True)
            t_err = threading.Thread(target=_drain, args=(proc.stderr, "stderr"), daemon=True)
            t_out.start()
            t_err.start()

            deadline = time.time() + timeout_sec
            while proc.poll() is None:
                if time.time() > deadline:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    with self._lock:
                        run["status"] = "timed_out"
                        run["error"] = f"执行超时（超过 {timeout_sec}s 已终止）"
                    self._append_event(run, {"kind": "stderr", "badge": "TIMEOUT", "text": run["error"]})
                    break
                time.sleep(0.1)

            t_out.join(timeout=2)
            t_err.join(timeout=2)
            code = proc.poll()

            # 读取修改后的候选文件内容（sandbox 隔离副本或工作区目标文件）
            target_after = (work_dir / rel_path).resolve()
            after_text = target_after.read_text(encoding="utf-8", errors="replace") if target_after.is_file() else orig_text
            changed = after_text != orig_text
            review = review_ai_proposal(orig_text, after_text, filename=rel_path, auto_restore_locks=False) if changed else None

            with self._lock:
                run["exit_code"] = code
                run["finished_at"] = time.time()
                run["proposal_changed"] = changed
                run["proposal_text"] = after_text if changed else ""
                run["proposal_review"] = review
                if run["cancelled"]:
                    run["status"] = "cancelled"
                elif run["status"] == "timed_out":
                    pass
                elif code == 0:
                    run["status"] = "completed"
                else:
                    run["status"] = "failed"
                    run["error"] = f"进程非零退出 (exit={code})"
                self._proc = None

            self._append_event(
                run,
                {
                    "kind": "system",
                    "badge": run["status"].upper(),
                    "text": f"Finished with status={run['status']}, exit={code}, file_changed={changed}",
                },
            )
        except Exception as err:
            with self._lock:
                run["status"] = "failed"
                run["error"] = str(err)
                run["finished_at"] = time.time()
                self._proc = None
            self._append_event(run, {"kind": "stderr", "badge": "ERROR", "text": str(err)})
        finally:
            if sandbox_dir and sandbox_dir.exists():
                shutil.rmtree(sandbox_dir, ignore_errors=True)
            elif prompt_file.parent.name.startswith("vibedoc-agent-prompt-"):
                shutil.rmtree(prompt_file.parent, ignore_errors=True)

    def cancel_run(self, run_id: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            run = self._current_run
            if not run or (run_id and run["run_id"] != run_id):
                return {"ok": False, "error": "未找到正在运行的任务"}
            run["cancelled"] = True
            proc = self._proc
            if proc and proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass
            return self._serialize_run(run)

    def get_status(self, run_id: Optional[str] = None) -> Dict[str, Any]:
        with self._lock:
            run = self._current_run
            if not run or (run_id and run["run_id"] != run_id):
                return {"ok": True, "status": "idle", "run": None}
            return self._serialize_run(run)

    def _serialize_run(self, run: Dict[str, Any]) -> Dict[str, Any]:
        end_t = run["finished_at"] or time.time()
        elapsed = round(max(0.0, end_t - run["started_at"]), 1)
        return {
            "ok": True,
            "status": run["status"],
            "run": {
                "run_id": run["run_id"],
                "preset_id": run["preset_id"],
                "mode": run["mode"],
                "path": run["path"],
                "task": run["task"],
                "command_preview": run["command_preview"],
                "status": run["status"],
                "elapsed_sec": elapsed,
                "exit_code": run["exit_code"],
                "events": list(run["events"]),
                "proposal_changed": run["proposal_changed"],
                "proposal_text": run["proposal_text"],
                "proposal_review": run["proposal_review"],
                "error": run["error"],
                "is_demo_simulator": run["preset_id"] == "builtin_demo",
                "not_os_sandbox": True,
                "control_mode": (
                    "temp_copy_candidate" if run["mode"] == "sandbox" else "direct_workspace_post_hoc_observation"
                ),
                "isolation_notice_zh": (
                    "临时副本候选模式：可减少误改正式文件，但子进程继承本机用户权限，不构成操作系统级沙盒。"
                    if run["mode"] == "sandbox"
                    else "工作区直写与事后观察模式：直接修改磁盘文件，不属于先审后写保证覆盖通道。"
                ),
            },
        }
