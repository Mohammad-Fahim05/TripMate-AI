"""Strict Decimal utilities for INR monetary calculations (zero float usage)."""

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

INR_QUANTUM = Decimal("0.01")


def to_decimal(value: object, *, field_name: str = "amount") -> Decimal:
    """Convert an int, str, or Decimal into a finite Decimal; reject float and bool."""
    if isinstance(value, bool):
        raise ValueError(f"{field_name} cannot be a boolean")
    if isinstance(value, float):
        raise ValueError(f"{field_name} cannot be a float; provide Decimal or string")
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, (int, str)):
        raw = str(value).strip().replace(",", "")
        if not raw:
            raise ValueError(f"{field_name} cannot be empty")
        try:
            dec = Decimal(raw)
        except InvalidOperation as exc:
            raise ValueError(f"{field_name} is not a valid decimal number: {value!r}") from exc
    else:
        raise ValueError(f"{field_name} has unsupported type {type(value).__name__}")

    if not dec.is_finite():
        raise ValueError(f"{field_name} must be finite")
    return dec


def quantize_inr(amount: Decimal) -> Decimal:
    """Round an INR Decimal value to 2 decimal places using ROUND_HALF_UP."""
    if not isinstance(amount, Decimal) or not amount.is_finite():
        raise ValueError("amount must be a finite Decimal")
    return amount.quantize(INR_QUANTUM, rounding=ROUND_HALF_UP)


def ceil_div(numerator: int, denominator: int) -> int:
    """Exact integer ceiling division without floating-point arithmetic."""
    if denominator <= 0:
        raise ValueError("denominator must be > 0")
    return (numerator + denominator - 1) // denominator
