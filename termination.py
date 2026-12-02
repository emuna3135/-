"""
חישוב זכויות סיום העסקה (שכיר במשכורת). ספרייה טהורה: אין גישה למסד נתונים.
עיקרון: כל רכיב נשען על פונקציה קיימת ב-labor_rules (ומקורה הרשום שם) או מוזן ידנית על ידי חשב השכר.
מה שלא ידוע מחזיר MANUAL ולא מנחש. המס על רכיבי הסיום (פטור/פריסה, טופס 161) אינו מחושב כאן.
"""
import datetime
from decimal import Decimal

import labor_rules as lr
from engine import BY_LAW, MANUAL, item, r2

D = Decimal


def full_months_of_service(start, end):
    """חודשים מלאים בין תחילת העבודה לסיומה (כולל יום הסיום). end לפני start -> ValueError."""
    if end < start:
        raise ValueError("תאריך סיום לפני תאריך תחילה")
    last = end + datetime.timedelta(days=1)
    months = (last.year - start.year) * 12 + (last.month - start.month)
    if last.day < start.day:
        months -= 1
    return months


def settlement(*, start_date, end_date, ended_by, severance_components, section14=False,
               unused_vacation_days=None, vacation_day_value=None,
               notice_days_unworked=None, notice_day_value=None, pay_type="monthly",
               min_wage_monthly=None, job_scope=None, quarter_wage=None, section14_terms=None,
               order_rates=False, prior_arrangement=False):
    """
    ended_by: "dismissed" | "resigned".
    section14: האם יש הסדר סעיף 14 (תשלומי המעסיק לקרן במקום פיצויים). אם כן הפיצויים משולמים מהקרן, והמעסיק חב רק
      בהשלמה אם ההפרשות נמוכות מהשכר הקובע; חישוב ההשלמה אינו ממומש -> ידני.
    unused_vacation_days / vacation_day_value: חשב השכר מזין (שווי יום חופשה לא הוכרע במערכת).
    notice_days_unworked / notice_day_value: ימי הודעה מוקדמת שלא ניתנו בפועל והשווי היומי (מוזנים).
    quarter_wage: לעובד בשכר - שכר רבע השנה לפני סיום (או רבע העבודה המלאה ביותר ב-12 חודשים לפי בחירת העובד) לחישוב שווי יום חופשה.
    section14_terms: dict לפי האישור הכללי (route, deposit_rate, completion_rate, disability_insurance, agreement_ok, covered_fraction=1 = חלק
      מהתקופה/השכר שהופקד עליו במלואו); חישוב: פיצויים מלאים x (1 - חלק מוחלף x covered_fraction) = השלמת מעסיק. ללא פרטים -> ידני.
    min_wage_monthly / job_scope: רצפת שכר מינימום לפי היקף משרה (§13ב לחוק פיצויי פיטורים); חסרים -> הפיצויים ידניים.
    מחזיר {"months": int, "items": {...}, "overall": סטטוס, "notes": [...]}
    """
    if ended_by not in ("dismissed", "resigned"):
        raise ValueError("ended_by חייב להיות dismissed או resigned")
    months = full_months_of_service(start_date, end_date)
    items, notes = {}, []

    wage = lr.severance_wage(severance_components)
    items["severance_wage"] = wage
    if ended_by == "resigned":
        items["severance"] = item(None, MANUAL, "התפטרות: זכאות לפיצויים רק בחריגים (§6-§11); לא מחושב אוטומטית")
    elif section14 and section14_terms and wage["value"] is not None:
        full = lr.severance_pay(wage["value"], months, pay_type, min_wage_monthly, job_scope)
        rep = lr.section14_replacement(section14_terms.get("route"), section14_terms.get("deposit_rate", 0),
                                       section14_terms.get("completion_rate", 0),
                                       section14_terms.get("disability_insurance", False),
                                       section14_terms.get("agreement_ok", False))
        if full["value"] is None or rep["value"] is None:
            items["severance"] = item(None, MANUAL, "סעיף 14: " + (rep["note"] if rep["value"] is None else full["note"]))
        else:
            cov = Decimal(str(section14_terms.get("covered_fraction", 1)))
            top_up = r2(D(str(full["value"])) * (1 - rep["value"] * cov))
            st = rep["status"] if full["status"] == rep["status"] else MANUAL
            items["severance"] = item(top_up, st, f"השלמת מעסיק אחרי סעיף 14: פיצויים מלאים {full['value']} x (1 - {rep['value']} x {cov}); " + rep["note"])
    elif section14 and order_rates and wage["value"] is not None:
        full = lr.severance_pay(wage["value"], months, pay_type, min_wage_monthly, job_scope)
        if full["value"] is None:
            items["severance"] = item(None, MANUAL, "פיצויים: " + full["note"])
        else:
            frac = order_covered_fraction(start_date, end_date, prior_arrangement)
            top_up = r2(D(str(full["value"])) * (1 - frac))
            st = full["status"] if full["status"] == lr._status("mandatory_pension_order") else MANUAL
            items["severance"] = item(top_up, st, f"השלמת מעסיק לפי שיעורי המינימום של הצו לפי שנים: פיצויים מלאים {full['value']} x (1 - {frac:.6f}). "
                                      "מניח הפקדה בשיעור המינימום על כל השכר; הפקדות בפועל לפי אישורי הקופה. תקופה לפני 2008 נחשבת כבלי הפקדה")
    elif section14:
        items["severance"] = item(None, MANUAL, "הסדר סעיף 14: הפיצויים משולמים מהקרן; להשלמה יש להעביר section14_terms או order_rates=True")
    elif wage["value"] is None:
        items["severance"] = item(None, MANUAL, "השכר הקובע לא הוכרע: " + wage["note"])
    else:
        items["severance"] = lr.severance_pay(wage["value"], months, pay_type, min_wage_monthly, job_scope)

    if vacation_day_value is None and quarter_wage is not None and pay_type != "monthly":
        dv = lr.vacation_day_value_wage_worker(quarter_wage)   # §10(ב)(2): שכר רבעון / 90
        vacation_day_value = dv["value"]
        notes.append("שווי יום חופשה נגזר משכר רבע השנה (§10(ב)(2) לחוק חופשה שנתית)")
        if unused_vacation_days is not None:
            items["vacation_redemption"] = item(r2(D(str(unused_vacation_days)) * D(str(vacation_day_value))), dv["status"],
                                                "פדיון = ימים x (שכר רבע שנה / 90), §10(ב)(2), §13")
    if "vacation_redemption" in items:
        pass
    elif unused_vacation_days is None or vacation_day_value is None:
        items["vacation_redemption"] = item(None, MANUAL, "יש להזין ימי חופשה שלא נוצלו ושווי יום (§13 לחוק חופשה שנתית)")
    else:
        items["vacation_redemption"] = item(r2(D(str(unused_vacation_days)) * D(str(vacation_day_value))),
                                            MANUAL, "ימים x שווי יום שהוזן; שווי היום לא נבדק מול הנוסח")

    if notice_days_unworked is None or notice_day_value is None:
        items["notice_pay"] = item(None, MANUAL, "יש להזין ימי הודעה מוקדמת שלא ניתנו והשווי היומי")
    else:
        due = lr.advance_notice_days_resignation(months, pay_type)
        note = "ימים x שווי יום שהוזן"
        if due["value"] is not None and D(str(notice_days_unworked)) > due["value"]:
            items["notice_pay"] = item(None, MANUAL,
                                       f"ימי ההודעה שהוזנו ({notice_days_unworked}) מעל הטבלה ({due['value']}); לבדוק")
        else:
            items["notice_pay"] = item(r2(D(str(notice_days_unworked)) * D(str(notice_day_value))), MANUAL,
                                       note + f"; לפי הטבלה בחוק עד {due['value']} ימים (טבלת התפטרות)")
        if ended_by == "dismissed":
            notes.append("טבלת ההודעה המוקדמת אומתה לנוסח ההתפטרות; זהותה לפיטורים לא נבדקה")

    notes.append("מס הכנסה, ביטוח לאומי ופטור/פריסה על רכיבי הסיום (טופס 161) לא מחושבים כאן")
    statuses = {v["status"] for v in items.values()}
    overall = MANUAL if MANUAL in statuses else BY_LAW
    return {"months": months, "items": items, "overall": overall, "notes": notes}


