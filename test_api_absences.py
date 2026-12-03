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

    def test_public_week_changes_overtime_divisor(self):
        a = self.calc(ot_hours_125=10)
        b = self.calc(ot_hours_125=10, week_type="public")
        self.assertEqual(a.status_code, 200, a.text)
        self.assertEqual(b.status_code, 200, b.text)
        self.assertEqual(round(a.json()["overtime_pay"], 2), round(9000 / 182 * 1.25 * 10, 2))
        self.assertEqual(round(b.json()["overtime_pay"], 2), round(9000 / 173.33 * 1.25 * 10, 2))

    def test_study_fund_above_ceiling_is_taxable_benefit(self):
        from lab import synthetic_lab as S
        r = self.c.post(f"/companies/{self.cid}/employees", headers=self.H, json=dict(
            id_number=S.make_id(700002), full_name="עובד שכר גבוה", gender="M", start_date="2026-01-01", base_salary=20000,
            employer_study_fund_rate=0.075, bank_code="12", bank_branch="600", bank_account_no="1000002",
            family_name="בדיוני", first_name="עובד", street="הרצל", city="תל אביב", zip="61000"))
        self.assertEqual(r.status_code, 200, r.text)
        eid = r.json()["id"]
        self.c.put(f"/companies/{self.cid}/employees/{eid}/form101/2026", headers=self.H,
                   json=dict(signed_on="2026-01-02", marital="single"))
        res = self.c.post(f"/companies/{self.cid}/employees/{eid}/calculate", headers=self.H, json=dict(year=2026, month=1))
        self.assertEqual(res.status_code, 200, res.text)
        # (20000 - 15712) * 7.5% = 321.60 נזקף כהכנסה חייבת
        self.assertEqual(round(res.json()["gross"], 2), round(20000 + 321.60, 2))

    def test_settings_review_and_card_week_type(self):
        from lab import synthetic_lab as S
        url = f"/companies/{self.cid}/employees"
        r = self.c.post(url, headers=self.H, json=dict(
            id_number=S.make_id(700003), full_name="עובד הגדרות", gender="M", start_date="2026-01-01", base_salary=9000))
        self.assertEqual(r.status_code, 200, r.text)
        eid = r.json()["id"]
        self.c.put(f"{url}/{eid}/form101/2026", headers=self.H, json=dict(signed_on="2026-01-02", marital="single"))
        calc = lambda: self.c.post(f"{url}/{eid}/calculate", headers=self.H,
                                   json=dict(year=2026, month=1, ot_hours_125=10)).json()
        before = calc()
        self.assertEqual({i["key"] for i in before["review"]}, {"overtime_settings", "pension_base"})
        self.assertEqual(before["overall_status"], "נדרש טיפול ידני")
        p = self.c.patch(f"{url}/{eid}", headers=self.H, json=dict(
            week_type="public", daily_hours_position="8", pension_base_approved=True))
        self.assertEqual(p.status_code, 200, p.text)
        after = calc()
        self.assertNotIn("review", after)
        self.assertEqual(round(after["overtime_pay"], 2), round(9000 / 173.33 * 1.25 * 10, 2))
        bad = self.c.patch(f"{url}/{eid}", headers=self.H, json=dict(daily_hours_position="10"))
        self.assertEqual(bad.status_code, 422)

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

    def test_hourly_reserve_below_threshold_paid_by_btl(self):
        base = self.calc()
        r = self.calc(reserve_days=5, reserve_worker_type="daily_hourly", reserve_counted_days=40)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIsNone(r.json()["reserve_claim"]["value"])
        self.assertEqual(r.json()["gross"], base.json()["gross"])

    def test_hourly_reserve_via_employer_added_to_pay(self):
        r = self.calc(reserve_days=5, reserve_worker_type="daily_hourly", reserve_counted_days=75,
                      reserve_income_3m=36000, reserve_worked_pay=7000)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["reserve_claim"]["value"], 2000.0)   # 36000/90 x 5
        self.assertEqual(float(r.json()["gross"]), 9000.0)

    def test_hourly_reserve_missing_inputs_rejected(self):
        kw = dict(reserve_days=5, reserve_worker_type="daily_hourly")
        self.assertEqual(self.calc(**kw).status_code, 422)
        self.assertEqual(self.calc(reserve_counted_days=80, **kw).status_code, 422)
        self.assertEqual(self.calc(reserve_counted_days=80, reserve_income_3m=36000, **kw).status_code, 422)
        self.assertEqual(self.calc(reserve_counted_days=80, reserve_income_3m=36000, reserve_worked_pay=0,
                                   ot_hours_125=2, **kw).status_code, 422)

    def test_retro_report_after_recalculation(self):
        url = f"/companies/{self.cid}/employees/{self.eid}/retro?year=2026&month=2"
        # בלי גרסה שנייה: 404
        self.calc_month(2)
        self.assertEqual(self.c.get(url, headers=self.H).status_code, 404)
        self.calc_month(3)
        self.calc_month(2, bonus=500)
        r = self.c.get(url, headers=self.H)
        self.assertEqual(r.status_code, 200, r.text)
        fields = {x["field"] for x in r.json()["changes"]}
        self.assertIn("gross", fields)
        self.assertEqual(r.json()["stale_months"], [{"year": 2026, "month": 3}])

    def calc_month(self, month, **kw):
        r = self.c.post(f"/companies/{self.cid}/employees/{self.eid}/calculate", headers=self.H,
                        json=dict(year=2026, month=month, **kw))
        self.assertEqual(r.status_code, 200, r.text)

    def test_audit_chain_two_entries_one_transaction(self):
        import main_api
        db = main_api.SessionLocal()
        try:
            main_api.audit(db, "u", self.cid, "t1", "x", "1", "a")
            main_api.audit(db, "u", self.cid, "t2", "x", "2", "b")
            db.commit()
            seqs = [c.seq for c in db.query(main_api.AuditChain).filter(main_api.AuditChain.company_id == self.cid)
                    .order_by(main_api.AuditChain.seq).all()]
        finally:
            db.close()
        self.assertEqual(seqs, list(range(1, len(seqs) + 1)))

    def test_audit_chain_detects_tampering(self):
        import main_api
        self.calc()
        url = f"/companies/{self.cid}/audit-log/verify"
        ok = self.c.get(url, headers=self.H)
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertTrue(ok.json()["ok"], ok.text)
        self.assertGreater(ok.json()["checked"], 0)
        db = main_api.SessionLocal()
        try:
            row = db.query(main_api.AuditLog).filter(main_api.AuditLog.company_id == self.cid,
                                                     main_api.AuditLog.action == "calculate").first()
            row.detail = "אל תסמכו"
            db.commit()
        finally:
            db.close()
        bad = self.c.get(url, headers=self.H).json()
        self.assertFalse(bad["ok"])

    def test_export_and_restore_round_trip(self):
        exp = self.c.get(f"/companies/{self.cid}/export", headers=self.H)
        self.assertEqual(exp.status_code, 200)
        data = exp.json()
        c2 = self.c.post("/companies", json={"name": "משרד שחזור", "tax_id": None}, headers=self.H).json()["id"]
        r = self.c.post(f"/companies/{c2}/restore", headers=self.H, json={"data": data})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["employees"], len(data["employees"]))
        emps = self.c.get(f"/companies/{c2}/employees", headers=self.H).json()
        self.assertEqual(len(emps), len(data["employees"]))
        # שחזור שני למשרד שכבר יש בו עובדים: נדחה
        self.assertEqual(self.c.post(f"/companies/{c2}/restore", headers=self.H, json={"data": data}).status_code, 409)

    def test_restore_rejects_bad_id_without_saving(self):
        c3 = self.c.post("/companies", json={"name": "משרד שחזור 2", "tax_id": None}, headers=self.H).json()["id"]
        bad = {"employees": [{"id": "x", "id_number": "123", "full_name": "א"}]}
        self.assertEqual(self.c.post(f"/companies/{c3}/restore", headers=self.H, json={"data": bad}).status_code, 422)
        self.assertEqual(self.c.get(f"/companies/{c3}/employees", headers=self.H).json(), [])


if __name__ == "__main__":
    unittest.main()
