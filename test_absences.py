import unittest
from decimal import Decimal as D

import absences as a


class TestAbsences(unittest.TestCase):
    def test_no_sick(self):
        self.assertEqual(a.sick_deduction(9000, 0)["value"], D("0.00"))

    def test_one_day_unpaid(self):
        self.assertEqual(a.sick_deduction(9000, 1)["value"], D("300.00"))

    def test_three_days(self):
        # יום 1: 100% ניכוי, ימים 2-3: 50% ניכוי כל אחד => 2 ימי שכר
        self.assertEqual(a.sick_deduction(9000, 3)["value"], D("600.00"))

    def test_five_days_only_first_three_reduced(self):
        self.assertEqual(a.sick_deduction(9000, 5)["value"], D("600.00"))

    def test_bad_days(self):
        with self.assertRaises(ValueError):
            a.sick_deduction(9000, 32)

    def test_unpaid_manual_without_divisor(self):
        r = a.unpaid_leave_deduction(9000, 2)
        self.assertIsNone(r["value"])

    def test_unpaid_with_divisor(self):
        self.assertEqual(a.unpaid_leave_deduction(9000, 2, 30)["value"], D("600.00"))

    def test_adjust_combined(self):
        s, lines = a.adjust_base_salary(9000, sick_days=3, unpaid_days=1, unpaid_divisor=30)
        self.assertEqual(s, D("8100.00"))
        self.assertEqual(len(lines), 2)

    def test_adjust_manual_propagates(self):
        s, _ = a.adjust_base_salary(9000, unpaid_days=1)
        self.assertIsNone(s)

    def test_reserve_claim_within_bounds(self):
        r = a.reserve_claim(2026, 27000, 5, 1500)   # 27000/90 = 300 -> מינימום 328.76 לפי הפרמטרים
        self.assertIsNotNone(r["value"])
        self.assertGreaterEqual(r["value"], D("1643.80"))

    def test_reserve_zero_days(self):
        self.assertEqual(a.reserve_claim(2026, 27000, 0, 0)["value"], D("0.00"))

    def test_reserve_bad_days(self):
        with self.assertRaises(ValueError):
            a.reserve_claim(2026, 27000, 40, 0)


if __name__ == "__main__":
    unittest.main()
