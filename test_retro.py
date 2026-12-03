import unittest

import retro as r


class TestRetro(unittest.TestCase):
    def test_compare_changes_only(self):
        old = {"gross": 9000, "net": 7000, "income_tax": 400, "employer": {"pension": 585}}
        new = {"gross": 9500, "net": 7400, "income_tax": 400, "employer": {"pension": 617.5}}
        d = {x["field"]: x for x in r.compare(old, new)}
        self.assertEqual(set(d), {"gross", "net", "employer.pension"})
        self.assertEqual(d["gross"]["diff"], 500.0)

    def test_compare_identical_empty(self):
        self.assertEqual(r.compare({"gross": 1}, {"gross": 1}), [])

    def test_stale_months(self):
        v = [{"year": 2026, "month": 1, "created_at": 1}, {"year": 2026, "month": 2, "created_at": 2},
             {"year": 2026, "month": 3, "created_at": 3}, {"year": 2026, "month": 1, "created_at": 10},
             {"year": 2026, "month": 3, "created_at": 11}]
        # חודש 1 תוקן ב-10; חודש 2 חושב ב-2 (ישן), חודש 3 חושב מחדש ב-11 (עדכני)
        self.assertEqual(r.stale_months(v, 2026, 1), [(2026, 2)])

    def test_stale_none_when_unknown_month(self):
        self.assertEqual(r.stale_months([], 2026, 1), [])


if __name__ == "__main__":
    unittest.main()
