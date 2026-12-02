"""
דמי חגים לעובד בשכר שעתי/יומי. נוצר 2.12.2026, ענף dev-components.

מקור רשמי שנקרא ב-2.12.2026: צו ההרחבה בענף השמירה והאבטחה (ילקוט הפרסומים 6899, 26.10.2014, gov.il/BlobFolder/dynamiccollectorresultitem/extention-order-securing-2014), סעיף 19: עובד בשכר זכאי לתשלום מלא ל-9 ימי חג אחרי 3 חודשי עבודה ובתנאי שלא נעדר סמוך לחג (19(א)); גובה התשלום = ממוצע שכר יום רגיל ב-3 החודשים שלפני חודש החג (19(ג)); עובד שעבד בחג מקבל תוספת 50% ויום מנוחה חלופי ואינו זכאי לדמי החג (19(ב)). זה נוסח צו ענפי, ואין לראות בו כלל כללי לכל המעסיקים.
חשוב (נבדק 2.12.2026): אין חוק כללי לדמי חגים לעובד שעתי/יומי. הזכות נובעת מצווי הרחבה ענפיים (למשל כוח אדם, בניין, ניקיון, שמירה) ומהסכמים קיבוציים, ולכן הכללים משתנים לפי ענף. תנאי 3 חודשים ו-9 ימים נקראו בעמודי כל-זכות על ענפי כוח אדם ובניין בלבד (משני); צו כללי רשמי לא נמצא.
כללי זכאות כפי שנאספו (מקורות משניים, נוסח צו ההרחבה/החוק לא נקרא כאן): 9 חגים בשנה; ותק של 3 חודשים לפחות;
אין היעדרות שלא באישור ביום העבודה שלפני או שאחרי החג; אין תשלום כשהחג חל ביום מנוחה שבועי/בימים שהעובד לא עובד.
גובה: שכר יום רגיל, על פי ממוצע שהוזן (שיטת הממוצע היא נוהג, לא נוסח חוק). עבודה בחג: 150% (שכר רגיל + תוספת 50%) ויום מנוחה חלופי, ללא דמי חג נוספים.
כל הערכים מסומנים לאישור חשבת השכר ולא "עפ"י החוק"; מקרה לא ברור מחזיר MANUAL.
"""
from decimal import Decimal as D

from engine import ACCOUNTANT, MANUAL, item, r2

MIN_SENIORITY_MONTHS = 3
WORK_ON_HOLIDAY_MULTIPLIER = D("1.5")
NOTE = "אין חוק כללי; הכלל תלוי בצו ענפי/הסכם קיבוצי (מקורות משניים). לאשר מול הצו הרלוונטי לענף"


def holiday_pay(avg_daily_wage, seniority_months, unexcused_absence_adjacent, works_on_holiday_day=True,
                worked_on_holiday=False, hours_worked=None, avg_hourly_wage=None):
    """avg_daily_wage: שכר יום ממוצע. works_on_holiday_day: האם החג חל ביום שבו העובד עובד בדרך כלל."""
    w, s = D(str(avg_daily_wage)), D(str(seniority_months))
    if w < 0 or s < 0:
        raise ValueError("ערכים שליליים אינם חוקיים")
    if s < MIN_SENIORITY_MONTHS:
        return item(D("0.00"), ACCOUNTANT, "ותק מתחת ל-3 חודשים: אין זכאות. " + NOTE)
    if not works_on_holiday_day:
        return item(D("0.00"), ACCOUNTANT, "החג חל ביום שהעובד לא עובד בו: אין תשלום. " + NOTE)
    if unexcused_absence_adjacent is None:
        return item(None, MANUAL, "לא ידוע אם הייתה היעדרות שלא באישור לפני/אחרי החג")
    if unexcused_absence_adjacent:
        return item(D("0.00"), ACCOUNTANT, "היעדרות שלא באישור ביום שלפני/אחרי החג: אין זכאות. " + NOTE)
    pay = r2(w)
    if worked_on_holiday:
        if hours_worked is None or avg_hourly_wage is None:
            return item(None, MANUAL, "עבודה בחג: נדרשים שעות ושכר שעתי לחישוב 250%")
        work = r2(D(str(hours_worked)) * D(str(avg_hourly_wage)) * WORK_ON_HOLIDAY_MULTIPLIER)
        return item(work, ACCOUNTANT, "עבודה בחג 150% (תוספת 50%, ללא דמי חג) לפי צו השמירה; ענפים אחרים עשויים להיות שונים. " + NOTE)
    return item(pay, ACCOUNTANT, "דמי חג = שכר יום ממוצע. " + NOTE)
