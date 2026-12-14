"""
אירוע חופשת לידה: חשבת השכר רושמת "יצאה לחופשת לידה בחודש X, צפויה לחזור בחודש Y", והמערכת מציעה את הערכים לחודשי החופשה.
נוצר 14.12.2026, ענף dev-components. כל פלט הוא הצעה לאישור (ACCOUNTANT) או MANUAL. המערכת לא מנחשת.

מה מבוסס על מקור:
- בסיס ההפקדה בחופשת לידה לעובד בשכר (לא במשכורת קבועה) = ממוצע השכר ב"ששת החודשים שבהם עבד בפועל" לפני תקופת הדמים. מקור רשמי: תקנות עבודת נשים (מועדים וכללים
  לתשלומים לקופת גמל), תשס"ח-2008, תקנה 1 (btl.gov.il/Laws1/02_0019_100009.pdf, נקרא 14.12.2026). לעובד במשכורת: המשכורת החודשית. המעסיק משלם בשיעורים הרגילים כאילו המשיכה לעבוד (תקנה 2, 4(ג)).
- חלק העובדת: מנוכה ככל הניתן מהשכר האחרון עד שיעור חודשיים, והיתרה כמקדמות על חשבון שכר שהמעסיק משלם (תקנה 4(ב), אותו מקור).
- חופשה ללא שכר: אין שכר ששולם, ולכן ההפקדות שמשלם המעסיק הן שווי שנזקף לשכר החייב (נצפה ב-10 תלושי "מיכפל" של עובדת אחת, מאי-יולי 2026: הזקיפה = בדיוק 20% מהשכר המבוטח,
  כלומר 6.5% תגמולים + 6% פיצויים + 7.5% השתלמות).
- חלק העובדת (פנסיה והשתלמות) משולם בחופשה כמקדמה על חשבון שכר ומוחזר אחרי החזרה (חוק עבודת נשים סעיף 7א ותקנות 2008).

מה לא ידוע ולכן MANUAL:
- איך חושב השכר המבוטח בתלושים שנבדקו: לא הצלחתי לשחזר אותו מהחודשים הנראים בתלושים (חסרים חודשי עבודה לפני ינואר). ההצעה כאן היא הכלל מהתקנות, לאימות.
- אם פיצויים נכללים בזקיפה: בתלוש שנבדק כן (6%), לא נבדק מול מקור רשמי. הפרמטר include_severance נשאר גלוי ומסומן.
- האם בכלל יש זקיפה בתקופת דמי הלידה: חילן מצטטת הנחיית רשות המסים (2021) שלפיה אין לחייב בשווי כשההפקדה כאילו המשיכה לקבל משכורת ובתוך התקרות. את ההנחיה עצמה לא קראתי
  מהמקור הרשמי, והיא סותרת את הזקיפה בתלושים שנבדקו. לא נקבע. נדרש מקור רשמי לפני שהמערכת מציעה זקיפה כברירת מחדל.
- הזקיפה החודשית השלילית אחרי החזרה (שורה 093 בתלוש) והחזר המקדמה: אין נוסחה במקור רשמי.
- תקרת קרן השתלמות (15,712) לא נבדקה מול טבלת רשות המסים, ולכן לא מיושמת כאן.
"""
from decimal import Decimal as D

from engine import ACCOUNTANT, MANUAL, item, r2

LOOKBACK_MONTHS = 6


def _ym(year, month):
    return year * 12 + (month - 1)


def _from_ym(n):
    return n // 12, n % 12 + 1


def average_insured_wage(history, leave_start):
    """ממוצע השכר המבוטח ב-6 החודשים שלפני leave_start=(שנה, חודש).
    history: רשימת {"year","month","insured_wage"}. חודשים חסרים לא מומצאים: אם יש פחות מ-6, מחשבים מהקיימים ומסמנים.
    """
    # תקנות עבודת נשים (מועדים וכללים לתשלומים לקופת גמל), תשס"ח-2008, תקנה 1 (btl.gov.il/Laws1/02_0019_100009.pdf):
    # לעובד בשכר = הממוצע "בששת החודשים שבהם עבדו בפועל" לפני התקופה. כלומר 6 החודשים האחרונים שבהם היה שכר, לא 6 חודשי לוח.
    start = _ym(*leave_start)
    worked = {}
    for h in history or []:
        k = _ym(int(h["year"]), int(h["month"]))
        w = D(str(h["insured_wage"]))
        if k < start and w > 0:
            worked[k] = w
    last = sorted(worked, reverse=True)[:LOOKBACK_MONTHS]
    if not last:
        return item(None, MANUAL, "אין היסטוריית חודשי עבודה לפני החופשה: יש להזין את השכר המבוטח או את הממוצע ידנית")
    avg = r2(sum(worked[k] for k in last) / len(last))
    if len(last) < LOOKBACK_MONTHS:
        return item(avg, ACCOUNTANT,
                    f"ממוצע של {len(last)} חודשים בלבד מתוך 6 (החסרים לא הומצאו). לאימות מול חשבת שכר")
    return item(avg, ACCOUNTANT, "ממוצע 6 החודשים האחרונים שבהם עבדה בפועל (תקנה 1 לתקנות 2008, עובד בשכר). לעובדת במשכורת קבועה הבסיס הוא המשכורת החודשית, לא ממוצע")


