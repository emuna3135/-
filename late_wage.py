"""
פיצוי הלנת שכר, סעיף 17 לחוק הגנת השכר. נוצר 2.12.2026, ענף dev-components.

הכלל (מקורות משניים: כל-זכות, פורטל זכויות העובדים, פרוטוקול; נוסח הסעיף עצמו לא נקרא; נוסח תיקון 1 בכנסת מאשר שהפיצוי הוא "הסכום הגבוה מבין" שתי חלופות):
א. 5% מהשכר המולן לשבוע הראשון שלאחר מועד התשלום, ו-10% לכל שבוע נוסף או חלק משבוע (לא מצטבר על הפיצוי עצמו).
ב. הפרשי הצמדה למדד לתקופה, ועוד 20% על (שכר מולן + הפרשי הצמדה) לכל חודש, חלק מחודש באופן יחסי.
הפיצוי הוא הגבוה משתי החלופות. השכר המולן הוא שכר העבודה ברוטו בלבד, בלי תשלומים נלווים או החזר הוצאות.
מועד התשלום ותחילת ההלנה (עד ה-9 בחודש העוקב): מוזן על ידי המשתמש. חלופה ב' דורשת שינוי מדד מוזן; בלעדיו מוחזר רק חסם תחתון עם סטטוס MANUAL.
חלק חודש בחלופה ב': ימים/30 (קירוב; לאשר). בית הדין רשאי להפחית פיצוי; החישוב כאן הוא הסכום המרבי לפי החוק, לא הערכה לפסק דין.
"""
from datetime import date
from decimal import Decimal as D
import math

from engine import ACCOUNTANT, MANUAL, item, r2

NOTE = "סעיף 17 לחוק הגנת השכר (מקורות משניים); מרבי לפי החוק, בית הדין רשאי להפחית"


def late_wage_compensation(late_gross_wage, due_date, paid_date, cpi_change=None):
    """late_gross_wage: שכר ברוטו שהולן. cpi_change: שינוי המדד בתקופה כשבר (0.012 = 1.2%), אם ידוע."""
    w = D(str(late_gross_wage))
    if w < 0:
        raise ValueError("שכר שלילי אינו חוקי")
    if not (isinstance(due_date, date) and isinstance(paid_date, date)):
        raise ValueError("תאריכים נדרשים")
    days = (paid_date - due_date).days
    if days <= 0:
        return item(D("0.00"), ACCOUNTANT, "שולם במועד: אין הלנה")
    weeks = math.ceil(days / 7)
    a = r2(w * (D("0.05") + D("0.10") * (weeks - 1)))
    if cpi_change is None:
        return item(a, MANUAL, f"חלופה א' בלבד ({weeks} שבועות): חסם תחתון. חלופה ב' (הצמדה + 20% לחודש) דורשת שינוי מדד. " + NOTE)
    c = D(str(cpi_change))
    diff = w * c
    b = r2(diff + (w + diff) * D("0.2") * D(days) / D(30))
    return item(max(a, b), ACCOUNTANT,
                f"הגבוה מבין א' {a} (שבועות: {weeks}) וב' {b} (ימים/30 לחלק חודש, קירוב). " + NOTE)
