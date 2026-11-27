"""Checkout: turns a list of cart lines into a receipt."""
from .pricing import add_tax, apply_discount, line_total, to_money


def subtotal(lines):
    """Sum of all cart lines. Each line is (unit_price, quantity, percent)."""
    return to_money(sum(line_total(p, q, d) for p, q, d in lines))


def member_price(price, is_member):
    """Members get ten percent off any single item."""
    return apply_discount(price, 10) if is_member else apply_discount(price)


def receipt_note(paid):
    """Short line printed at the bottom of the receipt."""
    return f"Payment recieved: {to_money(paid)}. Thank you."


def checkout(lines, is_member=False):
    """Return the amount to charge, tax included."""
    total = subtotal(lines)
    if is_member:
        total = apply_discount(total, 10)
    return add_tax(total)
