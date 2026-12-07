from __future__ import annotations

from decimal import Decimal, InvalidOperation

from ..errors import ValidationError


def parse_amount(value) -> int:
    """Parse a positive amount with at most 2 decimals into integer cents (no float drift)."""
    try:
        d = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise ValidationError("Invalid amount.") from None
    if not d.is_finite():
        raise ValidationError("Invalid amount.")
    if d <= 0:
        raise ValidationError("Amount must be greater than zero.")
    if d != d.quantize(Decimal("0.01")):
        raise ValidationError("Amount can have at most 2 decimal places.")
    return int(d * 100)


def parse_non_negative(value) -> int:
    try:
        return 0 if Decimal(str(value)) == 0 else parse_amount(value)
    except InvalidOperation:
        raise ValidationError("Invalid amount.") from None


def format_cents(cents: int) -> str:
    return f"${cents / 100:,.2f}"
