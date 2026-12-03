"""
הגדרות חובה לעובד וסימונים לאישור חשבת השכר (WORKPLAN סעיף 14). פונקציות טהורות, נבדקות ב-test_employee_settings.py.

אין ברירת מחדל שקטה: כשהגדרה שתלויה בעסק לא נבחרה בכרטיס העובד, החישוב מסומן לאישור (approve)
או לטיפול ידני (manual). המודול אינו משנה סכומים.

מקורות (נקראו 3.12.2026):
- מחלק 182 ושבוע 42 שעות: צו הרחבה לקיצור שבוע העבודה 2018 (gov.il), סעיפים 2.1, 2.8.
- סף יומי: ברשמי מופיעים 8, 8.6 ו-9 (ראו sources_catalog "סף יומי לשעות נוספות"), ולכן נקבע לכל עובד.
- גיל פרישה: לפי כל זכות, עפ"י רואת חשבון (לא "עפ"י החוק"):
  https://www.kolzchut.org.il/he/הפרשות_לביטוח_פנסיוני_לעובד_או_עובדת_שהגיעו_לגיל_פרישה (נקרא 3.12.2026).
  עובד קיים שעבר את גיל 67 אצל אותו מעסיק: ממשיכים להפריש. מי שהתקבל מגיל 67: תלוי בקצבה שאינה של ביטוח לאומי;
  הדף סותר את עצמו (שני תנאים מצטברים מול "לפחות אחד"), ולכן כל מי שהתקבל מגיל 67 נשאר בטיפול ידני.
- משרד החינוך (poh.education.gov.il/administrative/salary/training-gemel/pension/, נקרא 3.12.2026) מסכם את סעיף 4(א)(6)
  לצו: מי שפרש בגיל פרישת חובה ומקבל קצבה (למעט ביטוח לאומי) אינו חייב בהפרשה. נוסח הצו עצמו (gov.il,
  workers-rights_working-conditions_pension_H096.pdf) לא נקרא: הגישה לקובץ לא אושרה בריצה. לא הושלמו 9 שכבות
  חיפוש, ולכן המודול רק מסמן ואינו משנה אף סכום.
"""
import datetime

import eligibility

MANUAL = "manual"
APPROVE = "approve"
MANDATORY_RETIREMENT_AGE = 67
_SOURCE_RETIRE = "לפי כל זכות (עמוד \"הפרשות לביטוח פנסיוני לעובד או עובדת שהגיעו לגיל פרישה\", נקרא 3.12.2026)"


def _item(key, level, note):
    return {"key": key, "level": level, "note": note}


def overtime_review(d, ot_hours, week_type_given=False):
    if not ot_hours:
        return []
    missing = []
    if not (week_type_given or d.get("week_type")):
        missing.append("סוג שבוע העבודה (42 או 40 שעות)")
    if not d.get("daily_hours_position"):
        missing.append("משרה יומית (8 / 8.6 / 9 שעות)")
    if not missing:
        return []
    return [_item("overtime_settings", MANUAL,
                  "שעות נוספות: לא הוגדרו בכרטיס העובד " + " ו".join(missing) + ". נדרש טיפול ידני: לוודא שספירת השעות "
                  "והמחלק מתאימים להסדר בעסק")]


def base_review(d):
    out = []
    pension = d.get("pension_employee_rate") or d.get("employer_pension_rate")
    custom = d.get("pension_base_codes") or d.get("pension_include_ot") or d.get("pension_include_bonus")
    if pension and not (d.get("pension_base_approved") or custom):
        out.append(_item("pension_base", APPROVE,
                         "בסיס הפנסיה תלוי בעסק ולא אושר לעובד: חושב לפי ברירת המחדל (יסוד ורכיבים קבועים). לאשר בכרטיס העובד"))
    study = d.get("study_fund_employee_rate") or d.get("employer_study_fund_rate")
    if study and not d.get("study_fund_base_approved"):
        out.append(_item("study_fund_base", APPROVE,
                         "בסיס קרן ההשתלמות תלוי בעסק ולא אושר לעובד: ההפקדות חושבו על בסיס הפנסיה. לאשר בכרטיס העובד"))
    return out


def _date(x):
    if isinstance(x, datetime.date):
        return x
    try:
        return datetime.date.fromisoformat(str(x)[:10]) if x else None
    except ValueError:
        return None


def retirement_review(d, year, month):
    age = eligibility.age_at_end_of_month(d.get("birth_date"), year, month)
    if age is None or age < MANDATORY_RETIREMENT_AGE:
        return []
    birth, start = _date(d.get("birth_date")), _date(d.get("start_date"))
    if start is None:
        return [_item("retirement_pension", MANUAL,
                      "עובד בגיל 67 ומעלה בלי תאריך תחילת עבודה: אי אפשר לדעת אם חלה חובת הפרשה לפנסיה. " + _SOURCE_RETIRE)]
    age_at_start = start.year - birth.year - ((start.month, start.day) < (birth.month, birth.day))
    if age_at_start < MANDATORY_RETIREMENT_AGE:
        return [_item("retirement_pension", APPROVE,
                      "עובד שהגיע לגיל 67 אצל אותו מעסיק: ממשיכים להפריש לפנסיה. עפ\"י רואת חשבון, " + _SOURCE_RETIRE)]
    receives = d.get("receives_work_pension")
    if receives is None:
        return [_item("retirement_pension", MANUAL,
                      "עובד שהתקבל מגיל 67 בלי הצהרה על קצבה (שאינה של ביטוח לאומי): ממשיכים להפריש לפי הכרטיס ומסמנים "
                      "לאישור. " + _SOURCE_RETIRE)]
    if receives:
        return [_item("retirement_pension", MANUAL,
                      "עובד שהתקבל מגיל 67 ומקבל קצבה: ייתכן שאין חובת הפרשה (תלוי במועד הפרישה הקודמת, והמקור סותר את עצמו). "
                      "טיפול ידני. " + _SOURCE_RETIRE)]
    return [_item("retirement_pension", MANUAL,
                  "עובד שהתקבל מגיל 67 ואינו מקבל קצבה (מלבד ביטוח לאומי): לפי המקור יש חובת הפרשה, אך הוא סותר את עצמו "
                  "לגבי מי שהתקבל מגיל 67. טיפול ידני. " + _SOURCE_RETIRE)]


def review_items(d, year, month, ot_hours=0, week_type_given=False):
    return overtime_review(d, ot_hours, week_type_given) + base_review(d) + retirement_review(d, year, month)
