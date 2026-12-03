import os, sys, tempfile, unittest


class TestApiAbsences(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = tempfile.mkdtemp()
        os.environ.update(DATABASE_URL="sqlite:///" + d + "/a.db", REQUIRE_2FA="false", JWT_SECRET="x" * 40)
        from cryptography.fernet import Fernet
        os.environ["FIELD_KEY"] = Fernet.generate_key().decode()
        sys.modules.pop("main_api", None)
        import main_api
        from fastapi.testclient import TestClient
        from lab import synthetic_lab as S
        c = TestClient(main_api.app)
        r = c.post("/auth/register", json={"email": "abs.qa@example.test", "password": "Aq9!zXv#2026kLm", "full_name": "בדיוני"})
        cls.H = {"Authorization": "Bearer " + r.json()["access_token"]}
        cls.cid = c.post("/companies", json={"name": "חברה בדיונית", "tax_id": None}, headers=cls.H).json()["id"]
        r = c.post(f"/companies/{cls.cid}/employees", headers=cls.H, json=dict(
            id_number=S.make_id(700001), full_name="עובד בדיוני", gender="M", start_date="2026-01-01", base_salary=9000,
            bank_code="12", bank_branch="600", bank_account_no="1000001", family_name="בדיוני", first_name="עובד",
            street="הרצל", city="תל אביב", zip="61000"))
        cls.eid = r.json()["id"]
        c.put(f"/companies/{cls.cid}/employees/{cls.eid}/form101/2026", headers=cls.H,
              json=dict(signed_on="2026-01-02", marital="single"))
        cls.c = c

    def calc(self, **kw):
        return self.c.post(f"/companies/{self.cid}/employees/{self.eid}/calculate", headers=self.H,
                           json=dict(year=2026, month=1, **kw))

    def test_sick_days_reduce_gross(self):
        base = self.calc()
        self.assertEqual(base.status_code, 200, base.text)
        sick = self.calc(sick_days=3)
        self.assertEqual(sick.status_code, 200, sick.text)
        self.assertEqual(sick.json()["absences"][0]["value"], 600.0)
        self.assertLess(sick.json()["gross"], base.json()["gross"])

    def test_unpaid_without_divisor_is_rejected(self):
        self.assertEqual(self.calc(unpaid_days=2).status_code, 422)

    def test_unpaid_with_divisor(self):
        r = self.calc(unpaid_days=2, unpaid_divisor=30)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["absences"][1]["value"], 600.0)

    def test_reserve_days_need_income(self):
        self.assertEqual(self.calc(reserve_days=5).status_code, 422)

    def test_reserve_claim_returned(self):
        r = self.calc(reserve_days=5, reserve_income_3m=27000)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertGreater(r.json()["reserve_claim"]["value"], 1600)


if __name__ == "__main__":
    unittest.main()
