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

    def test_manual_cases(self):
        self.assertIsNone(T.order_covered_fraction(datetime.date(2008, 5, 1), datetime.date(2010, 1, 1)))
        self.assertIsNone(T.order_covered_fraction(datetime.date(2007, 6, 1), datetime.date(2010, 1, 1)))

    def test_bad_dates(self):
        with self.assertRaises(ValueError):
            T.order_covered_fraction(datetime.date(2020, 1, 2), datetime.date(2020, 1, 1))


if __name__ == "__main__":
    unittest.main()
