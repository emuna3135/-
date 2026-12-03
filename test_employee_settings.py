import unittest

import employee_settings as S

BASE = {"pension_employee_rate": 0.06, "employer_pension_rate": 0.065, "birth_date": "1985-05-05", "start_date": "2020-01-01"}


def keys(items):
    return {i["key"]: i["level"] for i in items}


class TestOvertime(unittest.TestCase):
    def test_no_hours_no_item(self):
        self.assertEqual(S.overtime_review({}, 0), [])

    def test_missing_settings_is_manual(self):
        self.assertEqual(keys(S.overtime_review({}, 3)), {"overtime_settings": "manual"})
        self.assertEqual(keys(S.overtime_review({"week_type": "private"}, 3)), {"overtime_settings": "manual"})
        self.assertEqual(keys(S.overtime_review({"daily_hours_position": "8.6"}, 3)), {"overtime_settings": "manual"})

    def test_defined(self):
        self.assertEqual(S.overtime_review({"week_type": "private", "daily_hours_position": "8.6"}, 3), [])
        self.assertEqual(S.overtime_review({"daily_hours_position": "8"}, 3, week_type_given=True), [])


class TestBases(unittest.TestCase):
    def test_pension_not_chosen(self):
        self.assertEqual(keys(S.base_review(BASE)), {"pension_base": "approve"})

    def test_pension_chosen(self):
        self.assertEqual(S.base_review({**BASE, "pension_base_approved": True}), [])
        self.assertEqual(S.base_review({**BASE, "pension_include_ot": True}), [])

    def test_study_fund(self):
        d = {**BASE, "pension_base_approved": True, "employer_study_fund_rate": 0.075}
        self.assertEqual(keys(S.base_review(d)), {"study_fund_base": "approve"})
        self.assertEqual(S.base_review({**d, "study_fund_base_approved": True}), [])


class TestRetirement(unittest.TestCase):
    def level(self, **kw):
        return keys(S.retirement_review({**BASE, **kw}, 2026, 10)).get("retirement_pension")

    def test_under_age(self):
        self.assertIsNone(self.level())
        self.assertIsNone(self.level(birth_date=None))

    def test_existing_employee_continues(self):
        self.assertEqual(self.level(birth_date="1958-01-01"), "approve")

    def test_hired_after_67(self):
        kw = {"birth_date": "1958-01-01", "start_date": "2026-01-01"}
        self.assertEqual(self.level(**kw), "manual")
        self.assertEqual(self.level(**kw, receives_work_pension=True), "manual")
        self.assertEqual(self.level(**kw, receives_work_pension=False), "manual")

    def test_no_start_date(self):
        self.assertEqual(self.level(birth_date="1958-01-01", start_date=None), "manual")


if __name__ == "__main__":
    unittest.main()
