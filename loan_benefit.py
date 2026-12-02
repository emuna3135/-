"""
שווי הטבה בגין הלוואה לעובד (הפרש ריבית, סעיף 3(ט) לפקודת מס הכנסה). נוצר 2.12.2026, עודכן לפי מקורות רשמיים באותו יום, ענף dev-components.

מקורות רשמיים שנקראו ב-2.12.2026:
- תקנות מס הכנסה (קביעת שיעור ריבית), התשמ"ה-1985 (btl.gov.il/Laws1/02_0103_100070.pdf): לשנת 2026 השיעור 6.53% (ק"ת 12151, עמ' 490).
- פקודת מס הכנסה, סעיף 3(ט) (btl.gov.il/Laws1/00_0103_000000.pdf): סכום ההלוואה לעניין 3(ט) לשנת 2026 = 8,640 ₪, שיעור הריבית 6.53%.
- לוח עזר 2026 של רשות המסים (gov.il): "תקרת ההלוואה 3(ט) שחל עליו רק שיעור עליית המדד: 8,640; שיעור הריבית 3(ט): 6.53%".
- מדריך רשות המסים לדוח השנתי (gov.il, Guides_IncomeTax_da-2025.pdf): הלוואה שיתרתה עד 8,640 (ושאינה לבעל שליטה): ההפרש בין הריבית ששולמה לשיעור עליית המדד;
  הלוואה מעל 8,640, או לבעל שליטה גם מתחת לסכום: ההפרש בין הריבית ששולמה לשיעור עליית המדד בתוספת שיעור ריבית שנתית (6.53% ב-2026).
הנוסחה כאן: הפרש ריבית שנתי = (ריבית ייחוס - ריבית שנגבתה בפועל), כשריבית הייחוס = עליית המדד (עד 8,640) או עליית המדד + 6.53% (מעל, או בעל שליטה).
הלוואה צמודה למדד: עליית המדד נכללת גם בצד הריבית בפועל, ולכן מתבטלת.
שנה אחרת מ-2026: MANUAL. עליית מדד שנתית שלא הוזנה בהלוואה לא צמודה: MANUAL. חישוב חודשי = יתרה x הפרש שנתי / 12 (קירוב; לאישור חשבת השכר).
"""
from decimal import Decimal as D

from engine import ACCOUNTANT, BY_LAW, MANUAL, item, r2

MIN_RATE = {2026: D("0.0653")}
CPI_RULE_LIMIT = {2026: D("8640")}
SRC = "סעיף 3(ט) לפקודה, תקנות ריבית 1985 ולוח עזר 2026"


def imputed_interest_monthly(balance, agreed_rate, year, principal=None, cpi_linked=False,
                             controlling_owner=False, cpi_annual=None):
    """balance: יתרה. agreed_rate: ריבית שנתית בפועל (0.02). principal: קרן/יתרה לבדיקת סף 8,640. cpi_annual: עליית מדד שנתית (0.03), נדרש להלוואה לא צמודה."""
    b, a = D(str(balance)), D(str(agreed_rate))
    p = b if principal is None else D(str(principal))
    if b < 0 or a < 0 or p < 0:
        raise ValueError("ערכים שליליים אינם חוקיים")
    if year not in MIN_RATE:
        return item(None, MANUAL, f"שיעור ריבית 3(ט) לשנת {year} לא ידוע (נתמך 2026 בלבד)")
    full_rate = controlling_owner or p > CPI_RULE_LIMIT[year]
    if cpi_linked:
        gap = (MIN_RATE[year] - a) if full_rate else D(0)      # עליית המדד מתבטלת: ההלוואה צמודה
    else:
        if cpi_annual is None:
            return item(None, MANUAL, "הלוואה לא צמודה: נדרשת עליית מדד שנתית לחישוב ריבית הייחוס (מדד + ריבית)")
        ref = D(str(cpi_annual)) + (MIN_RATE[year] if full_rate else D(0))
        gap = ref - a
    value = r2(b * max(gap, D(0)) / 12)
    how = "מדד + 6.53%" if full_rate else "מדד בלבד"
    return item(value, BY_LAW, f"יתרה x (ריבית ייחוס [{how}] פחות ריבית בפועל) / 12; {SRC}; חישוב חודשי = שנתי/12 (קירוב)")
