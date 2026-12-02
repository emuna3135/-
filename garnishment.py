"""
עיקול שכר אצל המעסיק: כמה מהנטו ניתן לעקל. נוצר 2.12.2026, ענף dev-components.

הכלל (חוק הגנת השכר, סעיף 8): מהשכר נטו מוגן סכום השווה לגמלת הבטחת הכנסה לפי הרכב המשפחה (טבלה).
אם הסכום המוגן גבוה מ-80% מהשכר נטו, מוגנים 80% מהשכר נטו. שכר יומי: הסכום המוגן הוא 1/25 מהחודשי.
חוב מזונות: אין הגבלה (ניתן לעקל את כל הנטו, לפי הוראות הצו).

מקור הסכומים: אתר ביטוח לאומי, הבטחת הכנסה, "סכום הקצבה" בתוקף מ-1.1.2026, בני 55 עד גיל הפרישה (נקרא ישירות 2.12.2026):
יחיד 2,596; בני זוג 3,893; זוג וילד 4,516; זוג ושני ילדים ומעלה 5,139; הורה יחיד וילד 4,250; הורה יחיד ושני ילדים ומעלה 5,289.
כלל ה-80% (8(א)), חלוקה ב-25 לשכר יומי (8(א1)) וחריג המזונות (8(ב)): נוסח חוק הגנת השכר נקרא 2.12.2026 מהעתק ביטוח לאומי (btl.gov.il/Laws1/00_0106_000000.pdf).
הוכרע (2.12.2026): בסיס ה-80% הוא הנטו. נוסח תיקון חוק הגנת השכר (הכנסת, fs.knesset.gov.il/11/law/11_lsr_210421.pdf) מגדיר "שכר העבודה החודשי" = השכר החודשי הנותר אחרי ניכוי תשלום שהמעסיק חייב לנכותו על פי חיקוק; והסכום המוגן הוא הגימלה לפי סעיף 5(א) לחוק הבטחת הכנסה לפי הרכב המשפחה של העובד בחודש שקדם לתשלום השכר.
לא הוכרע: איזה גיל/טור בטבלה חל על כל עובד (הטבלה שבקוד: בני 55 עד פרישה), ומקרה נטו שאינו עולה על הטבלה (הנוסח הלשוני מקטין את המוגן ל-80%, כלומר 20% ניתן לעיקול; כל-זכות ופסיקת רשם מביאות גם "אין לעקל כלל"). לכן הסטטוס נשאר ACCOUNTANT והמקרה האחרון MANUAL.
מקרה לא מוכרע: שכר נטו שאינו עולה על הסכום בטבלה. כל-זכות מביאה שני נוסחים סותרים (החלטת רשם בכרמיאל: אין לעקל כלל;
מצד שני דוגמה בעמוד עצמו שבה נשארים 80% ומעקלים את היתרה). המערכת לא מנחשת: MANUAL.
לא מטופל: סדר עדיפויות בין כמה צווים, תוקף הצו, וניכוי מצטבר מכמה חודשים.
"""
from decimal import Decimal as D

from engine import ACCOUNTANT, MANUAL, item, r2

PROTECTED_MONTHLY_2026 = {
    "single": D("2596"),
    "couple": D("3893"),
    "couple_one_child": D("4516"),
    "couple_two_plus": D("5139"),
    "single_parent_one_child": D("4250"),
    "single_parent_two_plus": D("5289"),
}
FAMILY_LABELS = {
    "single": "יחיד/ה", "couple": "בני זוג", "couple_one_child": "בני זוג וילד",
    "couple_two_plus": "בני זוג ושני ילדים ומעלה", "single_parent_one_child": "הורה עצמאי וילד",
    "single_parent_two_plus": "הורה עצמאי ושני ילדים ומעלה",
}
CAP_SHARE = D("0.8")
DAILY_DIVISOR = D(25)
SOURCE_NOTE = "סכומי 2026: אתר ביטוח לאומי, הבטחת הכנסה, בני 55 עד פרישה (מ-1.1.2026); כלל ה-80% לפי מקורות משניים"


def garnishable(net, family, period="monthly", alimony=False):
    """net: שכר נטו לתקופה (אחרי ניכויי חובה). period: monthly/daily. מחזיר item עם סכום העיקול המרבי."""
    try:
        n = D(str(net))
    except Exception:
        raise ValueError("שכר נטו לא תקין")
    if n < 0:
        raise ValueError("שכר נטו שלילי")
    if period not in ("monthly", "daily"):
        raise ValueError("תקופה חייבת להיות monthly או daily")
    if alimony:
        return item(r2(n), ACCOUNTANT, "חוב מזונות: אין הגבלה על העיקול לפי החוק; יש לפעול לפי הוראות הצו")
    if family not in PROTECTED_MONTHLY_2026:
        return item(None, MANUAL, "הרכב משפחה לא מוכר: " + str(family))
    table = PROTECTED_MONTHLY_2026[family]
    if period == "daily":
        table = table / DAILY_DIVISOR
    label = FAMILY_LABELS[family]
    if n <= table:
        return item(None, MANUAL,
                    f"שכר נטו {r2(n)} אינו עולה על הסכום המוגן {r2(table)} ({label}). המקורות סותרים: החלטת רשם הוצאה לפועל "
                    "מורה שאין לעקל כלל, ומנגד לפי כלל ה-80% ניתן לעקל 20% מהנטו. נדרשת הכרעה לפי הצו")
    protected = min(table, n * CAP_SHARE)
    amount = r2(n - protected)
    capped = " (הוגבל ל-80% מהנטו)" if protected < table else ""
    return item(amount, ACCOUNTANT, f"נטו {r2(n)} פחות סכום מוגן {r2(protected)} ({label}){capped}. {SOURCE_NOTE}")
