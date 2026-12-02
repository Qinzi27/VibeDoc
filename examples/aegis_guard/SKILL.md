---
name: aegis-guard
title: AegisGuard — Local-First AI Agent Safety & Telemetry Gateway
owner: Platform Security & Agent Infrastructure Team
status: Production Ready
version: 2.4.0
tags: [ai-protocol, agent-safety, zero-trust, local-inference, vibe-coding]
description: Zero-dependency local safety gateway, PII redaction engine, and cryptographic audit pipeline for autonomous AI agents governed by @AI:* protocol boundaries.
---

# AegisGuard · Local-First AI Agent Safety Gateway

**AegisGuard** is a complete, multi-language reference project demonstrating how human architects and autonomous coding agents collaborate safely using the **`@AI:*` Protocol** (`@AI:CONTEXT`, `@AI:CONSTRAINT`, `@AI:LOCK`, `@AI:EDIT`, `@AI:SKIP`, and `@AI:END`).

It combines ==zero-egress PII sanitization==, *deterministic cryptographic audit trails*, ~~legacy cloud telemetry~~, and **portable preflight verification** across Markdown specs, plain-text blueprints, Python engines, ES Modules, and Shell pipelines.

> [!IMPORTANT] Core Governance Principle
> Cryptographic verification, PII redaction, and process isolation are sealed inside `@AI:LOCK` blocks. Autonomous agents are strictly scoped to iterate on `@AI:EDIT` policy heuristics while mechanical preflight gates enforce `@AI:CONSTRAINT` rules before any disk write occurs.

---

## 1. Project Architecture & File Map

```text
aegis_guard/
├── SKILL.md                           # AI Skill manifest, protocol matrix & cross-file workflow map
├── README.md                          # Live Presenter Walkthrough & CLI preflight verification guide
├── references/
│   ├── system_blueprint.txt           # Plain-text (.txt) system blueprint with ==== banners & @AI:* blocks
│   └── policy_matrix.md               # Markdown (.md) threat model, rule definitions & embedded protocol specs
└── scripts/
    ├── guardrail_engine.py            # Python (.py) strict explicit-block engine (Preflight Gate ready)
    ├── edge_dispatcher.js             # JavaScript (.js) ES Module zero-trust loopback RPC router
    └── verify_release.sh              # Bash (.sh) end-to-end preflight & smoke verification pipeline
```

> [!TIP] Interactive Navigation in VibeDoc
> Click any file badge below (such as `scripts/guardrail_engine.py` or `references/system_blueprint.txt`) or click the `🔗` dependency badges inside the **🗺️ Flowchart Directory** on the left to jump directly between modules.

---

## 2. Multi-Language `@AI:*` Protocol Coverage Matrix

| Module Path | Format | `@AI:CONSTRAINT` Invariants | `@AI:LOCK` Protected Primitives | `@AI:EDIT` Agent Targets |
| :--- | :---: | :--- | :--- | :--- |
| `references/system_blueprint.txt` | `.txt` | Zero external network calls; deterministic token accounting | `verify_enclave_attestation()`, `seal_audit_record()` | `plan_context_window_budget()` |
| `references/policy_matrix.md` | `.md` | Strict reversible plain-text spec; no silent rule bypass | `compile_redaction_regex()` | `score_injection_heuristics()` |
| `scripts/guardrail_engine.py` | `.py` | `FORBID_IMPORT: requests, urllib3, httpx, openai, anthropic` | `redact_sensitive_tokens()`, `compute_audit_fingerprint()` | `evaluate_prompt_policy()` |
| `scripts/edge_dispatcher.js` | `.js` | Loopback-only (`127.0.0.1`); constant-time HMAC check | `verifyHmacSignature()`, `invokeGuardrailRpc()` | `dispatchAgentTurn()` |
| `scripts/verify_release.sh` | `.sh` | Require Python 3.9+ & isolated temp workspace verification | `run_preflight_gate_check()` | `run_gateway_smoke_suite()` |

---

## 3. Iteration Roadmap & Verification Checklist

- [x] Seal PII token redaction and SHA-256 audit fingerprinting inside `@AI:LOCK` blocks in `scripts/guardrail_engine.py`
- [x] Enforce static import ban (`FORBID_IMPORT`) via `@AI:CONSTRAINT` and verify with `experiments.preflight_lab`
  - [x] Reject unauthorized edits to `@AI:LOCK` functions (`redact_sensitive_tokens`, `compute_audit_fingerprint`)
  - [x] Reject forbidden network client imports (`requests`, `urllib3`, `httpx`, `openai`)
- [x] Wire Node.js HMAC-SHA256 loopback dispatcher in `scripts/edge_dispatcher.js`
- [x] Automate end-to-end release verification in `scripts/verify_release.sh`
- [ ] Fine-tune multi-turn prompt risk weights inside `@AI:EDIT` (`evaluate_prompt_policy`)

---

## 4. Skill-Level Protocol Declarations

# @AI:CONTEXT
# AegisGuard separates immutable security mechanisms from adaptive policy heuristics.
# Security engineers own all @AI:LOCK primitives in scripts/guardrail_engine.py and scripts/edge_dispatcher.js.
# Coding agents are authorized to refine @AI:EDIT scoring and routing functions without altering function signatures.

# @AI:CONSTRAINT
# All gateway components must operate 100% offline using standard library primitives.
# Never introduce external HTTP clients (FORBID_IMPORT: requests, urllib3, httpx, openai) or modify @AI:LOCK blocks.

```python
# @AI:LOCK
def verify_gateway_contract(schema_version: str = "2.4.0") -> bool:
    # Immutable contract check; ensures downstream skills match the locked telemetry schema.
    return schema_version.startswith("2.")

# @AI:EDIT
def summarize_gateway_health(total_requests: int, blocked_count: int) -> dict:
    # Target for agent iteration: compute block rate and status tier for dashboard reporting.
    safe_total = max(total_requests, 1)
    block_rate = round(blocked_count / safe_total, 4)
    return {"status": "healthy" if block_rate < 0.25 else "elevated", "block_rate": block_rate}
```

> [!WARNING] Mechanical Preflight Enforcement
> When modifying `scripts/guardrail_engine.py` through the Preflight Gate (`python3 -m experiments.preflight_lab`), any attempt to alter a `@AI:LOCK` block, change a public function signature, or import a forbidden package is automatically rejected before touching disk.

# @AI:SKIP
# Maintainer scratchpad (AI ignore):
# Exploring optional eBPF socket filters for Linux container deployments in v3.0.
# Do not generate or wire any eBPF or kernel module code in the v2.4 branch.
