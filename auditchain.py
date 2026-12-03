"""
שרשרת גיבוב ליומן הביקורת: כל רשומה מקבלת גיבוב שתלוי ברשומה הקודמת של אותו משרד. שינוי, מחיקה או הוספה בדיעבד של רשומה
שוברים את השרשרת ומתגלים בבדיקה. נוצר 3.12.2026. זו הגנה מפני שינוי בשקט, לא הגנה מבעל גישה מלאה למסד (הוא יכול לבנות מחדש את השרשרת).
"""
import hashlib

GENESIS = "0" * 64
FIELDS = ("id", "at", "user_id", "company_id", "action", "entity", "entity_id", "detail")


def entry_hash(prev_hash, row):
    """row: dict עם FIELDS (at כמחרוזת ISO). None מומר למחרוזת ריקה; מפריד \\x1f כדי למנוע בלבול בין שדות."""
    parts = [prev_hash] + ["" if row.get(k) is None else str(row.get(k)) for k in FIELDS]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def verify(chain, rows_by_id):
    """chain: רשימת {seq, log_id, prev_hash, hash} מסודרת לפי seq. rows_by_id: {id: row dict}.
    מחזיר {"ok": bool, "checked": n, "broken_at": seq או None, "reason": טקסט}."""
    prev = GENESIS
    for n, c in enumerate(chain):
        if c["seq"] != n + 1:
            return {"ok": False, "checked": n, "broken_at": c["seq"], "reason": "פער או כפילות במספור השרשרת"}
        row = rows_by_id.get(c["log_id"])
        if row is None:
            return {"ok": False, "checked": n, "broken_at": c["seq"], "reason": "רשומת יומן נמחקה"}
        if c["prev_hash"] != prev or entry_hash(prev, row) != c["hash"]:
            return {"ok": False, "checked": n, "broken_at": c["seq"], "reason": "תוכן הרשומה או סדרה שונו"}
        prev = c["hash"]
    return {"ok": True, "checked": len(chain), "broken_at": None, "reason": "השרשרת תקינה"}
