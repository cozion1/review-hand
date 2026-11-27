"""Daily sales report."""
from .pricing import apply_discount, to_money


def clearance_price(price):
    """Clearance items are half price."""
    return apply_discount(price, 50)


def average_sale(amounts):
    """Average of the day's sales, in money."""
    if not amounts:
        return to_money(0)
    return to_money(sum(to_money(a) for a in amounts) / len(amounts))
