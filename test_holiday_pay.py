import unittest
from decimal import Decimal as D

import holiday_pay as h


class TestHolidayPay(unittest.TestCase):
    def test_eligible(self):
        self.assertEqual(h.holiday_pay(300, 12, False)["value"], D("300.00"))

    def test_short_seniority(self):
        self.assertEqual(h.holiday_pay(300, 2, False)["value"], D("0.00"))

    def test_non_work_day(self):
        self.assertEqual(h.holiday_pay(300, 12, False, works_on_holiday_day=False)["value"], D("0.00"))

    def test_absence_adjacent(self):
        self.assertEqual(h.holiday_pay(300, 12, True)["value"], D("0.00"))

    def test_unknown_absence_manual(self):
        self.assertIsNone(h.holiday_pay(300, 12, None)["value"])

    def test_work_on_holiday_150(self):
        r = h.holiday_pay(300, 12, False, worked_on_holiday=True, hours_worked=8, avg_hourly_wage=35)
        self.assertEqual(r["value"], D("420.00"))

    def test_work_on_holiday_missing_inputs(self):
        self.assertIsNone(h.holiday_pay(300, 12, False, worked_on_holiday=True)["value"])

    def test_negative(self):
        with self.assertRaises(ValueError):
            h.holiday_pay(-1, 12, False)


class TestHolidayDays(unittest.TestCase):
    def test_general_nine(self):
        self.assertEqual(h.holiday_days_per_year("general")["value"], 9)

    def test_construction_ten(self):
        self.assertEqual(h.holiday_days_per_year("construction")["value"], 10)

    def test_unknown_sector_manual(self):
        self.assertEqual(h.holiday_days_per_year("x")["status"], "נדרש טיפול ידני")


if __name__ == "__main__":
    unittest.main()
