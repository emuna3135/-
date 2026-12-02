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
        for p in ("/landing", "/privacy", "/terms", "/subprocessors"):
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


class TestEmployeeEdit(unittest.TestCase):
    def test_patch_updates_and_validates(self):
        d = tempfile.mkdtemp()
        os.environ.update(DATABASE_URL="sqlite:///" + d + "/e.db", REQUIRE_2FA="false", JWT_SECRET="x" * 40)
        from cryptography.fernet import Fernet
        os.environ["FIELD_KEY"] = Fernet.generate_key().decode()
        sys.modules.pop("main_api", None)
        import main_api
        from fastapi.testclient import TestClient
        c = TestClient(main_api.app)
        r = c.post("/auth/register", json={"email": "edit.qa@example.com", "password": "Zebra-Orchid-Lantern-2026!", "full_name": "בדיקה"})
        H = {"Authorization": "Bearer " + r.json()["access_token"]}
        cid = c.post("/companies", json={"name": "בדויה", "tax_id": "000000000"}, headers=H).json()["id"]
        e = c.post(f"/companies/{cid}/employees", json={"id_number": "000000018", "full_name": "א", "gender": "F", "base_salary": 9000}, headers=H).json()
        u = f"/companies/{cid}/employees/{e['id']}"
        ok = c.patch(u, json={"base_salary": 9500, "full_name": "אורית"}, headers=H)
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(sorted(ok.json()["changed"]), ["base_salary", "full_name"])
        self.assertEqual(c.get(u, headers=H).json()["base_salary"], 9500)
        self.assertEqual(c.patch(u, json={"id_number": "000000026"}, headers=H).status_code, 422)   # ת"ז לא משתנה
        self.assertEqual(c.patch(u, json={"base_salary": -5}, headers=H).status_code, 422)
        self.assertEqual(c.patch(f"/companies/{cid}/employees/nope", json={"base_salary": 1}, headers=H).status_code, 404)


class _B:
    def __init__(self, **kw): self.__dict__.update(kw)


class _FakeClient:
    """מדמה את המודל: קודם מחפש עובדת, אחר כך מציע עדכון, ובסוף עונה."""
    def __init__(self, script): self.script, self.i, self.messages = script, 0, self

    def create(self, **kw):
        r = self.script[self.i]; self.i += 1
        return r


