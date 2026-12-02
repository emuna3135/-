"""
טופס 161, "הודעה על פרישה מעבודה", חלק א' (הודעת המעסיק): מבנה נתונים, בדיקות תקינות וחישובי עזר. נוצר 2.12.2026, ענף dev-components.

מקור רשמי שנקרא ב-2.12.2026: הטופס עצמו (נוסח סופי 2023, מעודכן 1.2024, מערך הדיגיטל הלאומי), סעיפים א1-א13 והערות השוליים (1)-(30),
ומכתב רשות המסים 28.9.2023 + מצגת מערכת עזיבת מקום עבודה (3.2024). נוסח ה-XSD והאקסל לא נקראו עדיין: קובץ XML אינו מיוצר כאן.
המערכת לא משדרת: חשבת השכר מכניסה את הנתונים למערכת רשות המסים בעצמה.

הנוסחאות (הערות שוליים 25-29):
- סכום המענק הכולל = סה"כ א9 + א10 + א11.
- מענק פטור לפי 7(9א): הנמוך מבין (משכורת חודשית אחרונה x 150%, עד תקרת 7(9א)(א) לכל שנת עבודה) x תקופת העבודה, וסה"כ המענקים בא9.
  תקרה 2026 = 13,750 לשנת עבודה (לוח עזר 2026 של רשות המסים, כפי שנרשם בקטלוג המקורות). שנה אחרת: MANUAL. פטירה (פי 2, 7(9א)(ב)): MANUAL, תקרה לא נקראה.
- תקרת רצף פיצויים = חבות הפיצויים + 4 x השכר הממוצע במשק x שנות הוותק (הערה 27). פירוש "השכר הממוצע" ופירוש 4 x לשנה/חודש: ACCOUNTANT, לאישור.
- תקופת עבודה (הערה 7): ימי עבודה בפועל בניכוי חל"ת, חלקי 365.
"""
import datetime
from decimal import Decimal as D

from engine import ACCOUNTANT, BY_LAW, MANUAL, item, r2

PAYER_CODES = {
    1: "המעסיק", 2: "מינהלת הגמלאות של עובדי המדינה", 3: "קופה מרכזית לפיצויים",
    4: "קופת גמל לפיצויים או לתגמולים (הפקדות עד 2008)", 5: "קופת פנסיה ותיקה", 6: "קופת גמל לקצבה",
}
PAYMENT_TYPES = {20: "מענק פרישה", 22: "מענק כוחות הביטחון", 23: "מענק פרישה עקב פטירה", 30: "קצבה טרם הפרישה"}
REASONS = {"retire": "גימלאות, פיטורין או התפטרות", "death": "פטירה", "disability": "נכות יציבה של 75% לפחות"}
EXEMPTION_CEILING_PER_YEAR = {2026: D("13750")}
EXEMPTION_SHARE = D("1.5")
MAX_GRANT_ROWS = 5


def work_period(start, end, unpaid_leave_days=0):
    """תקופת עבודה בפועל: ימים (כולל יום ההתחלה והפרישה) בניכוי חל"ת, ושנים = ימים / 365."""
    if end < start:
        raise ValueError("תאריך פרישה מוקדם מתחילת העבודה")
    if unpaid_leave_days < 0:
        raise ValueError("ימי חל\"ת שליליים")
    days = (end - start).days + 1 - int(unpaid_leave_days)
    if days <= 0:
        raise ValueError("אין ימי עבודה בפועל")
    return {"days": days, "years": D(days) / D(365)}


def exempt_grant(last_monthly_salary, work_years, total_grants, year, reason="retire"):
    """סכום מענק פטור לפי 7(9א) (הערה 28)."""
    s, y, t = D(str(last_monthly_salary)), D(str(work_years)), D(str(total_grants))
    if s < 0 or y < 0 or t < 0:
        raise ValueError("ערכים שליליים אינם חוקיים")
    if reason == "death":
        return item(None, MANUAL, "פטירה: פטור פי 2 עד תקרת 7(9א)(ב), התקרה לא נקראה")
    ceil = EXEMPTION_CEILING_PER_YEAR.get(year)
    if ceil is None:
        return item(None, MANUAL, f"תקרת הפטור לשנת {year} לא ידועה (נתמך: 2026)")
    per_year = min(s * EXEMPTION_SHARE, ceil)
    value = r2(min(per_year * y, t))
    return item(value, BY_LAW, f"min(min(150% x משכורת אחרונה, {ceil}) x {r2(y)} שנות עבודה, סה\"כ מענקים {r2(t)}); נוסח: טופס 161 הערה 28")