# שיעורי הפרשת מעביד לפיצויים לפי הצו (נוסח משולב, ילקוט הפרסומים 6302, 27.9.2011, עמ' 6940, סעיף 6ד, עמודה "הפרשות המעביד לפיצויים").
# 2014 ואילך: 6% (צו 2016 קובע "לא פחות מ-6%"; ראי labor_rules.pension_floor). מנה: 8.33% = פיצויים מלאים.
ORDER_SEVERANCE_RATE_BY_YEAR = {2008: D("0.834"), 2009: D("1.68"), 2010: D("2.5"), 2011: D("3.34"), 2012: D("4.18"), 2013: D("5"), 2014: D("6")}
FULL_SEVERANCE_RATE = D("8.33")


def order_covered_fraction(start, end, prior_arrangement=False):
    """החלק מפיצויי הפיטורים המלאים שמכוסה בהפרשות מינימום של הצו (סעיף 14 חל אוטומטית על הפרשות הצו מ-2008).
    covered = סכום על כל ימי ההעסקה של (שיעור הפיצויים בשנה / 8.33%) חלקי סך ימי ההעסקה; תקופה לפני תחילת ההפרשות = 0.
    מתחילת ההפרשות לפי סעיף 6ה-ז של הצו: ראי _order_deposit_start.
    החישוב מניח הפקדה בשיעור המינימום של הצו על השכר כולו (עד התקרה). הפקדות בפועל לפי אישורי הקופה הן שקובעות. מחזיר Decimal."""
    if end < start:
        raise ValueError("תאריך סיום לפני תאריך תחילה")
    jan08 = datetime.date(2008, 1, 1)
    dep_from = _order_deposit_start(start, prior_arrangement)
    total = (end - start).days + 1
    covered = D(0)
    d = max(dep_from, start)
    for year in range(d.year, end.year + 1):
        y_start = max(d, datetime.date(year, 1, 1))
        y_end = min(end, datetime.date(year, 12, 31))
        if y_end < y_start:
            continue
        rate = ORDER_SEVERANCE_RATE_BY_YEAR.get(year, ORDER_SEVERANCE_RATE_BY_YEAR[2014])
        covered += D((y_end - y_start).days + 1) * min(D(1), rate / FULL_SEVERANCE_RATE)
    return covered / D(total)