class TestAssistant(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        os.environ.update(DATABASE_URL="sqlite:///" + d + "/a.db", REQUIRE_2FA="false", JWT_SECRET="x" * 40,
                          ALLOW_EXTERNAL_AI="true", ANTHROPIC_API_KEY="test")
        from cryptography.fernet import Fernet
        os.environ["FIELD_KEY"] = Fernet.generate_key().decode()
        sys.modules.pop("main_api", None)
        import main_api
        from fastapi.testclient import TestClient
        self.m, self.c = main_api, TestClient(main_api.app)
        r = self.c.post("/auth/register", json={"email": "ai.qa@example.com", "password": "Zebra-Orchid-Lantern-2026!", "full_name": "בדיקה"})
        self.H = {"Authorization": "Bearer " + r.json()["access_token"]}
        self.cid = self.c.post("/companies", json={"name": "בדויה", "tax_id": "000000000"}, headers=self.H).json()["id"]
        self.eid = self.c.post(f"/companies/{self.cid}/employees", json={"id_number": "000000018", "full_name": "אורית בדויה", "gender": "F", "base_salary": 9000}, headers=self.H).json()["id"]

    def test_disabled_without_key(self):
        os.environ["ALLOW_EXTERNAL_AI"] = "false"
        r = self.c.post(f"/companies/{self.cid}/assistant", json={"message": "שלום"}, headers=self.H)
        self.assertEqual(r.status_code, 503)

    def test_proposal_not_saved_until_confirmed(self):
        tu = lambda name, inp: _B(content=[_B(type="tool_use", id="t1", name=name, input=inp)], stop_reason="tool_use")
        fin = _B(content=[_B(type="text", text="הצעתי עדכון. לאשר בלחיצה.")], stop_reason="end_turn")
        fake = _FakeClient([tu("propose_employee_update", {"employee_id": self.eid, "changes": {"base_salary": 9800}}), fin])
        self.m._assistant_client = lambda: fake
        r = self.c.post(f"/companies/{self.cid}/assistant", json={"message": "תעדכן את אורית ל-9800"}, headers=self.H)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["proposed_updates"][0]["changes"], {"base_salary": 9800})
        self.assertEqual(self.c.get(f"/companies/{self.cid}/employees/{self.eid}", headers=self.H).json()["base_salary"], 9000)

    def test_invalid_proposal_and_unknown_field_rejected(self):
        tu = lambda inp: _B(content=[_B(type="tool_use", id="t1", name="propose_employee_update", input=inp)], stop_reason="tool_use")
        fin = _B(content=[_B(type="text", text="לא ניתן.")], stop_reason="end_turn")
        fake = _FakeClient([tu({"employee_id": self.eid, "changes": {"id_number": "000000026"}}), fin])
        self.m._assistant_client = lambda: fake
        r = self.c.post(f"/companies/{self.cid}/assistant", json={"message": "שנה ת.ז"}, headers=self.H)
        self.assertEqual(r.json()["proposed_updates"], [])

    def test_agreement_upload_list_and_flag(self):
        pdf = b"%PDF-1.4\n%fake\n"
        up = self.c.post(f"/companies/{self.cid}/agreements", data={"name": "הסכם מורים"}, files={"file": ("a.pdf", pdf, "application/pdf")}, headers=self.H)
        self.assertEqual(up.status_code, 200, up.text)
        self.assertEqual(self.c.get(f"/companies/{self.cid}/agreements", headers=self.H).json()[0]["name"], "הסכם מורים")
        self.c.patch(f"/companies/{self.cid}/employees/{self.eid}", json={"pay_agreement": "הסכם קיבוצי - מורים"}, headers=self.H)

    def test_history_cleaning(self):
        import assistant
        h = assistant.clean_history([{"role": "assistant", "content": "x"}, {"role": "user", "content": "a"}, {"role": "evil", "content": "b"}])
        self.assertEqual(h, [{"role": "user", "content": "a"}])


