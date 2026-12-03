"""בדיקות שנת המס 2024. הערכים הצפויים חושבו ידנית מהמקורות הרשמיים הרשומים ב-engine.py."""
import unittest
from decimal import Decimal as D

import card
import engine as e
import ni_benefits
import payslip


class Test2024(unittest.TestCase):
    def test_brackets(self):
        # 7,010x10% + 3,050x14% + 6,090x20% + 3,850x31%
        self.assertEqual(e.tax_before_credits("20000", 1, 2024), D("3539.50"))

    def test_employee_ni_and_health(self):
        ni, health = e.ni_health(2024, "10000", 3)
        self.assertEqual(ni["value"], D("203.548"))     # 7,522x0.4% + 2,478x7%
        self.assertEqual(health["value"], D("357.082"))  # 7,522x3.1% + 2,478x5%

    def test_employer_ni_and_cap(self):
        self.assertEqual(e.ni_employer(2024, "10000")["value"], D("455.359"))
        self.assertEqual(e.ni_employer(2024, "60000")["value"], e.ni_employer(2024, "49030")["value"])

    def test_monthly_slip_is_computed(self):
        r = e.compute_month(year=2024, month=1, gross="10000", points="2.25", pension_employee_rate="0.06")
        self.assertEqual(r["unresolved"], [])
        # 701 + 418.60 = 1,119.60; פחות 2.25x242 = 544.50; פחות 35%x600 = 210
        self.assertEqual(r["items"]["income_tax"]["value"], D("365"))

    def test_car_2024(self):
        self.assertEqual(e.car_benefit(600000, "electric", year=2024)["value"], D("12670"))  # 563,790x2.48% -> 13,980, פחות 1,310
        self.assertIsNone(e.car_benefit(300000, year=2023)["value"])

    def test_min_wage_change_in_april(self):
        self.assertEqual(payslip.min_wage(2024, 3)[0], "5571.75")
        self.assertEqual(payslip.min_wage(2024, 4)[0], "5880.02")
        self.assertIsNone(payslip.min_wage(2023, 12))
        self.assertEqual(ni_benefits.min_wage_monthly(2024, 4), D("5880.02"))

    def test_points_only_base_is_automatic(self):
        self.assertEqual(card.points_from_form101(2024, True, "M", {})[0], 2.25)
        self.assertIsNone(card.points_from_form101(2024, True, "F", {"custody_birth_years": [2018], "marital": "married"})[0])
        self.assertIsNone(card.points_from_form101(2024, True, "M", {"discharge_date": "2023-01-01"})[0])

    def test_2023_stays_manual(self):
        ni, _ = e.ni_health(2023, "10000")
        self.assertIsNone(ni["value"])


if __name__ == "__main__":
    unittest.main()