def scheduled_monthly_wage(year, month, daily_rate):
    """שכר חודשי "כאילו עבדה": שכר יומי כפול ימי עבודה בחודש (ראשון עד חמישי). נצפה בתלוש אחד: ינואר, אפריל, מאי, יוני 2026 יצאו בדיוק כך
    (שכר יומי קבוע כפול 21/22/21/22 ימים). יולי, פברואר ומרץ לא התאימו. לאימות, לא כלל מאומת במקור רשמי."""
    import calendar
    import datetime
    n = sum(1 for d in range(1, calendar.monthrange(year, month)[1] + 1)
            if datetime.date(year, month, d).weekday() in (6, 0, 1, 2, 3))
    return r2(D(str(daily_rate)) * n)


def entitled_by_law(employment_start, pregnancy_start, employed_throughout_pregnancy):
    """האם חלה חובת הפקדה לפי סעיף 7א לחוק עבודת נשים: ותק של 6 חודשים לפחות לפני תחילת ההיריון, וגם יחסי עבודה לאורך כל ההיריון.
    employment_start, pregnancy_start: (שנה, חודש) או None אם לא ידוע. employed_throughout_pregnancy: True/False/None.
    מחזיר True/False/None (None = חסר מידע, המערכת לא מנחשת). חודשים מחושבים בקירוב (הפרש חודשי לוח), לאימות.
    """
    if employed_throughout_pregnancy is False:
        return False
    if employment_start is None or pregnancy_start is None or employed_throughout_pregnancy is None:
        return None
    if _ym(*pregnancy_start) - _ym(*employment_start) < 6:
        return False
    return True


def _imputation_fraction(year, month, entitled, benefit_end):
    """חלק החודש שבו יש זקיפה. entitled=False: כל החודש. True: רק הימים אחרי תום תקופת דמי הלידה. None: לא ידוע."""
    import calendar
    import datetime
    if entitled is False:
        return D(1)
    if entitled is None or benefit_end is None:
        return None
    dim = calendar.monthrange(year, month)[1]
    if datetime.date(year, month, dim) <= benefit_end:
        return D(0)
    if datetime.date(year, month, 1) > benefit_end:
        return D(1)
    return D(dim - benefit_end.day) / D(dim)


