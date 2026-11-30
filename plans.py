"""מסלולי מנוי ותקופת ניסיון. מודול טהור: אין כאן גבייה ואין ספק סליקה.
המחירים והמגבלות הם ערכי טיוטה (None = עוד לא נקבע) ויוגדרו אחרי הפיילוט."""
import datetime

TRIAL_DAYS = 30
PLANS = {
    "pilot": {"label": "פיילוט", "max_active_employees": 50, "price_month": 0},
    "start": {"label": "התחלה", "max_active_employees": None, "price_month": None},
    "freelance": {"label": "עצמאית", "max_active_employees": None, "price_month": None},
    "office": {"label": "משרד", "max_active_employees": None, "price_month": None},
}


def trial_end(start: datetime.date, days: int = TRIAL_DAYS) -> datetime.date:
    return start + datetime.timedelta(days=days)


def status(plan: str, started: datetime.date, today: datetime.date, paid_until=None) -> str:
    """'active' | 'trial' | 'expired'. פיילוט נחשב פעיל עד שמסיימים אותו ידנית."""
    if plan not in PLANS:
        raise ValueError("מסלול לא מוכר")
    if plan == "pilot":
        return "active"
    if paid_until and today <= paid_until:
        return "active"
    return "trial" if today <= trial_end(started) else "expired"


def can_add_employee(plan: str, active_count: int) -> tuple:
    """(מותר, סיבה). מגבלה None = עדיין לא נקבעה, ולכן לא חוסמים."""
    if plan not in PLANS:
        raise ValueError("מסלול לא מוכר")
    lim = PLANS[plan]["max_active_employees"]
    if lim is not None and active_count >= lim:
        return False, f"המסלול '{PLANS[plan]['label']}' מוגבל ל-{lim} עובדים פעילים"
    return True, None
