"""
גילום (ברוטו מנטו מבוקש), חודש בודד. נוצר 2.12.2026, ענף dev-components.

מוצא את הברוטו הנמוך ביותר שנטו שלו (לפי engine.compute_month, בדיוק אותם כללים ושיעורים) לפחות הנטו המבוקש,
בחיפוש בינארי עם דיוק של אגורה אחת (הנטו קופץ בסדר גודל של אגורה בגלל עיגולים, ולכן "מינימלי" מדויק עד כשקל). כל פרמטר אחר של compute_month מועבר כמות שהוא (נקודות זיכוי, פנסיה, מצטבר וכו').
אם החישוב מחזיר פריט שאינו מוכרע (MANUAL/None), הגילום לא מוכרע ומוחזר MANUAL ולא מנחשים.
לא מטופל: גילום על רכיב נפרד בשנה מצטברת (השפעה על חודשים הבאים), הטבות בשווי שאינן במזומן, ותקרות ב"ל מצטברות.
"""
from decimal import Decimal as D

from engine import MANUAL, compute_month, item, r2

CENT = D("0.01")


def _net(gross, **kw):
    r = compute_month(gross=gross, **kw)
    return r["net"], r


def gross_for_net(target_net, **kw):
    """target_net: הנטו המבוקש. kw: year, month, points, mode, prev וכו' כמו ב-compute_month (לא כולל gross)."""
    t = D(str(target_net))
    if t < 0:
        raise ValueError("נטו שלילי אינו חוקי")
    if "gross" in kw:
        raise ValueError("gross אינו פרמטר")
    lo, hi = D(0), max(t * 2, D(1000))
    for _ in range(40):                      # הרחבת הגבול העליון עד שהנטו מגיע ליעד
        n, _r = _net(hi, **kw)
        if n is None:
            return item(None, MANUAL, "פריט שכר אינו מוכרע בטווח הזה: גילום לא ניתן לחישוב")
        if n >= t:
            break
        hi *= 2
    else:
        return item(None, MANUAL, "לא נמצא ברוטו שמגיע לנטו המבוקש")
    while hi - lo > CENT:
        mid = r2((lo + hi) / 2)
        if mid <= lo or mid >= hi:
            break
        n, _r = _net(mid, **kw)
        if n is None:
            return item(None, MANUAL, "פריט שכר אינו מוכרע: גילום לא ניתן לחישוב")
        if n >= t:
            hi = mid
        else:
            lo = mid
    n, res = _net(hi, **kw)
    return item(hi, res["overall_status"],
                f"ברוטו מינימלי שנטו שלו {n} (יעד {t}); מחושב לפי אותם כללי compute_month")
