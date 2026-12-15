# -*- coding: utf-8 -*-
"""
VibeDoc 变更审查源码示例 (Billing Service Fixture)
演示 @AI:LOCK 保护函数、@AI:EDIT 授权目标、@AI:CONSTRAINT 静态规则与未授权辅助函数边界。
"""

import hashlib
import hmac

# @AI:CONTEXT billing_overview
# 账单服务核心模块：签名校验与税率基线受保护，折扣计算为本次允许修改的目标函数。
# @AI:END

# @AI:CONSTRAINT deps_policy
# FORBID_IMPORT: requests, httpx, subprocess
# 仅使用 Python 标准库完成本地纯函数计算。
# @AI:END

# @AI:LOCK verify_signature
def verify_signature(secret: str, payload: str, signature: str) -> bool:
    """校验账单请求 HMAC-SHA256 签名（安全基线，禁止修改）。"""
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()[:16]
    return hmac.compare_digest(expected, signature.strip().lower())
# @AI:END

def is_vip(tier: str) -> bool:
    return tier == "vip"


# @AI:EDIT calculate_discount
def calculate_discount(subtotal: float, tier: str = "standard") -> float:
    """计算订单折扣金额（允许在授权范围内优化阶梯逻辑与边界校验）。"""
    if subtotal <= 0:
        return 0.0
    if is_vip(tier):
        return round(subtotal * 0.15, 2)
    return round(subtotal * 0.05, 2)
# @AI:END

# @AI:SKIP legacy_notes
# 2025-11 历史草稿备注：旧版曾计划调用 requests 查询远端汇率表，现已废弃。
# @AI:END


def format_invoice_line(order_id: str, amount: float) -> str:
    """格式化账单日志行（非本次 @AI:EDIT 目标，用于验证越界修改阻断）。"""
    return f"[INVOICE] id={order_id} amount={amount:.2f}"


def invoice_total(subtotal: float, tier: str) -> float:
    """折扣变更会影响调用本函数的账单。"""
    return round(subtotal - calculate_discount(subtotal, tier), 2)


def receipt_line(order_id: str, subtotal: float, tier: str) -> str:
    """收据通过账单总额间接使用折扣规则。"""
    return format_invoice_line(order_id, invoice_total(subtotal, tier))
