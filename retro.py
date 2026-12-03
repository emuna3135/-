"""
תיקון תלוש רטרואקטיבי: השוואת גרסאות של אותו חודש וזיהוי חודשים מאוחרים שנשענים על גרסה ישנה. נוצר 3.12.2026.

חישוב מחדש של חודש (קריאה נוספת ל-calculate) שומר גרסה חדשה ואינו מוחק את הקודמת (PaystubV2 הוא רשומות מצטברות; התלוש
האחרון הוא הנוכחי). המצטבר של החודש מוחלף, ולכן חודשים מאוחרים יותר שחושבו לפני התיקון נשענים על מצטבר ישן ומסומנים "דורשים חישוב מחדש".
המודול רק משווה ומסמן; החישוב מחדש של החודשים המאוחרים נעשה בידי המשתמש/ת (חשב שכר מאשר כל חודש).
"""
from decimal import Decimal as D

COMPARED = ("gross", "taxable", "income_tax", "national_insurance", "health", "pension_employee", "net")
EMPLOYER_KEYS = ("national_insurance", "pension", "severance", "study_fund")


def _num(v):
    return None if v is None else D(str(v))


def compare(old, new):
    """מחזיר רשימת הפרשים {field, old, new, diff} לשדות שהשתנו, ועוד הפרשי מעביד."""
    out = []
    for k in COMPARED:
        a, b = _num(old.get(k)), _num(new.get(k))
        if a != b:
            out.append({"field": k, "old": None if a is None else float(a), "new": None if b is None else float(b),
                        "diff": None if a is None or b is None else float(b - a)})
    eo, en = old.get("employer") or {}, new.get("employer") or {}
    for k in sorted(set(eo) | set(en)):
        a, b = _num(eo.get(k)), _num(en.get(k))
        if a != b:
            out.append({"field": "employer." + k, "old": None if a is None else float(a),
                        "new": None if b is None else float(b),
                        "diff": None if a is None or b is None else float(b - a)})
    return out


def stale_months(versions, year, month):
    """versions: רשימת {year, month, created_at} של כל גרסאות התלוש של העובד (ללא ערבוב עובדים).
    מחזיר חודשים מאוחרים משנת/חודש התיקון (באותה שנה ואחריה) שהגרסה האחרונה שלהם נוצרה לפני הגרסה האחרונה של חודש התיקון."""
    latest = {}
    for v in versions:
        key = (v["year"], v["month"])
        if key not in latest or v["created_at"] > latest[key]:
            latest[key] = v["created_at"]
    base = latest.get((year, month))
    if base is None:
        return []
    return sorted(k for k, t in latest.items() if k > (year, month) and t < base)
