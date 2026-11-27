import unittest
from decimal import Decimal

from cart.checkout import checkout, member_price, receipt_note, subtotal
from cart.pricing import add_tax, apply_discount, line_total, to_money
from cart.report import average_sale, clearance_price


class PricingTests(unittest.TestCase):
    def test_to_money_rounds_half_up(self):
        self.assertEqual(to_money("2.675"), Decimal("2.68"))

    def test_discount(self):
        self.assertEqual(apply_discount(200, 15), Decimal("170.00"))
        self.assertEqual(apply_discount("19.99"), Decimal("19.99"))

    def test_discount_out_of_range(self):
        with self.assertRaises(ValueError):
            apply_discount(10, 150)

    def test_line_total(self):
        self.assertEqual(line_total("9.99", 3, 10), Decimal("26.97"))

    def test_tax(self):
        self.assertEqual(add_tax(100), Decimal("117.00"))


class CheckoutTests(unittest.TestCase):
    def test_subtotal(self):
        self.assertEqual(subtotal([("10", 2, 0), ("5.50", 1, 0)]), Decimal("25.50"))

    def test_member_price(self):
        self.assertEqual(member_price(100, True), Decimal("90.00"))

    def test_checkout_keeps_cents(self):
        self.assertEqual(checkout([("0.99", 1, 0)]), Decimal("1.16"))

    def test_receipt_note_shows_amount(self):
        self.assertIn("12.50", receipt_note("12.5"))


class ReportTests(unittest.TestCase):
    def test_clearance(self):
        self.assertEqual(clearance_price(80), Decimal("40.00"))

    def test_average(self):
        self.assertEqual(average_sale([10, 20, "30.50"]), Decimal("20.17"))


if __name__ == "__main__":
    unittest.main()