def severance_continuity_ceiling(severance_liability, avg_monthly_wage, seniority_years):
    """תקרת רצף פיצויים (הערה 27): חבות הפיצויים + 4 x השכר הממוצע x שנות ותק."""
    a, w, y = D(str(severance_liability)), D(str(avg_monthly_wage)), D(str(seniority_years))
    if a < 0 or w < 0 or y < 0:
        raise ValueError("ערכים שליליים אינם חוקיים")
    return item(r2(a + 4 * w * y), ACCOUNTANT,
                "חבות פיצויים + 4 x שכר ממוצע x שנות ותק (טופס 161 הערה 27); פירוש 'שכר ממוצע' (חודשי, לגמלאות) ו-'לשנה' לאישור")


def validate_part_a(data):
    """מחזיר רשימת בעיות [{field, text, level}] ו-totals. לא זורק על קלט חסר."""
    issues = []

    def bad(field, text, level="error"):
        issues.append({"field": field, "text": text, "level": level})

    emp, er = data.get("employee") or {}, data.get("employer") or {}
    for f in ("id", "last_name", "first_name", "birth_date"):
        if not emp.get(f):
            bad(f"employee.{f}", "שדה חובה חסר (א1)")
    if not er.get("name") or not er.get("deduction_file"):
        bad("employer", "שם המעסיק ומספר תיק ניכויים חובה (א2)")
    if data.get("reason") not in REASONS:
        bad("reason", "סיבת פרישה לא תקינה (א3)")
    start, end = data.get("start_date"), data.get("end_date")
    if not isinstance(start, datetime.date) or not isinstance(end, datetime.date):
        bad("dates", "תאריכי התחלה ופרישה חובה (א4)")
    elif end < start:
        bad("dates", "תאריך פרישה מוקדם מתחילת העבודה")
    sal = data.get("salaries") or {}
    for k, label in (("last_monthly", "משכורת חודשית אחרונה"), ("insured_last", "משכורת מבוטחת אחרונה"),
                     ("severance_liable", "משכורת חבות פיצויים")):
        if sal.get(k) is None:
            bad(f"salaries.{k}", f"{label} חסרה (א6)", "warn")
    rows = data.get("grants") or []
    if len(rows) > MAX_GRANT_ROWS:
        bad("grants", f"יותר מ-{MAX_GRANT_ROWS} שורות בא9: יש להוסיף עמוד", "warn")
    total = D(0)
    for i, g in enumerate(rows, 1):
        if g.get("payer_code") not in PAYER_CODES:
            bad(f"grants[{i}].payer_code", "קוד משלם לא תקין")
        if g.get("payment_type") not in PAYMENT_TYPES:
            bad(f"grants[{i}].payment_type", "סוג תשלום לא תקין")
        try:
            amt = D(str(g.get("amount", 0)))
        except Exception:
            amt = D(0)
            bad(f"grants[{i}].amount", "סכום לא מספרי")
        if amt < 0:
            bad(f"grants[{i}].amount", "סכום שלילי")
        total += amt
    for g in data.get("taxed_deposits") or []:
        total += D(str(g.get("amount", 0)))
    for g in data.get("pre_retirement_annuity") or []:
        total += D(str(g.get("total_basis", 0)))
    if emp.get("is_controlling_owner") or emp.get("is_relative_of_owner"):
        bad("employee", "בעל שליטה או קרוב: הטיפול עובר לפקיד שומה (חלק ג'2)", "warn")
    return {"issues": issues, "ok": not any(i["level"] == "error" for i in issues), "total_grant": r2(total)}
