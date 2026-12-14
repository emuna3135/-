"""בדיקת נקודת הקצה של הצעת חופשת לידה. נתונים בדיוניים בלבד."""
import os, sys, tempfile, unittest


class TestApiMaternityLeave(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = tempfile.mkdtemp()
        os.environ.update(DATABASE_URL="sqlite:///" + d + "/m.db", REQUIRE_2FA="false", JWT_SECRET="x" * 40)
        from cryptography.fernet import Fernet
        os.environ["FIELD_KEY"] = Fernet.generate_key().decode()
        sys.modules.pop("main_api", None)
        import main_api
        from fastapi.testclient import TestClient
        from lab import synthetic_lab as S
        c = TestClient(main_api.app)
        r = c.post("/auth/register", json={"email": "ml.qa@example.test", "password": "Aq9!zXv#2026kLm", "full_name": "בדיוני"})
        cls.H = {"Authorization": "Bearer " + r.json()["access_token"]}
        cls.cid = c.post("/companies", json={"name": "חברה בדיונית", "tax_id": None}, headers=cls.H).json()["id"]
        r = c.post(f"/companies/{cls.cid}/employees", headers=cls.H, json=dict(
            id_number=S.make_id(700011), full_name="עובדת בדיונית", gender="F", start_date="2026-01-01", base_salary=9000,
            employer_study_fund_rate=0.075, study_fund_employee_rate=0.025,
            bank_code="12", bank_branch="600", bank_account_no="1000011", family_name="בדיונית", first_name="עובדת",
            street="הרצל", city="תל אביב", zip="61000"))
        cls.eid = r.json()["id"]
        cls.c = c

    def post(self, **kw):
        body = dict(leave_start=dict(year=2026, month=5), expected_return=dict(year=2026, month=8))
        body.update(kw)
        return self.c.post(f"/companies/{self.cid}/employees/{self.eid}/maternity-leave/propose", headers=self.H, json=body)

    def test_not_entitled_full_imputation(self):
        # התחילה לעבוד בינואר 2026, היריון מיולי 2025: אין ותק, אין חובה בחוק
        r = self.post(pregnancy_start=dict(year=2025, month=7), employed_throughout_pregnancy=False, daily_rate=200)
        self.assertEqual(r.status_code, 200, r.text)
        j = r.json()
        self.assertIs(j["entitled_by_law"], False)
        self.assertEqual([m["imputation"] for m in j["months"]], [840.0, 880.0, 880.0])

    def test_no_deposit_month(self):
        r = self.post(pregnancy_start=dict(year=2025, month=7), employed_throughout_pregnancy=False, daily_rate=200,
                      no_deposit_months=[dict(year=2026, month=7)])
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual([m["imputation"] for m in r.json()["months"]], [840.0, 880.0, 0.0])

    def test_unknown_entitlement_no_imputation(self):
        r = self.post(daily_rate=200)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIsNone(r.json()["entitled_by_law"])
        self.assertTrue(all(m["imputation"] is None for m in r.json()["months"]))

    def test_bad_dates_rejected(self):
        r = self.post(expected_return=dict(year=2026, month=5))
        self.assertEqual(r.status_code, 422, r.text)

    def test_requires_login(self):
        r = self.c.post(f"/companies/{self.cid}/employees/{self.eid}/maternity-leave/propose",
                        json=dict(leave_start=dict(year=2026, month=5), expected_return=dict(year=2026, month=8)))
        self.assertIn(r.status_code, (401, 403))


if __name__ == "__main__":
    unittest.main()
