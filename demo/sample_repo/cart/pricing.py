"""Money maths for the cart. All amounts are Decimal, never float."""
from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")


def to_money(value) -> Decimal:
    """Convert a number or string to a Decimal rounded to cents."""
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def apply_discount(price, percent=0) -> Decimal:
    """Return price after a percentage discount."""
    if not 0 <= percent <= 100:
        raise ValueError("percent must be between 0 and 100")
    factor = Decimal(100 - percent) / Decimal(100)
    return to_money(Decimal(str(price)) * factor)


def line_total(unit_price, quantity, percent=0) -> Decimal:
    """Total for one cart line."""
    return to_money(apply_discount(unit_price, percent) * quantity)


def add_tax(amount, rate=Decimal("0.17")) -> Decimal:
    """Add sales tax to an amount."""
    return to_money(Decimal(str(amount)) * (Decimal(1) + rate))
