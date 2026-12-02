import unittest
from decimal import Decimal as D

import loan_benefit as lb


class TestLoanBenefit(unittest.TestCase):
    def test_interest_free_large_loan(self):
        r = lb.imputed_interest_monthly(100000, 0, 2026)
        self.assertEqual(r["value"], D("544.17"))

    def test_partial_interest(self):
        r = lb.imputed_interest_monthly(60000, "0.03", 2026)
        self.assertEqual(r["value"], D("176.50"))

    def test_rate_above_minimum_no_benefit(self):
        self.assertEqual(lb.imputed_interest_monthly(50000, "0.08", 2026)["value"], D("0.00"))

    def test_small_cpi_loan_flagged_for_accountant(self):
        r = lb.imputed_interest_monthly(5000, 0, 2026, cpi_linked=True)
        self.assertEqual(r["value"], D("0.00"))
        self.assertNotEqual(r["status"], "עפ\"י החוק")

    def test_small_loan_not_cpi_is_manual(self):
        self.assertIsNone(lb.imputed_interest_monthly(5000, 0, 2026)["value"])

    def test_other_year_manual(self):
        self.assertIsNone(lb.imputed_interest_monthly(100000, 0, 2027)["value"])

    def test_negative_raises(self):
        with self.assertRaises(ValueError):
            lb.imputed_interest_monthly(-1, 0, 2026)


if __name__ == "__main__":
    unittest.main()
