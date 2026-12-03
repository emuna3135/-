"""
יתרות חופשה, מחלה והבראה לעובד. נוצר 25.11.2026, ענף dev-components.

עקרונות:
1. יתרה = פתיחה (מוזנת ע"י רואת החשבון) + צבירה/זכאות - ניצול. אין ניחוש של מה שלא נקבע במקור רשמי.
2. מחלה: צבירה יום וחצי לחודש עבודה מלא, תקרה 90 מצטבר (חוק דמי מחלה §4(א)). חודש חלקי: חלקיות מוזנת (§4(ב)).
3. חופשה: זכאות שנתית לפי labor_rules (קלנדרי בשבוע 6 ימים; ימי עבודה בשבוע 5 ימים רק בכפוף לכללים שם). העברת יתרה לשנה
   הבאה אינה מוגדרת כאן: היתרה הפותחת מוזנת ידנית ("עפ"י רואת חשבון").
4. הבראה: ימים לפי ותק (engine.recuperation_days); מימוש הכסף נעשה ב-engine.recuperation_pay.
5. יתרה שלילית (ניצול מעבר לזכאות) לא נחסמת; היא מסומנת לטיפול ידני.
"""
from decimal import Decimal as D

import engine as E
import labor_rules as L

SICK_PER_MONTH = D("1.5")
SICK_CAP = D(90)


def _d(x, name):
    try:
        v = D(str(x))
    except Exception:
        raise ValueError(f"{name}: ערך לא תקין")
    if v < 0:
        raise ValueError(f"{name}: ערך שלילי")
    return v


def sick_balance(opening=0, month_fractions=(), used=0):
    """month_fractions: חלקיות כל חודש עבודה בתקופה (1 = חודש מלא). הצבירה נעצרת בתקרה 90 (מצטבר)."""
    bal = _d(opening, "opening")
    if bal > SICK_CAP:
        raise ValueError("יתרת פתיחה מעל תקרת 90 ימים")
    accrued = D(0)
    for i, f in enumerate(month_fractions):
        f = _d(f, f"month_fractions[{i}]")
        if f > 1:
            raise ValueError("חלקיות חודש מעל 1")
        add = min(SICK_PER_MONTH * f, SICK_CAP - bal)
        bal += add
        accrued += add
    used = _d(used, "used")
    remaining = bal - used
    notes = ["יום וחצי לחודש עבודה מלא, עד 90 יום מצטבר (חוק דמי מחלה §4(א))"]
    if remaining < 0:
        notes.append("ניצול מעבר לצבירה: נדרש טיפול ידני")
    return {"status": L._status("sick_accrual"), "opening": D(str(opening)), "accrued": accrued,
            "used": used, "remaining": remaining, "notes": notes}


def vacation_balance(year_of_service, five_day_week=False, days_worked=None, continuous_year=True,
                     opening=0, used=0, as_of_year=2026):
    """זכאות שנתית + יתרה. days_worked: ימי עבודה בשנה (לחלקיות לפי §3(ב)/(ג)); None = שנה מלאה."""
    base = (L.annual_leave_net_days_five_day_week(year_of_service, as_of_year) if five_day_week
            else L.annual_leave_statutory_days(year_of_service))
    ent = base["value"]
    status = base["status"]
    notes = [base["note"]]
    if ent is not None and days_worked is not None:
        p = L.annual_leave_proportional(ent, _d(days_worked, "days_worked"), continuous_year)
        ent, status = p["value"], p["status"]
        notes.append(p["note"])
    if ent is None:
        return {"status": L.MANUAL, "entitlement": None, "opening": D(str(opening)), "used": D(str(used)),
                "remaining": None, "notes": notes + ["זכאות לא נקבעה ממקור רשמי: להזין ידנית"]}
    ent = D(str(ent))
    opening, used = _d(opening, "opening"), _d(used, "used")
    remaining = opening + ent - used
    notes.append("יתרה פותחת מוזנת ידנית (העברה בין שנים: עפ\"י רואת חשבון)")
    if remaining < 0:
        notes.append("ניצול מעבר לזכאות: נדרש טיפול ידני")
    return {"status": status, "entitlement": ent, "opening": opening, "used": used,
            "remaining": remaining, "notes": notes}


