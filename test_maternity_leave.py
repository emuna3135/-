"""בדיקות לאירוע חופשת לידה. כל הנתונים מומצאים (עובדת בדויה), לא נתוני אמת."""
import os
import unittest

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("FIELD_KEY", "test-only-key-for-unit-tests-0123456789abcdef")

import datetime

import maternity_leave as ml
from engine import ACCOUNTANT, MANUAL

# עובדת בדויה: שכר מבוטח קבוע-משתנה, חודשים 11/2025 עד 4/2026
HISTORY = [
    {"year": 2025, "month": 11, "insured_wage": 6000},
    {"year": 2025, "month": 12, "insured_wage": 6200},
    {"year": 2026, "month": 1, "insured_wage": 5800},
    {"year": 2026, "month": 2, "insured_wage": 6000},
    {"year": 2026, "month": 3, "insured_wage": 6400},
    {"year": 2026, "month": 4, "insured_wage": 5600},
]


class TestAverage(unittest.TestCase):
    def test_six_month_average(self):
        r = ml.average_insured_wage(HISTORY, (2026, 5))
        self.assertEqual(float(r["value"]), 6000.0)
        self.assertEqual(r["status"], ACCOUNTANT)

    def test_only_six_months_before_leave(self):
        h = HISTORY + [{"year": 2025, "month": 10, "insured_wage": 99999}]  # ישן מדי
        self.assertEqual(float(ml.average_insured_wage(h, (2026, 5))["value"]), 6000.0)

    def test_missing_months_not_invented(self):
        r = ml.average_insured_wage(HISTORY[-2:], (2026, 5))
        self.assertEqual(float(r["value"]), 6000.0)   # (6400+5600)/2
        self.assertIn("2 חודשים", r["note"])

    def test_months_without_work_skipped_and_look_further_back(self):
        # תקנה 1: ששת החודשים שבהם עבדה בפועל. חודש בלי שכר לא נספר, ומחפשים אחורה
        h = [{"year": 2025, "month": 9, "insured_wage": 7000}, {"year": 2025, "month": 10, "insured_wage": 0}] + HISTORY[1:]
        r = ml.average_insured_wage(h, (2026, 5))
        self.assertEqual(r["status"], ACCOUNTANT)
        self.assertNotIn("בלבד", r["note"])  # יש 6 חודשי עבודה
        self.assertEqual(float(r["value"]), round((7000 + 6200 + 5800 + 6000 + 6400 + 5600) / 6, 2))

    def test_no_history_is_manual(self):
        r = ml.average_insured_wage([], (2026, 5))
        self.assertIsNone(r["value"])
        self.assertEqual(r["status"], MANUAL)


class TestPropose(unittest.TestCase):
    def test_leave_months_and_amounts(self):
        r = ml.propose_leave(HISTORY, (2026, 5), (2026, 9), entitled=False)
        self.assertEqual([(m["year"], m["month"]) for m in r["months"]], [(2026, 5), (2026, 6), (2026, 7), (2026, 8)])
        m = r["months"][0]
        self.assertEqual(m["base_salary"], 0)
        self.assertEqual(m["pension_base_override"], 6000.0)
        self.assertEqual(m["imputation"], 1200.0)           # 20% מ-6000
        self.assertEqual(m["employee_share_advance"], 510.0)  # 8.5% מ-6000
        self.assertEqual(r["advance_total"]["value"], 2040.0)

    def test_year_boundary(self):
        r = ml.propose_leave(HISTORY, (2026, 11), (2027, 2), entitled=False)
        self.assertEqual([(m["year"], m["month"]) for m in r["months"]], [(2026, 11), (2026, 12), (2027, 1)])

    def test_without_severance(self):
        r = ml.propose_leave(HISTORY, (2026, 5), (2026, 6), include_severance=False, entitled=False)
        self.assertEqual(r["months"][0]["imputation"], 840.0)  # 14% מ-6000
        self.assertFalse(any("פיצויים" in f for f in r["flags"]))

    def test_severance_flag_visible(self):
        r = ml.propose_leave(HISTORY, (2026, 5), (2026, 6), entitled=False)
        self.assertTrue(any("פיצויים" in f for f in r["flags"]))

    def test_after_return_is_manual(self):
        r = ml.propose_leave(HISTORY, (2026, 5), (2026, 9), entitled=False)
        self.assertIsNone(r["after_return"]["value"])
        self.assertEqual(r["after_return"]["status"], MANUAL)

    def test_no_history_nothing_invented(self):
        r = ml.propose_leave([], (2026, 5), (2026, 7), entitled=False)
        for m in r["months"]:
            self.assertIsNone(m["imputation"])
            self.assertEqual(m["status"], MANUAL)
        self.assertIsNone(r["advance_total"]["value"])

    def test_manual_insured_wage_override(self):
        r = ml.propose_leave([], (2026, 5), (2026, 6), insured_wage_override=5000, entitled=False)
        self.assertEqual(r["months"][0]["imputation"], 1000.0)

    def test_return_must_be_after_leave(self):
        with self.assertRaises(ValueError):
            ml.propose_leave(HISTORY, (2026, 5), (2026, 5))


