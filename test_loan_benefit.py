import unittest
from decimal import Decimal as D

import loan_benefit as lb


class TestLoanBenefit(unittest.TestCase):
    def test_large_cpi_linked_interest_free(self):
        # מדד מתבטל: הפרש 6.53% על 100,000 = 544.17 לחודש
        self.assertEqual(lb.imputed_interest_monthly(100000, 0, 2026, cpi_linked=True)["value"], D("544.17"))

    def test_large_cpi_linked_partial_interest(self):
        self.assertEqual(lb.imputed_interest_monthly(60000, "0.03", 2026, cpi_linked=True)["value"], D("176.50"))

    def test_large_cpi_linked_rate_above_minimum(self):
        self.assertEqual(lb.imputed_interest_monthly(50000, "0.08", 2026, cpi_linked=True)["value"], D("0.00"))

    def test_large_not_linked_needs_cpi(self):
        self.assertIsNone(lb.imputed_interest_monthly(100000, 0, 2026)["value"])

    def test_large_not_linked_with_cpi(self):
        # ייחוס 3% + 6.53% = 9.53% על 100,000 / 12
        self.assertEqual(lb.imputed_interest_monthly(100000, 0, 2026, cpi_annual="0.03")["value"], D("794.17"))

    def test_small_cpi_linked_no_benefit(self):
        self.assertEqual(lb.imputed_interest_monthly(5000, 0, 2026, cpi_linked=True)["value"], D("0.00"))

    def test_small_not_linked_cpi_only(self):
        # 5,000 x (3% - 1%) / 12
        self.assertEqual(lb.imputed_interest_monthly(5000, "0.01", 2026, cpi_annual="0.03")["value"], D("8.33"))

    def test_small_to_controlling_owner_uses_full_rate(self):
        r = lb.imputed_interest_monthly(5000, 0, 2026, cpi_linked=True, controlling_owner=True)
        self.assertEqual(r["value"], D("27.21"))

    def test_other_year_manual(self):
        self.assertIsNone(lb.imputed_interest_monthly(100000, 0, 2027, cpi_linked=True)["value"])

    def test_negative_raises(self):
        with self.assertRaises(ValueError):
            lb.imputed_interest_monthly(-1, 0, 2026)


if __name__ == "__main__":
    unittest.main()
