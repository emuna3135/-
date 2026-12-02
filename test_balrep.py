import datetime, unittest
from decimal import Decimal as D
import balances as B


class TestReport(unittest.TestCase):
    T = datetime.date(2026, 12, 2)

    def test_years_of_service(self):
        self.assertEqual(B._years_of_service(datetime.date(2026, 12, 2), self.T), 1)
        self.assertEqual(B._years_of_service(datetime.date(2025, 12, 3), self.T), 1)
        self.assertEqual(B._years_of_service(datetime.date(2025, 12, 2), self.T), 2)
        self.assertIsNone(B._years_of_service(datetime.date(2027, 1, 1), self.T))
        self.assertIsNone(B._years_of_service(None, self.T))

    def test_full_months(self):
        self.assertEqual(B._full_months(datetime.date(2026, 6, 2), self.T), 6)
        self.assertEqual(B._full_months(datetime.date(2026, 6, 3), self.T), 5)

    def test_sick_accrual_from_as_of(self):
        d = {"full_name": "דנה", "start_date": "2024-01-01", "bal_as_of": "2026-06-02",
             "bal_sick_opening": 10, "bal_sick_used": 2}
        r = B.employee_report_row(d, self.T)
        self.assertEqual(r["sick"]["remaining"], D(10) + D("1.5") * 6 - 2)

    def test_no_as_of_no_accrual(self):
        r = B.employee_report_row({"full_name": "א", "start_date": "2024-01-01", "bal_sick_opening": 5}, self.T)
        self.assertEqual(r["sick"]["remaining"], D(5))
        self.assertTrue(any("חסר תאריך" in n for n in r["notes"]))

    def test_no_start_date(self):
        r = B.employee_report_row({"full_name": "א"}, self.T)
        self.assertNotIn("sick", r)
        self.assertTrue(r["notes"])


if __name__ == "__main__":
    unittest.main()
