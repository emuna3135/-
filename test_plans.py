import datetime
import unittest

import plans

D = datetime.date


class TestPlans(unittest.TestCase):
    def test_trial_window(self):
        s = D(2026, 12, 1)
        self.assertEqual(plans.trial_end(s), D(2026, 12, 31))
        self.assertEqual(plans.status("start", s, D(2026, 12, 31)), "trial")
        self.assertEqual(plans.status("start", s, D(2027, 1, 1)), "expired")

    def test_paid_overrides_expiry(self):
        self.assertEqual(plans.status("freelance", D(2026, 1, 1), D(2026, 6, 1), paid_until=D(2026, 6, 30)), "active")
        self.assertEqual(plans.status("freelance", D(2026, 1, 1), D(2026, 7, 1), paid_until=D(2026, 6, 30)), "expired")

    def test_pilot_always_active(self):
        self.assertEqual(plans.status("pilot", D(2020, 1, 1), D(2026, 12, 1)), "active")

    def test_limits(self):
        self.assertEqual(plans.can_add_employee("pilot", 49), (True, None))
        self.assertFalse(plans.can_add_employee("pilot", 50)[0])
        self.assertTrue(plans.can_add_employee("office", 10 ** 6)[0])   # עוד לא נקבעה מגבלה

    def test_unknown_plan(self):
        with self.assertRaises(ValueError):
            plans.status("x", D(2026, 1, 1), D(2026, 1, 2))


if __name__ == "__main__":
    unittest.main()