def recreation_balance(seniority_year, paid_days=0, job_fraction="1"):
    """ימי הבראה לפי ותק, פחות מה ששולם בשנת ההבראה. חלקיות משרה משפיעה על הסכום בכסף (recuperation_pay), לא על הימים."""
    r = E.recuperation_days(seniority_year)
    if r["value"] is None:
        return {"status": L.MANUAL, "entitled": None, "paid": D(str(paid_days)), "remaining": None, "notes": [r["note"]]}
    paid = _d(paid_days, "paid_days")
    rem = D(str(r["value"])) - paid
    notes = [r["note"]]
    if rem < 0:
        notes.append("שולם מעבר לזכאות: נדרש טיפול ידני")
    return {"status": r["status"], "entitled": D(str(r["value"])), "paid": paid, "remaining": rem, "notes": notes}


def _years_of_service(start, today):
    """שנת העסקה שבעיצומה: שנים מלאות מאז תחילת העבודה + 1. None אם אין תאריך תחילה או שהוא בעתיד."""
    if not start or start > today:
        return None
    full = today.year - start.year - ((today.month, today.day) < (start.month, start.day))
    return full + 1


def _full_months(since, today):
    if not since or since > today:
        return 0
    return (today.year - since.year) * 12 + today.month - since.month - (1 if today.day < since.day else 0)


def employee_report_row(d, today):
    """שורת דוח יתרות לעובד. d = רשומת עובד (dict). קלט היתרות ידני (bal_*); שום דבר לא מנוחש.
    מחלה: הצבירה נספרת לפי חודשים מלאים מ-bal_as_of; חלקיות חודש לא מחושבת. חופשה: זכאות שנתית לשנת העסקה הנוכחית."""
    import datetime as _dt
    def _date(x):
        if isinstance(x, _dt.date):
            return x
        try:
            return _dt.date.fromisoformat(str(x)) if x else None
        except ValueError:
            return None
    start, as_of = _date(d.get("start_date")), _date(d.get("bal_as_of"))
    yos = _years_of_service(start, today)
    row = {"full_name": d.get("full_name"), "year_of_service": yos, "notes": []}
    if yos is None:
        row["notes"].append("אין תאריך תחילת עבודה תקין: אי אפשר לחשב ותק")
        return row
    f = lambda k: d.get(k) or 0
    try:
        months = _full_months(as_of, today) if as_of else 0
        row["sick"] = sick_balance(f("bal_sick_opening"), [1] * months, f("bal_sick_used"))
        if not as_of:
            row["notes"].append("חסר תאריך שאליו מתייחסות יתרות הפתיחה: לא נספרה צבירת מחלה")
        elif months:
            row["notes"].append(f"צבירת מחלה נספרה ל-{months} חודשים מלאים מאז {as_of.isoformat()}; חלקיות חודש לא מחושבת")
        row["vacation"] = vacation_balance(yos, bool(d.get("five_day_week")), None, True,
                                           f("bal_vacation_opening"), f("bal_vacation_used"), today.year)
        if not d.get("vacation_table_approved"):
            row["vacation"]["needs_approval"] = True
            row["vacation"]["notes"].append("טבלת החופשה תלויה בעסק ולא אושרה לעובד: חושבה לפי החוק (שבוע "
                                            + ("5" if d.get("five_day_week") else "6") + " ימים). לאשר בכרטיס העובד")
        row["recreation"] = recreation_balance(yos, f("bal_recreation_used"))
    except ValueError as e:
        row["notes"].append(str(e))
    return row
