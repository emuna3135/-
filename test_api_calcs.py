import os
import unittest

os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
from fastapi.testclient import TestClient

import main_api


class FakeUser:
    id = "u"
    role = "accountant"


class TestCalcEndpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        main_api.app.dependency_overrides[main_api.current_user] = lambda: FakeUser()
        cls.c = TestClient(main_api.app)

    @classmethod
    def tearDownClass(cls):
        main_api.app.dependency_overrides.clear()

    def test_loan(self):
        r = self.c.post("/loan-benefit/calc", json={"balance": 100000, "agreed_rate": 0, "year": 2026, "cpi_linked": True})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["value"], 544.17)

    def test_holiday(self):
        r = self.c.post("/holiday-pay/calc", json={"avg_daily_wage": 300, "seniority_months": 12,
                                                   "unexcused_absence_adjacent": False})
        self.assertEqual(r.json()["value"], 300.0)

    def test_late_wage(self):
        r = self.c.post("/late-wage/calc", json={"late_gross_wage": 10000, "due_date": "2026-05-09",
                                                 "paid_date": "2026-05-14"})
        self.assertEqual(r.json()["value"], 500.0)

    def test_grossup(self):
        r = self.c.post("/grossup/calc", json={"target_net": 9000, "year": 2026, "month": 6})
        self.assertEqual(r.status_code, 200)
        self.assertGreater(r.json()["value"], 9000)

    def test_bad_input_422(self):
        r = self.c.post("/loan-benefit/calc", json={"balance": -1, "agreed_rate": 0, "year": 2026})
        self.assertEqual(r.status_code, 422)


if __name__ == "__main__":
    unittest.main()
