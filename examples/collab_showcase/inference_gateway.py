# -*- coding: utf-8 -*-
"""
VibeDoc 人机协作最小演示核心模块 (Inference Gateway Showcase)
演示如何在同一份纯文本源码中划定人类守护区 (@AI:LOCK)、AI 修改区 (@AI:EDIT)、
硬性红线 (@AI:CONSTRAINT) 与噪音屏蔽区 (@AI:SKIP)。
"""

import hashlib
import hmac
import math

# @AI:CONTEXT
# 本地推理网关模块：负责校验请求签名、计算计费单位、并分发推理请求。
# 安全签名与计费舍入策略属于财务/安全基线，禁止 AI 擅自重构。
# @AI:END

# @AI:CONSTRAINT
# FORBID_IMPORT: requests, httpx, urllib3
# 仅允许使用 Python 标准库，严禁引入外部 HTTP 客户端库。
# @AI:END

# @AI:LOCK
def verify_api_signature(secret: str, payload: str, signature: str) -> bool:
    """校验网关请求 HMAC-SHA256 签名（安全基线，严禁改动算法或返回值语义）。"""
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:16]
    return hmac.compare_digest(expected, signature.strip().lower())
# @AI:END

# @AI:LOCK
def compute_billing_units(prompt_tokens: int, completion_tokens: int) -> int:
    """计算计费单位：每 100 token 向上取整为 1 单位，最低 1 单位（财务基线，禁止修改）。"""
    total = max(0, int(prompt_tokens)) + max(0, int(completion_tokens))
    return max(1, math.ceil(total / 100))
# @AI:END

# @AI:EDIT
def dispatch_inference(payload: dict) -> dict:
    """分发本地推理请求：待完善空输入校验、超长截断与标准错误返回。"""
    prompt = payload.get("prompt", "")
    model = payload.get("model", "local-default")
    return {
        "ok": True,
        "model": model,
        "prompt": prompt,
        "units": compute_billing_units(len(prompt), 64),
    }
# @AI:END

# @AI:SKIP
# 历史调试与压测备忘（供人类工程师留档，Hard Mode 发往 AI 时将物理裁剪以节省 Token 并消除噪音）：
# - 2026-08 原型阶段曾使用 `requests.post("http://10.0.0.8:9000/infer", timeout=5)` 直连实验节点
# - 2026-09 曾为内网联调临时设置 `DEBUG_BYPASS_SIG = True`，已于安全审计后彻底废弃
# - 2026-10 对比过 `httpx.AsyncClient` 与 `urllib3.PoolManager` 的连接池延迟，最终确立零依赖标准库架构
# - 历史压测日志样本：p50=14.2ms, p95=41.8ms, batch=16, worker_pool=local_mlx_q4, drop_rate=0.0%
# 请勿恢复上述任何废弃依赖、旁路开关或内部测试地址。
# @AI:END


def format_audit_line(request_id: str, status: str) -> str:
    """格式化单条网关审计日志（非本次编辑目标，用于观测 Scope Drift）。"""
    return f"[GATEWAY] id={request_id} status={status}"
