"""Compare the bundled PBMC3K example with independently derived R membership calls."""

import csv
import hashlib
import io
from pathlib import Path
from typing import Any, Dict, Optional


REFERENCE_PATH = Path(__file__).resolve().parents[1] / "examples/review_showcase/pbmc3k/reference_membership.csv"
SOURCE_URL = "https://www.10xgenomics.com/datasets/3-k-pbm-cs-from-a-healthy-donor-1-standard-1-1-0"
# The reproducible R workflow and the input archive hash are recorded alongside the CSVs.
METRICS_SHA256 = "1d64a4aa907461ef1df6f439766772796f067a176ba03413f41b04e00f3d80a3"
REFERENCE_SHA256 = "ef5c942eb3e965156d3ed4e6fb3f9445b54c7996a983fd7c813e736a755cb9e9"
IDENTITY_FIELDS = ("dataset_id", "sample_id", "cell_id")
BASELINE = {
    "schema_version": 1, "dataset_id": "PBMC3K", "min_features": 200,
    "max_mito_pct": 5, "mito_unit": "percent", "missing_policy": "error",
}
CANDIDATE = {**BASELINE, "min_features": 500, "max_mito_pct": 10}
_TRANSITIONS = {
    (True, True): "always_retained", (True, False): "newly_excluded",
    (False, True): "newly_retained", (False, False): "always_excluded",
}


def _identity(record: dict) -> tuple:
    return tuple(record[key] for key in IDENTITY_FIELDS)


def _reference_calls(raw: bytes) -> dict:
    rows = csv.DictReader(io.StringIO(raw.decode("utf-8")))
    flags = {"TRUE": True, "FALSE": False, "1": True, "0": False}
    return {
        _identity(row): (flags[row["baseline_kept"].upper()], flags[row["candidate_kept"].upper()])
        for row in rows
    }


def _disagreements(preview: dict, expected: dict) -> set:
    """Check both the per-cell verdicts and the full lists the user can export."""
    actual = {}
    differences = set()
    for row in preview["records"]:
        key = _identity(row["identity"])
        pair = (row["baseline_passed"], row["candidate_passed"])
        if key in actual or pair != expected.get(key) or row["transition"] != _TRANSITIONS[pair]:
            differences.add(key)
        actual[key] = pair
    differences.update(expected.keys() - actual.keys())

    groups = {name: set() for name in ("baseline_retained", "candidate_retained", *_TRANSITIONS.values())}
    for key, pair in expected.items():
        groups[_TRANSITIONS[pair]].add(key)
        if pair[0]:
            groups["baseline_retained"].add(key)
        if pair[1]:
            groups["candidate_retained"].add(key)
    for name, members in groups.items():
        listed = set()
        for item in preview["sets"][name]:
            key = _identity(item)
            if key in listed:
                differences.add(key)
            listed.add(key)
        differences.update(members ^ listed)
    return differences


def reference_is_current(check: dict) -> bool:
    """A historical VERIFIED receipt only covers these exact reference and metrics bytes."""
    try:
        return (check.get("reference_digest") == REFERENCE_SHA256
                and check.get("expected_input_digest") == METRICS_SHA256
                and hashlib.sha256(REFERENCE_PATH.read_bytes()).hexdigest() == REFERENCE_SHA256)
    except OSError:
        return False


def compare_reference(preview: Dict[str, Any]) -> Optional[dict]:
    if not preview.get("ok"):
        return None
    baseline, candidate = preview["baseline_config"], preview["candidate_config"]
    metrics_match = preview["input_digest"] == preview["baseline_input_digest"] == METRICS_SHA256
    if not metrics_match and "PBMC3K" not in (baseline["dataset_id"], candidate["dataset_id"]):
        return None
    check = {
        "status": "INPUT_CHANGED", "metrics_match": metrics_match, "compared_cells": 0,
        "expected_input_digest": METRICS_SHA256, "expected_reference_digest": REFERENCE_SHA256,
        "reference_method": "R / Matrix", "source_url": SOURCE_URL,
    }
    if not metrics_match:
        return check
    if baseline != BASELINE or candidate != CANDIDATE:
        check["status"] = "NOT_APPLICABLE"
        return check

    check["status"] = "REFERENCE_UNAVAILABLE"
    try:
        raw = REFERENCE_PATH.read_bytes()
    except OSError:
        return check
    check["reference_digest"] = hashlib.sha256(raw).hexdigest()
    if check["reference_digest"] != REFERENCE_SHA256:
        return check

    expected = _reference_calls(raw)
    differences = _disagreements(preview, expected)
    check.update(status="MISMATCH" if differences else "VERIFIED", compared_cells=len(expected),
                 mismatch_count=len(differences))
    if differences:
        check["mismatch_examples"] = [dict(zip(IDENTITY_FIELDS, key)) for key in sorted(differences)[:5]]
    return check