def _order_deposit_start(start, prior_arrangement=False):
    """מועד תחילת ההפרשות לפי צו הפנסיה (ילקוט הפרסומים 6302, עמ' 6940-6941, סעיף 6ה-ז):
    - הסדר פנסיוני קודם: מהיום הראשון לעבודה (ולא לפני 1.1.2008), בלי תקופת המתנה.
    - אחרת: תקופת המתנה של 6 חודשים; עד 31.12.2008 תקופת ההמתנה 9 חודשים.
    - מי שהועסק 9 חודשים ויותר ב-1.1.2008: מ-1.1.2008. מי שהשלים 6 חודשים עד 1.1.2009 (ולא 9 לפני כן): מ-1.1.2009."""
    jan08, jan09 = datetime.date(2008, 1, 1), datetime.date(2009, 1, 1)
    if prior_arrangement:
        return max(start, jan08)
    nine = _add_months(start, 9)
    if nine <= jan08:
        return jan08
    if nine <= datetime.date(2008, 12, 31):
        return nine
    six = _add_months(start, 6)
    if six <= jan09:
        return jan09
    return six


def _add_months(d, n):
    m = d.month - 1 + n
    y, mo = d.year + m // 12, m % 12 + 1
    day = min(d.day, [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][mo - 1])
    return datetime.date(y, mo, day)