def propose_leave(history, leave_start, expected_return, employer_pension_rate=0.065, employer_severance_rate=0.06,
                  employer_study_fund_rate=0.075, employee_pension_rate=0.06, employee_study_fund_rate=0.025,
                  include_severance=True, insured_wage_override=None, entitled=None, benefit_end=None, daily_rate=None, no_deposit_months=None):
    """leave_start, expected_return: (שנה, חודש). חודש החזרה = החודש הראשון שבו העובדת חזרה לעבוד.
    daily_rate: שכר יומי. כשמוזן (והפקדה מרצון, entitled=False), הבסיס לכל חודש = שכר יומי כפול ימי העבודה בחודש, כפי שנצפה בתלוש, ולא ממוצע.
    no_deposit_months: קבוצת (שנה, חודש) שבהם המעסיק לא הפקיד בפועל (למשל חודש בלי יחסי עבודה): אין זקיפה ואין מקדמה.
    entitled: תוצאת entitled_by_law (True/False/None). benefit_end: datetime.date, יום אחרון של דמי הלידה לפי מכתב הביטוח הלאומי.
    זקיפה: אם entitled=False (אין חובה בחוק) - מלאה בכל חודשי החופשה (הפקדה מרצון בלי שכר). אם True - רק על הימים אחרי benefit_end
    (נספח 134 לדוח השנתי של רשות המסים מצביע על כך שבתקופת דמי הלידה ההפקדות בתוך הפטור; לא נקרא מלא). None - לא ידוע, MANUAL.
    """
    s, r = _ym(*leave_start), _ym(*expected_return)
    if r <= s:
        raise ValueError("חודש החזרה חייב להיות אחרי חודש היציאה")
    flags = []
    if insured_wage_override is not None:
        avg = item(r2(insured_wage_override), ACCOUNTANT, "שכר מבוטח שהוזן ידנית")
    else:
        avg = average_insured_wage(history, leave_start)
    if avg["status"] == ACCOUNTANT and "בלבד" in avg["note"]:
        flags.append(avg["note"])
    imp_rate = D(str(employer_pension_rate)) + D(str(employer_study_fund_rate))
    if include_severance:
        imp_rate += D(str(employer_severance_rate))
        flags.append("הזקיפה כוללת פיצויים (כך נצפה בתלוש אחד). לאימות")
    emp_rate = D(str(employee_pension_rate)) + D(str(employee_study_fund_rate))
    if entitled is None:
        flags.append("לא ידוע אם חלה חובת הפקדה בחוק (ותק 6 חודשים לפני ההיריון ויחסי עבודה לאורך כל ההיריון): הזקיפה לא הוצעה")

    months, advance = [], D("0")
    for n in range(s, r):
        y, m = _from_ym(n)
        if (y, m) in set(no_deposit_months or ()):
            months.append({"year": y, "month": m, "base_salary": 0, "pension_base_override": None, "imputation": 0.0,
                           "employee_share_advance": 0.0, "status": ACCOUNTANT,
                           "note": "סומן: המעסיק לא הפקיד בחודש הזה, ולכן אין זקיפה ואין מקדמה. לאישור"})
            continue
        if avg["value"] is None and not (daily_rate is not None and entitled is False):
            months.append({"year": y, "month": m, "base_salary": 0, "pension_base_override": None, "imputation": None,
                           "status": MANUAL, "note": avg["note"]})
            continue
        base = avg["value"]
        if daily_rate is not None and entitled is False:
            base = scheduled_monthly_wage(y, m, daily_rate)
        frac = _imputation_fraction(y, m, entitled, benefit_end)
        adv = r2(base * emp_rate)
        advance += adv
        if frac is None:
            months.append({"year": y, "month": m, "base_salary": 0, "pension_base_override": float(base), "imputation": None,
                           "employee_share_advance": float(adv), "status": MANUAL,
                           "note": "חסר מידע לקביעת זקיפה (חובה בחוק או תאריך סיום דמי לידה)"})
            continue
        imp = r2(base * imp_rate * frac)
        note = ("הפקדה מרצון, בלי חובה בחוק ובלי שכר: זקיפה מלאה" if entitled is False else
                "בתוך תקופת דמי הלידה: אין זקיפה" if frac == 0 else
                "אחרי תום דמי הלידה: זקיפה" + (" חלקית (חלק מהחודש), לאימות" if frac < 1 else ""))
        months.append({"year": y, "month": m, "base_salary": 0, "pension_base_override": float(base),
                       "imputation": float(imp), "employee_share_advance": float(adv), "status": ACCOUNTANT,
                       "note": note + ". הצעה לאישור"})
    if benefit_end is not None and any(x["year"] == benefit_end.year and x["month"] == benefit_end.month for x in months):
        flags.append(f"חודש {benefit_end.month}/{benefit_end.year} (חודש סיום דמי הלידה): בתלוש שנבדק השכר המבוטח בו היה שונה מכל כלל שנמצא "
                     "(כ-62% מהחודש המלא, בלי הסבר). ההצעה לחודש הזה היא לא מאומתת, יש לבדוק ידנית")
    ry, rm = _from_ym(r)
    after = item(None, MANUAL, f"מחודש {rm}/{ry}: ביטול הדרגתי של הזקיפה (שורה 093) והחזר המקדמה. אין נוסחה במקור רשמי, יש להזין ידנית")
    return {"avg": avg, "months": months,
            "advance_total": item(float(r2(advance)) if months and all(x.get("employee_share_advance") is not None for x in months) else None, ACCOUNTANT,
                                  "סך המקדמה על חלק העובדת, להחזרה אחרי החזרה לעבודה; אופן ההחזר ידני"),
            "after_return": after, "flags": flags}