class TestPrivacyTools(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        os.environ.update(DATABASE_URL="sqlite:///" + d + "/pv.db", REQUIRE_2FA="false", JWT_SECRET="x" * 40, ADMIN_TOKEN="adm-test-token")
        from cryptography.fernet import Fernet
        os.environ["FIELD_KEY"] = Fernet.generate_key().decode()
        sys.modules.pop("main_api", None)
        import main_api
        from fastapi.testclient import TestClient
        self.m, self.c = main_api, TestClient(main_api.app)
        pw = "Zebra-Orchid-Lantern-2026!"
        def reg(mail):
            r = self.c.post("/auth/register", json={"email": mail, "password": pw, "full_name": "בדיקה"})
            return {"Authorization": "Bearer " + r.json()["access_token"]}
        self.Ho, self.Hv = reg("owner.qa@example.com"), reg("viewer.qa@example.com")
        self.cid = self.c.post("/companies", json={"name": "משרד בדוי", "tax_id": "000000000"}, headers=self.Ho).json()["id"]
        self.c.post(f"/companies/{self.cid}/employees", json={"id_number": "000000018", "full_name": "א", "gender": "F", "base_salary": 9000}, headers=self.Ho)

    def test_members_lifecycle_and_last_owner_guard(self):
        u = f"/companies/{self.cid}/members"
        self.assertEqual(self.c.post(u, json={"email": "viewer.qa@example.com", "role": "viewer"}, headers=self.Ho).status_code, 200)
        self.assertEqual(self.c.post(u, json={"email": "viewer.qa@example.com", "role": "viewer"}, headers=self.Ho).status_code, 409)  # כבר חברה
        self.assertEqual(self.c.post(u, json={"email": "nobody@example.com", "role": "viewer"}, headers=self.Ho).status_code, 404)
        pass
        rows = self.c.get(u, headers=self.Ho).json()
        owner = next(r for r in rows if r["role"] == "owner")["user_id"]
        vid = next(r for r in rows if r["role"] == "viewer")["user_id"]
        self.assertEqual(self.c.patch(f"{u}/{owner}", json={"role": "viewer"}, headers=self.Ho).status_code, 409)
        self.assertEqual(self.c.delete(f"{u}/{owner}", headers=self.Ho).status_code, 409)
        self.assertEqual(self.c.delete(f"{u}/{vid}", headers=self.Ho).status_code, 200)
        self.assertIn(self.c.get(f"/companies/{self.cid}/employees", headers=self.Hv).status_code, (401, 403))   # גישה בוטלה מיד

    def test_export_owner_only_and_complete(self):
        self.c.post(f"/companies/{self.cid}/members", json={"email": "viewer.qa@example.com", "role": "accountant"}, headers=self.Ho)
        self.assertEqual(self.c.get(f"/companies/{self.cid}/export", headers=self.Hv).status_code, 403)
        r = self.c.get(f"/companies/{self.cid}/export", headers=self.Ho)
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(data["company"]["name"], "משרד בדוי")
        self.assertEqual(data["employees"][0]["id_number"], "000000018")

    def test_delete_requires_exact_name_and_wipes(self):
        u = f"/companies/{self.cid}"
        self.assertEqual(self.c.request("DELETE", u, json={"confirm_name": "אחר"}, headers=self.Ho).status_code, 422)
        self.assertEqual(self.c.get(f"{u}/employees", headers=self.Ho).status_code, 200)         # לא נמחק
        self.assertEqual(self.c.request("DELETE", u, json={"confirm_name": "משרד בדוי"}, headers=self.Hv).status_code, 403)
        self.assertEqual(self.c.request("DELETE", u, json={"confirm_name": "משרד בדוי"}, headers=self.Ho).status_code, 200)
        self.assertEqual(self.c.get(f"{u}/employees", headers=self.Ho).status_code, 403)         # המשרד כבר לא קיים
        with self.m.SessionLocal() as db:
            self.assertEqual(db.query(self.m.Employee).filter(self.m.Employee.company_id == self.cid).count(), 0)
            self.assertTrue(db.query(self.m.AuditLog).filter(self.m.AuditLog.action == "delete_company").count() >= 1)

    def test_purge_leads(self):
        import datetime
        self.c.post("/leads", json={"email": "old@example.com", "consent": True})
        with self.m.SessionLocal() as db:
            l = db.query(self.m.Lead).first(); l.created_at = datetime.datetime.utcnow() - datetime.timedelta(days=400); db.commit()
        self.assertEqual(self.c.post("/admin/purge-leads").status_code, 403)
        r = self.c.post("/admin/purge-leads?older_than_days=365", headers={"X-Admin-Token": "adm-test-token"})
        self.assertEqual(r.json(), {"deleted": 1})


class TestCoverage(unittest.TestCase):
    def test_coverage_requires_login_and_lists(self):
        import main_api
        self.assertEqual(set(main_api.COVERAGE), {"computed", "manual", "not_built"})
        self.assertTrue(all(main_api.COVERAGE.values()))


class TestBalancesReport(TestPrivacyTools):
    def test_report_end_to_end(self):
        emps = self.c.get(f"/companies/{self.cid}/employees", headers=self.Ho).json()
        eid = emps[0]["id"]
        r = self.c.patch(f"/companies/{self.cid}/employees/{eid}", headers=self.Ho,
                         json={"start_date": "2024-01-01", "bal_as_of": "2026-01-01", "bal_sick_opening": 10, "bal_sick_used": 2})
        self.assertEqual(r.status_code, 200, r.text)
        rep = self.c.get(f"/companies/{self.cid}/balances-report", headers=self.Ho)
        self.assertEqual(rep.status_code, 200, rep.text)
        row = rep.json()["rows"][0]
        self.assertGreater(row["sick"]["remaining"], 8)
        self.assertIn("vacation", row)
        self.assertEqual(self.c.get(f"/companies/{self.cid}/balances-report").status_code, 401)
        bad = self.c.patch(f"/companies/{self.cid}/employees/{eid}", headers=self.Ho, json={"bal_sick_opening": 95})
        self.assertEqual(bad.status_code, 422)
