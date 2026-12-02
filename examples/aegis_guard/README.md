---
title: AegisGuard — Live Demo & Presenter Walkthrough Guide
owner: Platform Security & Agent Infrastructure Team
status: Active Showcase
tags: [demo-guide, walkthrough, preflight-gate, ai-protocol]
description: Step-by-step presenter script for demonstrating VibeDoc and the @AI:* protocol to engineering teams.
---

# AegisGuard · Live Presenter Walkthrough Guide

This document provides a **ready-to-present 5-minute demonstration script** showcasing how **VibeDoc** and the **`@AI:*` Protocol** solve the hardest problem in AI-assisted software engineering: **letting AI iterate rapidly on business logic without breaking critical security or architectural invariants**.

> [!TIP] Quick Start for Presenters
> You can present this showcase in two ways:
> 1. **Visual Architecture Tour** inside the VibeDoc desktop/web editor (`python3 app.py`)
> 2. **Live Mechanical Verification** in the terminal (`bash examples/aegis_guard/scripts/verify_release.sh`)

---

## Step 1: Show the Plain-Text Architecture Blueprint (`.txt`)

Open `references/system_blueprint.txt` in VibeDoc to demonstrate how a 100% plain-text file renders into a structured architectural view:

1. Point out the **`📄 HEADER` Banner Card** parsed automatically from the `====` ASCII border.
2. Show the 5 semantic `@AI:*` cards in action:
   - **`@AI:CONTEXT`** (Blue) — High-level architectural background for both humans and LLMs.
   - **`@AI:CONSTRAINT`** (Red) — Pinned non-negotiable rules (`FORBID_IMPORT: requests, urllib3, httpx, openai`).
   - **`@AI:LOCK`** (Amber, Collapsed) — `verify_enclave_attestation()` and `seal_audit_record()` hide their internal implementation lines by default, exposing only the function signature, docstring purpose, and **SHA-256 fingerprint**.
   - **`@AI:EDIT`** (Green, Expanded Focus) — `plan_context_window_budget()` is highlighted in full so the developer and AI know exactly where changes belong.
   - **`@AI:SKIP`** (Muted Gray) — Personal scratchpad notes that are stripped out during hard context compilation.

---

## Step 2: Explore Cross-Language Code & Call Graphs (`.py`, `.js`, `.sh`)

Click through the implementation modules in `scripts/` and watch the **🗺️ Flowchart Directory** update in real time:

| File to Open | What to Highlight to Your Audience |
| :--- | :--- |
| `scripts/guardrail_engine.py` | **Strict Explicit-Block Python**: Uses `# @AI:TAG <id>` and `# @AI:END`. Notice how `evaluate_prompt_policy()` (`@AI:EDIT`) automatically shows **`call()` dependency arrows** to `redact_sensitive_tokens()` and `compute_audit_fingerprint()` (`@AI:LOCK`). |
| `scripts/edge_dispatcher.js` | **JavaScript ES Module**: Renders the `⚡ HEADER` card with ES module imports (`node:crypto`), locked HMAC signature verification, and cross-function call edges from `dispatchAgentTurn()`. |
| `scripts/verify_release.sh` | **Interactive Shell Pipeline**: Renders the `🐚 HEADER` card (`set -euo pipefail` + exported env pills), stage cards, and cross-file links (`🔗 scripts/guardrail_engine.py`). Toggle **💡 Shell Tips** in the top bar (or hold <kbd>Alt</kbd>/<kbd>Opt</kbd>) to hover over shell builtins! |
| `references/policy_matrix.md` | **Executable Markdown Spec**: Combines GitHub alerts, threat tables, and embedded `@AI:*` protocol blocks inside fenced code blocks. |

---

## Step 3: Live Terminal Demo — Mechanical Preflight Gate

Run the automated release verification script to show the `@AI:*` protocol being **mechanically enforced** (no LLM API key required):

```bash
# Run the complete AegisGuard verification pipeline:
bash examples/aegis_guard/scripts/verify_release.sh
```

Or run an interactive single-block preflight check on `scripts/guardrail_engine.py` using `experiments.preflight_lab`:

```bash
# 1. Create an isolated temporary workspace with guardrail_engine.py
demo_dir="$(mktemp -d)"
cp examples/aegis_guard/scripts/guardrail_engine.py "$demo_dir/guardrail_engine.py"

# 2. Prepare the governed context package for the @AI:EDIT block 'evaluate_prompt_policy'
python3 -m experiments.preflight_lab prepare \
  --workspace "$demo_dir" \
  --file guardrail_engine.py \
  --block evaluate_prompt_policy \
  --task "Flag prompts exceeding 80% of max_chars as 'elevated_length' while preserving signature."
```

---

## Step 4: Governance Summary Block

# @AI:CONTEXT
# Presenters can click this card in VibeDoc to demonstrate inline vs. modal block editing.
# Switching between Inline Editor and Popup Modal in the top toolbar preserves unsaved draft changes.

# @AI:CONSTRAINT
# Demo files must remain 100% self-contained, English-only, and executable with Python 3.9+ standard library.
