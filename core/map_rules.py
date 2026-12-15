"""Project-scoped module import rules, separate from source and graph layout."""

import hashlib
import json
import re
import stat
import threading
from pathlib import Path

from core.platform_utils import get_user_data_dir
from core.review_store import atomic_write_bytes


_VERSION = 1
_MAX_BYTES = 2 * 1024 * 1024
_DIGEST = re.compile(r"[0-9a-f]{64}")
_LOCK = threading.Lock()


class RevisionConflict(Exception):
    """The rule set changed after the editor loaded it."""


def is_digest(value) -> bool:
    return isinstance(value, str) and _DIGEST.fullmatch(value) is not None


def _unique_fields(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError("Duplicate field")
    return result


def decode(raw: bytes) -> dict:
    """Reject ambiguous JSON in both submitted and persisted rules."""
    if len(raw) > _MAX_BYTES:
        raise ValueError("Rules too large")
    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
    except RecursionError as exc:
        raise ValueError("Excessive nesting") from exc
    if not isinstance(doc, dict):
        raise ValueError("Expected an object")
    return doc


def _module(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= 512 or not value.strip()
            or re.search(r"[\\\x00-\x1f\x7f-\x9f]|^[A-Za-z]:", value)
            or any(part in ("", ".", "..") for part in value.split("/"))):
        raise ValueError("Invalid module ID")
    value.encode("utf-8")  # Reject lone surrogates. Preserve valid Unicode names as-is.
    return value


def _validate(rules):
    if not isinstance(rules, list) or len(rules) > 128:
        raise ValueError("Invalid rule count")
    modes, pairs = {}, set()
    for rule in rules:
        if not isinstance(rule, dict) or rule.keys() != {"kind", "from", "to"}:
            raise ValueError("Invalid rule fields")
        source, target = _module(rule["from"]), _module(rule["to"])
        kind = rule["kind"]
        if kind not in ("allow", "deny") or modes.setdefault(source, kind) != kind:
            raise ValueError("Use either an allow list or a deny list per source module")
        if source == target or (source, target) in pairs:
            raise ValueError("Duplicate or self-directed rule")
        pairs.add((source, target))


def _file(project_id: str) -> Path:
    if not is_digest(project_id):
        raise ValueError("Invalid project ID")
    folder = get_user_data_dir() / "map_rules"
    target = folder / (project_id + ".json")
    for path, expected in ((folder, stat.S_ISDIR), (target, stat.S_ISREG)):
        try:
            info = path.lstat()
        except FileNotFoundError:
            break
        if not expected(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise OSError("Invalid rule storage location")
    return target


def _encode(rules):
    return json.dumps({"version": _VERSION, "rules": rules}, sort_keys=True,
                      ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _read(target: Path) -> list:
    try:
        with target.open("rb") as stream:
            doc = decode(stream.read(_MAX_BYTES + 1))
        if (doc.keys() != {"version", "rules"} or type(doc["version"]) is not int
                or doc["version"] != _VERSION):
            raise ValueError("Unknown rule format")
        _validate(doc["rules"])
        return doc["rules"]
    except FileNotFoundError:
        return []
    except ValueError as exc:
        # A damaged or newer file must never look like an empty set ready for overwrite.
        raise OSError("Unreadable saved rules") from exc


def _result(rules):
    return {"rules": rules, "revision": hashlib.sha256(_encode(rules)).hexdigest()}


def load_rules(project_id: str) -> dict:
    with _LOCK:
        return _result(_read(_file(project_id)))


def save_rules(project_id: str, revision: str, rules: list) -> dict:
    """Atomically compare and replace across concurrent desktop HTTP requests."""
    if not is_digest(revision):
        raise ValueError("Invalid rule revision")
    _validate(rules)
    with _LOCK:
        target = _file(project_id)
        previous = _read(target)
        if revision != _result(previous)["revision"]:
            raise RevisionConflict()
        if rules != previous:
            atomic_write_bytes(target, _encode(rules))
        return _result(rules)
