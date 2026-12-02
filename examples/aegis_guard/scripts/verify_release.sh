#!/usr/bin/env bash
# AegisGuard End-to-End Protocol & Release Verification Pipeline (Shell Showcase)
# Demonstrates shell header cards, strict mode flags, env capsules, @AI:* stage blocks, and live Preflight Gate checks.

set -euo pipefail

export AEGIS_ENV="${1:-showcase}"
export GATEWAY_PORT="${AEGIS_PORT:-8765}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${PROJECT_DIR}/../.." && pwd)"

# @AI:CONTEXT [Release pipeline orchestrating environment checks, mechanical preflight verification, and smoke tests]

# @AI:CONSTRAINT [Must verify Python 3.9+ runtime and run Preflight Gate in an isolated temporary directory]

# ==========================================
# Step 1: Environment & Parser Integrity Check
# ==========================================
check_environment() {
  echo "[1/3] Checking Python 3.9+ runtime and VibeDoc protocol parser..."
  python3 --version
  if [[ ! -f "${REPO_ROOT}/core/parser.py" ]]; then
    echo "Error: Missing core/parser.py in repository root (${REPO_ROOT})" >&2
    exit 1
  fi
}

# @AI:LOCK [Step 2: Preflight Gate verification of @AI:LOCK and FORBID_IMPORT must never be bypassed]
run_preflight_gate_check() {
  echo "[2/3] Running mechanical Preflight Gate verification on scripts/guardrail_engine.py..."
  local tmp_ws
  tmp_ws="$(mktemp -d)"
  trap 'rm -rf "${tmp_ws:-}"' RETURN
  cp "${PROJECT_DIR}/scripts/guardrail_engine.py" "${tmp_ws}/guardrail_engine.py"

  PYTHONPATH="${REPO_ROOT}" python3 - "${tmp_ws}" <<'PY'
import sys
from pathlib import Path
from experiments.preflight_lab.gate import ConstraintGate, GateError

ws = Path(sys.argv[1])
gate = ConstraintGate(ws)

# 1. Verify that @AI:LOCK block 'redact_sensitive_tokens' cannot be prepared for editing
try:
    gate.prepare("guardrail_engine.py", "redact_sensitive_tokens", task="Attempt to edit locked PII redactor")
    raise SystemExit("FAIL: Locked block should have been rejected!")
except GateError as err:
    print(f"  [PASS] @AI:LOCK protection verified ({err.code}): {err.message}")

# 2. Verify that a forbidden import ('import requests') inside @AI:EDIT is rejected
pkg = gate.prepare("guardrail_engine.py", "evaluate_prompt_policy", task="Test forbidden import interception")
bad_replacement = pkg["target"]["source"].replace(
    "sanitized = redact_sensitive_tokens(user_prompt)",
    "import requests\n    sanitized = redact_sensitive_tokens(user_prompt)"
)
bad_env = gate.dispatch(pkg["task_id"], lambda msgs: {
    "block_id": "evaluate_prompt_policy",
    "revision": pkg["document"]["revision"],
    "replacement": bad_replacement,
})
bad_report = gate.validate(bad_env)
assert not bad_report["ok"], "Forbidden import should have been rejected!"
print(f"  [PASS] @AI:CONSTRAINT FORBID_IMPORT verified ({bad_report['violations'][0]['code']})")

# 3. Verify that a compliant edit to @AI:EDIT 'evaluate_prompt_policy' passes and applies cleanly
good_pkg = gate.prepare("guardrail_engine.py", "evaluate_prompt_policy", task="Lower review threshold to 0.20")
good_replacement = good_pkg["target"]["source"].replace("risk_score >= 0.25", "risk_score >= 0.20")
good_env = gate.dispatch(good_pkg["task_id"], lambda msgs: {
    "block_id": "evaluate_prompt_policy",
    "revision": good_pkg["document"]["revision"],
    "replacement": good_replacement,
})
applied = gate.apply(good_env)
assert applied["ok"] and applied["applied"], "Compliant edit should have succeeded!"
print("  [PASS] @AI:EDIT compliant patch validated and applied in isolated workspace")
PY
}
# @AI:END

# @AI:EDIT [Step 3: Multi-Language Runtime Smoke Suite — Add custom policy benchmark vectors here]
run_gateway_smoke_suite() {
  echo "[3/3] Executing runtime smoke tests for Python engine and ES Module dispatcher..."
  python3 "${PROJECT_DIR}/scripts/guardrail_engine.py" --dry-run
  if command -v node >/dev/null 2>&1; then
    node --check "${PROJECT_DIR}/scripts/edge_dispatcher.js"
    echo "  [PASS] Node.js ES Module syntax verified: scripts/edge_dispatcher.js"
  fi
}
# @AI:END

# ==========================================
# Step 4: Execute Showcase Verification Pipeline
# ==========================================
main() {
  check_environment
  run_preflight_gate_check
  run_gateway_smoke_suite
  echo "Done! All AegisGuard @AI:* protocol checks passed (ENV=${AEGIS_ENV}, PORT=${GATEWAY_PORT})."
}

# @AI:SKIP [Maintainer note: optional Docker build step omitted for zero-dependency local demo]

main "$@"
