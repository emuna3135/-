import unittest
from decimal import Decimal as D

import engine
from grossup import gross_for_net

KW = dict(year=2026, month=6, points="2.25", mode="cumulative")


class TestGrossup(unittest.TestCase):
    def test_roundtrip(self):
        r = engine.compute_month(gross=12000, **KW)
        g = gross_for_net(r["net"], **KW)
        self.assertLessEqual(abs(g["value"] - D("12000")), D("1"))
        self.assertGreaterEqual(engine.compute_month(gross=g["value"], **KW)["net"], r["net"])

    def test_minimality(self):
        target = D("9000")
        g = gross_for_net(target, **KW)["value"]
        self.assertGreaterEqual(engine.compute_month(gross=g, **KW)["net"], target)
        self.assertLess(engine.compute_month(gross=g - D("1"), **KW)["net"], target)

    def test_higher_target_needs_higher_gross(self):
        a = gross_for_net(8000, **KW)["value"]
        b = gross_for_net(15000, **KW)["value"]
        self.assertGreater(b, a)

    def test_unresolved_is_manual(self):
        r = gross_for_net(8000, year=2030, month=6, points="2.25", mode="cumulative")
        self.assertIsNone(r["value"])

    def test_negative(self):
        with self.assertRaises(ValueError):
            gross_for_net(-5, **KW)


if __name__ == "__main__":
    unittest.main()
