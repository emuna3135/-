import datetime, unittest
from decimal import Decimal as D
import termination as T


class TestOrderFraction(unittest.TestCase):
    def test_example_2005_to_2025(self):
        f = T.order_covered_fraction(datetime.date(2005, 1, 1), datetime.date(2025, 12, 31))
        # 36 חודשים לפני הצו = 0; 2008-2013 בעלייה; 2014-2025 ב-6/8.33
        years = [D("0.834"), D("1.68"), D("2.5"), D("3.34"), D("4.18"), D("5")]
        exp_days = sum(D(366 if y % 4 == 0 else 365) * (r / D("8.33")) for y, r in zip(range(2008, 2014), years))
        exp_days += sum(D(366 if y % 4 == 0 else 365) * (D(6) / D("8.33")) for y in range(2014, 2026))
        total = (datetime.date(2025, 12, 31) - datetime.date(2005, 1, 1)).days + 1
        self.assertLess(abs(f - exp_days / D(total)), D('1e-12'))
        self.assertTrue(D("0.50") < f < D("0.53"))

    def test_started_2014_no_prior(self):
        f = T.order_covered_fraction(datetime.date(2014, 1, 1), datetime.date(2014, 12, 31))
        self.assertTrue(D("0.35") < f < D("0.37"))   # חצי שנה בלי הפרשות, חצי שנה ב-72%

    def test_prior_arrangement_from_day_one(self):
        f = T.order_covered_fraction(datetime.date(2015, 1, 1), datetime.date(2015, 12, 31), prior_arrangement=True)
        self.assertLess(abs(f - D("6") / D("8.33")), D("1e-12"))

    def test_deposit_start_transition_rules(self):
        d = datetime.date
        f = T._order_deposit_start
        self.assertEqual(f(d(2007, 3, 1)), d(2008, 1, 1))     # 9 חודשים ויותר ב-1.1.2008
        self.assertEqual(f(d(2007, 5, 1)), d(2008, 2, 1))     # מקרה הדוגמה בצו: 9 חודשים ב-1.2.2008
        self.assertEqual(f(d(2008, 4, 1)), d(2009, 1, 1))     # 6 חודשים ב-1.1.2009 או לפני
        self.assertEqual(f(d(2008, 8, 1)), d(2009, 2, 1))     # 6 חודשים אחרי 1.1.2009
        self.assertEqual(f(d(2010, 3, 15)), d(2010, 9, 15))
        self.assertEqual(f(d(2010, 3, 15), True), d(2010, 3, 15))
        self.assertEqual(f(d(2005, 1, 1), True), d(2008, 1, 1))

    def test_started_2008_now_computed(self):
        f = T.order_covered_fraction(datetime.date(2008, 4, 1), datetime.date(2010, 12, 31))
        self.assertTrue(0 < f < 1)

    def test_bad_dates(self):
        with self.assertRaises(ValueError):
            T.order_covered_fraction(datetime.date(2020, 1, 2), datetime.date(2020, 1, 1))


if __name__ == "__main__":
    unittest.main()


class TestSettlementOrderRates(unittest.TestCase):
    def test_settlement_uses_order_rates(self):
        import labor_rules as lr
        # בדיקה בלי תלות במבנה רכיבי השכר: ללא order_rates נשאר ידני
        r = T.settlement(start_date=datetime.date(2005, 1, 1), end_date=datetime.date(2025, 12, 31), ended_by="dismissed",
                         severance_components=[], section14=True)
        self.assertIsNone(r["items"]["severance"]["value"])
        self.assertIn("order_rates", r["items"]["severance"]["note"])

    def test_settlement_example_2005_2025(self):
        r = T.settlement(start_date=datetime.date(2005, 1, 1), end_date=datetime.date(2025, 12, 31), ended_by="dismissed",
                         severance_components=[("base", 10000)], section14=True, order_rates=True)
        sv = r["items"]["severance"]
        self.assertIsNotNone(sv["value"], sv)
        frac = T.order_covered_fraction(datetime.date(2005, 1, 1), datetime.date(2025, 12, 31))
        self.assertTrue(0.4 < sv["value"] / (10000 * 21) < 0.6)
        self.assertLess(abs(D(str(sv["value"])) - D(10000) * D(r["months"]) / D(12) * (1 - frac)), D("1"))
