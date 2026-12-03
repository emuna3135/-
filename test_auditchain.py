import unittest

import auditchain as a


def build(rows):
    chain, prev = [], a.GENESIS
    for i, r in enumerate(rows, 1):
        h = a.entry_hash(prev, r)
        chain.append({"seq": i, "log_id": r["id"], "prev_hash": prev, "hash": h})
        prev = h
    return chain


ROWS = [{"id": f"r{i}", "at": f"2026-12-0{i}T10:00:00", "user_id": "u", "company_id": "c", "action": "calculate",
         "entity": "employee", "entity_id": "e", "detail": f"d{i}"} for i in range(1, 4)]


class TestChain(unittest.TestCase):
    def test_ok(self):
        r = a.verify(build(ROWS), {x["id"]: x for x in ROWS})
        self.assertTrue(r["ok"]); self.assertEqual(r["checked"], 3)

    def test_modified_row_detected(self):
        ch = build(ROWS)
        bad = {x["id"]: dict(x) for x in ROWS}
        bad["r2"]["detail"] = "changed"
        r = a.verify(ch, bad)
        self.assertFalse(r["ok"]); self.assertEqual(r["broken_at"], 2)

    def test_deleted_row_detected(self):
        ch = build(ROWS)
        rows = {x["id"]: x for x in ROWS}
        del rows["r2"]
        self.assertEqual(a.verify(ch, rows)["broken_at"], 2)

    def test_removed_chain_entry_detected(self):
        ch = build(ROWS)
        del ch[1]
        self.assertFalse(a.verify(ch, {x["id"]: x for x in ROWS})["ok"])

    def test_empty_chain_ok(self):
        self.assertTrue(a.verify([], {})["ok"])


if __name__ == "__main__":
    unittest.main()
