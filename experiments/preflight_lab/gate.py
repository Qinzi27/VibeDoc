"""独立的约束准备、宿主送达记录与单块写入试作。
Portable prototype for constraint preparation, host delivery records, and single-block writes.

宿主和接入程序须受信任；本模块不是沙盒，也不证明模型理解了约束。
The host and adapter must be trusted; this module is not a sandbox or proof of model understanding.
"""

import ast
import copy
import difflib
import hashlib
import json
import os
import stat
import tempfile
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .protocol import ProtocolError, parse_source


class GateError(ValueError):
    """带稳定错误码的准备或接入错误。
    Preparation or adapter error with a stable error code.
    """

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _canonical(value: Any) -> str:
    """固定 JSON 序列化用于内容绑定，不接受非 JSON 数值。
    Use deterministic JSON serialization for content binding, rejecting non-JSON numbers.
    """
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _hash_bytes(value: bytes) -> str:
    """对原始字节生成完整 SHA-256，不归一化空白。
    Hash exact bytes with full SHA-256 without normalizing whitespace.
    """
    return hashlib.sha256(value).hexdigest()


def _digest(value: Any) -> str:
    """绑定结构化消息或提案的完整内容。
    Bind the complete content of structured messages or proposals.
    """
    return _hash_bytes(_canonical(value).encode("utf-8"))


def _parse(source: str) -> Dict[str, Any]:
    """将严格解析错误转换成统一的前检错误。
    Translate strict protocol errors into the gate's common error type.
    """
    try:
        return parse_source(source)
    except ProtocolError as error:
        raise GateError(error.code, error.message) from error


