"""
בסיס ההפרשה המינימלית לפנסיית חובה ובדיקת הפקדה. נוצר 2.12.2026, ענף dev-components.

מקור רשמי שנקרא ב-2.12.2026: צו הרחבה (נוסח משולב) לפנסיה חובה, י"פ 6302 (gov.il/BlobFolder/guide/labor-wage/he/workers-rights_working-conditions_pension_H096.pdf):
2(ב): "השכר הממוצע במשק" = לפי אופן החישוב המותווה בסעיף 2 לחוק הביטוח הלאומי; 6(ב): השכר המבוטח = שכר העובד ורכיביו במשמעם בחוק ובתקנות פיצויי פיטורים;
6(ג): חובת הביטוח חלה על השכר ששולם לעובד או על השכר הממוצע במשק, הנמוך מביניהם. רכיבי השכר לפי תקנה 1 לתקנות פיצויי פיטורים (חישוב הפיצויים והתפטרות), התשכ"ד-1964.
חוזר רשות שוק ההון 2025-174: "השכר הממוצע" בתקנוני הקרנות = סעיף 2(ב) לחוק הביטוח הלאומי (גמלאות), 13,316 ב-2025 בלי הקפאה; החוזר מופנה לקרנות ולא למעסיקים.
לא הוכרע: איזו הגדרה (גמלאות או דמי ביטוח, 12,536 ב-2025) חלה על המעסיק לפי הצו. לכן השכר הממוצע הוא קלט, ובלעדיו התוצאה MANUAL. הסטטוס תמיד ACCOUNTANT.
מעל הבסיס המינימלי מותר להפקיד יותר (וולונטרי); הבדיקה כאן רק שההפקדה לא נמוכה מהמינימום.
"""
from decimal import Decimal as D

from engine import ACCOUNTANT, MANUAL, PENSION_FLOOR, item, r2


def mandatory_base(insured_wage, avg_monthly_wage):
    """הבסיס המינימלי להפרשת חובה: הנמוך מבין השכר המבוטח לפי תקנה 1 לבין השכר הממוצע במשק (צו 6(ג))."""
    if avg_monthly_wage is None:
        return item(None, MANUAL, "השכר הממוצע במשק לא הוזן (הגדרה לא הוכרעה: גמלאות או דמי ביטוח)")
    w, a = D(str(insured_wage)), D(str(avg_monthly_wage))
    if w < 0 or a <= 0:
        raise ValueError("ערכים לא חוקיים")
    return item(r2(min(w, a)), ACCOUNTANT, "min(שכר מבוטח, שכר ממוצע במשק); צו הפנסיה 6(ג); הגדרת השכר הממוצע לאישור")


def min_deposits(insured_wage, avg_monthly_wage):
    """הפקדות מינימום חודשיות לפי רצפת 2017+: עובד 6%, מעסיק 6.5%, פיצויים 6%."""
    base = mandatory_base(insured_wage, avg_monthly_wage)
    if base["value"] is None:
        return base
    b = base["value"]
    return item({k: r2(b * rate) for k, rate in PENSION_FLOOR.items()}, ACCOUNTANT,
                f"בסיס {b} x רצפות הצו (עובד 6%, מעסיק 6.5%, פיצויים 6%)")


def check_deposits(insured_wage, avg_monthly_wage, actual):
    """actual: {'employee','employer','severance'} סכומים בפועל. מחזיר רשימת חוסרים (ריקה = תקין)."""
    m = min_deposits(insured_wage, avg_monthly_wage)
    if m["value"] is None:
        return item(None, MANUAL, m["note"])
    short = {k: r2(m["value"][k] - D(str(actual.get(k, 0)))) for k in m["value"]
             if D(str(actual.get(k, 0))) < m["value"][k]}
    return item(short, ACCOUNTANT, "חוסר = מינימום פחות בפועל (רק רכיבים חסרים)" if short else "ההפקדות לא נמוכות מהמינימום")