class TestEntitlement(unittest.TestCase):
    def test_not_whole_pregnancy_means_not_entitled(self):
        self.assertFalse(ml.entitled_by_law((2025, 1), (2025, 7), False))

    def test_short_seniority(self):
        self.assertFalse(ml.entitled_by_law((2025, 3), (2025, 7), True))

    def test_entitled(self):
        self.assertTrue(ml.entitled_by_law((2024, 1), (2025, 7), True))

    def test_unknown_is_none(self):
        self.assertIsNone(ml.entitled_by_law(None, (2025, 7), True))
        self.assertIsNone(ml.entitled_by_law((2024, 1), (2025, 7), None))

    def test_unknown_entitlement_proposes_no_imputation(self):
        r = ml.propose_leave(HISTORY, (2026, 5), (2026, 7))
        for m in r["months"]:
            self.assertIsNone(m["imputation"])
            self.assertEqual(m["status"], MANUAL)

    def test_entitled_only_after_benefit_end(self):
        end = datetime.date(2026, 7, 21)
        r = ml.propose_leave(HISTORY, (2026, 5), (2026, 9), entitled=True, benefit_end=end)
        imp = {m["month"]: m["imputation"] for m in r["months"]}
        self.assertEqual(imp[5], 0.0)
        self.assertEqual(imp[6], 0.0)
        self.assertEqual(imp[7], round(1200.0 * 10 / 31, 2))   # 10 ימים מתוך 31 אחרי 21.7
        self.assertEqual(imp[8], 1200.0)

    def test_entitled_without_end_date_is_manual(self):
        r = ml.propose_leave(HISTORY, (2026, 5), (2026, 6), entitled=True)
        self.assertIsNone(r["months"][0]["imputation"])


class TestDailyRate(unittest.TestCase):
    def test_scheduled_wage_counts_sun_to_thu(self):
        self.assertEqual(float(ml.scheduled_monthly_wage(2026, 5, 200)), 4200.0)   # מאי 2026: 21 ימי ראשון-חמישי
        self.assertEqual(float(ml.scheduled_monthly_wage(2026, 6, 200)), 4400.0)   # יוני 2026: 22

    def test_voluntary_deposit_uses_daily_rate_not_average(self):
        r = ml.propose_leave(HISTORY, (2026, 5), (2026, 7), entitled=False, daily_rate=200)
        self.assertEqual([m["pension_base_override"] for m in r["months"]], [4200.0, 4400.0])
        self.assertEqual(r["months"][0]["imputation"], 840.0)   # 20% מ-4200

    def test_daily_rate_works_without_history(self):
        r = ml.propose_leave([], (2026, 5), (2026, 6), entitled=False, daily_rate=200)
        self.assertEqual(r["months"][0]["imputation"], 840.0)
        self.assertEqual(r["months"][0]["status"], ACCOUNTANT)


class TestNoDeposit(unittest.TestCase):
    def test_no_deposit_month_has_no_imputation_or_advance(self):
        r = ml.propose_leave(HISTORY, (2026, 5), (2026, 9), entitled=False, daily_rate=200,
                             no_deposit_months={(2026, 8)})
        aug = [m for m in r["months"] if m["month"] == 8][0]
        self.assertEqual(aug["imputation"], 0.0)
        self.assertEqual(aug["employee_share_advance"], 0.0)
        other = [m for m in r["months"] if m["month"] == 6][0]
        self.assertEqual(other["imputation"], 880.0)

    def test_no_deposit_works_when_entitlement_unknown(self):
        r = ml.propose_leave(HISTORY, (2026, 5), (2026, 7), no_deposit_months={(2026, 5)})
        self.assertEqual(r["months"][0]["imputation"], 0.0)


class TestBenefitEndMonth(unittest.TestCase):
    def test_end_month_flagged(self):
        r = ml.propose_leave(HISTORY, (2026, 5), (2026, 9), entitled=False, daily_rate=200, benefit_end=datetime.date(2026, 7, 21))
        self.assertTrue(any("חודש סיום דמי הלידה" in f for f in r["flags"]))


class TestThroughCompute(unittest.TestCase):
    """ההצעה מוזנת למנוע האמיתי: בחודש חופשה השכר החייב שווה לזקיפה, והנטו שלילי רק בגובה המקדמה."""

    def test_leave_month_taxable_equals_imputation(self):
        import main_api
        db = main_api.SessionLocal()
        prop = ml.propose_leave(HISTORY, (2026, 5), (2026, 6), entitled=False)["months"][0]
        p = main_api.PaystubIn(emp_id_number="000000018", emp_name="בדיקה", year=2026, month=5,
                               base_salary=prop["base_salary"], imputation=prop["imputation"],
                               pension_base_override=prop["pension_base_override"],
                               pension_employee_rate=0.06, study_fund_employee_rate=0.025,
                               prev_cum_taxable=0, prev_cum_tax=0, prev_cum_deposits=0,
                               prev_cum_life=0, prev_cum_ni_base=0)
        r = main_api.compute(p, db, "x")
        self.assertAlmostEqual(r["taxable"], 1200.0, places=2)
        self.assertAlmostEqual(r["pension_base"], 6000.0, places=2)


if __name__ == "__main__":
    unittest.main()
