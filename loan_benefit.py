"""
שווי הטבה בגין הלוואה לעובד (ריבית מדומה, סעיף 3(ט) לפקודת מס הכנסה). נוצר 2.12.2026, ענף dev-components.

הכלל כפי שנקבע בסשן: ריבית מינימום שנתית 2026 = 6.53% (2025: 6.69%). הלוואה שקרן ההלוואה בה עד 8,640 ₪ ושצמודה
למדד בלבד: לפי כלל ההצמדה (2024-2027) לא נוצרת הטבה. מעל 8,640: הריבית המינימלית על כל היתרה, ההטבה = יתרה × (ריבית מינימום - ריבית בפועל) / 12.
מקור הריבית 2026: פרסום רשות המסים (נקרא בסשן); כלל ההצמדה עד 8,640: מקור משני, נוסח הסעיף עצמו לא נקרא. לכן המקרה הזה מסומן
לאישור חשבת השכר ולא כ"עפ"י החוק". שנה אחרת מ-2026: MANUAL (שיעור לא ידוע, לא מנחשים).
"""
from decimal import Decimal as D

from engine import ACCOUNTANT, BY_LAW, MANUAL, item, r2

MIN_RATE = {2026: D("0.0653")}
CPI_RULE_LIMIT = D("8640")


def imputed_interest_monthly(balance, agreed_rate, year, principal=None, cpi_linked=False):
    """balance: יתרת ההלוואה בחודש. agreed_rate: ריבית שנתית בפועל (0.02 = 2%). principal: קרן מקורית (ברירת מחדל = יתרה)."""
    b, a = D(str(balance)), D(str(agreed_rate))
    p = b if principal is None else D(str(principal))
    if b < 0 or a < 0 or p < 0:
        raise ValueError("ערכים שליליים אינם חוקיים")
    if year not in MIN_RATE:
        return item(None, MANUAL, f"שיעור ריבית מינימום לשנת {year} לא ידוע (נתמך 2026 בלבד)")
    if p <= CPI_RULE_LIMIT:
        if cpi_linked and a == 0:
            return item(D("0.00"), ACCOUNTANT,
                        "קרן עד 8,640 ₪ צמודה למדד בלבד: לפי כלל ההצמדה אין הטבה. מקור משני, לאשר")
        return item(None, MANUAL, "קרן עד 8,640 ₪ שאינה צמודה למדד בלבד: דורש בדיקה ידנית")
    gap = MIN_RATE[year] - a
    value = r2(b * gap / 12) if gap > 0 else D("0.00")
    return item(value, BY_LAW, f"יתרה x (ריבית מינימום {MIN_RATE[year] * 100}% פחות ריבית בפועל) / 12")
