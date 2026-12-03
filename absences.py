"""
היעדרויות בחישוב החודשי של עובד בשכר חודשי: ימי מחלה וחל"ת. נוצר 3.12.2026, ענף dev-components.

ימי מחלה: חוק דמי מחלה, התשל"ו-1976 (btl.gov.il/Laws1/00_098_000000.pdf), סעיף 2(א): יום 1 ללא תשלום, ימים 2-3 מחצית,
מהיום הרביעי מלא; סעיף 5(א): שכר שהיה מקבל. עובד חודשי: ימי לוח כולל מנוחה (labor_rules.sick_pay_percent).
כלומר ניכוי מהשכר החודשי = שכר יומי x סכום (1 - אחוז התשלום) לכל יום מחלה רצוף.
שכר יומי לעובד חודשי = שכר חודשי / 30 (כפי שמופיע ב-labor_rules.sick_pay: ימי לוח). מצב זה נשאר "עפ"י רואת חשבון":
המקור ליום של עובד חודשי (חלוקה ב-30) לא נקרא כנוסח רשמי כאן.
חל"ת (חופשה ללא תשלום): אין כאן מקור רשמי למחלק היומי. ללא divisor מפורש מחזיר MANUAL; עם divisor (לרוב 30 או 25, לפי הסכם
העסקה) מחזיר ACCOUNTANT.
מילואים: התגמול משולם דרך המעסיק ומוחזר ע"י הביטוח הלאומי; ראו ni_benefits.reserve_*; אינו מוזן כאן.
"""
from decimal import Decimal as D

from engine import ACCOUNTANT, MANUAL, item, r2
from labor_rules import sick_pay_percent

DAYS_IN_MONTH_FOR_DAILY = D(30)
SICK_NOTE = "ימי מחלה רצופים בחודש: יום 1 ללא תשלום, 2-3 מחצית, 4+ מלא (חוק דמי מחלה §2(א)); שכר יומי = חודשי/30"


def sick_deduction(monthly_salary, sick_days):
    """סכום לניכוי מהשכר החודשי בגין ימי מחלה רצופים. sick_days: ספירת ימי לוח רצופים בחודש (0 = אין)."""
    s = D(str(monthly_salary))
    n = int(sick_days)
    if s < 0 or n < 0 or n > 31:
        raise ValueError("שכר או ימי מחלה לא תקינים")
    if n == 0:
        return item(D("0.00"), ACCOUNTANT, "אין ימי מחלה")
    daily = s / DAYS_IN_MONTH_FOR_DAILY
    loss = sum((D(1) - sick_pay_percent(d) for d in range(1, n + 1)), D(0)) * daily
    return item(r2(loss), ACCOUNTANT, f"{n} ימי מחלה: " + SICK_NOTE)


def unpaid_leave_deduction(monthly_salary, unpaid_days, divisor=None):
    """ניכוי חל"ת. divisor: חלוקת השכר החודשי ליום (30/25/...) לפי הסכם ההעסקה; ללא divisor: טיפול ידני."""
    s = D(str(monthly_salary))
    n = int(unpaid_days)
    if s < 0 or n < 0 or n > 31:
        raise ValueError("שכר או ימי חל\"ת לא תקינים")
    if n == 0:
        return item(D("0.00"), ACCOUNTANT, "אין ימי חל\"ת")
    if divisor in (None, 0):
        return item(None, MANUAL, "ניכוי יום חל\"ת: לא הוגדר מחלק יומי (30/25). המקור נקבע בהסכם ההעסקה")
    d = D(str(divisor))
    if d <= 0:
        raise ValueError("מחלק יומי חייב להיות חיובי")
    return item(r2(s / d * n), ACCOUNTANT, f"{n} ימי חל\"ת x שכר חודשי/{d.normalize()} (לפי הסכם העסקה)")


def adjust_base_salary(monthly_salary, sick_days=0, unpaid_days=0, unpaid_divisor=None):
    """בסיס שכר מותאם לחודש. מחזיר (שכר מותאם או None, רשימת פריטים). None = לפחות רכיב אחד דורש טיפול ידני."""
    lines = []
    s = D(str(monthly_salary))
    total = D(0)
    ok = True
    for label, it in (("מחלה", sick_deduction(s, sick_days)),
                      ("חל\"ת", unpaid_leave_deduction(s, unpaid_days, unpaid_divisor))):
        lines.append({"kind": label, **it})
        if it["value"] is None:
            ok = False
        else:
            total += it["value"]
    if not ok:
        return None, lines
    return r2(max(s - total, D(0))), lines
