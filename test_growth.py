import os, sys, tempfile, unittest


class TestGrowth(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d = tempfile.mkdtemp()
        os.environ.update(DATABASE_URL="sqlite:///" + d + "/g.db", REQUIRE_2FA="false", JWT_SECRET="x" * 40, ADMIN_TOKEN="adm-test-token")
        from cryptography.fernet import Fernet
        os.environ["FIELD_KEY"] = Fernet.generate_key().decode()
        sys.modules.pop("main_api", None)
        import main_api
        from fastapi.testclient import TestClient
        cls.m, cls.c = main_api, TestClient(main_api.app)

    def test_pages_served(self):
        for p in ("/landing", "/privacy", "/terms"):
            r = self.c.get(p)
            self.assertEqual(r.status_code, 200, p)
            self.assertIn("charset=utf-8", r.headers["content-type"])
        self.assertIn("טיוטה", self.c.get("/privacy").text)

    def test_lead_needs_consent_and_dedupes(self):
        r = self.c.post("/leads", json={"email": "a@example.com", "consent": False})
        self.assertEqual(r.status_code, 422)
        bad = self.c.post("/leads", json={"email": "not-an-email", "consent": True})
        self.assertEqual(bad.status_code, 422)
        ok = {"email": "Lead1@Example.com", "consent": True, "utm_source": "google"}
        self.assertEqual(self.c.post("/leads", json=ok).status_code, 200)
        self.assertEqual(self.c.post("/leads", json=ok).status_code, 200)
        rows = self.c.get("/admin/leads", headers={"X-Admin-Token": "adm-test-token"}).json()
        self.assertEqual([r["email"] for r in rows].count("lead1@example.com"), 1)
        self.assertEqual(rows[0]["source"], "google")

    def test_admin_leads_protected(self):
        self.assertEqual(self.c.get("/admin/leads").status_code, 403)
        self.assertEqual(self.c.get("/admin/leads", headers={"X-Admin-Token": "wrong"}).status_code, 403)

    def test_register_creates_pilot_subscription(self):
        r = self.c.post("/auth/register", json={"email": "sub.qa@example.com", "password": "Zebra-Orchid-Lantern-2026!",
                                                  "full_name": "בדיקה", "utm_campaign": "nov"})
        H = {"Authorization": "Bearer " + r.json()["access_token"]}
        s = self.c.get("/me/subscription", headers=H).json()
        self.assertEqual((s["plan"], s["status"]), ("pilot", "active"))

    def test_pilot_employee_limit(self):
        import plans
        r = self.c.post("/auth/register", json={"email": "lim.qa@example.com", "password": "Zebra-Orchid-Lantern-2026!", "full_name": "בדיקה"})
        H = {"Authorization": "Bearer " + r.json()["access_token"]}
        cid = self.c.post("/companies", json={"name": "בדויה", "tax_id": "000000000"}, headers=H).json()["id"]
        old = plans.PLANS["pilot"]["max_active_employees"]
        plans.PLANS["pilot"]["max_active_employees"] = 1
        try:
            e = {"id_number": "000000018", "full_name": "א", "gender": "F", "base_salary": 9000}
            self.assertEqual(self.c.post(f"/companies/{cid}/employees", json=e, headers=H).status_code, 200)
            e2 = dict(e, id_number="000000026", full_name="ב")
            self.assertEqual(self.c.post(f"/companies/{cid}/employees", json=e2, headers=H).status_code, 402)
        finally:
            plans.PLANS["pilot"]["max_active_employees"] = old


if __name__ == "__main__":
    unittest.main()