class ConstraintGate:
    """受信宿主内的任务状态；导出的 JSON 不能独立授予写入权限。
    Task state inside a trusted host; exported JSON does not independently authorize writes.
    """

    def __init__(self, workspace: Any):
        self.workspace = Path(workspace).resolve(strict=True)
        if not self.workspace.is_dir():
            raise GateError("invalid_workspace", "工作区必须是目录 / Workspace must be a directory")
        self._tasks: Dict[str, Dict[str, Any]] = {}
        self._receipts: Dict[str, Dict[str, Any]] = {}

    def _path(self, relative_path: str) -> Path:
        """限定普通工作区文件，并拒绝路径穿越和任意层级符号链接。
        Restrict access to regular workspace files, rejecting traversal and symlinks at any level.
        """
        if not isinstance(relative_path, str) or not relative_path:
            raise GateError("invalid_path", "缺少相对路径 / Missing relative path")
        relative = Path(relative_path)
        if relative.is_absolute() or ".." in relative.parts:
            raise GateError("invalid_path", "只接受工作区相对路径 / Only workspace-relative paths are accepted")
        target = self.workspace
        for part in relative.parts:
            target = target / part
            if target.is_symlink():
                raise GateError("symlink_rejected", "试作不写符号链接 / The prototype does not write through symlinks")
        try:
            target = target.resolve(strict=True)
            target.relative_to(self.workspace)
            if not target.is_file():
                raise ValueError("Not a regular file")
        except (OSError, ValueError) as error:
            raise GateError("invalid_path", "目标不是工作区内的文件 / Target is not a file inside the workspace") from error
        return target

    def prepare(self, path: str, block_id: str, task: str = "") -> Dict[str, Any]:
        """保存精确快照并返回完整约束包；本步骤不记录模型已读。
        Capture an exact snapshot and return a complete constraint package; this does not record model reading.
        """
        target_path = self._path(path)
        if target_path.suffix.lower() != ".py":
            raise GateError("unsupported_language", "试作目前仅支持 Python / The prototype currently supports Python only")
        try:
            original = target_path.read_bytes()
            source = original.decode("utf-8")
        except (OSError, UnicodeError) as error:
            raise GateError("read_failed", "无法读取 UTF-8 源码 / Cannot read UTF-8 source") from error
        parsed = _parse(source)
        matches = [block for block in parsed["blocks"] if block["id"] == block_id]
        if not matches:
            raise GateError("unknown_block", "找不到指定块 / Requested block was not found")
        block = matches[0]
        if block["tag"] != "EDIT":
            raise GateError("target_not_editable", "仅允许选择 EDIT 块 / Only EDIT blocks may be selected")
        task_id = uuid.uuid4().hex
        revision = _hash_bytes(original)
        package = {
            "schema_version": 1,
            "task_id": task_id,
            "task": str(task),
            "document": {"path": target_path.relative_to(self.workspace).as_posix(), "revision": revision, "source": "disk"},
            "target": {"id": block_id, "source": block["body"], "symbol": block["symbol"],
                       "start_line": block["start_line"], "end_line": block["end_line"]},
            "constraints": [{"id": item["id"], "source": item["raw_text"]}
                            for item in parsed["blocks"] if item["tag"] == "CONSTRAINT"],
            "context": [{"id": item["id"], "source": item["raw_text"]}
                        for item in parsed["blocks"] if item["tag"] == "CONTEXT"],
            "locked_interfaces": [{"id": item["id"], "signature": item["signature"]}
                                  for item in parsed["blocks"] if item["tag"] == "LOCK"],
            "mechanical_rules": parsed["constraints"],
            "unverified_constraints": parsed["unsupported_constraints"],
            "policy": {
                "allowed_block_ids": [block_id],
                "preserve_function_signature": True,
                "preserve_other_source_bytes": True,
                "response_fields": ["block_id", "revision", "replacement"],
                "replacement_scope": "target function source without protocol marker lines",
                "import_check": "static Python import statements only; not a sandbox",
            },
        }
        package["package_hash"] = _digest(package)
        self._tasks[task_id] = {
            "package": copy.deepcopy(package), "path": target_path, "original": original,
            "source": source, "parsed": parsed, "block": block,
            "mode": stat.S_IMODE(target_path.stat().st_mode), "applied": False,
        }
        return copy.deepcopy(package)

    def _task(self, task_id: str) -> Dict[str, Any]:
        """只信任当前宿主内存中的任务，不导入模型提供的任务记录。
        Trust only tasks in this host's memory, never task records supplied by the model.
        """
        if not isinstance(task_id, str) or task_id not in self._tasks:
            raise GateError("unknown_task", "任务不属于当前宿主 / Task does not belong to this host")
        return self._tasks[task_id]

    def messages(self, task_id: str) -> List[Dict[str, str]]:
        """提供实际接入输入的独立副本，规则原文与版本均保留。
        Return an independent copy of adapter input, retaining original rules and their version.
        """
        package = self._task(task_id)["package"]
        return [
            {"role": "system", "content": (
                "只提出指定函数块的修改，保留签名，遵守约束。返回 JSON 对象，且仅含 block_id、revision、replacement；不要直接写文件。\n"
                "Propose changes only to the specified function, preserve its signature, and follow the constraints. "
                "Return a JSON object with only block_id, revision, and replacement; do not write files directly."
            )},
            {"role": "user", "content": _canonical(package)},
        ]

    def _current(self, record: Dict[str, Any]) -> None:
        """每次接入、验证和应用都重新核对文件路径与精确字节。
        Recheck the path and exact bytes before dispatch, validation, and application.
        """
        path = self._path(record["package"]["document"]["path"])
        if record["applied"]:
            raise GateError("task_consumed", "任务已应用，需重新准备 / Task was applied; prepare a new one")
        try:
            current = path.read_bytes()
        except OSError as error:
            raise GateError("read_failed", "无法重新读取文件 / Cannot reread file") from error
        if path != record["path"] or current != record["original"]:
            raise GateError("stale_revision", "文件或约束已变化，需重新准备 / File or constraints changed; prepare again")

    def dispatch(self, task_id: str, adapter: Callable, messages: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
        """宿主核对完整输入后调用接入程序，成功返回才登记送达回执。
        Verify complete input before invoking the adapter; record delivery only after a successful return.
        """
        record = self._task(task_id)
        self._current(record)
        expected = self.messages(task_id)
        submitted = expected if messages is None else messages
        if submitted != expected:
            raise GateError("context_missing_or_changed", "上下文缺失或被修改 / Context is missing or changed")
        if not callable(adapter):
            raise GateError("invalid_adapter", "接入程序必须可调用 / Adapter must be callable")
        try:
            proposal = adapter(copy.deepcopy(submitted))
        except GateError:
            raise
        except Exception as error:
            raise GateError("adapter_failed", "接入程序执行失败 / Adapter execution failed") from error
        if not isinstance(proposal, dict) or set(proposal) != {"block_id", "revision", "replacement"}:
            raise GateError("invalid_proposal", "提案字段必须恰为 block_id、revision、replacement / Proposal must contain exactly block_id, revision, replacement")
        if not all(isinstance(value, str) for value in proposal.values()):
            raise GateError("invalid_proposal", "提案字段必须是字符串 / Proposal fields must be strings")
        try:
            proposal_hash = _digest(proposal)
        except (TypeError, ValueError) as error:
            raise GateError("invalid_proposal", "提案必须能表示为 UTF-8 JSON / Proposal must be representable as UTF-8 JSON") from error
        receipt_id = uuid.uuid4().hex
        # 回执绑定本次提案，不能换成另一份修改；证据只到接入程序边界。
        # Bind the receipt to this proposal to prevent substitution; evidence stops at the adapter boundary.
        self._receipts[receipt_id] = {
            "task_id": task_id, "request_hash": _digest(submitted),
            "proposal_hash": proposal_hash, "consumed": False,
        }
        return {"task_id": task_id, "receipt_id": receipt_id, "proposal": copy.deepcopy(proposal),
                "evidence": {"level": "adapter_received", "request_hash": _digest(submitted),
                             "model_understanding_verified": False}}

    def _candidate(self, envelope: Dict[str, Any]) -> Dict[str, Any]:
        """检查宿主回执、实际差异、结构和可机械验证的规则，不执行候选代码。
        Check host receipts, actual differences, structure, and mechanical rules without executing candidate code.
        """
        if not isinstance(envelope, dict):
            raise GateError("missing_receipt", "缺少宿主回执 / Missing host receipt")
        record = self._task(envelope.get("task_id"))
        receipt_id = envelope.get("receipt_id")
        receipt = self._receipts.get(receipt_id) if isinstance(receipt_id, str) else None
        if not receipt or receipt["task_id"] != envelope["task_id"]:
            raise GateError("missing_receipt", "回执不属于此任务 / Receipt does not belong to this task")
        if receipt["consumed"]:
            raise GateError("receipt_consumed", "回执已使用 / Receipt has already been used")
        self._current(record)
        proposal = envelope.get("proposal")
        try:
            if _digest(proposal) != receipt["proposal_hash"]:
                raise GateError("proposal_changed", "提案与送达记录不匹配 / Proposal differs from the delivery record")
        except (TypeError, ValueError) as error:
            if isinstance(error, GateError):
                raise
            raise GateError("invalid_proposal", "提案不是有效 JSON / Proposal is not valid JSON") from error
        package = record["package"]
        if proposal["block_id"] != package["target"]["id"]:
            raise GateError("wrong_target", "提案超出允许块 / Proposal targets a different block")
        if proposal["revision"] != package["document"]["revision"]:
            raise GateError("stale_revision", "提案版本不匹配 / Proposal revision does not match")
        if record["parsed"]["unsupported_constraints"]:
            raise GateError("unverified_constraint", "存在尚不能机械验证的约束 / Some constraints cannot yet be checked mechanically")
        block = record["block"]
        replacement = proposal["replacement"]
        # 仅转换新插入部分的换行风格，块外前后缀逐字节保留。
        # Adapt only the inserted text's line endings; preserve surrounding source byte for byte.
        newline = "\r\n" if "\r\n" in block["body"] and "\n" not in block["body"].replace("\r\n", "") else "\n"
        replacement = replacement.replace("\r\n", "\n").replace("\n", newline)
        if not replacement.endswith(newline):
            replacement += newline
        source = record["source"]
        candidate = source[:block["body_start"]] + replacement + source[block["body_end"]:]
        candidate_parsed = _parse(candidate)
        original_tags = [(item["id"], item["tag"]) for item in record["parsed"]["blocks"]]
        candidate_tags = [(item["id"], item["tag"]) for item in candidate_parsed["blocks"]]
        if candidate_tags != original_tags:
            raise GateError("protocol_changed", "不允许改动协议声明 / Protocol declarations cannot change")
        old_tree = ast.parse(source)
        new_tree = ast.parse(candidate)
        index = next((i for i, node in enumerate(old_tree.body)
                      if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == block["symbol"]
                      and block["start_line"] < node.lineno < block["end_line"]), None)
        if index is None or len(old_tree.body) != len(new_tree.body):
            raise GateError("scope_changed", "修改改变了块外结构 / Change affects structure outside the target")
        for i, (old_node, new_node) in enumerate(zip(old_tree.body, new_tree.body)):
            if i == index:
                old_node, new_node = copy.deepcopy(old_node), copy.deepcopy(new_node)
                if not isinstance(new_node, type(old_node)):
                    raise GateError("signature_changed", "必须保留函数类型 / Function type must be preserved")
                old_node.body = []
                new_node.body = []
            if ast.dump(old_node, include_attributes=False) != ast.dump(new_node, include_attributes=False):
                raise GateError("signature_changed" if i == index else "scope_changed",
                                "必须保留函数签名和块外结构 / Preserve the function signature and outside structure")
        for rule in record["parsed"]["constraints"]:
            if rule["kind"] != "forbid_import":
                raise GateError("unverified_constraint", "未知机械规则 / Unknown mechanical rule")
            for node in ast.walk(new_tree):
                imported = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
                if isinstance(node, ast.ImportFrom):
                    # 相对导入缺少包解析信息；星号导入也不能排除被禁止的子模块。
                    # Relative imports lack package-resolution data; star imports cannot exclude forbidden submodules.
                    if node.level:
                        raise GateError("unverified_import", "当前无法核验相对导入 / Relative imports cannot currently be verified")
                    if node.module:
                        imported.append(node.module)
                        for alias in node.names:
                            if alias.name == "*":
                                if any(name.startswith(node.module + ".") for name in rule["modules"]):
                                    raise GateError("unverified_import", "星号导入可能包含受限子模块 / Star import may include a restricted submodule")
                            else:
                                imported.append(node.module + "." + alias.name)
                for name in imported:
                    if any(name == forbidden or name.startswith(forbidden + ".") for forbidden in rule["modules"]):
                        raise GateError("forbidden_import", "违反静态导入约束 / Static import constraint violated: " + name)
        return {"record": record, "receipt": receipt, "text": candidate, "bytes": candidate.encode("utf-8")}

    def validate(self, envelope: Dict[str, Any]) -> Dict[str, Any]:
        """仅返回校验报告和差异，不修改文件。
        Return a validation report and diff without modifying files.
        """
        try:
            result = self._candidate(envelope)
        except GateError as error:
            return {"ok": False, "applied": False, "violations": [{"code": error.code, "message": error.message}], "diff": ""}
        record = result["record"]
        path = record["package"]["document"]["path"]
        diff = "".join(difflib.unified_diff(record["source"].splitlines(keepends=True), result["text"].splitlines(keepends=True),
                                            fromfile="a/" + path, tofile="b/" + path))
        return {"ok": True, "applied": False, "violations": [], "diff": diff,
                "evidence_level": "adapter_received", "model_understanding_verified": False,
                "new_revision": _hash_bytes(result["bytes"])}

    def apply(self, envelope: Dict[str, Any]) -> Dict[str, Any]:
        """重新校验后同目录原子替换；合作锁不隔离任意外部写入者。
        Revalidate and atomically replace in the same directory; the cooperative lock does not isolate arbitrary external writers.
        """
        report = self.validate(envelope)
        if not report["ok"]:
            return report
        record = self._task(envelope["task_id"])
        lock_path = record["path"].with_name(record["path"].name + ".vibedoc-preflight.lock")
        lock_fd = None
        temporary = None
        try:
            lock_fd = os.open(str(lock_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            result = self._candidate(envelope)
            fd, temporary = tempfile.mkstemp(prefix=".vibedoc-preflight-", suffix=".tmp", dir=str(record["path"].parent))
            with os.fdopen(fd, "wb") as stream:
                # 使用跨平台路径接口复制文件模式；部分平台仅支持其中的权限位。
                # Copy the file mode through the cross-platform path API; some platforms support only a subset of its bits.
                os.chmod(temporary, record["mode"])
                stream.write(result["bytes"])
                stream.flush()
                os.fsync(stream.fileno())
            # 替换前再核对一次；本地原子替换不构成针对非合作进程的比较并交换。
            # Recheck immediately before replacement; local atomic replacement is not compare-and-swap against noncooperating processes.
            self._current(record)
            os.replace(temporary, record["path"])
            temporary = None
            result["receipt"]["consumed"] = True
            record["applied"] = True
            report["applied"] = True
        except GateError as error:
            report = {"ok": False, "applied": False, "violations": [{"code": error.code, "message": error.message}], "diff": ""}
        except OSError as error:
            report = {"ok": False, "applied": False, "violations": [{"code": "write_failed", "message": str(error)}], "diff": ""}
        finally:
            # 清理失败不能掩盖实际提交结果；留下的临时文件或锁会在报告中明确提示。
            # Cleanup failures must not obscure the commit outcome; report leftover temporary files or locks explicitly.
            cleanup_warnings = []
            if temporary is not None:
                try:
                    Path(temporary).unlink(missing_ok=True)
                except OSError as error:
                    cleanup_warnings.append({"code": "temporary_cleanup_failed", "message": str(error)})
            if lock_fd is not None:
                try:
                    os.close(lock_fd)
                except OSError as error:
                    cleanup_warnings.append({"code": "lock_close_failed", "message": str(error)})
                try:
                    lock_path.unlink(missing_ok=True)
                except OSError as error:
                    cleanup_warnings.append({"code": "lock_cleanup_failed", "message": str(error)})
            if cleanup_warnings:
                report["cleanup_warnings"] = cleanup_warnings
        return report
