import unittest
from decimal import Decimal as D

import pension_base as pb


class TestPensionBase(unittest.TestCase):
    def test_unknown_average_is_manual(self):
        self.assertIsNone(pb.mandatory_base(9000, None)["value"])

    def test_base_is_lower_of_two(self):
        self.assertEqual(pb.mandatory_base(9000, 13000)["value"], D("9000.00"))
        self.assertEqual(pb.mandatory_base(20000, 13000)["value"], D("13000.00"))

    def test_min_deposits(self):
        r = pb.min_deposits(10000, 13000)["value"]
        self.assertEqual(r["employee"], D("600.00"))
        self.assertEqual(r["employer"], D("650.00"))
        self.assertEqual(r["severance"], D("600.00"))

    def test_above_cap_uses_cap(self):
        r = pb.min_deposits(30000, 13000)["value"]
        self.assertEqual(r["employer"], D("845.00"))

    def test_check_ok(self):
        r = pb.check_deposits(10000, 13000, {"employee": 600, "employer": 650, "severance": 600})
        self.assertEqual(r["value"], {})

    def test_check_shortfall(self):
        r = pb.check_deposits(10000, 13000, {"employee": 600, "employer": 400, "severance": 600})
        self.assertEqual(r["value"], {"employer": D("250.00")})

    def test_check_manual_without_average(self):
        self.assertIsNone(pb.check_deposits(10000, None, {})["value"])

    def test_bad_input(self):
        with self.assertRaises(ValueError):
            pb.mandatory_base(-1, 13000)


if __name__ == "__main__":
    unittest.main()
