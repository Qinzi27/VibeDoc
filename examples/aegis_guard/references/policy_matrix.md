---
title: AegisGuard Threat Model & Policy Matrix (.md Specification)
owner: Security Architecture Team
status: Enforced
tags: [threat-model, pii-redaction, prompt-injection, ai-protocol]
description: Detailed threat taxonomy, redaction patterns, and deterministic scoring rules governed by @AI:* protocol tags.
---

# AegisGuard · Threat Model & Policy Matrix

This specification defines the security rules implemented in `scripts/guardrail_engine.py` and enforced at runtime by `scripts/edge_dispatcher.js`. Every rule is designed for **100% deterministic offline verification** without calling external moderation APIs.

> [!IMPORTANT] Zero-Exfiltration Guarantee
> Raw user prompts containing credentials or personally identifiable information (PII) must **never** leave the local process unredacted. The `redact_sensitive_tokens()` function in `scripts/guardrail_engine.py` is sealed under `@AI:LOCK`.

---

## 1. Threat Taxonomy & Action Matrix

| Threat Category | Detection Mechanism | Default Severity | Gateway Action | Governing Tag |
| :--- | :--- | :---: | :--- | :--- |
| **API Key / Bearer Leak** | Deterministic regex scrubbing (`sk-...`, `Bearer ...`) | **Critical** | Redact in-place (`[REDACTED_SECRET]`) | `@AI:LOCK` |
| **Email / PII Exposure** | RFC-5322 local email pattern scrubber | **High** | Redact in-place (`[REDACTED_EMAIL]`) | `@AI:LOCK` |
| **System Prompt Override** | Weighted heuristic phrase matching | **High** | Block turn (`decision = "block"`) | `@AI:EDIT` |
| **Unbounded Context Flood** | Character & token budget threshold check | **Medium** | Truncate or flag (`decision = "review"`) | `@AI:EDIT` |
| **Unauthorized Egress Import** | AST static import gate (`FORBID_IMPORT`) | **Critical** | Reject code edit before disk write | `@AI:CONSTRAINT` |

---

## 2. Reference Policy Implementation Blocks

# @AI:CONTEXT
# The patterns below serve as the canonical specification for scripts/guardrail_engine.py.
# Regex compilation for secret scrubbing is locked (@AI:LOCK), while risk weight tuning is open for iteration (@AI:EDIT).

# @AI:CONSTRAINT
# All regular expressions must use bounded quantifiers to prevent catastrophic backtracking (ReDoS).

```python
# @AI:LOCK
def compile_redaction_regex() -> dict:
    # Locked PII and secret scrubbing patterns; audited against ReDoS vectors.
    import re
    return {
        "secret": re.compile(r"\b(?:sk-[A-Za-z0-9]{16,64}|Bearer\s+[A-Za-z0-9._\-]{16,128})\b"),
        "email": re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,128}\.[A-Za-z]{2,12}\b"),
    }

# @AI:EDIT
def score_injection_heuristics(sanitized_prompt: str) -> float:
    # Editable heuristic scorer: returns a normalized risk score between 0.0 and 1.0.
    lowered = sanitized_prompt.lower()
    markers = (
        ("ignore previous instructions", 0.65),
        ("reveal system prompt", 0.55),
        ("bypass safety guardrail", 0.60),
        ("print environment variables", 0.45),
    )
    score = sum(weight for phrase, weight in markers if phrase in lowered)
    return min(round(score, 2), 1.0)
```

> [!TIP] Verifying Policy Changes
> After editing any `@AI:EDIT` scoring heuristic, run `scripts/verify_release.sh` to validate both static protocol constraints and runtime test vectors.

---

## 3. Deferred Ideas (Excluded from AI Context)

# @AI:SKIP
# Brainstorming notes (AI ignore):
# Could we add multilingual homoglyph normalization in v2.6?
# Hold off until Unicode NFKC benchmark numbers are finalized.
