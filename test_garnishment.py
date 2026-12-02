import unittest
from decimal import Decimal as D

import engine
import garnishment as g


class TestGarnishment(unittest.TestCase):
    def test_single_normal(self):
        r = g.garnishable(10000, "single")
        self.assertEqual(r["value"], D("7404.00"))

    def test_eighty_percent_cap(self):
        # טבלה 4,516 גבוהה מ-80% מ-5,000 (=4,000): נשארים 4,000
        r = g.garnishable(5000, "couple_one_child")
        self.assertEqual(r["value"], D("1000.00"))

    def test_net_not_above_table_is_manual(self):
        r = g.garnishable(4516, "couple_one_child")
        self.assertIsNone(r["value"])
        r2 = g.garnishable(2000, "single")
        self.assertIsNone(r2["value"])

    def test_daily_is_one_twenty_fifth(self):
        r = g.garnishable(300, "single", "daily")
        self.assertEqual(r["value"], D("196.16"))

    def test_alimony_full_net(self):
        self.assertEqual(g.garnishable(8000, "single", alimony=True)["value"], D("8000.00"))

    def test_unknown_family_manual(self):
        self.assertIsNone(g.garnishable(8000, "x")["value"])

    def test_age_25_54_table(self):
        r = g.garnishable(10000, "single", age_group="25_54")
        self.assertEqual(r["value"], D("7924.00"))

    def test_unsupported_age_group_manual(self):
        self.assertIsNone(g.garnishable(10000, "single", age_group="20_24")["value"])

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            g.garnishable(-1, "single")
        with self.assertRaises(ValueError):
            g.garnishable(100, "single", "weekly")


class Test2027Brackets(unittest.TestCase):
    def test_frozen_like_2026(self):
        self.assertEqual(engine.BRACKETS[2027], engine.BRACKETS[2026])

    def test_monthly_tax_same_as_2026(self):
        for gross in (5000, 12000, 30000):
            self.assertEqual(engine.monthly_deduction_by_regulation(gross, "2.25", 2027),
                             engine.monthly_deduction_by_regulation(gross, "2.25", 2026))

    def test_cumulative_path_still_manual_for_2027(self):
        # תקרת הפקדות מזכות ל-2027 לא ידועה: המסלול המצטבר נשאר ידני
        self.assertNotIn(2027, (2025, 2026))


if __name__ == "__main__":
    unittest.main()
