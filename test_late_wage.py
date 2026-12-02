import unittest
from datetime import date
from decimal import Decimal as D

import late_wage as lw


class TestLateWage(unittest.TestCase):
    def test_on_time(self):
        self.assertEqual(lw.late_wage_compensation(10000, date(2026, 5, 9), date(2026, 5, 9))["value"], D("0.00"))

    def test_first_week_only(self):
        r = lw.late_wage_compensation(10000, date(2026, 5, 9), date(2026, 5, 14))
        self.assertEqual(r["value"], D("500.00"))

    def test_three_weeks_matches_source_example(self):
        # 5% + 10% + 10% = 25% (דוגמת פרוטוקול: 3 שבועות)
        r = lw.late_wage_compensation(10000, date(2026, 1, 9), date(2026, 1, 30))
        self.assertEqual(r["value"], D("2500.00"))

    def test_part_week_counts_as_week(self):
        r = lw.late_wage_compensation(10000, date(2026, 5, 9), date(2026, 5, 17))
        self.assertEqual(r["value"], D("1500.00"))

    def test_without_cpi_is_marked_manual(self):
        r = lw.late_wage_compensation(10000, date(2026, 5, 9), date(2026, 5, 20))
        self.assertEqual(r["status"], "נדרש טיפול ידני")

    def test_alternative_b_can_win_for_long_delay_no(self):
        # 30 יום: א' = 5%+10%*4 = 45% ; ב' = 20% + הצמדה 1% -> א' גבוה
        r = lw.late_wage_compensation(10000, date(2026, 5, 9), date(2026, 6, 8), cpi_change="0.01")
        self.assertEqual(r["value"], D("4500.00"))

    def test_negative(self):
        with self.assertRaises(ValueError):
            lw.late_wage_compensation(-1, date(2026, 5, 9), date(2026, 5, 10))


if __name__ == "__main__":
    unittest.main()
