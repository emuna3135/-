import datetime
import unittest
from decimal import Decimal as D

import form161 as f


class TestForm161(unittest.TestCase):
    def test_work_period(self):
        r = f.work_period(datetime.date(2020, 1, 1), datetime.date(2022, 12, 31))
        self.assertEqual(r["days"], 1096)
        self.assertEqual(round(r["years"], 3), D("3.003"))

    def test_work_period_unpaid_leave(self):
        r = f.work_period(datetime.date(2025, 1, 1), datetime.date(2025, 12, 31), 30)
        self.assertEqual(r["days"], 335)

    def test_work_period_bad(self):
        with self.assertRaises(ValueError):
            f.work_period(datetime.date(2025, 2, 1), datetime.date(2025, 1, 1))

    def test_exemption_capped_by_ceiling(self):
        # 150% x 12,000 = 18,000 > 13,750; 5 שנים: 68,750
        r = f.exempt_grant(12000, 5, 100000, 2026)
        self.assertEqual(r["value"], D("68750.00"))

    def test_exemption_capped_by_total(self):
        r = f.exempt_grant(8000, 5, 30000, 2026)        # 12,000 x 5 = 60,000 > 30,000
        self.assertEqual(r["value"], D("30000.00"))

    def test_exemption_by_salary_share(self):
        r = f.exempt_grant(6000, 2, 100000, 2026)       # 9,000 x 2
        self.assertEqual(r["value"], D("18000.00"))

    def test_death_and_other_year_manual(self):
        self.assertIsNone(f.exempt_grant(8000, 5, 1, 2026, "death")["value"])
        self.assertIsNone(f.exempt_grant(8000, 5, 1, 2027)["value"])

    def test_continuity_ceiling(self):
        r = f.severance_continuity_ceiling(100000, 13566, 3)
        self.assertEqual(r["value"], D("262792.00"))

    def test_validate_ok_and_total(self):
        data = {"employee": {"id": "1", "last_name": "א", "first_name": "ב", "birth_date": "1990-01-01"},
                "employer": {"name": "מ", "deduction_file": "9"}, "reason": "retire",
                "start_date": datetime.date(2020, 1, 1), "end_date": datetime.date(2025, 1, 1),
                "salaries": {"last_monthly": 9000, "insured_last": 9000, "severance_liable": 9000},
                "grants": [{"payer_code": 6, "payment_type": 20, "amount": 50000},
                           {"payer_code": 1, "payment_type": 20, "amount": 5000}]}
        r = f.validate_part_a(data)
        self.assertTrue(r["ok"])
        self.assertEqual(r["total_grant"], D("55000.00"))

    def test_validate_bad_codes(self):
        r = f.validate_part_a({"grants": [{"payer_code": 9, "payment_type": 99, "amount": 1}]})
        self.assertFalse(r["ok"])
        self.assertTrue(any("קוד משלם" in i["text"] for i in r["issues"]))

    def test_controlling_owner_warns(self):
        r = f.validate_part_a({"employee": {"is_controlling_owner": True}})
        self.assertTrue(any("חלק ג'2" in i["text"] for i in r["issues"]))


if __name__ == "__main__":
    unittest.main()
