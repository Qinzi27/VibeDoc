"""Example caller for cross-file impact review. No network or file I/O."""

from ..billing_service import calculate_discount, format_invoice_line


def order_summary(order_id: str, subtotal: float, tier: str) -> str:
    """Apply the current discount before formatting an invoice."""
    savings = calculate_discount(subtotal, tier)
    return format_invoice_line(order_id, round(subtotal - savings, 2))
