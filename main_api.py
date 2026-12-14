import csv
import datetime
import io
import os
import uuid
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Dict, List, Optional

import bcrypt
import jwt
import card
import payslip
import templating
import termination
import attendance_pdf
import json
import attendance_excel
import components
import deductions
import garnishment
import loan_benefit
import holiday_pay
import late_wage
import grossup
import absences
import ni_benefits
import retro
import maternity_leave
import auditchain
import balances
import masav
import cost_report
import intake
import engine as pe  # מנוע החישוב המאומת (engine.py)
import params
import sources_catalog
import accounting_export
import eligibility
import employee_settings
import import_preview
import plans
import assistant
import employee_import
import authpolicy
import proposals
import overrides
import upload_rules
import localities
import secure
import totp
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import (Boolean, Column, Date, DateTime, ForeignKey, Integer, LargeBinary, Numeric,
                        String, create_engine, text)
from sqlalchemy.orm import Session, declarative_base, sessionmaker

# ---------------------------------------------------------------------------
# הגדרות - כל הסודות מגיעים ממשתני סביבה ב-Render (לא כתובים בקוד!)
# ---------------------------------------------------------------------------
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./local_test.db")
JWT_SECRET = os.getenv("JWT_SECRET", "")
# Render נותן postgres:// או postgresql://. מפורשות psycopg2 (שב-requirements), כי SQLAlchemy 2.1 ברירת המחדל שלו היא psycopg (גרסה 3).
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg2://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://", 1)
_cfg_errors, _cfg_warnings = authpolicy.production_config_problems(os.environ)
for _w in _cfg_warnings:
    print("CONFIG WARNING:", _w)
if _cfg_errors:
    # בפרודקשן השרת לא עולה עם הגדרות אבטחה חסרות
    raise RuntimeError("הגדרות אבטחה חסרות בפרודקשן: " + "; ".join(_cfg_errors))
REQUIRE_2FA = authpolicy.two_factor_required(os.environ)
if not JWT_SECRET:
    # פיתוח בלבד (בפרודקשן נחסם למעלה). מפתח זמני אקראי - כל הכניסות יתאפסו בכל הפעלה.
    JWT_SECRET = uuid.uuid4().hex + uuid.uuid4().hex
    print("WARNING: JWT_SECRET not set - using a temporary random key")
RATE_LIMITER = authpolicy.RateLimiter()

# DB_SCHEMA (אופציונלי, PostgreSQL בלבד): מריץ את המערכת בסכמה נפרדת באותו מסד, כך שסביבה אחת לא נוגעת בטבלאות של סביבה אחרת.
_DB_SCHEMA = os.getenv("DB_SCHEMA", "").strip()
_engine_args = {}
if _DB_SCHEMA:
    import re as _re
    if not _re.fullmatch(r"[a-z][a-z0-9_]{0,40}", _DB_SCHEMA) or not DATABASE_URL.startswith("postgresql"):
        raise RuntimeError("DB_SCHEMA חייב להיות אותיות קטנטנות/ספרות/קו תחתון, ורק עם PostgreSQL")
    _boot = create_engine(DATABASE_URL)
    with _boot.begin() as _c:
        _c.exec_driver_sql(f'CREATE SCHEMA IF NOT EXISTS "{_DB_SCHEMA}"')
    _boot.dispose()
    _engine_args["connect_args"] = {"options": f"-csearch_path={_DB_SCHEMA}"}
engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_recycle=300, **_engine_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
Base = declarative_base()


def new_id() -> str:
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"
    id = Column(String, primary_key=True, default=new_id)
    email = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    full_name = Column(String, nullable=False)


class Subscription(Base):
    """מסלול ותקופת ניסיון לכל משתמש. אין כאן גבייה; paid_until יעודכן ידנית עד שיחובר ספק סליקה."""
    __tablename__ = "subscriptions"
    user_id = Column(String, ForeignKey("users.id"), primary_key=True)
    plan = Column(String, nullable=False, default="pilot")
    started_at = Column(DateTime, default=datetime.datetime.utcnow)
    paid_until = Column(DateTime)
    utm_source = Column(String(100))
    utm_medium = Column(String(100))
    utm_campaign = Column(String(100))


class Lead(Base):
    """פנייה מדף הנחיתה. נשמרת רק עם הסכמה מפורשת לקבלת פנייה."""
    __tablename__ = "leads"
    id = Column(String, primary_key=True, default=new_id)
    email = Column(String(200), index=True, nullable=False)
    name = Column(String(120))
    phone = Column(String(40))
    consent_at = Column(DateTime, nullable=False)
    utm_source = Column(String(100))
    utm_medium = Column(String(100))
    utm_campaign = Column(String(100))
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class Company(Base):
    __tablename__ = "companies"
    id = Column(String, primary_key=True, default=new_id)
    name = Column(String, nullable=False)
    tax_id = Column(String)


class Membership(Base):
    """מי מורשה לעבוד על איזה משרד. זה מה שמבטיח הפרדה בין משרדים."""
    __tablename__ = "memberships"
    id = Column(String, primary_key=True, default=new_id)
    user_id = Column(String, ForeignKey("users.id"), index=True, nullable=False)
    company_id = Column(String, ForeignKey("companies.id"), index=True, nullable=False)
    # owner / accountant / viewer (authpolicy.ROLES). ברירת מחדל = owner רק עבור יוצר המשרד (create_company)
    role = Column(String, nullable=False, default="viewer")


class Paystub(Base):
    __tablename__ = "paystubs"
    id = Column(String, primary_key=True, default=new_id)
    company_id = Column(String, ForeignKey("companies.id"), index=True, nullable=False)
    emp_id_number = Column(String, nullable=False)
    emp_name = Column(String, nullable=False)
    period = Column(String)
    gross = Column(Numeric(12, 2))
    income_tax = Column(Numeric(12, 2))
    # ביטוח לאומי ובריאות: שורות נפרדות, ללא עיגול באחסון (תשובת רו"ח 11.11.2026)
    national_insurance = Column(Numeric(16, 8))
    health_insurance = Column(Numeric(16, 8))
    pension_employee = Column(Numeric(12, 2))
    net = Column(Numeric(12, 2))
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class CompanyKey(Base):
    """מפתח הצפנה נפרד לכל משרד. מוצפן במפתח הראשי (FIELD_KEY)."""
    __tablename__ = "company_keys"
    company_id = Column(String, ForeignKey("companies.id"), primary_key=True)
    dek_enc = Column(String, nullable=False)


# כל הנתונים הרגישים נשמרים ב-payload_enc (JSON מוצפן במפתח המשרד).
# בעמודות גלויות נשארים רק מזהים טכניים לחיפוש.
class Employee(Base):
    __tablename__ = "employees_v2"
    id = Column(String, primary_key=True, default=new_id)
    company_id = Column(String, ForeignKey("companies.id"), index=True, nullable=False)
    id_hash = Column(String, index=True, nullable=False)
    payload_enc = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class EmployeeYear(Base):
    """נתוני טופס 101 לשנת מס אחת."""
    __tablename__ = "employee_years_v2"
    id = Column(String, primary_key=True, default=new_id)
    company_id = Column(String, index=True, nullable=False)
    employee_id = Column(String, ForeignKey("employees_v2.id"), index=True, nullable=False)
    year = Column(Integer, nullable=False)
    payload_enc = Column(String, nullable=False)


class Cumulative(Base):
    """מצטבר מתחילת שנת מס לכל עובד (לחישוב מס מצטבר)."""
    __tablename__ = "cumulative_v2"
    id = Column(String, primary_key=True, default=new_id)
    company_id = Column(String, index=True, nullable=False)
    emp_key = Column(String, index=True, nullable=False)
    year = Column(Integer, nullable=False)
    month = Column(Integer, nullable=False)
    payload_enc = Column(String, nullable=False)


class PaystubV2(Base):
    __tablename__ = "paystubs_v2"
    id = Column(String, primary_key=True, default=new_id)
    company_id = Column(String, index=True, nullable=False)
    emp_key = Column(String, index=True, nullable=False)
    year = Column(Integer)
    month = Column(Integer)
    payload_enc = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class CompanyProfile(Base):
    """פרטי חברה לדיווח לרשויות (טופס 126), מוצפנים."""
    __tablename__ = "company_profiles"
    company_id = Column(String, ForeignKey("companies.id"), primary_key=True)
    payload_enc = Column(String, nullable=False)


class UserSecurity(Base):
    """הגדרות אבטחה למשתמש (2FA). טבלה נפרדת כדי לא לשנות את טבלת users הקיימת."""
    __tablename__ = "user_security"
    user_id = Column(String, ForeignKey("users.id"), primary_key=True)
    totp_secret_enc = Column(String)
    totp_enabled = Column(Boolean, default=False)
    totp_last_step = Column(Integer)                              # הצעד האחרון שנוצל: קוד לא משמש פעמיים
    token_version = Column(Integer, nullable=False, default=0)   # העלאה = ביטול כל הטוקנים הקיימים
    disabled = Column(Boolean, nullable=False, default=False)    # משתמש שהושבת (תקנה 9(ג))
    password_changed_at = Column(DateTime)


class LoginAttempt(Base):
    __tablename__ = "login_attempts"
    id = Column(String, primary_key=True, default=new_id)
    email = Column(String, index=True, nullable=False)
    ok = Column(Boolean, nullable=False)
    at = Column(DateTime, default=datetime.datetime.utcnow, index=True)


class AuditLog(Base):
    """יומן פעולות. לא נשמרים בו ערכים רגישים (ת"ז, שכר) - רק מה נעשה ועל איזו ישות."""
    __tablename__ = "audit_log"
    id = Column(String, primary_key=True, default=new_id)
    at = Column(DateTime, default=datetime.datetime.utcnow, index=True)
    user_id = Column(String, index=True)
    company_id = Column(String, index=True)
    action = Column(String, nullable=False)
    entity = Column(String)
    entity_id = Column(String)
    detail = Column(String)


class AuditChain(Base):
    """שרשרת גיבוב של יומן הביקורת, לפי משרד (auditchain.py). טבלה נפרדת: לא משנה את טבלת היומן הקיימת."""
    __tablename__ = "audit_chain"
    id = Column(String, primary_key=True, default=new_id)
    company_id = Column(String, index=True, nullable=False)
    seq = Column(Integer, nullable=False)
    log_id = Column(String, nullable=False)
    prev_hash = Column(String, nullable=False)
    hash = Column(String, nullable=False)


class Document(Base):
    """קובץ שהועלה (PDF/תמונה). התוכן מוצפן במפתח המשרד; נשמר גיבוב לזיהוי כפילויות."""
    __tablename__ = "documents"
    id = Column(String, primary_key=True, default=new_id)
    company_id = Column(String, ForeignKey("companies.id"), index=True, nullable=False)
    kind = Column(String, nullable=False)
    ext = Column(String, nullable=False)
    sha256 = Column(String, index=True, nullable=False)
    size = Column(Integer, nullable=False)
    blob_enc = Column(LargeBinary, nullable=False)
    uploaded_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class Proposal(Base):
    """הצעה שממתינה לאישור חשב שכר. התוכן (שדות + אימות) מוצפן; רק מצב ומזהים גלויים."""
    __tablename__ = "proposals"
    id = Column(String, primary_key=True, default=new_id)
    company_id = Column(String, ForeignKey("companies.id"), index=True, nullable=False)
    document_id = Column(String, ForeignKey("documents.id"))
    kind = Column(String, nullable=False)
    status = Column(String, index=True, nullable=False, default=proposals.PENDING)
    employee_id = Column(String)
    year = Column(Integer)
    payload_enc = Column(String, nullable=False)
    created_by = Column(String, nullable=False)
    decided_by = Column(String)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)
    decided_at = Column(DateTime)


class CompanyRule(Base):
    """הנחיה שאושרה על ידי חשב. שייכת למשרד אחד בלבד, גרסאות, לא נמחקת. לא משנה חישוב עד חיבור מפורש."""
    __tablename__ = "company_rules"
    id = Column(String, primary_key=True, default=new_id)
    company_id = Column(String, ForeignKey("companies.id"), index=True, nullable=False)
    proposal_id = Column(String, nullable=False)
    topic = Column(String, index=True, nullable=False)
    version = Column(Integer, nullable=False)
    active = Column(Boolean, default=True, nullable=False)
    payload_enc = Column(String, nullable=False)
    approved_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


class ParamOverride(Base):
    """שינוי של חשב השכר לפרמטר שנתי (הכפתור "שנה"). שייך למשרד אחד, גרסאות, לא נמחק: ביטול = active False.
    הערך מחליף את ערך החוק בחישוב ומסומן "עפ"י רואת חשבון"; ערך החוק נשמר בקוד ולא משתנה."""
    __tablename__ = "param_overrides"
    id = Column(String, primary_key=True, default=new_id)
    company_id = Column(String, ForeignKey("companies.id"), index=True, nullable=False)
    name = Column(String, index=True, nullable=False)
    year = Column(Integer, nullable=False)
    value = Column(String, nullable=False)
    reason = Column(String, nullable=False)
    set_by = Column(String, nullable=False)
    version = Column(Integer, nullable=False, default=1)
    active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)


Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------------------------------------------------------------------------
# הצפנה: מפתח לכל משרד
# ---------------------------------------------------------------------------
def company_dek(db: Session, company_id: str) -> bytes:
    row = db.get(CompanyKey, company_id)
    if row:
        return secure.unwrap_dek(row.dek_enc)
    dek = secure.new_dek()
    db.add(CompanyKey(company_id=company_id, dek_enc=secure.wrap_dek(dek)))
    db.flush()
    return dek


def seal(db: Session, company_id: str, obj) -> str:
    return secure.seal(company_dek(db, company_id), obj)


def unseal(db: Session, company_id: str, token: str):
    return secure.unseal(company_dek(db, company_id), token)


def emp_key(company_id: str, id_number: str) -> str:
    return secure.lookup_hash(f"{company_id}:{id_number}")


# ---------------------------------------------------------------------------
# קלט וחישוב - כל הכללים נמצאים ב-engine.py ונבדקים ב-test_engine.py
# ---------------------------------------------------------------------------
MONTHLY_HOURS = Decimal("182")   # 42 ש' בשבוע (משרד העבודה) x 52 / 12; הסף היומי 8.6: המלצת רואת חשבון, לא בנוסח החוק
STUDY_FUND_CEILING = Decimal("15712")   # תקרת משכורת חודשית להפקדת מעסיק פטורה לקרן השתלמות: 15,712 (רשות המסים: טופס 134 לשנות 2022-2025; 2026: לוח העזר החודשי 2026, 188,544 לשנה)
PUBLIC_MONTHLY_HOURS = Decimal("173.33")   # מגזר ציבורי/מלונאות, שבוע 40 שעות (כל זכות)


class PaystubIn(BaseModel):
    emp_id_number: str
    emp_name: str
    birth_date: Optional[str] = None       # לבדיקת גיל לביטוח לאומי (eligibility.py)
    gender: Optional[str] = None
    worker_type: Optional[str] = None
    old_age_pension: Optional[bool] = None
    origin_country: Optional[str] = None   # עובד זר: מדינת מוצא (אמנה או לא)
    start_date: Optional[str] = None       # תחילת עבודה: חודש התחלה = מצטבר קודם אפס
    year: int = Field(..., ge=2000, le=2100)
    month: int = Field(..., ge=1, le=12)
    base_salary: float = Field(..., ge=0)         # 0 מותר: חודש חופשת לידה (שכר לא משולם, יש רק זקיפה)
    ot_hours_125: float = Field(0, ge=0)
    ot_hours_150: float = Field(0, ge=0)
    week_type: str = Field("private", pattern="^(private|public)$")   # שבוע עבודה: private=42 ש' (182), public=40 ש' (173.33)
    bonus: float = Field(0, ge=0)
    tax_exempt: float = Field(0, ge=0)            # רכיבים פטורים ממס (למשל החזר טלפון)
    pension_base_override: Optional[float] = Field(None, ge=0)   # בסיס פנסיה והשתלמות ידני (למשל חופשת לידה: "שכר מבוטח" מהתלוש), במקום השכר ששולם
    imputation: float = Field(0)                  # זקיפה ידנית כפי שבתלוש (חיובית או שלילית): נכנסת לשכר החייב במס, בביטוח לאומי ובבריאות, לא לנטו
    month_weight: float = Field(1, gt=0, le=1)    # חודש עבודה חלקי (למשל 17/25); לא מאומת מעבר לתלוש אחד
    # הטבות (זקיפת שווי): חייבות במס וב"ל, לא משולמות במזומן
    phone_expense: float = Field(0, ge=0)         # הוצאה חודשית על רט"ן שהמעסיק משלם
    pay_agreement: Optional[str] = Field(None, max_length=80)
    phone_employee_share_rate: float = Field(0, ge=0, le=1)
    phone_employee_share_amount: float = Field(0, ge=0)   # השתתפות בסכום קבוע בחודש
    car_price: float = Field(0, ge=0)             # מחיר מתואם לצרכן (רכב שנרשם מ-2010)
    car_kind: str = Field("regular", pattern="^(regular|hybrid|plugin|electric)$")
    # השתתפות מעסיק בפעילות ועד עובדים (יום כיף וכד'): סכום לעובד, ואם נקבעה לפי עובד ספציפית
    committee_per_employee: float = Field(0, ge=0)
    committee_specific_per_employee: Optional[bool] = None
    # רכב תפעולי = כל שלושת התנאים מתקיימים (אחרת נזקף שווי):
    car_business_use_only: Optional[bool] = None
    car_leaves_workplace_after_hours: Optional[bool] = None
    car_workplace_is_residence: bool = False
    car_gross_weight_kg: Optional[float] = Field(None, gt=0)   # 3,500 ק"ג ומעלה: אין שווי
    credit_points: float = Field(2.25, ge=0)
    locality: Optional[str] = Field(None, max_length=80)      # יישוב מוטב §11 (שם כמו בלוח העזר 2026)
    tax_mode: str = Field("cumulative", pattern="^(cumulative|no_coordination|fixed_rate|daily)$")
    daily_wage: Optional[float] = Field(None, gt=0)      # עובד יומי (tax_mode=daily): שכר ליום עבודה
    days_worked: Optional[int] = Field(None, ge=1, le=31)
    fixed_rate: Optional[float] = Field(None, ge=0, le=0.5)      # אישור תיאום מס: שיעור ניכוי קבוע (tax_mode=fixed_rate)
    pension_employee_rate: float = Field(0.06, ge=0, le=0.5)
    study_fund_employee_rate: float = Field(0, ge=0, le=0.5)
    life_insurance: float = Field(0, ge=0)
    employer_pension_rate: float = Field(0, ge=0, le=0.5)
    employer_severance_rate: float = Field(0, ge=0, le=0.5)
    employer_study_fund_rate: float = Field(0, ge=0, le=0.5)
    other_deductions: float = Field(0, ge=0)
    manual_income_tax: Optional[float] = None     # הזנה ידנית כשהמערכת לא מחשבת
    # מצטבר ממערכת קודמת - רק לעובד שמתחיל באמצע שנה ואין לו חודשים קודמים כאן
    prev_cum_taxable: Optional[float] = None
    prev_cum_tax: Optional[float] = None
    prev_cum_deposits: Optional[float] = None
    prev_cum_life: Optional[float] = None
    prev_cum_ni_base: Optional[float] = None
    period: Optional[str] = None
    # רכיבי שכר קבועים נוספים (components.CATALOG): נסיעות, פרמיה, תוספות, החזר טלפון. ריק = התנהגות כמו קודם.
    components: List[dict] = Field(default_factory=list, max_length=20)
    component_month: dict = Field(default_factory=dict)          # כמויות החודש לרכיבי כמות (למשל ימי נסיעות)
    pension_base_codes: List[str] = Field(default_factory=list, max_length=20)   # רכיבים שרואת החשבון קבעה שנכללים בבסיס הפנסיה
    fixed_deductions: List[dict] = Field(default_factory=list, max_length=20)   # ניכויים קבועים/הלוואות (deductions.py)
    pension_include_ot: bool = False      # עפ"י רואת חשבון/הסכם: לכלול שעות נוספות בבסיס הפנסיה
    pension_include_bonus: bool = False   # עפ"י רואת חשבון/הסכם: לכלול בונוס בבסיס הפנסיה


def load_prev(db: Session, company_id: str, p: PaystubIn) -> dict:
    """המצטבר עד החודש הקודם. חסר ובאמצע השנה -> שגיאה ברורה, לא ניחוש."""
    if p.month == 1 or (eligibility.is_start_month(p.start_date, p.year, p.month)
                        and p.prev_cum_taxable is None):
        out = dict(pe.ZERO_PREV)        # חודש 1, או חודש תחילת העבודה: אין חודשים קודמים אצל המעסיק
        if p.month > 1:
            out["cum_weight"] = Decimal(0)      # בלי זה החודשים שלפני תחילת העבודה היו נספרים כחודשי עבודה (ממוצע נמוך מדי, מס אפס)
            out["cum_ni_base"] = Decimal(0)
            out["cum_months"] = Decimal(0)
        return out
    row = (db.query(Cumulative)
           .filter(Cumulative.company_id == company_id,
                   Cumulative.emp_key == emp_key(company_id, p.emp_id_number),
                   Cumulative.year == p.year, Cumulative.month == p.month - 1)
           .first())
    if row:
        d = unseal(db, company_id, row.payload_enc)
        out = {"cum_taxable": Decimal(d["cum_taxable"]), "cum_tax": int(d["cum_tax"]),
               "cum_deposits": Decimal(d["cum_deposits"]), "cum_life": Decimal(d["cum_life"])}
        if "cum_weight" in d:
            out["cum_weight"] = Decimal(d["cum_weight"])
        if "cum_ni_base" in d:
            out["cum_ni_base"] = Decimal(d["cum_ni_base"])
        if "cum_months" in d:
            out["cum_months"] = Decimal(d["cum_months"])
        return out
    if p.prev_cum_taxable is not None and p.prev_cum_tax is not None:
        return {"cum_taxable": Decimal(str(p.prev_cum_taxable)),
                "cum_tax": int(round(p.prev_cum_tax)),
                "cum_deposits": Decimal(str(p.prev_cum_deposits or 0)),
                "cum_life": Decimal(str(p.prev_cum_life or 0)),
                **({"cum_ni_base": Decimal(str(p.prev_cum_ni_base))} if p.prev_cum_ni_base is not None else {})}
    raise ValueError(
        f"חסר מצטבר לחודש {p.month - 1}/{p.year} של העובד. חשבו את החודשים הקודמים כאן "
        "או הזינו מצטבר ממערכת קודמת (prev_cum_taxable, prev_cum_tax)")


def compute(p: PaystubIn, db: Session, company_id: str) -> dict:
    base = Decimal(str(p.base_salary))
    if p.tax_mode == "daily":
        if not (p.daily_wage and p.days_worked):
            raise ValueError("עובד יומי: חובה שכר יומי וימי עבודה")
        if p.ot_hours_125 or p.ot_hours_150:
            raise ValueError("עובד יומי: שעות נוספות דורשות חישוב ידני (אין כלל רשמי מאומת לשכר שעתי של עובד יומי)")
        base = Decimal(str(p.daily_wage)) * p.days_worked
    month_hours = PUBLIC_MONTHLY_HOURS if p.week_type == "public" else MONTHLY_HOURS
    hourly = base / month_hours
    ot = hourly * Decimal("1.25") * Decimal(str(p.ot_hours_125)) \
        + hourly * Decimal("1.50") * Decimal(str(p.ot_hours_150))
    core_cash = base + ot + Decimal(str(p.bonus))
    extras, extras_pension, comp_lines, comp_open = components.extras_for_paystub(
        p.components, p.component_month, p.pension_base_codes)
    cash_gross = core_cash + extras
    # בסיס פנסיה: ברירת מחדל = שכר יסוד בלבד (צו הרחבה לפנסיית חובה, ילקוט הפרסומים 6302, סעיף 6(ב):
    # "שכר העובד ורכיביו כמשמעם בחוק ובתקנות פיצויי פיטורים"; שעות נוספות ובונוס אינם ברשימה).
    pension_base = base + extras_pension \
        + (ot if p.pension_include_ot else Decimal(0)) \
        + (Decimal(str(p.bonus)) if p.pension_include_bonus else Decimal(0))
    if p.pension_base_override is not None:
        pension_base = Decimal(str(p.pension_base_override))
    ded = deductions.month_deductions(p.fixed_deductions, p.year, p.month)
    other_total = Decimal(str(p.other_deductions)) + ded["amount"]
    benefits = {}
    if p.phone_expense > 0:
        benefits["שווי רט\"ן"] = pe.phone_benefit(p.phone_expense, p.phone_employee_share_rate,
                                                       p.phone_employee_share_amount)["value"]
    if p.committee_per_employee > 0 and p.committee_specific_per_employee is not False:
        cb = pe.works_committee_benefit(p.committee_per_employee, p.committee_specific_per_employee)
        if cb["value"] is None:
            raise ValueError(cb["note"])
        benefits["השתתפות מעסיק בפעילות ועד"] = cb["value"]
    operational = pe.is_operational_car(p.car_business_use_only, p.car_leaves_workplace_after_hours,
                                        p.car_workplace_is_residence)
    if p.car_price > 0 or operational or p.car_gross_weight_kg:
        car = pe.car_benefit(p.car_price, p.car_kind, operational, p.car_gross_weight_kg, year=p.year)
        if car["value"] is None:
            raise ValueError("סוג רכב לא מוכר")
        if car["value"]:
            benefits["שווי שימוש ברכב"] = car["value"]
    sf_salary = cash_gross - ot    # בסיס קרן השתלמות: הכנסת עבודה למעט שעות נוספות והחזרי הוצאות (טופס 134 לדוח השנתי, רשות המסים)
    if p.employer_study_fund_rate > 0 and sf_salary > STUDY_FUND_CEILING:
        # פקודת מס הכנסה סעיף 3(ה3): הפקדת מעסיק מעל שיעור x min(משכורת, תקרה) נחשבת הכנסת עבודה של העובד
        benefits["הפקדת מעסיק לקרן השתלמות מעל התקרה"] = (
            (sf_salary - STUDY_FUND_CEILING) * Decimal(str(p.employer_study_fund_rate))).quantize(Decimal("0.01"))
    if p.imputation:
        benefits["זקיפה ידנית (כפי שבתלוש)"] = Decimal(str(p.imputation))
    noncash = sum(benefits.values(), Decimal(0))
    gross = cash_gross + noncash          # ברוטו למס ולביטוח לאומי כולל ההטבות
    taxable = gross - Decimal(str(p.tax_exempt))

    prev = load_prev(db, company_id, p)
    loc = None
    if p.locality:
        loc = localities.lookup(p.locality, p.year)
        if loc is None:
            raise ValueError("יישוב לא מוכר או שנת מס שאינה 2026: אין הנחת יישוב מוטב, נדרשת הזנה ידנית")
    elig = eligibility.ni_health_issue(p.birth_date, p.gender, p.worker_type, p.year, p.month)
    ni_cat_name, ni_cat_reason = eligibility.foreign_category(p.worker_type, p.origin_country)
    if ni_cat_name is None and ni_cat_reason is None:
        ni_cat_reason = eligibility.area_resident_issue(p.worker_type)
    if ni_cat_name is None and ni_cat_reason is None:
        ni_cat_name, ni_cat_reason = eligibility.ni_category(p.birth_date, p.gender, p.old_age_pension, p.year, p.month)
    if ni_cat_name and p.year < 2025:    # טבלאות הקטגוריות המיוחדות אינן ל-2024
        ni_cat_name, ni_cat_reason = None, f"קטגוריית ביטוח מיוחדת: שיעורי {p.year} לא הוזנו; טיפול ידני"
    if ni_cat_reason:
        elig["ni"] = elig["health"] = ni_cat_reason
    ni_cat = eligibility._CATEGORIES.get(ni_cat_name) if ni_cat_name else None
    r = pe.compute_month(
        year=p.year, month=p.month, gross=gross, taxable_gross=taxable,
        points=p.credit_points, mode=p.tax_mode, prev=prev,
        pension_employee_rate=p.pension_employee_rate,
        study_fund_employee_rate=p.study_fund_employee_rate,
        life_insurance=p.life_insurance, manual_income_tax=p.manual_income_tax,
        pension_base=pension_base, noncash_benefits=noncash,
        other_deductions=other_total,
        employer_pension_rate=p.employer_pension_rate,
        employer_severance_rate=p.employer_severance_rate,
        employer_study_fund_rate=p.employer_study_fund_rate, weight=p.month_weight,
        locality=loc, fixed_rate=p.fixed_rate,
        daily=((p.daily_wage, p.days_worked) if p.tax_mode == "daily" else None),
        ni_manual_reason=elig["ni"], health_manual_reason=elig["health"], ni_category=ni_cat)

    flags = []
    if comp_lines:
        flags.extend(comp_open)
        if p.pension_base_codes:
            flags.append("בסיס פנסיה כולל רכיבים שנבחרו (עפ\"י רואת חשבון): " + ", ".join(p.pension_base_codes))
    if elig["missing_birth"]:
        flags.append("תאריך לידה חסר: לא נבדק גיל לביטוח לאומי (מתחת ל-18 או בגיל פרישה יש שיעורים אחרים)")
    if p.pay_agreement:
        flags.append(f"עובד לפי הסכם: {p.pay_agreement}. רכיבי השכר לפי ההסכם (דרגה, ותק, תוספות) לא מחושבים אוטומטית. לאמת מול ההסכם (עפ\"י רואת חשבון)")
    if p.tax_exempt > 0:
        flags.append("סכום פטור ממס: ביטוח לאומי ובריאות חושבו על הברוטו המלא. לפי חוזר ביטוח לאומי 1460 (21.2.2019, btl.gov.il) "
                     "פטורים מדמי ביטוח רק הרכיבים שברשימת החוזר (למשל החזר הוצאות לפי קבלות); רכיב אחר דורש אישור מראש ובכתב. "
                     "הפטור לא ממומש בחישוב: לבדוק ולטפל ידנית")
    if p.pension_base_override is not None:
        flags.append(f"בסיס פנסיה והשתלמות הוזן ידנית: {p.pension_base_override:.2f} ₪ (כפי שבתלוש), במקום השכר ששולם. לאמת מול חשבת שכר")
    if p.imputation:
        flags.append(f"זקיפה ידנית {p.imputation:+.2f} ₪ (כפי שבתלוש): נוספה לשכר החייב במס ולבסיס ביטוח לאומי ובריאות, ולא לנטו. "
                     "הסכום הוזן ידנית עפ\"י התלוש ולא חושב לפי חוק: לאמת מול חשבת שכר")
    if p.month > 1 and eligibility.is_start_month(p.start_date, p.year, p.month) and p.prev_cum_taxable is None:
        flags.append("חודש תחילת העבודה: המצטבר מהחודשים הקודמים הוגדר אפס. לוודא בטופס 101 שלא הייתה הכנסה מתחילת השנה עד תחילת העבודה")
    if ot > 0 or p.bonus > 0:
        inc = [n for n, on, v in (("שעות נוספות", p.pension_include_ot, ot), ("בונוס", p.pension_include_bonus, p.bonus)) if v > 0 and on]
        exc = [n for n, on, v in (("שעות נוספות", p.pension_include_ot, ot), ("בונוס", p.pension_include_bonus, p.bonus)) if v > 0 and not on]
        if inc:
            flags.append("בסיס פנסיה כולל " + ", ".join(inc) + " (עפ\"י רואת חשבון)")
        if exc:
            flags.append("בסיס פנסיה: יסוד ורכיבים קבועים (כמו ותק), ללא " + ", ".join(exc) + " (עפ\"י רואת חשבון, כל זכות ומרכז המחקר של הכנסת; הרחבה בהסכם: נדרש אישור רואת חשבון)")
    if ot > 0:
        flags.append(f"שעות נוספות: שכר יסוד/{month_hours} (שבוע {'40' if p.week_type == 'public' else '42'} שעות), עפ\"י רואת חשבון (כל זכות); המשרה היומית נקבעת לפי שבוע העבודה במקום העבודה")
    if p.bonus > 0:
        flags.append("בונוס: ננוכה כשכר רגיל, לא אומת טיפול מיוחד")
    if p.credit_points == 0 and p.tax_mode == "cumulative":
        flags.append("0 נקודות זיכוי - לוודא מול טופס 101")
    mw = payslip.min_wage(p.year, p.month)    # (חודשי, שעתי) מאומת לפי תקופה; None = תקופה לא מאומתת
    if mw is None:
        flags.append("שכר מינימום לתקופה זו לא מאומת במערכת - לבדוק ידנית")
    elif hourly < Decimal(mw[1]):
        flags.append(f"שכר שעתי נמוך משכר המינימום השעתי ({mw[1]} ל-182 שעות) - לבדוק")
    flags.extend(ded["open"])
    if other_total > 0 and other_total > gross / 4:
        flags.append("ניכויי רשות מעל רבע מהשכר: חוק הגנת השכר §25(א)(6) מגביל ניכוי חוב על פי התחייבות בכתב "
                     "לרבע משכר העבודה (לבדוק סוג הניכוי; מקדמות לפי §25(א)(7) כפופות לכלל אחר)")

    items = {k: {"value": (float(v["value"]) if v["value"] is not None else None),
                 "status": v["status"], "note": v["note"]}
             for k, v in r["items"].items()}
    return {
        "emp_id_number": p.emp_id_number, "emp_name": p.emp_name, "period": p.period or f"{p.month:02d}/{p.year}",
        "year": p.year, "month": p.month,
        "gross": float(pe.r2(gross)), "overtime_pay": float(pe.r2(ot)),
        "taxable": float(pe.r2(taxable)), "bonus": float(p.bonus),
        "benefits": {k: float(v) for k, v in benefits.items()},
        "fixed_deductions": [{"code": l["code"], "label": l["label"], "kind": l["kind"], "amount": float(l["amount"])}
                             for l in ded["lines"]],
        "deduction_balances": [{"code": b["code"], "label": b["label"], "remaining_after": float(b["remaining_after"])}
                               for b in ded["balances"]],
        "components": [{"code": l["code"], "name": l["name"], "amount": float(l["amount"]), "note": l["note"]}
                       for l in comp_lines],
        "points": p.credit_points if p.tax_mode in ("cumulative", "daily") else "-",
        "items": items,
        "income_tax": items["income_tax"]["value"],
        "national_insurance": items["national_insurance"]["value"],
        "health": items["health"]["value"],
        "pension_employee": items["pension_employee"]["value"],
        "net": float(r["net"]) if r["net"] is not None else None,
        "employer": {k: (float(v["value"]) if v["value"] is not None else None) for k, v in r["employer"].items()},
        "pension_base": float(r["pension_base"]),
        "cumulative_taxable": float(r["cumulative"]["cum_taxable"]),
        "cumulative_tax": int(r["cumulative"]["cum_tax"]),
        "cumulative_ni_base": (float(r["cumulative"]["cum_ni_base"]) if "cum_ni_base" in r["cumulative"] else None),
        "overall_status": r["overall_status"],
        "unresolved": r["unresolved"],
        "flags": flags,
        "_cumulative": r["cumulative"],
    }


# ---------------------------------------------------------------------------
# אבטחה
# ---------------------------------------------------------------------------
bearer = HTTPBearer(auto_error=False)


TOKEN_ISSUER = "ai-payroll"


def _epoch(dt: datetime.datetime) -> int:
    return int(dt.replace(tzinfo=datetime.timezone.utc).timestamp())


def make_token(user: User, scope: str = "full", ver: int = 0, auth_time: Optional[int] = None) -> str:
    """
    scope=full: גישה מלאה. scope=enroll: רק להקמת 2FA (משתמש שעוד אין לו 2FA כשהוא חובה).
    תוקף הטוקן = חלון אי-פעילות (authpolicy.IDLE_MINUTES); נחדש בפעילות. auth_time = זמן הכניסה המקורי (תקרה מוחלטת).
    ver = גרסת הטוקן של המשתמש; העלאתה מבטלת את כל הטוקנים.
    """
    minutes = authpolicy.IDLE_MINUTES if scope == "full" else 15
    now = datetime.datetime.utcnow()
    payload = {
        "sub": user.id, "scope": scope, "iss": TOKEN_ISSUER, "jti": uuid.uuid4().hex,
        "iat": now, "exp": now + datetime.timedelta(minutes=minutes),
        "ver": ver, "at": auth_time if auth_time is not None else _epoch(now),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def _sec_state(db: Session, user: User):
    sec = db.get(UserSecurity, user.id)
    return (sec.token_version or 0) if sec else 0, bool(sec and sec.disabled), sec


def _user_from_token(cred, db: Session, allowed_scopes, response: Optional[Response] = None) -> User:
    if cred is None:
        raise HTTPException(401, "נדרשת התחברות")
    try:
        data = jwt.decode(cred.credentials, JWT_SECRET, algorithms=["HS256"], issuer=TOKEN_ISSUER,
                          options={"require": ["exp", "sub", "iss"]})
    except Exception:
        raise HTTPException(401, "הכניסה פגה או לא תקינה - התחברי מחדש")
    if data.get("scope") not in allowed_scopes:
        raise HTTPException(403, "נדרשת הקמת אימות דו-שלבי לפני שימוש במערכת")
    user = db.get(User, data.get("sub"))
    if not user:
        raise HTTPException(401, "משתמש לא קיים")
    ver, disabled, _sec = _sec_state(db, user)
    if authpolicy.token_problem(data, ver, disabled):
        # מושבת / בוטל / פג תוקף מוחלט: אותה הודעה, בלי לחשוף את הסיבה
        raise HTTPException(401, "הכניסה פגה או לא תקינה - התחברי מחדש")
    if response is not None and data.get("scope") == "full" and authpolicy.should_refresh(data.get("iat")):
        # חלון אי-פעילות: טוקן חדש בתשובה (הלקוח מחליף). לא עוקף את התקרה המוחלטת (at נשמר)
        response.headers["X-Refreshed-Token"] = make_token(user, "full", ver, data.get("at"))
    return user


def current_user(
    response: Response,
    cred: Optional[HTTPAuthorizationCredentials] = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    return _user_from_token(cred, db, ("full",), response)


def user_for_2fa(
    cred: Optional[HTTPAuthorizationCredentials] = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    """לנקודות הקצה של הקמת 2FA בלבד: מקבל גם טוקן מוגבל."""
    return _user_from_token(cred, db, ("full", "enroll"))


def rate_limit(request: Request, bucket: str, limit: int, window: int = 60) -> None:
    ip = request.client.host if request.client else "unknown"
    if not RATE_LIMITER.allow(f"{bucket}:{ip}", limit, window):
        raise HTTPException(429, "יותר מדי בקשות. נסי שוב בעוד דקה")


def require_company(company_id: str, user: User, db: Session, action: str = "read") -> None:
    """action: read | write | admin (authpolicy.role_can). הרשאה לפי תפקיד, ברירת מחדל חוסמת."""
    ok = (
        db.query(Membership)
        .filter(Membership.user_id == user.id, Membership.company_id == company_id)
        .first()
    )
    if not ok:
        # אותה תשובה גם אם המשרד לא קיים - לא חושפים מה קיים
        raise HTTPException(403, "אין הרשאה למשרד הזה")
    if not authpolicy.role_can(ok.role, action):
        raise HTTPException(403, "אין לך הרשאה לפעולה הזו במשרד הזה")


def audit(db: Session, user_id, company_id, action, entity=None, entity_id=None, detail=None):
    row = AuditLog(id=new_id(), at=datetime.datetime.utcnow(), user_id=user_id, company_id=company_id, action=action,
                   entity=entity, entity_id=entity_id, detail=detail)
    db.add(row)
    if company_id:
        db.flush()   # הסשן בלי autoflush: כדי שרשומות שרשרת שנוספו קודם באותה עסקה ייראו
        last = (db.query(AuditChain).filter(AuditChain.company_id == company_id)
                .order_by(AuditChain.seq.desc()).first())
        prev = last.hash if last else auditchain.GENESIS
        h = auditchain.entry_hash(prev, _audit_dict(row))
        db.add(AuditChain(company_id=company_id, seq=(last.seq + 1) if last else 1, log_id=row.id,
                          prev_hash=prev, hash=h))


def _audit_dict(r):
    return {"id": r.id, "at": r.at.isoformat() if r.at else "", "user_id": r.user_id, "company_id": r.company_id,
            "action": r.action, "entity": r.entity, "entity_id": r.entity_id, "detail": r.detail}


def check_totp_once(sec, code) -> bool:
    """מאמת קוד 2FA ורושם את הצעד שנוצל; אותו קוד (או ישן ממנו) נדחה. השמירה נעשית ב-commit של הקורא."""
    step = totp.match_step(secure.decrypt(sec.totp_secret_enc), code)
    if step is None or (sec.totp_last_step is not None and step <= sec.totp_last_step):
        return False
    sec.totp_last_step = step
    return True


MAX_FAILED = 5
LOCK_MINUTES = 15


def check_not_locked(db: Session, email: str) -> None:
    since = datetime.datetime.utcnow() - datetime.timedelta(minutes=LOCK_MINUTES)
    fails = (db.query(LoginAttempt)
             .filter(LoginAttempt.email == email, LoginAttempt.ok == False,  # noqa: E712
                     LoginAttempt.at > since).count())
    if fails >= MAX_FAILED:
        raise HTTPException(429, f"יותר מדי ניסיונות כושלים. נסי שוב בעוד {LOCK_MINUTES} דקות")


app = FastAPI(title="חשבות בקליק API", version="3.1.0")
# CORS: ברירת מחדל - אין גישה מאתרים אחרים. להגדרה: ALLOWED_ORIGINS=https://my-site.com,https://other.com
_origins = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["X-Refreshed-Token"],
)


@app.exception_handler(secure.KeyMissing)
async def key_missing_handler(request: Request, exc: secure.KeyMissing):
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=500, content={"detail": str(exc)})


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    resp.headers["Cache-Control"] = "no-store"
    return resp


class RegisterIn(BaseModel):
    email: str = Field(..., min_length=5)
    password: str = Field(..., min_length=10)
    full_name: str
    utm_source: Optional[str] = Field(None, max_length=100)
    utm_medium: Optional[str] = Field(None, max_length=100)
    utm_campaign: Optional[str] = Field(None, max_length=100)


class LeadIn(BaseModel):
    email: str = Field(..., min_length=5, max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    name: Optional[str] = Field(None, max_length=120)
    phone: Optional[str] = Field(None, max_length=40)
    consent: bool
    utm_source: Optional[str] = Field(None, max_length=100)
    utm_medium: Optional[str] = Field(None, max_length=100)
    utm_campaign: Optional[str] = Field(None, max_length=100)


class LoginIn(BaseModel):
    email: str
    password: str
    totp_code: Optional[str] = None


class CompanyIn(BaseModel):
    name: str
    tax_id: Optional[str] = None


class FeedbackIn(BaseModel):
    area: str = Field("general", pattern="^(general|calc|law|screens|other)$")
    text: str = Field(..., min_length=3, max_length=2000)


@app.post("/companies/{company_id}/feedback")
def feedback(company_id: str, body: FeedbackIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """משוב ממשתמשי הניסוי. נשמר ביומן הפעולות וגם בלוג השרת. אין לכתוב נתונים אישיים."""
    require_company(company_id, user, db, "read")
    audit(db, user.id, company_id, "feedback", "feedback", body.area, body.text)
    db.commit()
    print("FEEDBACK", body.area, body.text.replace("\n", " ")[:2000], flush=True)
    return {"ok": True}


@app.get("/sources")
def sources(user: User = Depends(current_user)):
    """קטלוג מקורות: כל כלל במערכת, החוק והסעיף, והסטטוס. נתוני חוק בלבד (לא נתוני משרד)."""
    return sources_catalog.catalog()


@app.get("/")
def root():
    # מגיש את מסך המערכת (index.html) מאותו שרת; הכתובת היחסית של ה-API נשארת ריקה
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
    if os.path.exists(path):
        with open(path, "rb") as f:
            return Response(f.read(), media_type="text/html; charset=utf-8")
    return {"status": "online", "service": "AI Payroll API"}


_PUBLIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "public")


def _public_page(name: str):
    path = os.path.join(_PUBLIC_DIR, name)
    if not os.path.exists(path):
        raise HTTPException(404, "העמוד לא נמצא")
    with open(path, "rb") as f:
        return Response(f.read(), media_type="text/html; charset=utf-8")


@app.get("/landing")
def landing_page():
    return _public_page("landing.html")


@app.get("/privacy")
def privacy_page():
    return _public_page("privacy.html")


@app.get("/subprocessors")
def subprocessors_page():
    return _public_page("subprocessors.html")


@app.get("/terms")
def terms_page():
    return _public_page("terms.html")


@app.post("/leads")
def create_lead(body: LeadIn, request: Request, db: Session = Depends(get_db)):
    rate_limit(request, "leads", 5)
    if not body.consent:
        raise HTTPException(422, "נדרשת הסכמה לקבלת פנייה")
    email = body.email.strip().lower()
    if not db.query(Lead).filter(Lead.email == email).first():
        db.add(Lead(email=email, name=body.name, phone=body.phone, consent_at=datetime.datetime.utcnow(),
                    utm_source=body.utm_source, utm_medium=body.utm_medium, utm_campaign=body.utm_campaign))
        db.commit()
    return {"ok": True}      # אותה תשובה גם אם כבר קיים, כדי לא לחשוף מי רשום


@app.get("/admin/leads")
def admin_leads(request: Request, db: Session = Depends(get_db)):
    """רשימת לידים לבעלת המערכת. כבוי עד שמוגדר ADMIN_TOKEN בסביבה."""
    import hmac
    token = os.getenv("ADMIN_TOKEN", "")
    if not token:
        raise HTTPException(404, "לא נמצא")
    if not hmac.compare_digest(request.headers.get("X-Admin-Token", ""), token):
        raise HTTPException(403, "אין הרשאה")
    rows = db.query(Lead).order_by(Lead.created_at.desc()).limit(500).all()
    return [{"email": r.email, "name": r.name, "phone": r.phone, "source": r.utm_source, "medium": r.utm_medium,
             "campaign": r.utm_campaign, "created_at": r.created_at.isoformat()} for r in rows]


@app.get("/me/subscription")
def my_subscription(user: User = Depends(current_user), db: Session = Depends(get_db)):
    sub = db.get(Subscription, user.id)
    if not sub:
        return {"plan": "pilot", "status": "active", "label": plans.PLANS["pilot"]["label"]}
    st = plans.status(sub.plan, sub.started_at.date(), datetime.date.today(), sub.paid_until.date() if sub.paid_until else None)
    return {"plan": sub.plan, "label": plans.PLANS[sub.plan]["label"], "status": st,
            "trial_ends": plans.trial_end(sub.started_at.date()).isoformat()}


@app.get("/params-status")
def params_status_endpoint():
    """סטטוס חלק הפרמטרים המשתנים לפי שנה (מעודכן ל-2026 / דרושה התערבות ידנית)."""
    import params
    return params.params_status()


@app.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        return {"status": "healthy", "database_connected": True}
    except Exception:
        return {"status": "degraded", "database_connected": False}


@app.post("/auth/register")
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)):
    rate_limit(request, "register", 5)
    if os.getenv("REGISTRATION_OPEN", "true").lower() != "true":
        raise HTTPException(403, "ההרשמה סגורה")
    email = body.email.strip().lower()
    problems = authpolicy.password_problems(body.password, email)
    if problems:
        raise HTTPException(422, "; ".join(problems))
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(400, "האימייל כבר רשום")
    pw = bcrypt.hashpw(body.password.encode(), bcrypt.gensalt()).decode()
    user = User(email=email, password_hash=pw, full_name=body.full_name)
    db.add(user)
    db.flush()
    db.add(UserSecurity(user_id=user.id, password_changed_at=datetime.datetime.utcnow(), token_version=0))
    plan = os.getenv("DEFAULT_PLAN", "pilot")
    db.add(Subscription(user_id=user.id, plan=plan if plan in plans.PLANS else "pilot",
                        utm_source=body.utm_source, utm_medium=body.utm_medium, utm_campaign=body.utm_campaign))
    audit(db, user.id, None, "register")
    db.commit()
    scope = "enroll" if authpolicy.needs_2fa_enrollment(REQUIRE_2FA, False) else "full"
    return {"access_token": make_token(user, scope), "token_type": "bearer",
            "two_factor_setup_required": scope == "enroll"}


_DUMMY_HASH = bcrypt.hashpw(b"dummy-password", bcrypt.gensalt()).decode()


@app.post("/auth/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    rate_limit(request, "login", 10)
    email = body.email.strip().lower()
    check_not_locked(db, email)
    user = db.query(User).filter(User.email == email).first()
    # בדיקת סיסמה תמיד מתבצעת (גם למשתמש לא קיים) כדי שלא יהיה הבדל בזמן תגובה
    pw_ok = bcrypt.checkpw(body.password.encode(),
                           (user.password_hash if user else _DUMMY_HASH).encode())
    sec = db.get(UserSecurity, user.id) if user else None
    if not (user and pw_ok and not (sec and sec.disabled)):
        db.add(LoginAttempt(email=email, ok=False))
        audit(db, user.id if user else None, None, "login_failed")
        db.commit()
        raise HTTPException(401, "אימייל או סיסמה שגויים")
    if sec and sec.totp_enabled:
        if not body.totp_code:
            raise HTTPException(401, "נדרש קוד אימות דו-שלבי (totp_code)")
        if not check_totp_once(sec, body.totp_code):
            db.add(LoginAttempt(email=email, ok=False))
            audit(db, user.id, None, "login_failed_2fa")
            db.commit()
            raise HTTPException(401, "קוד אימות שגוי")
    if authpolicy.password_expired(sec.password_changed_at if sec else None):
        # תקנה 9(ב)(2)(א): סיסמה לא תעלה על 6 חודשים. מחליפים דרך /auth/change-password (בלי טוקן)
        audit(db, user.id, None, "login_password_expired")
        db.commit()
        raise HTTPException(403, "הסיסמה פגה (חלפו יותר מ-6 חודשים). יש להחליף סיסמה במסך 'החלפת סיסמה'")
    db.add(LoginAttempt(email=email, ok=True))
    enroll = authpolicy.needs_2fa_enrollment(REQUIRE_2FA, bool(sec and sec.totp_enabled))
    tver = (sec.token_version or 0) if sec else 0
    audit(db, user.id, None, "login_enroll_only" if enroll else "login")
    db.commit()
    if enroll:
        # אין 2FA והוא חובה: טוקן מוגבל להקמת 2FA בלבד, בלי גישה לנתונים
        return {"access_token": make_token(user, "enroll", tver), "token_type": "bearer",
                "two_factor_setup_required": True, "companies": []}
    companies = (
        db.query(Company)
        .join(Membership, Membership.company_id == Company.id)
        .filter(Membership.user_id == user.id)
        .all()
    )
    return {
        "access_token": make_token(user, "full", tver),
        "token_type": "bearer",
        "two_factor_setup_required": False,
        "companies": [{"id": c.id, "name": c.name} for c in companies],
    }


class TotpIn(BaseModel):
    code: str


@app.post("/auth/2fa/setup")
def setup_2fa(user: User = Depends(user_for_2fa), db: Session = Depends(get_db)):
    """יוצר סוד חדש. ההפעלה מתבצעת רק אחרי שהמשתמש מאמת קוד ב-/auth/2fa/enable."""
    try:
        secret = totp.new_secret()
        enc = secure.encrypt(secret)
    except secure.KeyMissing as e:
        raise HTTPException(500, str(e))
    sec = db.get(UserSecurity, user.id) or UserSecurity(user_id=user.id)
    if sec.totp_enabled:
        # 2FA פעיל לא מוחלף דרך טוקן בלבד (מונע השבתת 2FA בעזרת טוקן גנוב)
        raise HTTPException(409, "אימות דו-שלבי כבר פעיל. החלפה דורשת טיפול ידני של מנהל המערכת")
    sec.totp_secret_enc, sec.totp_enabled, sec.totp_last_step = enc, False, None
    db.merge(sec)
    audit(db, user.id, None, "2fa_setup")
    db.commit()
    return {"secret": secret, "otpauth_uri": totp.otpauth_uri(secret, user.email)}


@app.post("/auth/2fa/enable")
def enable_2fa(body: TotpIn, request: Request, user: User = Depends(user_for_2fa),
               db: Session = Depends(get_db)):
    rate_limit(request, "2fa_enable", 10)
    sec = db.get(UserSecurity, user.id)
    if not sec or not sec.totp_secret_enc:
        raise HTTPException(400, "קודם יש להפעיל /auth/2fa/setup")
    if not check_totp_once(sec, body.code):
        raise HTTPException(400, "קוד שגוי")
    sec.totp_enabled = True
    audit(db, user.id, None, "2fa_enabled")
    db.commit()
    # אחרי הקמה מוצלחת מונפק טוקן מלא
    return {"two_factor": "enabled", "access_token": make_token(user, "full", sec.token_version or 0),
            "token_type": "bearer"}


class ChangePasswordIn(BaseModel):
    email: str
    old_password: str
    new_password: str = Field(..., min_length=10)
    totp_code: Optional[str] = None


@app.post("/auth/logout")
def logout(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """מבטל את כל הטוקנים של המשתמש (גם במכשירים אחרים)."""
    sec = db.get(UserSecurity, user.id) or UserSecurity(user_id=user.id, token_version=0)
    sec.token_version = (sec.token_version or 0) + 1
    db.merge(sec)
    audit(db, user.id, None, "logout")
    db.commit()
    return {"status": "logged_out"}


@app.post("/auth/change-password")
def change_password(body: ChangePasswordIn, request: Request, db: Session = Depends(get_db)):
    """
    החלפת סיסמה בלי טוקן (גם כשהסיסמה פגה). דורש סיסמה ישנה (+ קוד 2FA אם פעיל).
    מבטל את כל הטוקנים הקיימים. אותה הגבלת ניסיונות כמו כניסה.
    """
    rate_limit(request, "chpw", 5)
    email = body.email.strip().lower()
    check_not_locked(db, email)
    user = db.query(User).filter(User.email == email).first()
    pw_ok = bcrypt.checkpw(body.old_password.encode(),
                           (user.password_hash if user else _DUMMY_HASH).encode())
    sec = db.get(UserSecurity, user.id) if user else None
    if not (user and pw_ok and not (sec and sec.disabled)):
        db.add(LoginAttempt(email=email, ok=False))
        audit(db, user.id if user else None, None, "change_password_failed")
        db.commit()
        raise HTTPException(401, "אימייל או סיסמה שגויים")
    if sec and sec.totp_enabled:
        if not body.totp_code or not check_totp_once(sec, body.totp_code):
            db.add(LoginAttempt(email=email, ok=False))
            audit(db, user.id, None, "change_password_failed_2fa")
            db.commit()
            raise HTTPException(401, "קוד אימות שגוי")
    problems = authpolicy.password_problems(body.new_password, email)
    if body.new_password == body.old_password:
        problems.append("הסיסמה החדשה חייבת להיות שונה מהישנה")
    if problems:
        raise HTTPException(422, "; ".join(problems))
    user.password_hash = bcrypt.hashpw(body.new_password.encode(), bcrypt.gensalt()).decode()
    sec = sec or UserSecurity(user_id=user.id, token_version=0)
    sec.password_changed_at = datetime.datetime.utcnow()
    sec.token_version = (sec.token_version or 0) + 1
    db.merge(sec)
    audit(db, user.id, None, "password_changed")
    db.commit()
    return {"status": "password_changed", "note": "כל הכניסות הקיימות בוטלו. התחברי מחדש"}


class MemberIn(BaseModel):
    email: str
    role: str


@app.get("/companies/{company_id}/members")
def list_members(company_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """רשימת ההרשאות התקפות (תקנה 8(ב))."""
    require_company(company_id, user, db, "read")
    rows = (db.query(Membership, User).join(User, User.id == Membership.user_id)
            .filter(Membership.company_id == company_id).all())
    audit(db, user.id, company_id, "list_members", "membership", None, f"count={len(rows)}")
    db.commit()
    return [{"user_id": u.id, "email": u.email, "full_name": u.full_name, "role": m.role} for m, u in rows]


@app.post("/companies/{company_id}/members")
def add_member(company_id: str, body: MemberIn, user: User = Depends(current_user),
               db: Session = Depends(get_db)):
    """הוספת משתמש קיים למשרד. רק owner. תפקיד: owner / accountant / viewer."""
    require_company(company_id, user, db, "admin")
    if body.role not in authpolicy.ROLES:
        raise HTTPException(422, "תפקיד לא מוכר. מותר: " + ", ".join(authpolicy.ROLES))
    target = db.query(User).filter(User.email == body.email.strip().lower()).first()
    if not target:
        raise HTTPException(404, "המשתמש לא קיים. הוא צריך להירשם קודם")
    if db.query(Membership).filter(Membership.user_id == target.id,
                                   Membership.company_id == company_id).first():
        raise HTTPException(409, "המשתמש כבר מורשה במשרד הזה")
    db.add(Membership(user_id=target.id, company_id=company_id, role=body.role))
    audit(db, user.id, company_id, "add_member", "membership", target.id, f"role={body.role}")
    db.commit()
    return {"user_id": target.id, "role": body.role}


@app.delete("/companies/{company_id}/members/{member_user_id}")
def remove_member(company_id: str, member_user_id: str, user: User = Depends(current_user),
                  db: Session = Depends(get_db)):
    """ביטול הרשאה (תקנה 9(ג)). רק owner. לא ניתן להסיר את ה-owner האחרון."""
    require_company(company_id, user, db, "admin")
    m = (db.query(Membership).filter(Membership.user_id == member_user_id,
                                     Membership.company_id == company_id).first())
    if not m:
        raise HTTPException(404, "המשתמש לא מורשה במשרד הזה")
    if m.role == "owner":
        owners = db.query(Membership).filter(Membership.company_id == company_id,
                                             Membership.role == "owner").count()
        if owners <= 1:
            raise HTTPException(409, "לא ניתן להסיר את הבעלים האחרון של המשרד")
    db.delete(m)
    db.flush()
    if not db.query(Membership).filter(Membership.user_id == member_user_id).count():
        # לא נשארה לו הרשאה באף משרד: משביתים את המשתמש ומבטלים את כל הטוקנים שלו (תקנה 9(ג))
        tsec = db.get(UserSecurity, member_user_id) or UserSecurity(user_id=member_user_id, token_version=0)
        tsec.disabled = True
        tsec.token_version = (tsec.token_version or 0) + 1
        db.merge(tsec)
    audit(db, user.id, company_id, "remove_member", "membership", member_user_id)
    db.commit()
    return {"status": "removed"}


@app.get("/companies/{company_id}/audit-log")
def get_audit_log(company_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db)
    rows = (db.query(AuditLog).filter(AuditLog.company_id == company_id)
            .order_by(AuditLog.at.desc()).limit(500).all())
    audit(db, user.id, company_id, "read_audit_log", "audit_log", None, f"count={len(rows)}")
    db.commit()
    return [{"at": r.at.isoformat(), "user_id": r.user_id, "action": r.action,
             "entity": r.entity, "entity_id": r.entity_id, "detail": r.detail} for r in rows]


@app.get("/companies/{company_id}/audit-log/verify")
def verify_audit_log(company_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """בדיקת שלמות שרשרת היומן: מגלה שינוי או מחיקה של רשומה בדיעבד."""
    require_company(company_id, user, db)
    chain = (db.query(AuditChain).filter(AuditChain.company_id == company_id)
             .order_by(AuditChain.seq.asc()).all())
    ids = [c.log_id for c in chain]
    rows = {r.id: _audit_dict(r) for r in db.query(AuditLog).filter(AuditLog.id.in_(ids)).all()} if ids else {}
    res = auditchain.verify([{"seq": c.seq, "log_id": c.log_id, "prev_hash": c.prev_hash, "hash": c.hash}
                             for c in chain], rows)
    res["note"] = "רשומות שנוצרו לפני הפעלת השרשרת אינן כלולות"
    return res


class ParamOverrideIn(BaseModel):
    value: str = Field(..., min_length=1, max_length=30)
    reason: str = Field(..., min_length=1, max_length=500)


def company_param_overrides(db: Session, company_id: str) -> dict:
    """הדריסות הפעילות של המשרד, בפורמט ש-params.use_overrides מקבל. חישוב של משרד אחד לא רואה דריסות של משרד אחר."""
    rows = db.query(ParamOverride).filter(ParamOverride.company_id == company_id,
                                          ParamOverride.active.is_(True)).all()
    return {(r.name, r.year): {"value": r.value, "reason": r.reason, "by": r.set_by,
                               "at": r.created_at.date().isoformat()} for r in rows}


def _param_view(name: str, year: int) -> dict:
    it = params.param(name, year)
    law = params.PARAMS.get(name, {}).get(year)
    return {"name": name, "year": year,
            "value": None if it["value"] is None else str(it["value"]),
            "status": it["status"], "note": it["note"],
            "overridden": it["status"] == pe.ACCOUNTANT,
            "law_value": None if law is None else str(law[0])}


@app.get("/companies/{company_id}/params")
def list_company_params(company_id: str, year: int = params.SYSTEM_YEAR,
                        user: User = Depends(current_user), db: Session = Depends(get_db)):
    """הפרמטרים השנתיים כפי שהם מחושבים למשרד: ערך החוק, או ערך חשב השכר אם שונה."""
    require_company(company_id, user, db)
    with params.use_overrides(company_param_overrides(db, company_id)):
        rows = [_param_view(n, year) for n in params.PARAMS]
    return {"year": year, "label": f"מעודכן ל-{year}", "params": rows}


@app.put("/companies/{company_id}/params/{name}/{year}")
def set_company_param(company_id: str, name: str, year: int, body: ParamOverrideIn,
                      user: User = Depends(current_user), db: Session = Depends(get_db)):
    """הכפתור "שנה": חשב השכר מחליף ערך חוק בערך משלו, עם סיבה. נרשם ביומן; ערך החוק נשאר בקוד."""
    require_company(company_id, user, db, "write")
    if name not in params.PARAMS:
        raise HTTPException(404, "פרמטר לא קיים")
    if not (2000 <= year <= 2100):
        raise HTTPException(422, "שנה לא תקינה")
    try:
        v = Decimal(body.value.strip())
    except (InvalidOperation, ValueError):
        raise HTTPException(422, "הערך חייב להיות מספר")
    if not v.is_finite() or v < 0:
        raise HTTPException(422, "הערך חייב להיות מספר חיובי")
    prev = (db.query(ParamOverride).filter(ParamOverride.company_id == company_id, ParamOverride.name == name,
                                           ParamOverride.year == year).order_by(ParamOverride.version.desc()).first())
    version = (prev.version + 1) if prev else 1
    db.query(ParamOverride).filter(ParamOverride.company_id == company_id, ParamOverride.name == name,
                                   ParamOverride.year == year, ParamOverride.active.is_(True)).update({"active": False})
    db.add(ParamOverride(company_id=company_id, name=name, year=year, value=str(v), reason=body.reason.strip(),
                         set_by=user.email, version=version))
    audit(db, user.id, company_id, "param_override_set", "param", f"{name}/{year}",
          f"value={v} reason={body.reason.strip()[:80]}")
    db.commit()
    with params.use_overrides(company_param_overrides(db, company_id)):
        return _param_view(name, year)


@app.delete("/companies/{company_id}/params/{name}/{year}")
def clear_company_param(company_id: str, name: str, year: int,
                        user: User = Depends(current_user), db: Session = Depends(get_db)):
    """חזרה לערך החוק. הגרסה הקודמת נשמרת (active=False) ולא נמחקת."""
    require_company(company_id, user, db, "write")
    if name not in params.PARAMS:
        raise HTTPException(404, "פרמטר לא קיים")
    n = (db.query(ParamOverride).filter(ParamOverride.company_id == company_id, ParamOverride.name == name,
                                        ParamOverride.year == year, ParamOverride.active.is_(True))
         .update({"active": False}))
    audit(db, user.id, company_id, "param_override_clear", "param", f"{name}/{year}", f"cleared={n}")
    db.commit()
    with params.use_overrides(company_param_overrides(db, company_id)):
        return _param_view(name, year)


@app.post("/companies")
def create_company(body: CompanyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = Company(name=body.name, tax_id=body.tax_id)
    db.add(c)
    db.flush()
    db.add(Membership(user_id=user.id, company_id=c.id, role="owner"))
    audit(db, user.id, c.id, "create_company", "company", c.id)
    db.commit()
    return {"id": c.id, "name": c.name}


@app.get("/companies")
def my_companies(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(Company)
        .join(Membership, Membership.company_id == Company.id)
        .filter(Membership.user_id == user.id)
        .all()
    )
    return [{"id": c.id, "name": c.name, "tax_id": c.tax_id} for c in rows]


def public_res(res: dict) -> dict:
    out = {k: v for k, v in res.items() if k != "_cumulative"}
    out["emp_id_number"] = "*****" + str(res["emp_id_number"])[-4:]
    return out


def save_stub(db: Session, company_id: str, res: dict) -> None:
    key = emp_key(company_id, res["emp_id_number"])
    stored = {k: v for k, v in res.items() if k != "_cumulative"}
    db.add(PaystubV2(company_id=company_id, emp_key=key, year=res["year"], month=res["month"],
                     payload_enc=seal(db, company_id, stored)))
    c = res.get("_cumulative")
    if c is not None:
        db.query(Cumulative).filter(
            Cumulative.company_id == company_id, Cumulative.emp_key == key,
            Cumulative.year == res["year"], Cumulative.month == res["month"]).delete()
        db.add(Cumulative(
            company_id=company_id, emp_key=key, year=res["year"], month=res["month"],
            payload_enc=seal(db, company_id, {k: str(v) for k, v in c.items()})))
    db.flush()  # כדי שהחודש הבא באותו קובץ יראה את המצטבר


class BalancesIn(BaseModel):
    kind: str = Field(pattern="^(sick|vacation|recreation)$")
    year_of_service: int = Field(1, ge=1, le=60)
    opening: float = Field(0, ge=0)
    used: float = Field(0, ge=0)
    month_fractions: List[float] = Field(default_factory=list, max_length=600)
    five_day_week: bool = False
    days_worked: Optional[float] = Field(None, ge=0, le=366)
    continuous_year: bool = True



class GarnishIn(BaseModel):
    net: float = Field(ge=0, le=10_000_000)
    family: str = Field(max_length=40)
    period: str = Field("monthly", pattern="^(monthly|daily)$")
    alimony: bool = False
    age_group: str = Field("55_retirement", max_length=20)


class LoanBenefitIn(BaseModel):
    balance: float = Field(ge=0, le=100_000_000)
    agreed_rate: float = Field(ge=0, le=1)
    year: int = Field(ge=2000, le=2100)
    principal: Optional[float] = Field(None, ge=0, le=100_000_000)
    cpi_linked: bool = False
    controlling_owner: bool = False
    cpi_annual: Optional[float] = Field(None, ge=-0.5, le=5)


class HolidayPayIn(BaseModel):
    avg_daily_wage: float = Field(ge=0, le=1_000_000)
    seniority_months: float = Field(ge=0, le=1200)
    unexcused_absence_adjacent: Optional[bool] = None
    works_on_holiday_day: bool = True
    worked_on_holiday: bool = False
    hours_worked: Optional[float] = Field(None, ge=0, le=24)
    avg_hourly_wage: Optional[float] = Field(None, ge=0, le=100_000)


class LateWageIn(BaseModel):
    late_gross_wage: float = Field(ge=0, le=100_000_000)
    due_date: datetime.date
    paid_date: datetime.date
    cpi_change: Optional[float] = Field(None, ge=-0.5, le=5)


class GrossupIn(BaseModel):
    target_net: float = Field(ge=0, le=10_000_000)
    year: int = Field(ge=2000, le=2100)
    month: int = Field(ge=1, le=12)
    points: str = Field("2.25", max_length=8)
    mode: str = Field("cumulative", pattern="^(cumulative|monthly)$")


COVERAGE = {
    "computed": [
        "מס הכנסה חודשי: מצטבר, ללא תיאום, שיעור קבוע, שני שיעורים, שכר יומי (שכר יומי לא אומת מול סימולטור יומי)",
        "ביטוח לאומי ובריאות לעובד ולמעסיק לפי גיל וסוג עובד, ללא עיגול",
        "נקודות זיכוי מטופס 101, תשלומים חריגים, פנסיה, פיצויים וקרן השתלמות",
        "ניכויים קבועים: הלוואות, מקדמות, עיקולים (הטבת ריבית וסכום עיקול נשארים ידניים)",
        "סיום העסקה, תלושים מיוחדים, טופס 106, קובץ 126, נתוני 102 למס הכנסה (סוג ניכוי 00)",
        "ייצוא להנהלת חשבונות (כללי), סיכום העברות, דוח עלות מעביד",
    ],
    "manual": [
        "שנים שאינן 2024, 2025 ו-2026",
        "עובד ממדינת אמנה בארגנטינה, בולגריה, פולין או רומניה, ותושב האזור",
        "חופשה שנתית לשבוע של חמישה ימים: ימי הצו (12 / 17 / 23) חלים רק על ענפי הצו; למעסיק אחר נקבע לפי החוק או ההסכם (הגדרה לכל משרד)",
        "בסיס פנסיה לשעות נוספות ובונוס (לפי בחירה, עפ\"י רואת חשבון)",
        "הסכמי שכר מיוחדים, כולל הסכם קיבוצי של מורים: המערכת מסמנת ולא מחשבת",
        "הטבת ריבית על הלוואה וסכום עיקול",
    ],
    "not_built": [
        "קובץ 102 וקובץ 100 לביטוח לאומי (ממתין למפרט)",
        "קובץ מס\"ב לבנק (ממתין לדוגמה מהבנק)",
        "טופס 161 ומס על פיצויים",
        "סוגי ניכוי 06 ו-10 בדיווח 102 למס הכנסה",
        
        "פורטל עובד",
        "שידור לרשויות: המערכת לא משדרת, החשבת משדרת בעצמה",
    ],
}


@app.get("/coverage")
def coverage(user: User = Depends(current_user)):
    return COVERAGE


@app.post("/garnishment/calc")
def garnishment_calc(body: GarnishIn, user: User = Depends(current_user)):
    try:
        r = garnishment.garnishable(body.net, body.family, body.period, body.alimony, body.age_group)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {k: (float(v) if isinstance(v, Decimal) else v) for k, v in r.items()}


def _jsonable(r):
    return {k: (float(v) if isinstance(v, Decimal) else v) for k, v in r.items()}


@app.post("/loan-benefit/calc")
def loan_benefit_calc(body: LoanBenefitIn, user: User = Depends(current_user)):
    try:
        return _jsonable(loan_benefit.imputed_interest_monthly(
            body.balance, body.agreed_rate, body.year, body.principal, body.cpi_linked,
            body.controlling_owner, body.cpi_annual))
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.post("/holiday-pay/calc")
def holiday_pay_calc(body: HolidayPayIn, user: User = Depends(current_user)):
    try:
        return _jsonable(holiday_pay.holiday_pay(
            body.avg_daily_wage, body.seniority_months, body.unexcused_absence_adjacent,
            body.works_on_holiday_day, body.worked_on_holiday, body.hours_worked, body.avg_hourly_wage))
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.post("/late-wage/calc")
def late_wage_calc(body: LateWageIn, user: User = Depends(current_user)):
    try:
        return _jsonable(late_wage.late_wage_compensation(
            body.late_gross_wage, body.due_date, body.paid_date, body.cpi_change))
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.post("/grossup/calc")
def grossup_calc(body: GrossupIn, user: User = Depends(current_user)):
    try:
        return _jsonable(grossup.gross_for_net(body.target_net, year=body.year, month=body.month,
                                               points=body.points, mode=body.mode))
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.post("/companies/{company_id}/balances")
def calc_balances(company_id: str, body: BalancesIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db, "read")
    try:
        if body.kind == "sick":
            r = balances.sick_balance(body.opening, body.month_fractions, body.used)
        elif body.kind == "vacation":
            r = balances.vacation_balance(body.year_of_service, body.five_day_week, body.days_worked,
                                          body.continuous_year, body.opening, body.used)
        else:
            r = balances.recreation_balance(body.year_of_service, body.used)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"kind": body.kind, **{k: (float(v) if isinstance(v, Decimal) else v) for k, v in r.items()}}


@app.post("/companies/{company_id}/calculate-paystub")
def calculate(company_id: str, body: PaystubIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db, "write")
    try:
        res = compute(body, db, company_id)
    except ValueError as e:
        raise HTTPException(422, str(e))
    save_stub(db, company_id, res)
    audit(db, user.id, company_id, "calculate_paystub", "paystub", None,
          f"{res['month']:02d}/{res['year']} status={res['overall_status']}")
    db.commit()
    return {"company_id": company_id, **public_res(res)}


@app.get("/companies/{company_id}/paystubs")
def list_paystubs(company_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db)
    rows = (db.query(PaystubV2).filter(PaystubV2.company_id == company_id)
            .order_by(PaystubV2.created_at.desc()).limit(500).all())
    out = []
    for r in rows:
        d = unseal(db, company_id, r.payload_enc)
        out.append({"emp_id_number": "*****" + str(d["emp_id_number"])[-4:],
                    "emp_name": d["emp_name"], "period": d.get("period"),
                    "gross": d["gross"], "net": d["net"], "status": d["overall_status"]})
    audit(db, user.id, company_id, "list_paystubs", "paystub", None, f"count={len(out)}")
    db.commit()
    return out


class EmployeeIn(BaseModel):
    id_number: str
    full_name: str = Field(..., min_length=1)
    gender: str = Field(..., pattern="^(F|M)$")
    birth_date: Optional[datetime.date] = None
    start_date: Optional[datetime.date] = None
    end_date: Optional[datetime.date] = None
    is_resident: bool = True
    old_age_pension: Optional[bool] = None   # מקבל קצבת זקנה (קובע שיעורי ב"ל מגיל פרישה)
    bank_account: Optional[str] = None
    bank_code: Optional[str] = Field(None, pattern=r"^\d{1,2}$")       # מבנה מס"ב: בנק 2 ספרות
    bank_branch: Optional[str] = Field(None, pattern=r"^\d{1,3}$")     # סניף 3 ספרות
    bank_account_no: Optional[str] = Field(None, pattern=r"^\d{1,9}$") # חשבון עד 9 ספרות
    base_salary: float = Field(..., gt=0)
    pension_employee_rate: float = Field(0.06, ge=0, le=0.5)
    study_fund_employee_rate: float = Field(0, ge=0, le=0.5)
    life_insurance_monthly: float = Field(0, ge=0)
    employer_pension_rate: float = Field(0.065, ge=0, le=0.5)
    employer_severance_rate: float = Field(0.06, ge=0, le=0.5)
    employer_study_fund_rate: float = Field(0, ge=0, le=0.5)
    position_scope_percent: float = Field(100, gt=0, le=100)
    # פרטי דיווח לרשויות (טופס 126) – אופציונליים
    family_name: Optional[str] = Field(None, max_length=20)
    first_name: Optional[str] = Field(None, max_length=15)
    street: Optional[str] = Field(None, max_length=20)
    city: Optional[str] = Field(None, max_length=15)
    zip: Optional[str] = Field(None, pattern=r"^\d{5}$")
    fixed_components: List[dict] = Field(default_factory=list, max_length=20)   # רכיבי שכר קבועים (components.CATALOG)
    pension_base_codes: List[str] = Field(default_factory=list, max_length=20)   # נקבע ע"י רואת החשבון
    fixed_deductions: List[dict] = Field(default_factory=list, max_length=20)
    pension_include_ot: bool = False      # נקבע ע"י רואת החשבון/הסכם
    pension_include_bonus: bool = False
    pay_agreement: Optional[str] = Field(None, max_length=80)   # שם הסכם השכר החל (קיבוצי/צו/חוזה). לא מחושב אוטומטית
    # יתרות פתיחה וניצול (מוזנות ע"י רואת החשבון; ראי balances.py)
    bal_as_of: Optional[datetime.date] = None
    bal_vacation_opening: float = Field(0, ge=0)
    bal_vacation_used: float = Field(0, ge=0)
    bal_sick_opening: float = Field(0, ge=0, le=90)
    bal_sick_used: float = Field(0, ge=0)
    bal_recreation_used: float = Field(0, ge=0)
    five_day_week: bool = False
    # הגדרות שתלויות בעסק (employee_settings.py). None = לא נבחר: החישוב מסומן לאישור או לטיפול ידני
    week_type: Optional[str] = Field(None, pattern="^(private|public)$")
    daily_hours_position: Optional[str] = Field(None, pattern=r"^(8|8\.6|9)$")
    pension_base_approved: Optional[bool] = None
    study_fund_base_approved: Optional[bool] = None
    vacation_table_approved: Optional[bool] = None
    receives_work_pension: Optional[bool] = None   # קצבה שאינה של ביטוח לאומי (לעובד שהתקבל מגיל 67)


class Form101In(BaseModel):
    signed_on: Optional[datetime.date] = None     # תאריך חתימה. ריק = אין 101 לשנה
    income_type: str = Field("main", pattern="^(main|additional)$")
    salary_kind: str = Field("monthly", pattern="^(monthly|partial|daily)$")   # טופס 101 חלק ד': משכורת חודש / חלקית / שכר עבודה (יומי)
    other_income: bool = False
    other_income_credit: Optional[str] = Field(None, pattern="^(here|elsewhere)$")   # טופס 101 הערות 7-8: here = נקודות זיכוי ומדרגות כנגד הכנסה זו
    other_credits_claimed: bool = False           # סומנו זיכויים מעבר לתושב/ה ואישה
    manual_points: Optional[float] = Field(None, ge=0)
    marital: Optional[str] = Field(None, pattern="^(single|married|divorced|widowed|separated)$")
    custody_birth_years: List[int] = Field(default_factory=list, max_length=20)
    noncustody_birth_years: List[int] = Field(default_factory=list, max_length=20)
    family_flags: List[str] = Field(default_factory=list, max_length=7)
    aliyah_date: Optional[datetime.date] = None
    discharge_date: Optional[datetime.date] = None
    soldier_full_service: Optional[bool] = None
    degrees: List[dict] = Field(default_factory=list, max_length=3)
    disabled_children: Optional[int] = Field(None, ge=0, le=20)
    alimony_ex_spouse: Optional[bool] = None
    locality: Optional[str] = Field(None, max_length=80)
    reserve_days_prev_year: Optional[int] = Field(None, ge=0, le=366)
    worker_type: Optional[str] = Field(None, pattern="^(resident|foreign_nursing|foreign_legal|area_resident|foreign_other)$")
    months_in_israel: Optional[int] = Field(None, ge=1, le=12)
    origin_country: Optional[str] = Field(None, max_length=40)


def get_employee(db: Session, company_id: str, employee_id: str):
    emp = db.query(Employee).filter(Employee.id == employee_id,
                                    Employee.company_id == company_id).first()
    if not emp:
        raise HTTPException(404, "עובד לא נמצא")
    return emp, unseal(db, company_id, emp.payload_enc)


def emp_public(emp_id: str, d: dict) -> dict:
    return {"id": emp_id, "id_number_masked": "*****" + d["id_number"][-4:],
            "full_name": d["full_name"], "gender": d["gender"],
            "start_date": d.get("start_date"), "base_salary": d["base_salary"],
            "pension_employee_rate": d["pension_employee_rate"],
            "study_fund_employee_rate": d["study_fund_employee_rate"],
            "life_insurance_monthly": d["life_insurance_monthly"]}


@app.post("/companies/{company_id}/employees")
def create_employee(company_id: str, body: EmployeeIn, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    require_company(company_id, user, db, "write")
    if not secure.valid_israeli_id(body.id_number):
        raise HTTPException(422, "מספר תעודת זהות לא תקין (ספרת ביקורת)")
    h = emp_key(company_id, body.id_number)
    if db.query(Employee).filter(Employee.company_id == company_id, Employee.id_hash == h).first():
        raise HTTPException(409, "עובד עם ת.ז הזו כבר קיים במשרד")
    owner = db.query(Membership).filter(Membership.company_id == company_id, Membership.role == "owner").first()
    sub = db.get(Subscription, owner.user_id) if owner else None
    if sub:
        n = (db.query(Employee).join(Membership, Membership.company_id == Employee.company_id)
             .filter(Membership.user_id == owner.user_id, Membership.role == "owner").count())
        ok, why = plans.can_add_employee(sub.plan, n)
        if not ok:
            raise HTTPException(402, why)
    data = body.model_dump(mode="json")
    emp = Employee(company_id=company_id, id_hash=h, payload_enc=seal(db, company_id, data))
    db.add(emp)
    db.flush()
    audit(db, user.id, company_id, "create_employee", "employee", emp.id)
    db.commit()
    return emp_public(emp.id, data)


_EDITABLE_EMP = {"full_name", "gender", "birth_date", "start_date", "end_date", "old_age_pension", "bank_account", "bank_code",
                 "bank_branch", "bank_account_no", "base_salary", "pension_employee_rate", "study_fund_employee_rate",
                 "life_insurance_monthly", "employer_pension_rate", "employer_severance_rate", "employer_study_fund_rate",
                 "position_scope_percent", "family_name", "first_name", "street", "city", "zip", "pension_include_ot",
                 "pension_include_bonus", "is_resident", "pay_agreement", "bal_as_of", "bal_vacation_opening",
                 "bal_vacation_used", "bal_sick_opening", "bal_sick_used", "bal_recreation_used", "five_day_week",
                 "week_type", "daily_hours_position", "pension_base_approved", "study_fund_base_approved",
                 "vacation_table_approved", "receives_work_pension"}


def _emp_row(db, company_id, employee_id):
    emp = db.query(Employee).filter(Employee.id == employee_id, Employee.company_id == company_id).first()
    if not emp:
        raise HTTPException(404, "העובד לא נמצא")
    return emp, unseal(db, company_id, emp.payload_enc)


@app.get("/companies/{company_id}/employees/{employee_id}")
def get_employee_details(company_id: str, employee_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db, "read")
    emp, d = _emp_row(db, company_id, employee_id)
    out = {k: d.get(k) for k in _EDITABLE_EMP}
    out.update({"id": emp.id, "id_number_masked": "*****" + d["id_number"][-4:]})
    return out


@app.patch("/companies/{company_id}/employees/{employee_id}")
def update_employee(company_id: str, employee_id: str, body: Dict[str, Any], user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    """עדכון פרטי עובד קיים. ת.ז לא ניתנת לשינוי. מאמתים את כל הרשומה מחדש לפני שמירה."""
    require_company(company_id, user, db, "write")
    emp, d = _emp_row(db, company_id, employee_id)
    unknown = sorted(set(body) - _EDITABLE_EMP)
    if unknown:
        raise HTTPException(422, "שדות שאינם ניתנים לעדכון: " + ", ".join(unknown))
    merged = {**d, **body}
    try:
        clean = EmployeeIn(**merged).model_dump(mode="json")
    except ValidationError as e:
        raise HTTPException(422, "; ".join(f"{'.'.join(str(x) for x in er['loc'])}: {er['msg']}" for er in e.errors()))
    changed = sorted(k for k in body if clean.get(k) != d.get(k))
    emp.payload_enc = seal(db, company_id, clean)
    audit(db, user.id, company_id, "update_employee", "employee", emp.id, "fields=" + ",".join(changed))
    db.commit()
    return {"ok": True, "changed": changed, **emp_public(emp.id, clean)}


@app.get("/companies/{company_id}/balances-report")
def balances_report(company_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """דוח יתרות מאוחד: חופשה, מחלה והבראה לכל העובדים הפעילים, לפי נתוני הפתיחה שהוזנו."""
    require_company(company_id, user, db, "read")
    today = datetime.date.today()
    rows = []
    for e in db.query(Employee).filter(Employee.company_id == company_id).all():
        d = unseal(db, company_id, e.payload_enc)
        end = d.get("end_date")
        if end and datetime.date.fromisoformat(str(end)) < today:
            continue
        r = balances.employee_report_row(d, today)
        rows.append(json.loads(json.dumps(r, default=lambda x: float(x) if isinstance(x, Decimal) else str(x))))
    rows.sort(key=lambda x: x["full_name"] or "")
    audit(db, user.id, company_id, "balances_report", "employee", None, f"count={len(rows)}")
    db.commit()
    return {"as_of": today.isoformat(), "rows": rows}


@app.get("/companies/{company_id}/employees")
def list_employees(company_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db)
    rows = db.query(Employee).filter(Employee.company_id == company_id).all()
    out = sorted((emp_public(e.id, unseal(db, company_id, e.payload_enc)) for e in rows),
                 key=lambda x: x["full_name"])
    audit(db, user.id, company_id, "list_employees", "employee", None, f"count={len(out)}")
    db.commit()
    return out


@app.put("/companies/{company_id}/employees/{employee_id}/form101/{year}")
def set_form101(company_id: str, employee_id: str, year: int, body: Form101In,
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db, "write")
    emp, d = get_employee(db, company_id, employee_id)
    data = body.model_dump(mode="json")
    row = db.query(EmployeeYear).filter(EmployeeYear.employee_id == emp.id,
                                        EmployeeYear.year == year).first()
    if row:
        row.payload_enc = seal(db, company_id, data)
    else:
        db.add(EmployeeYear(company_id=company_id, employee_id=emp.id, year=year,
                            payload_enc=seal(db, company_id, data)))
    audit(db, user.id, company_id, "set_form101", "employee", emp.id, f"year={year}")
    db.commit()
    pts, status, note = card.points_from_form101(year, d["is_resident"], d["gender"], data)
    return {"year": year, "credit_points": pts, "points_status": status, "points_note": note}


class FamilyFixIn(BaseModel):
    """השלמת פרטי משפחה במילים פשוטות; המערכת מתרגמת אותם לנקודות זיכוי לפי הכללים שאומתו מול סימולטור רשות המסים."""
    marital: Optional[str] = Field(None, pattern="^(single|married|divorced|widowed|separated)$")
    custody_birth_years: List[int] = Field(default_factory=list, max_length=20)
    noncustody_birth_years: List[int] = Field(default_factory=list, max_length=20)
    family_flags: List[str] = Field(default_factory=list, max_length=7)
    worker_type: Optional[str] = Field(None, pattern="^(resident|foreign_nursing|foreign_legal|area_resident|foreign_other)$")
    months_in_israel: Optional[int] = Field(None, ge=1, le=12)
    origin_country: Optional[str] = Field(None, max_length=40)


@app.post("/companies/{company_id}/employees/{employee_id}/form101/{year}/family")
def fix_family(company_id: str, employee_id: str, year: int, body: FamilyFixIn,
               user: User = Depends(current_user), db: Session = Depends(get_db)):
    """מעדכן רק את פרטי המשפחה בטופס 101 של השנה (שאר הטופס נשמר) ומחזיר את הנקודות שהמערכת גוזרת מהם."""
    require_company(company_id, user, db, "write")
    emp, d = get_employee(db, company_id, employee_id)
    unknown = set(body.family_flags) - card._KNOWN_FLAGS
    if unknown:
        raise HTTPException(422, "מצב חיים לא מוכר: " + ", ".join(sorted(unknown)))
    row = db.query(EmployeeYear).filter(EmployeeYear.employee_id == emp.id, EmployeeYear.year == year).first()
    if not row:
        raise HTTPException(404, "אין טופס 101 לעובד לשנה הזו. יש להעלות אותו קודם")
    data = unseal(db, company_id, row.payload_enc)
    data.update(marital=body.marital, custody_birth_years=body.custody_birth_years,
                noncustody_birth_years=body.noncustody_birth_years, family_flags=body.family_flags)
    if body.worker_type:
        data["worker_type"] = body.worker_type
    if body.months_in_israel:
        data["months_in_israel"] = body.months_in_israel
    if body.origin_country:
        data["origin_country"] = body.origin_country
    row.payload_enc = seal(db, company_id, Form101In(**data).model_dump(mode="json"))
    audit(db, user.id, company_id, "fix_family", "employee", emp.id, f"year={year}")
    db.commit()
    pts, status, note = card.points_from_form101(year, d["is_resident"], d["gender"], data)
    return {"year": year, "credit_points": pts, "points_status": status, "points_note": note}


def _err_text(e) -> str:
    """הודעת שגיאה קצרה בעברית-חברותית: לשגיאת pydantic מציגים את השדה והסיבה הראשונה."""
    try:
        first = e.errors()[0]
        return f"{'.'.join(str(x) for x in first['loc'])}: {first['msg']}"
    except Exception:
        return str(e)


def _save_form101(db: Session, company_id: str, employee_id: str, year: int, data: dict) -> None:
    row = db.query(EmployeeYear).filter(EmployeeYear.employee_id == employee_id, EmployeeYear.year == year).first()
    if row:
        row.payload_enc = seal(db, company_id, data)
    else:
        db.add(EmployeeYear(company_id=company_id, employee_id=employee_id, year=year,
                            payload_enc=seal(db, company_id, data)))


@app.post("/companies/{company_id}/employees/upload-excel/preview")
async def upload_employees_excel_preview(company_id: str, file: UploadFile = File(...),
                                         user: User = Depends(current_user), db: Session = Depends(get_db)):
    """מסך 'מה קראתי': מה המערכת הבינה מכל שורה בקובץ. לא שומר דבר."""
    require_company(company_id, user, db, "read")
    if not (file.filename or "").lower().endswith(".xlsx"):
        raise HTTPException(400, "נדרש קובץ xlsx")
    content = await file.read(5 * 1024 * 1024 + 1)
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(400, "הקובץ גדול מדי (מעל 5MB)")
    try:
        sheets = employee_import.read_sheets(content)
    except Exception:
        raise HTTPException(400, "לא ניתן לקרוא את הקובץ")
    if len(sheets.get(employee_import.SHEET_EMPLOYEES) or []) > 500:
        raise HTTPException(400, "יותר מדי שורות (עד 500 עובדים)")
    existing = {unseal(db, company_id, e.payload_enc).get("id_number")
                for e in db.query(Employee).filter(Employee.company_id == company_id).all()}
    res = import_preview.build(sheets, existing)
    audit(db, user.id, company_id, "upload_preview", "employee", None, f"rows={res.get('counts', {}).get('total', 0)}")
    db.commit()
    return res


@app.post("/companies/{company_id}/employees/upload-excel")
async def upload_employees_excel(company_id: str, file: UploadFile = File(...),
                                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    """הקמת עובדים (גיליון 'עובדים') וטפסי 101 (גיליון 'טופס 101') מקובץ xlsx. עובד קיים לא נדרס; טופס 101 שלו מתעדכן."""
    require_company(company_id, user, db, "write")
    if not (file.filename or "").lower().endswith(".xlsx"):
        raise HTTPException(400, "נדרש קובץ xlsx")
    content = await file.read(5 * 1024 * 1024 + 1)
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(400, "הקובץ גדול מדי (מעל 5MB)")
    try:
        sheets = employee_import.read_sheets(content)
    except Exception:
        raise HTTPException(400, "לא ניתן לקרוא את הקובץ")
    emp_rows = sheets.get(employee_import.SHEET_EMPLOYEES)
    if emp_rows is None:
        raise HTTPException(400, "חסר גיליון בשם 'עובדים'")
    f101_rows = sheets.get(employee_import.SHEET_FORM101, [])
    if len(emp_rows) > 500 or len(f101_rows) > 2000:
        raise HTTPException(400, "יותר מדי שורות (עד 500 עובדים)")
    errors, f101_by_id = [], {}
    for i, row in enumerate(f101_rows, start=2):
        try:
            idn, year, f = employee_import.parse_form101(row)
            f101_by_id.setdefault(idn, []).append((year, Form101In(**f).model_dump(mode="json")))
        except ValueError as e:
            errors.append({"sheet": employee_import.SHEET_FORM101, "row": i, "error": _err_text(e), **_row_who(row)})
    created = existing = forms = 0
    for i, row in enumerate(emp_rows, start=2):
        try:
            body = EmployeeIn(**employee_import.parse_employee(row))
            if not secure.valid_israeli_id(body.id_number):
                raise ValueError("מספר תעודת זהות לא תקין (ספרת ביקורת)")
            h = emp_key(company_id, body.id_number)
            emp = db.query(Employee).filter(Employee.company_id == company_id, Employee.id_hash == h).first()
            if emp:
                existing += 1
                cur = unseal(db, company_id, emp.payload_enc)
                add = {k: v for k, v in body.model_dump(mode="json").items()
                       if k in ("family_name", "first_name", "street", "city", "zip") and v and not cur.get(k)}
                if add:   # משלים רק פרטי דיווח חסרים; לא דורס ערכים קיימים
                    emp.payload_enc = seal(db, company_id, {**cur, **add})
            else:
                emp = Employee(company_id=company_id, id_hash=h, payload_enc=seal(db, company_id, body.model_dump(mode="json")))
                db.add(emp)
                db.flush()
                created += 1
            for year, data in f101_by_id.get(body.id_number, []):
                _save_form101(db, company_id, emp.id, year, data)
                forms += 1
        except ValueError as e:
            errors.append({"sheet": employee_import.SHEET_EMPLOYEES, "row": i, "error": _err_text(e), **_row_who(row)})
    employer_saved = False
    er = sheets.get(employee_import.SHEET_EMPLOYER) or []
    if er:
        try:
            prof = ProfileIn(**employee_import.parse_employer(er[0])).model_dump(mode="json")
            prow = db.get(CompanyProfile, company_id)
            pen_emp = employee_import.parse_employer_pension(er[0])
            prev_pen = ((unseal(db, company_id, prow.payload_enc) or {}).get("pension") or {}) if prow else {}
            if pen_emp or prev_pen:
                prof["pension"] = {**prev_pen, **pen_emp}
            if prow:
                prow.payload_enc = seal(db, company_id, prof)
            else:
                db.add(CompanyProfile(company_id=company_id, payload_enc=seal(db, company_id, prof)))
            employer_saved = True
        except ValueError as e:
            errors.append({"sheet": employee_import.SHEET_EMPLOYER, "row": 2, "error": _err_text(e)})
    pension_rows = 0
    by_idn = {}
    for i, row in enumerate(sheets.get(employee_import.SHEET_PENSION) or [], start=2):
        try:
            pr = employee_import.parse_pension_row(row)
            by_idn.setdefault(pr["id_number"], []).append(pr)
        except ValueError as e:
            errors.append({"sheet": employee_import.SHEET_PENSION, "row": i, "error": _err_text(e), **_row_who(row)})
    for idn, rows in by_idn.items():
        e = db.query(Employee).filter(Employee.company_id == company_id, Employee.id_hash == emp_key(company_id, idn)).first()
        if not e:
            errors.append({"sheet": employee_import.SHEET_PENSION, "row": 0, "error": "העובד אינו קיים בגיליון 'עובדים'; שורות הפנסיה שלו לא נשמרו", **_row_who({"תעודת זהות": idn})})
            continue
        cur = unseal(db, company_id, e.payload_enc)
        e.payload_enc = seal(db, company_id, {**cur, "pension_funds": rows})
        pension_rows += len(rows)
    audit(db, user.id, company_id, "upload_employees_excel", "file", None,
          f"rows={len(emp_rows)} pension={pension_rows} created={created} existing={existing} form101={forms} employer={employer_saved} errors={len(errors)}")
    db.commit()
    return {"created": created, "existing": existing, "form101_saved": forms, "employer_saved": employer_saved, "pension_rows": pension_rows, "errors": errors}


class CalcFromCardIn(BaseModel):
    daily_wage: Optional[float] = Field(None, gt=0)
    days_worked: Optional[int] = Field(None, ge=1, le=31)
    year: int = Field(..., ge=2000, le=2100)
    month: int = Field(..., ge=1, le=12)
    ot_hours_125: float = Field(0, ge=0)
    ot_hours_150: float = Field(0, ge=0)
    week_type: Optional[str] = Field(None, pattern="^(private|public)$")   # ריק = לפי כרטיס העובד
    bonus: float = Field(0, ge=0)
    tax_exempt: float = Field(0, ge=0)
    other_deductions: float = Field(0, ge=0)
    month_weight: float = Field(1, gt=0, le=1)
    phone_expense: float = Field(0, ge=0)
    phone_employee_share_rate: float = Field(0, ge=0, le=1)
    phone_employee_share_amount: float = Field(0, ge=0)
    committee_per_employee: float = Field(0, ge=0)
    committee_specific_per_employee: Optional[bool] = None
    car_price: float = Field(0, ge=0)
    car_kind: str = Field("regular", pattern="^(regular|hybrid|plugin|electric)$")
    car_business_use_only: Optional[bool] = None
    car_leaves_workplace_after_hours: Optional[bool] = None
    car_workplace_is_residence: bool = False
    car_gross_weight_kg: Optional[float] = Field(None, gt=0)
    base_salary: Optional[float] = Field(None, gt=0)   # חריגה חד-פעמית לחודש
    sick_days: int = Field(0, ge=0, le=31)             # ימי מחלה רצופים בחודש (עובד חודשי)
    unpaid_days: int = Field(0, ge=0, le=31)           # ימי חל"ת בחודש
    unpaid_divisor: Optional[float] = Field(None, gt=0, le=31)   # מחלק יומי לחל"ת (30/25); ללא: טיפול ידני
    reserve_days: int = Field(0, ge=0, le=31)          # ימי שירות מילואים בחודש (עובד חודשי: המעסיק משלם ותובע החזר)
    reserve_income_3m: Optional[float] = Field(None, ge=0)   # ברוטו ב-3 החודשים שלפני השירות (נדרש כשיש ימי מילואים)
    reserve_worker_type: str = Field("monthly", pattern="^(monthly|daily_hourly)$")
    reserve_counted_days: Optional[int] = Field(None, ge=0, le=93)   # יומי/שעתי: ימים שנספרים לסף 75 ב-3 החודשים שלפני השירות
    reserve_worked_pay: Optional[float] = Field(None, ge=0)          # יומי/שעתי: השכר בעד העבודה בפועל בחודש (בלי ימי המילואים)
    manual_income_tax: Optional[float] = None
    coordination_rate: Optional[float] = Field(None, ge=0, le=0.5)   # אישור תיאום מס: שיעור ניכוי קבוע מהאישור
    prev_cum_taxable: Optional[float] = None
    prev_cum_tax: Optional[float] = None
    prev_cum_deposits: Optional[float] = None
    prev_cum_life: Optional[float] = None
    prev_cum_ni_base: Optional[float] = None
    period: Optional[str] = None
    component_month: dict = Field(default_factory=dict)       # כמויות החודש לרכיבי כמות מכרטיס העובד
    # נתוני תלוש שמגיעים מרישומי המעסיק (לא מחושבים בחוק): נשמרים עם החישוב ומוצגים בתלוש
    worked: Optional[str] = Field(None, max_length=80)
    vacation: Optional[str] = Field(None, max_length=80)
    sick: Optional[str] = Field(None, max_length=80)
    payment: Optional[str] = Field(None, max_length=80)
    regular_hour_value: Optional[float] = Field(None, gt=0)   # הוזן על ידי חשב השכר


@app.post("/companies/{company_id}/employees/{employee_id}/calculate")
def calculate_from_card(company_id: str, employee_id: str, body: CalcFromCardIn,
                        user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db, "write")
    emp, d = get_employee(db, company_id, employee_id)
    yr_row = db.query(EmployeeYear).filter(EmployeeYear.employee_id == emp.id,
                                           EmployeeYear.year == body.year).first()
    y = unseal(db, company_id, yr_row.payload_enc) if yr_row else None
    present = bool(y and y.get("signed_on"))
    mode, mode_note = card.tax_mode(present, y["income_type"] if y else "main",
                                    bool(y and y["other_income"]), (y or {}).get("other_income_credit"),
                                    (y or {}).get("salary_kind", "monthly"))
    if mode == "manual" and (y or {}).get("salary_kind") == "daily" and body.daily_wage and body.days_worked \
            and body.manual_income_tax is None and body.coordination_rate is None:
        mode = "daily"           # עובד יומי: תוספת ב' (engine.daily_wage_deduction)
    if mode == "manual":
        if body.manual_income_tax is None and body.coordination_rate is None:
            raise HTTPException(422, mode_note)
        mode = "cumulative"      # המס מוזן ידנית (manual_income_tax) או לפי אישור תיאום
    pts, pts_note = 0.0, ""
    if mode in ("cumulative", "daily") and body.coordination_rate is None:
        pts, _status, pts_note = card.points_from_form101(body.year, d["is_resident"], d["gender"], y, body.month)
        if pts is None and body.manual_income_tax is None:
            raise HTTPException(422, pts_note)
        pts = pts or 0.0
    base_for_month = body.base_salary or d["base_salary"]
    absence_lines = None
    if mode == "daily" and (body.sick_days or body.unpaid_days):
        raise HTTPException(422, "עובד יומי: ניכוי מחלה/חל\"ת מחושב כאן רק לעובד חודשי; יש להזין ימי עבודה בפועל ולטפל ידנית")
    reserve_info = None
    if body.reserve_days and body.reserve_worker_type == "daily_hourly":
        if body.sick_days or body.unpaid_days or body.ot_hours_125 or body.ot_hours_150:
            raise HTTPException(422, "מילואים לעובד יומי/שעתי יחד עם שעות נוספות, מחלה או חל\"ת: טיפול ידני")
        if body.reserve_counted_days is None:
            raise HTTPException(422, "עובד יומי/שעתי: חסר מספר הימים שנספרים לסף 75")
        via = ni_benefits.reserve_via_employer("hourly", body.reserve_counted_days)
        if not via["value"]:
            reserve_info = {"value": None, "status": via["status"],
                            "note": "התגמול משולם ישירות מהביטוח הלאומי ואינו נכלל בתלוש: " + via["note"]}
        else:
            if body.reserve_income_3m is None:
                raise HTTPException(422, "ימי מילואים: חסר סכום הברוטו ב-3 החודשים שלפני השירות")
            comp = ni_benefits.reserve_pay_period(body.year, body.reserve_income_3m, body.reserve_days)
            if comp["value"] is None:
                raise HTTPException(422, comp["note"])
            if mode == "daily":
                raise HTTPException(422, f"תגמול המילואים {comp['value']} ₪ משולם דרך המעסיק; שילובו בניכוי המס היומי: טיפול ידני")
            if body.reserve_worked_pay is None:
                raise HTTPException(422, "חסר השכר בעד העבודה בפועל בחודש (reserve_worked_pay; אפשר 0)")
            base_for_month = float(Decimal(str(body.reserve_worked_pay)) + comp["value"])
            reserve_info = {"value": float(comp["value"]), "status": absences.ACCOUNTANT,
                            "note": f"{via['note']}. תגמול {body.reserve_days} ימים נכלל בשכר כשכר עבודה "
                                    f"(שכר בעבודה בפועל {body.reserve_worked_pay:.2f}); המעסיק תובע החזר מהביטוח הלאומי. "
                                    "תיקון חוק לשירות מ-1.5.2025 לא נקרא: לאשר מול הביטוח הלאומי"}
    elif body.reserve_days and mode == "daily":
        raise HTTPException(422, "עובד יומי: יש לבחור סוג עובד יומי/שעתי לחישוב המילואים")
    if body.sick_days or body.unpaid_days:
        adj, absence_lines = absences.adjust_base_salary(base_for_month, body.sick_days, body.unpaid_days,
                                                         body.unpaid_divisor)
        if adj is None:
            raise HTTPException(422, "; ".join(l["note"] for l in absence_lines if l["value"] is None))
        base_for_month = float(adj)
    p = PaystubIn(
        emp_id_number=d["id_number"], emp_name=d["full_name"], year=body.year, month=body.month,
        birth_date=d.get("birth_date"), gender=d.get("gender"), old_age_pension=d.get("old_age_pension"), worker_type=(y or {}).get("worker_type"), origin_country=(y or {}).get("origin_country"),
        start_date=d.get("start_date"), pay_agreement=d.get("pay_agreement"),
        base_salary=base_for_month,
        ot_hours_125=body.ot_hours_125, ot_hours_150=body.ot_hours_150, bonus=body.bonus,
        tax_exempt=body.tax_exempt, credit_points=pts, locality=(y or {}).get("locality"),
        tax_mode=("fixed_rate" if body.coordination_rate is not None else mode),
        fixed_rate=body.coordination_rate,
        daily_wage=body.daily_wage, days_worked=body.days_worked,
        pension_employee_rate=d["pension_employee_rate"],
        study_fund_employee_rate=d["study_fund_employee_rate"],
        life_insurance=d["life_insurance_monthly"],
        employer_pension_rate=d.get("employer_pension_rate", 0),
        employer_severance_rate=d.get("employer_severance_rate", 0),
        employer_study_fund_rate=d.get("employer_study_fund_rate", 0),
        other_deductions=body.other_deductions, manual_income_tax=body.manual_income_tax,
        month_weight=body.month_weight, phone_expense=body.phone_expense,
        phone_employee_share_rate=body.phone_employee_share_rate,
        phone_employee_share_amount=body.phone_employee_share_amount,
        committee_per_employee=body.committee_per_employee,
        committee_specific_per_employee=body.committee_specific_per_employee, car_price=body.car_price,
        car_kind=body.car_kind, car_business_use_only=body.car_business_use_only,
        car_leaves_workplace_after_hours=body.car_leaves_workplace_after_hours,
        car_workplace_is_residence=body.car_workplace_is_residence,
        car_gross_weight_kg=body.car_gross_weight_kg,
        prev_cum_taxable=body.prev_cum_taxable, prev_cum_tax=body.prev_cum_tax,
        prev_cum_deposits=body.prev_cum_deposits, prev_cum_life=body.prev_cum_life,
        prev_cum_ni_base=body.prev_cum_ni_base,
        components=d.get("fixed_components", []), component_month=body.component_month,
        pension_base_codes=d.get("pension_base_codes", []),
        fixed_deductions=d.get("fixed_deductions", []),
        pension_include_ot=bool(d.get("pension_include_ot", False)),
        pension_include_bonus=bool(d.get("pension_include_bonus", False)),
        week_type=body.week_type or d.get("week_type") or "private",
        period=body.period or f"{body.month:02d}/{body.year}")
    try:
        res = compute(p, db, company_id)
    except ValueError as e:
        raise HTTPException(422, str(e))
    if mode_note:
        res["flags"].append(mode_note)
    if pts_note:
        res["flags"].append("נקודות זיכוי: " + pts_note)
    if absence_lines:
        res["absences"] = [{"kind": l["kind"], "value": float(l["value"]), "status": l["status"], "note": l["note"]}
                           for l in absence_lines]
        res["flags"].append("שכר הבסיס הותאם להיעדרויות (מחלה/חל\"ת); בסיס הפנסיה נגזר מהשכר המותאם, יש לאשר מול הסכם ההעסקה")
    if reserve_info:
        res["reserve_claim"] = reserve_info
        res["flags"].append("מילואים (יומי/שעתי): " + reserve_info["note"])
    elif body.reserve_days:
        if body.reserve_income_3m is None:
            raise HTTPException(422, "ימי מילואים: חסר סכום הברוטו ב-3 החודשים שלפני השירות")
        salary_for_days = float(body.base_salary or d["base_salary"]) / 30 * body.reserve_days
        rc = absences.reserve_claim(body.year, body.reserve_income_3m, body.reserve_days, salary_for_days)
        res["reserve_claim"] = {"value": float(rc["value"]) if rc["value"] is not None else None,
                                "status": rc["status"], "note": rc["note"]}
        res["flags"].append("מילואים: השכר ששולם אינו משתנה; יש להגיש תביעת החזר לביטוח לאומי (הסכום מופיע בתוצאה)")
        if rc["value"] is not None and float(rc["value"]) > salary_for_days:
            res["flags"].append("מילואים: התגמול המחושב גבוה מהשכר ששולם לימי השירות; לבדוק אם יש להשלים לעובד את ההפרש (לא חושב כאן)")
    ex = {k: getattr(body, k) for k in ("worked", "vacation", "sick", "payment", "regular_hour_value") if getattr(body, k) not in (None, "")}
    if ex:
        res["payslip_extras"] = ex
    review = employee_settings.review_items(d, body.year, body.month, body.ot_hours_125 + body.ot_hours_150,
                                            week_type_given=bool(body.week_type))
    if review:
        res["review"] = review
        res["flags"].extend(i["note"] for i in review)
        if any(i["level"] == employee_settings.MANUAL for i in review):
            res["overall_status"] = pe.MANUAL
    save_stub(db, company_id, res)
    audit(db, user.id, company_id, "calculate", "employee", emp.id,
          f"{body.month:02d}/{body.year} status={res['overall_status']}")
    db.commit()
    return {"company_id": company_id, "employee_id": emp.id, **public_res(res)}


@app.get("/companies/{company_id}/employees/{employee_id}/retro")
def retro_report(company_id: str, employee_id: str, year: int = Query(..., ge=2000, le=2100),
                 month: int = Query(..., ge=1, le=12),
                 user: User = Depends(current_user), db: Session = Depends(get_db)):
    """השוואה בין שתי הגרסאות האחרונות של חודש, והחודשים המאוחרים שדורשים חישוב מחדש."""
    require_company(company_id, user, db, "read")
    emp, d = get_employee(db, company_id, employee_id)
    key = emp_key(company_id, d["id_number"])
    rows = (db.query(PaystubV2).filter(PaystubV2.company_id == company_id, PaystubV2.emp_key == key,
                                       PaystubV2.year == year).order_by(PaystubV2.created_at.asc()).all())
    mine = [r for r in rows if r.month == month]
    if len(mine) < 2:
        raise HTTPException(404, "אין שתי גרסאות לחודש הזה: חשבו מחדש את החודש כדי ליצור גרסת תיקון")
    old, new = unseal(db, company_id, mine[-2].payload_enc), unseal(db, company_id, mine[-1].payload_enc)
    stale = retro.stale_months([{"year": r.year, "month": r.month, "created_at": r.created_at} for r in rows],
                               year, month)
    return {"year": year, "month": month, "versions": len(mine), "changes": retro.compare(old, new),
            "stale_months": [{"year": y, "month": mo} for y, mo in stale],
            "note": "חודשים ברשימה חושבו לפני התיקון ונשענים על מצטבר ישן: יש לחשבם מחדש ולאשר"}


class YM(BaseModel):
    year: int = Field(..., ge=2000, le=2100)
    month: int = Field(..., ge=1, le=12)


class MaternityLeaveIn(BaseModel):
    leave_start: YM                                   # חודש היציאה לחופשה
    expected_return: YM                               # חודש החזרה הצפוי (החודש הראשון בעבודה)
    pregnancy_start: Optional[YM] = None              # תחילת ההיריון (בקירוב), לבדיקת חובת ההפקדה בחוק
    employed_throughout_pregnancy: Optional[bool] = None
    benefit_end: Optional[datetime.date] = None       # היום האחרון של דמי הלידה, ממכתב הביטוח הלאומי
    daily_rate: Optional[float] = Field(None, gt=0)   # שכר יומי (הפקדה מרצון בלי חובה בחוק)
    insured_history: List[dict] = Field(default_factory=list, max_length=36)   # [{"year","month","insured_wage"}]
    insured_wage_override: Optional[float] = Field(None, ge=0)
    no_deposit_months: List[YM] = Field(default_factory=list, max_length=24)   # חודשים שבהם המעסיק לא הפקיד בפועל


@app.post("/companies/{company_id}/employees/{employee_id}/maternity-leave/propose")
def maternity_leave_propose(company_id: str, employee_id: str, body: MaternityLeaveIn,
                            user: User = Depends(current_user), db: Session = Depends(get_db)):
    """הצעה (לא שמירה) לחודשי חופשת לידה: זקיפה, בסיס פנסיה ומקדמה. כל ערך הוא הצעה לאישור חשבת שכר או MANUAL."""
    require_company(company_id, user, db, "read")
    emp, d = _emp_row(db, company_id, employee_id)
    start = d.get("start_date")
    emp_start = None
    if start:
        sd = datetime.date.fromisoformat(str(start))
        emp_start = (sd.year, sd.month)
    preg = (body.pregnancy_start.year, body.pregnancy_start.month) if body.pregnancy_start else None
    entitled = maternity_leave.entitled_by_law(emp_start, preg, body.employed_throughout_pregnancy)
    try:
        res = maternity_leave.propose_leave(
            body.insured_history, (body.leave_start.year, body.leave_start.month),
            (body.expected_return.year, body.expected_return.month),
            employer_pension_rate=d.get("employer_pension_rate", 0.065),
            employer_severance_rate=d.get("employer_severance_rate", 0.06),
            employer_study_fund_rate=d.get("employer_study_fund_rate", 0),
            employee_pension_rate=d.get("pension_employee_rate", 0.06),
            employee_study_fund_rate=d.get("study_fund_employee_rate", 0),
            insured_wage_override=body.insured_wage_override, entitled=entitled,
            benefit_end=body.benefit_end, daily_rate=body.daily_rate,
            no_deposit_months={(x.year, x.month) for x in body.no_deposit_months})
    except ValueError as e:
        raise HTTPException(422, str(e))
    audit(db, user.id, company_id, "maternity_propose", "employee", emp.id, f"months={len(res['months'])}")
    db.commit()
    out = json.loads(json.dumps(res, default=lambda x: float(x) if isinstance(x, Decimal) else str(x)))
    out["entitled_by_law"] = entitled
    out["note"] = "הצעה בלבד: לא נשמר דבר. כל חודש מסומן לאישור חשבת שכר, וחלקים ללא מקור רשמי מסומנים כידניים"
    return out


class PayslipIn(BaseModel):
    year: int = Field(..., ge=2000, le=2100)
    month: int = Field(..., ge=1, le=12)
    employer_address: Optional[str] = None
    worked: Optional[str] = None        # למשל "22 ימים / 182 שעות"
    vacation: Optional[str] = None      # "ניצול / יתרה"
    sick: Optional[str] = None
    payment: Optional[str] = None
    regular_hour_value: Optional[float] = Field(None, gt=0)    # ערך שעת עבודה רגילה (סעיף 24)
    seniority_override: Optional[str] = None                   # ותק מצטבר אם שונה מתאריך תחילת העבודה
    approve: bool = False               # אישור חשב השכר: מסיר סימן "טיוטה"
    template: Optional[str] = Field(None, pattern="^[a-z0-9_]{1,40}$")   # שם תבנית מתיקיית templates (בלי נתיב)


def _payslip_inputs(db, company_id, employee_id, body):
    emp, d = get_employee(db, company_id, employee_id)
    key = emp_key(company_id, d["id_number"])
    row = (db.query(PaystubV2).filter(PaystubV2.company_id == company_id,
                                      PaystubV2.emp_key == key, PaystubV2.year == body.year,
                                      PaystubV2.month == body.month)
           .order_by(PaystubV2.created_at.desc()).first())
    if not row:
        raise HTTPException(404, "לא נמצא חישוב לחודש הזה. חשבו את החודש קודם")
    res = unseal(db, company_id, row.payload_enc)
    company = db.get(Company, company_id)
    extras = {"employer_address": body.employer_address, "worked": body.worked,
              "vacation": body.vacation, "sick": body.sick, "payment": body.payment,
              "regular_hour_value": body.regular_hour_value, "seniority_override": body.seniority_override,
              "bonus": res.get("bonus", 0)}
    for k, v in (res.get("payslip_extras") or {}).items():      # נתונים שהוזנו עם החישוב; מה שנשלח עכשיו גובר
        if extras.get(k) in (None, ""):
            extras[k] = v
    return res, extras, d, {"name": company.name, "tax_id": company.tax_id}


class OverrideIn(BaseModel):
    year: int = Field(..., ge=2000, le=2100)
    month: int = Field(..., ge=1, le=12)
    field: str
    new_value: float
    reason: str = Field(..., min_length=1, max_length=500)


@app.post("/companies/{company_id}/employees/{employee_id}/override")
def override_item(company_id: str, employee_id: str, body: OverrideIn,
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    """תיקון ידני של חשב השכר לרכיב ניכוי. נרשם ביומן, מסומן בתלוש, והנטו מחושב מחדש בקוד."""
    require_company(company_id, user, db, "write")
    emp, d = get_employee(db, company_id, employee_id)
    key = emp_key(company_id, d["id_number"])
    row = (db.query(PaystubV2).filter(PaystubV2.company_id == company_id, PaystubV2.emp_key == key,
                                      PaystubV2.year == body.year, PaystubV2.month == body.month)
           .order_by(PaystubV2.created_at.desc()).first())
    if not row:
        raise HTTPException(404, "לא נמצא חישוב לחודש הזה. חשבו את החודש קודם")
    res = unseal(db, company_id, row.payload_enc)
    try:
        new_res = overrides.apply_override(res, body.field, body.new_value, body.reason, user.email)
    except overrides.OverrideError as e:
        raise HTTPException(422, str(e))
    db.add(PaystubV2(company_id=company_id, emp_key=key, year=body.year, month=body.month,
                     payload_enc=seal(db, company_id, new_res)))
    audit(db, user.id, company_id, "override", "employee", emp.id,
          f"{body.month:02d}/{body.year} field={body.field} reason={body.reason[:80]}")
    db.commit()
    return {"company_id": company_id, "employee_id": emp.id, **public_res(new_res)}


@app.get("/companies/{company_id}/employees/{employee_id}/calculation")
def show_calculation(company_id: str, employee_id: str, year: int, month: int,
                     user: User = Depends(current_user), db: Session = Depends(get_db)):
    """"הצג חישוב": החישוב השמור האחרון של העובד לחודש, עם הערות ומקורות לכל שורה ותיקונים ידניים. קריאה בלבד."""
    require_company(company_id, user, db, "read")
    emp, d = get_employee(db, company_id, employee_id)
    key = emp_key(company_id, d["id_number"])
    row = (db.query(PaystubV2).filter(PaystubV2.company_id == company_id, PaystubV2.emp_key == key,
                                      PaystubV2.year == year, PaystubV2.month == month)
           .order_by(PaystubV2.created_at.desc()).first())
    if not row:
        raise HTTPException(404, "לא נמצא חישוב לחודש הזה. חשבו את החודש קודם")
    res = unseal(db, company_id, row.payload_enc)
    audit(db, user.id, company_id, "show_calculation", "employee", emp.id, f"{month:02d}/{year}")
    db.commit()
    return {"company_id": company_id, "employee_id": emp.id, "overridable": overrides.ALLOWED, **public_res(res)}


class TerminationIn(BaseModel):
    end_date: datetime.date
    ended_by: str = Field(..., pattern="^(dismissed|resigned)$")
    section14: bool = False
    section14_terms: Optional[dict] = Field(None, description="route(pension|insurance), deposit_rate, completion_rate, disability_insurance, agreement_ok, covered_fraction")
    severance_components: list = Field(default_factory=list, description="רשימת [סוג, סכום]; ראו labor_rules.severance_wage")
    unused_vacation_days: Optional[float] = Field(None, ge=0)
    vacation_day_value: Optional[float] = Field(None, ge=0)
    notice_days_unworked: Optional[float] = Field(None, ge=0)
    notice_day_value: Optional[float] = Field(None, ge=0)
    job_scope: Optional[float] = Field(None, gt=0, le=1, description="היקף משרה (1 = מלאה) לרצפת שכר מינימום §13ב")
    pay_type: str = Field("monthly", pattern="^(monthly|daily_hourly)$")
    quarter_wage: Optional[float] = Field(None, ge=0, description="עובד בשכר: שכר רבע השנה לחישוב שווי יום חופשה (§10(ב)(2))")


@app.post("/companies/{company_id}/employees/{employee_id}/termination")
def termination_settlement(company_id: str, employee_id: str, body: TerminationIn,
                           user: User = Depends(current_user), db: Session = Depends(get_db)):
    """חישוב זכויות סיום העסקה. מחשבון עזר בלבד: מה שלא ידוע מסומן ידני, והמס על הרכיבים לא מחושב."""
    require_company(company_id, user, db, "write")
    emp, d = get_employee(db, company_id, employee_id)
    if not d.get("start_date"):
        raise HTTPException(422, "חסר תאריך תחילת עבודה בכרטיס העובד")
    try:
        comps = [(str(k), v) for k, v in body.severance_components]
        mw = payslip.min_wage(body.end_date.year, body.end_date.month)   # שכר מינימום בחודש הסיום; None = לא מאומת
        r = termination.settlement(
            start_date=datetime.date.fromisoformat(str(d["start_date"])), end_date=body.end_date,
            ended_by=body.ended_by, severance_components=comps, section14=body.section14, section14_terms=body.section14_terms,
            unused_vacation_days=body.unused_vacation_days, vacation_day_value=body.vacation_day_value,
            notice_days_unworked=body.notice_days_unworked, notice_day_value=body.notice_day_value,
            min_wage_monthly=(mw[0] if mw else None), job_scope=body.job_scope,
            pay_type=body.pay_type, quarter_wage=body.quarter_wage)
    except (ValueError, TypeError) as e:
        raise HTTPException(422, str(e))
    audit(db, user.id, company_id, "termination_calc", "employee", emp.id, f"end={body.end_date}")
    db.commit()
    return {"months": r["months"], "overall_status": r["overall"], "notes": r["notes"],
            "items": {k: {"value": (str(v["value"]) if v["value"] is not None else None),
                          "status": v["status"], "note": v["note"]} for k, v in r["items"].items()}}


@app.get("/templates")
def list_templates(user: User = Depends(current_user)):
    """תבניות התלוש הזמינות (קבצי JSON בתיקיית templates). רק שם ותיאור, בלי נתיבים."""
    import glob
    out = []
    for path in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates", "*.json"))):
        try:
            spec = templating.load(path)
        except templating.TemplateError:
            continue
        out.append({"id": os.path.splitext(os.path.basename(path))[0], "name": spec.get("name", ""),
                    "unmapped": spec.get("unmapped", [])})
    return out


@app.post("/companies/{company_id}/employees/{employee_id}/payslip/check")
def payslip_check(company_id: str, employee_id: str, body: PayslipIn,
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    """בודק מה חסר לפני הפקה: שדות חובה וסטטוס החישוב. לא מפיק קובץ."""
    require_company(company_id, user, db, "write")
    res, extras, d, company = _payslip_inputs(db, company_id, employee_id, body)
    _data, missing, reasons = payslip.prepare(res, extras, d, company)
    return {"missing_required_fields": missing, "calculation_notes": reasons,
            "would_be_draft": bool(missing or reasons) and not body.approve}


@app.post("/companies/{company_id}/employees/{employee_id}/payslip")
def payslip_pdf(company_id: str, employee_id: str, body: PayslipIn,
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db, "write")
    res, extras, d, company = _payslip_inputs(db, company_id, employee_id, body)
    tpl_missing = []
    if body.template:
        spec_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates", body.template + ".json")
        if not os.path.isfile(spec_path):
            raise HTTPException(404, "תבנית לא נמצאה")
        try:
            spec = templating.load(spec_path)
            data, missing, reasons = payslip.prepare(res, extras, d, company)
            draft = bool(missing or reasons) and not (body.approve and not missing and res.get("net") is not None)
            pdf, tpl_missing = templating.render(spec, data, draft=draft)
        except templating.TemplateError as e:
            raise HTTPException(422, "תבנית לא תקינה: " + str(e))
    else:
        pdf, missing, reasons, draft = payslip.render(res, extras, d, company, approved=body.approve)
    audit(db, user.id, company_id, "payslip_pdf", "employee", employee_id,
          f"{body.month:02d}/{body.year} draft={draft} approved={body.approve} template={body.template}")
    db.commit()
    return Response(content=pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="payslip-{body.year}-{body.month:02d}.pdf"',
                             "X-Payslip-Draft": str(draft).lower(),
                             "X-Template-Missing": str(len(tpl_missing))})



# ---------------------------------------------------------------------------
# הצעות לאישור: העלאת טופס 101 -> חילוץ (AI אם הופעל) -> אימות -> בדיקה ואישור של חשב השכר
# ---------------------------------------------------------------------------
def _get_proposal(db, company_id, proposal_id):
    pr = db.query(Proposal).filter(Proposal.id == proposal_id, Proposal.company_id == company_id).first()
    if not pr:
        raise HTTPException(404, "הצעה לא נמצאה")
    return pr, unseal(db, company_id, pr.payload_enc)


def _proposal_ctx(db, company_id, employee_id):
    emp, d = get_employee(db, company_id, employee_id)
    return emp, {"id_number": d["id_number"], "is_resident": d["is_resident"], "gender": d["gender"]}


@app.post("/companies/{company_id}/proposals/form101")
async def upload_form101(company_id: str, employee_id: str = Form(...), file: UploadFile = File(...),
                         user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db, "write")
    emp, ctx = _proposal_ctx(db, company_id, employee_id)
    data = await file.read(proposals.MAX_FILE_BYTES + 1)   # קריאה חסומה: לא טוענים לזיכרון קובץ ענק
    ext, err = proposals.check_upload(data)
    if err:
        raise HTTPException(400, err)
    try:
        extractor = proposals.get_extractor()
        extraction = extractor.extract(proposals.KIND_FORM101, data, file.filename or "")
    except proposals.ExtractorNotConfigured as e:
        raise HTTPException(422, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Exception:
        raise HTTPException(502, "החילוץ האוטומטי נכשל. אפשר להזין את השדות ידנית בבדיקת ההצעה")
    prop, val = proposals.build_proposal(proposals.KIND_FORM101, extraction.fields, extraction.source,
                                         extraction.notes, ctx=ctx)
    doc = Document(company_id=company_id, kind=proposals.KIND_FORM101, ext=ext,
                   sha256=proposals.sha256_hex(data), size=len(data),
                   blob_enc=seal(db, company_id, {"b64": __import__("base64").b64encode(data).decode("ascii")}).encode("ascii"),
                   uploaded_by=user.id)
    db.add(doc)
    db.flush()
    year = prop["fields"].get("tax_year")
    pr = Proposal(company_id=company_id, document_id=doc.id, kind=proposals.KIND_FORM101,
                  employee_id=emp.id, year=year, payload_enc=seal(db, company_id, prop), created_by=user.id)
    db.add(pr)
    audit(db, user.id, company_id, "upload_form101", "proposal", pr.id,
          f"source={extraction.source} errors={len(val.errors)}")
    db.commit()
    return {"id": pr.id, "status": pr.status, "extraction_source": extraction.source,
            "fields": prop["fields"], "validation": val.to_dict()}


@app.post("/companies/{company_id}/agreements")
async def upload_agreement(company_id: str, name: str = Form(..., max_length=80), file: UploadFile = File(...),
                           user: User = Depends(current_user), db: Session = Depends(get_db)):
    """העלאת הסכם שכר (קיבוצי, צו הרחבה, חוזה). נשמר מוצפן. אינו משנה חישוב: משמש לעיון ולעוזר החכם."""
    require_company(company_id, user, db, "write")
    data = await file.read(proposals.MAX_FILE_BYTES + 1)
    ext, err = proposals.check_upload(data)
    if err:
        raise HTTPException(400, err)
    blob = seal(db, company_id, {"b64": __import__("base64").b64encode(data).decode("ascii"), "name": name.strip()})
    doc = Document(company_id=company_id, kind="agreement", ext=ext, sha256=proposals.sha256_hex(data), size=len(data),
                   blob_enc=blob.encode("ascii"), uploaded_by=user.id)
    db.add(doc)
    db.flush()
    audit(db, user.id, company_id, "upload_agreement", "document", doc.id, f"size={len(data)}")
    db.commit()
    return {"id": doc.id, "name": name.strip(), "size": len(data)}


@app.get("/companies/{company_id}/agreements")
def list_agreements(company_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db, "read")
    rows = (db.query(Document).filter(Document.company_id == company_id, Document.kind == "agreement")
            .order_by(Document.created_at.desc()).limit(50).all())
    out = []
    for r in rows:
        meta = unseal(db, company_id, r.blob_enc.decode("ascii"))
        out.append({"id": r.id, "name": meta.get("name", ""), "ext": r.ext, "size": r.size,
                    "created_at": r.created_at.isoformat() if r.created_at else None})
    return out


# ---------------------------------------------------------------------------
# ניהול משתמשים, ייצוא ומחיקה של נתוני משרד, שמירת מידע (הגנת הפרטיות)
# ---------------------------------------------------------------------------
class RoleIn(BaseModel):
    role: str


class DeleteCompanyIn(BaseModel):
    confirm_name: str


def _owners_count(db, company_id):
    return db.query(Membership).filter(Membership.company_id == company_id, Membership.role == "owner").count()


@app.patch("/companies/{company_id}/members/{user_id}")
def change_member_role(company_id: str, user_id: str, body: RoleIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db, "admin")
    if body.role not in authpolicy.ROLES:
        raise HTTPException(422, "תפקיד לא תקין")
    m = db.query(Membership).filter(Membership.user_id == user_id, Membership.company_id == company_id).first()
    if not m:
        raise HTTPException(404, "המשתמשת לא נמצאה במשרד")
    if m.role == "owner" and body.role != "owner" and _owners_count(db, company_id) <= 1:
        raise HTTPException(409, "אי אפשר להוריד את הבעלים האחרונה של המשרד")
    m.role = body.role
    audit(db, user.id, company_id, "change_role", "user", user_id, f"role={body.role}")
    db.commit()
    return {"ok": True}


@app.get("/companies/{company_id}/export")
def export_company(company_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """ייצוא כל נתוני המשרד (עיון / מעבר למערכת אחרת / סיום התקשרות). בעלים בלבד. כולל נתונים אישיים: לשמור בזהירות."""
    require_company(company_id, user, db, "admin")
    comp = db.get(Company, company_id)
    out = {"exported_at": datetime.datetime.utcnow().isoformat() + "Z", "company": {"name": comp.name, "tax_id": comp.tax_id},
           "employees": [], "employee_years": [], "paystubs": [], "rules": [], "agreements": []}
    for e in db.query(Employee).filter(Employee.company_id == company_id).all():
        out["employees"].append({"id": e.id, **unseal(db, company_id, e.payload_enc)})
    for y in db.query(EmployeeYear).filter(EmployeeYear.company_id == company_id).all():
        out["employee_years"].append({"employee_id": y.employee_id, "year": y.year, **unseal(db, company_id, y.payload_enc)})
    for ps in db.query(PaystubV2).filter(PaystubV2.company_id == company_id).all():
        out["paystubs"].append(unseal(db, company_id, ps.payload_enc))
    for r in db.query(CompanyRule).filter(CompanyRule.company_id == company_id).all():
        out["rules"].append({"topic": r.topic, "version": r.version, "active": r.active, **unseal(db, company_id, r.payload_enc)})
    out["agreements"] = _agreements(db, company_id)
    audit(db, user.id, company_id, "export_company", "company", company_id, f"employees={len(out['employees'])}")
    db.commit()
    return Response(json.dumps(out, ensure_ascii=False, default=str).encode("utf-8"), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="company-export.json"'})


class RestoreIn(BaseModel):
    data: dict


@app.post("/companies/{company_id}/restore")
def restore_company(company_id: str, body: RestoreIn, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    """שחזור עובדים, נתוני טופס 101 והיסטוריית תלושים מקובץ הייצוא (GET /export) למשרד ריק. בעלים בלבד.
    המצטבר לא מיוצא: לפני חישוב החודש הבא יש להזין מצטבר ידנית או לחשב מחדש את החודשים מתחילת השנה."""
    require_company(company_id, user, db, "admin")
    if db.query(Employee).filter(Employee.company_id == company_id).first():
        raise HTTPException(409, "שחזור אפשרי רק למשרד ללא עובדים")
    emps = body.data.get("employees")
    if not isinstance(emps, list) or not emps:
        raise HTTPException(422, "קובץ הייצוא אינו מכיל עובדים")
    owner = db.query(Membership).filter(Membership.company_id == company_id, Membership.role == "owner").first()
    sub = db.get(Subscription, owner.user_id) if owner else None
    if sub:
        ok, why = plans.can_add_employee(sub.plan, len(emps) - 1)
        if not ok:
            raise HTTPException(402, why)
    for e in emps:
        if not isinstance(e, dict) or not secure.valid_israeli_id(str(e.get("id_number", ""))):
            raise HTTPException(422, "בקובץ יש עובד עם ת.ז לא תקינה: השחזור בוטל, לא נשמר דבר")
    idmap = {}
    for e in emps:
        old_id = e.get("id")
        payload = {k: v for k, v in e.items() if k != "id"}
        row = Employee(company_id=company_id, id_hash=emp_key(company_id, str(payload["id_number"])),
                       payload_enc=seal(db, company_id, payload))
        db.add(row)
        db.flush()
        idmap[old_id] = row.id
    years = 0
    for y in body.data.get("employee_years") or []:
        new_eid = idmap.get(y.get("employee_id"))
        if new_eid is None or not isinstance(y.get("year"), int):
            continue
        payload = {k: v for k, v in y.items() if k not in ("employee_id", "year")}
        db.add(EmployeeYear(company_id=company_id, employee_id=new_eid, year=y["year"],
                            payload_enc=seal(db, company_id, payload)))
        years += 1
    stubs = 0
    for s in body.data.get("paystubs") or []:
        if isinstance(s, dict) and s.get("emp_id_number") and isinstance(s.get("year"), int) \
                and isinstance(s.get("month"), int):
            db.add(PaystubV2(company_id=company_id, emp_key=emp_key(company_id, str(s["emp_id_number"])),
                             year=s["year"], month=s["month"], payload_enc=seal(db, company_id, s)))
            stubs += 1
    audit(db, user.id, company_id, "restore_company", "company", company_id,
          f"employees={len(idmap)} years={years} paystubs={stubs}")
    db.commit()
    return {"employees": len(idmap), "employee_years": years, "paystubs": stubs,
            "note": "המצטבר לא שוחזר: יש להזין מצטבר או לחשב מחדש לפני החודש הבא. כללי המשרד והסכמי השכר לא שוחזרו"}


@app.delete("/companies/{company_id}")
def delete_company(company_id: str, body: DeleteCompanyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """מחיקה מלאה ובלתי הפיכה של כל נתוני המשרד. בעלים בלבד, ורק עם הקלדת שם המשרד המדויק. יומן הפעולות נשמר."""
    require_company(company_id, user, db, "admin")
    comp = db.get(Company, company_id)
    if body.confirm_name.strip() != comp.name:
        raise HTTPException(422, "שם המשרד שהוקלד אינו תואם. לא נמחק דבר")
    for model in (EmployeeYear, Cumulative, PaystubV2, Paystub, Employee, Document, Proposal, CompanyRule, ParamOverride,
                  CompanyProfile, CompanyKey, Membership):
        db.query(model).filter(model.company_id == company_id).delete(synchronize_session=False)
    audit(db, user.id, company_id, "delete_company", "company", company_id)
    db.delete(comp)
    db.commit()
    return {"ok": True}


@app.post("/admin/purge-leads")
def purge_leads(request: Request, older_than_days: int = Query(365, ge=30, le=3650), db: Session = Depends(get_db)):
    """מחיקת לידים ישנים (צמצום מידע). כבוי עד שמוגדר ADMIN_TOKEN."""
    import hmac
    token = os.getenv("ADMIN_TOKEN", "")
    if not token:
        raise HTTPException(404, "לא נמצא")
    if not hmac.compare_digest(request.headers.get("X-Admin-Token", ""), token):
        raise HTTPException(403, "אין הרשאה")
    cutoff = datetime.datetime.utcnow() - datetime.timedelta(days=older_than_days)
    n = db.query(Lead).filter(Lead.created_at < cutoff).delete(synchronize_session=False)
    db.commit()
    return {"deleted": n}


class AssistantIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    history: List[dict] = Field(default_factory=list, max_length=20)


class _AssistantTools:
    """הכלים שהעוזר רשאי להפעיל. קריאה בלבד, חוץ מהצעת עדכון שלא נשמרת."""
    def __init__(self, db, company_id, client, model):
        self.db, self.cid, self.client, self.model = db, company_id, client, model

    def _emps(self):
        rows = self.db.query(Employee).filter(Employee.company_id == self.cid).limit(500).all()
        return [(e.id, unseal(self.db, self.cid, e.payload_enc)) for e in rows]

    def find_employees(self, query):
        q = (query or "").strip()
        return [{"id": i, "name": d["full_name"], "id_number_masked": "*****" + d["id_number"][-4:], "base_salary": d["base_salary"]}
                for i, d in self._emps() if q and q in d["full_name"]][:20]

    def employee_details(self, employee_id):
        emp, d = _emp_row(self.db, self.cid, employee_id)
        out = {k: d.get(k) for k in _EDITABLE_EMP}
        out.update({"id": emp.id, "id_number_masked": "*****" + d["id_number"][-4:]})
        return out

    def recent_paystubs(self):
        rows = (self.db.query(PaystubV2).filter(PaystubV2.company_id == self.cid)
                .order_by(PaystubV2.created_at.desc()).limit(15).all())
        out = []
        for r in rows:
            d = unseal(self.db, self.cid, r.payload_enc)
            out.append({"month": f"{d['month']:02d}/{d['year']}", "name": d.get("emp_name"), "gross": d["gross"],
                        "net": d["net"], "status": d["overall_status"]})
        return out

    def list_agreements(self):
        return _agreements(self.db, self.cid)

    def read_agreement(self, agreement_id, question):
        doc = self.db.query(Document).filter(Document.id == agreement_id, Document.company_id == self.cid,
                                             Document.kind == "agreement").first()
        if not doc:
            return {"error": "הסכם לא נמצא"}
        meta = unseal(self.db, self.cid, doc.blob_enc.decode("ascii"))
        if doc.ext != "pdf":
            return {"error": "קריאה אפשרית רק בקובץ PDF"}
        r = self.client.messages.create(model=self.model, max_tokens=900, messages=[{"role": "user", "content": [
            {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": meta["b64"]}},
            {"type": "text", "text": "ענה לפי המסמך בלבד. צטט את הסעיף. אם לא כתוב במסמך, כתוב שלא כתוב. שאלה: " + question[:500]}]}])
        return {"agreement": meta.get("name", ""), "answer": "".join(getattr(b, "text", "") for b in r.content)[:3000]}

    def propose_employee_update(self, employee_id, changes):
        emp, d = _emp_row(self.db, self.cid, employee_id)
        bad = sorted(set(changes) - _EDITABLE_EMP)
        if bad:
            return {"error": "שדות לא ניתנים לעדכון: " + ", ".join(bad)}
        try:
            EmployeeIn(**{**d, **changes})
        except ValidationError as e:
            return {"error": "; ".join(f"{er['loc'][0] if er['loc'] else ''}: {er['msg']}" for er in e.errors())}
        return {"ok": True, "employee_id": emp.id, "name": d["full_name"], "changes": changes,
                "note": "לא נשמר. ממתין לאישור המשתמשת."}


def _agreements(db, company_id):
    rows = db.query(Document).filter(Document.company_id == company_id, Document.kind == "agreement").limit(50).all()
    return [{"id": r.id, "name": unseal(db, company_id, r.blob_enc.decode("ascii")).get("name", "")} for r in rows]


@app.get("/assistant/status")
def assistant_status(user: User = Depends(current_user)):
    on = os.getenv("ALLOW_EXTERNAL_AI", "").lower() == "true" and bool(os.getenv("ANTHROPIC_API_KEY"))
    return {"enabled": on, "reason": None if on else "העוזר כבוי: נדרשים ALLOW_EXTERNAL_AI=true ומפתח ANTHROPIC_API_KEY בהגדרות השרת"}


@app.post("/companies/{company_id}/assistant")
def assistant_chat(company_id: str, body: AssistantIn, request: Request, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    require_company(company_id, user, db, "write")
    rate_limit(request, "assistant", 20)
    if os.getenv("ALLOW_EXTERNAL_AI", "").lower() != "true" or not os.getenv("ANTHROPIC_API_KEY"):
        raise HTTPException(503, "העוזר כבוי: נדרשים ALLOW_EXTERNAL_AI=true ומפתח ANTHROPIC_API_KEY בהגדרות השרת")
    client = _assistant_client()
    model = os.getenv("ASSISTANT_MODEL", "claude-sonnet-5-5")
    try:
        res = assistant.run(client, model, body.history, body.message, _AssistantTools(db, company_id, client, model))
    except Exception:
        raise HTTPException(502, "העוזר לא זמין כרגע. אפשר לנסות שוב.")
    audit(db, user.id, company_id, "assistant_chat", None, None, f"proposals={len(res['proposed_updates'])}")
    db.commit()
    return res


def _assistant_client():
    import anthropic
    return anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])


@app.get("/companies/{company_id}/proposals")
def list_proposals(company_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db)
    rows = db.query(Proposal).filter(Proposal.company_id == company_id).order_by(Proposal.created_at.desc()).all()
    audit(db, user.id, company_id, "list_proposals", "proposal", None, f"count={len(rows)}")
    db.commit()
    return [{"id": r.id, "kind": r.kind, "status": r.status, "year": r.year,
             "created_at": r.created_at.isoformat() if r.created_at else None,
             "usable": proposals.is_usable(r.status)} for r in rows]


@app.get("/companies/{company_id}/proposals/{proposal_id}")
def get_proposal(company_id: str, proposal_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db)
    pr, prop = _get_proposal(db, company_id, proposal_id)
    audit(db, user.id, company_id, "read_proposal", "proposal", pr.id)
    db.commit()
    return {"id": pr.id, "status": pr.status, "year": pr.year, "employee_id": pr.employee_id, **prop}


@app.put("/companies/{company_id}/proposals/{proposal_id}/fields")
def edit_proposal_fields(company_id: str, proposal_id: str, body: dict,
                         user: User = Depends(current_user), db: Session = Depends(get_db)):
    """חשב השכר מתקן/משלים שדות לפני אישור. עובר שוב סכמה ואימות; רק הצעה ממתינה."""
    require_company(company_id, user, db, "write")
    pr, prop = _get_proposal(db, company_id, proposal_id)
    if pr.status != proposals.PENDING:
        raise HTTPException(409, "אפשר לערוך רק הצעה שממתינה לאישור")
    merged = dict(prop["fields"]); merged.update(body or {})
    ctx = {}
    if pr.employee_id:
        _emp, ctx = _proposal_ctx(db, company_id, pr.employee_id)
    new_prop, val = proposals.build_proposal(pr.kind, merged, prop["extraction"]["source"],
                                             prop["extraction"]["notes"] + ["נערך על ידי חשב השכר"], ctx=ctx)
    pr.payload_enc = seal(db, company_id, new_prop)
    pr.year = new_prop["fields"].get("tax_year", pr.year)
    audit(db, user.id, company_id, "edit_proposal", "proposal", pr.id, "fields=" + ",".join(sorted((body or {}).keys())))
    db.commit()
    return {"id": pr.id, "status": pr.status, **new_prop}


class DecisionIn(BaseModel):
    action: str = Field(..., pattern="^(approve|reject)$")
    confirm: bool = False
    floor_ack: bool = False


@app.post("/companies/{company_id}/proposals/{proposal_id}/decision")
def decide_proposal(company_id: str, proposal_id: str, body: DecisionIn,
                    user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db, "write")
    pr, prop = _get_proposal(db, company_id, proposal_id)
    val = proposals.Validation(errors=dict(prop["validation"]["errors"]),
                               warnings=list(prop["validation"]["warnings"]),
                               checks=dict(prop["validation"]["checks"]),
                               floor_status=prop["validation"]["floor_status"])
    try:
        new_status = proposals.decide(pr.status, body.action, val, body.confirm, body.floor_ack)
    except proposals.TransitionError as e:
        raise HTTPException(409, str(e))
    pr.status = new_status
    pr.decided_by = user.id
    pr.decided_at = datetime.datetime.utcnow()
    if new_status == proposals.APPROVED and pr.kind == proposals.KIND_FORM101 and pr.employee_id:
        emp, _ctx = _proposal_ctx(db, company_id, pr.employee_id)
        year = prop["fields"]["tax_year"]
        payload = proposals.form101_to_employee_year(prop["fields"])
        row = db.query(EmployeeYear).filter(EmployeeYear.employee_id == emp.id, EmployeeYear.year == year).first()
        if row:
            row.payload_enc = seal(db, company_id, payload)
        else:
            db.add(EmployeeYear(company_id=company_id, employee_id=emp.id, year=year,
                                payload_enc=seal(db, company_id, payload)))
    audit(db, user.id, company_id, "proposal_" + body.action, "proposal", pr.id, f"status={new_status}")
    db.commit()
    return {"id": pr.id, "status": new_status}


COLUMN_MAP = {
    "emp_id_number": ["emp_id_number", "תעודת זהות", "ת.ז", "ת\"ז", "מספר עובד"],
    "emp_name": ["emp_name", "שם", "שם עובד", "שם העובד"],
    "base_salary": ["base_salary", "שכר יסוד", "שכר בסיס", "שכר"],
    "ot_hours_125": ["ot_hours_125", "שעות 125", "שעות נוספות 125"],
    "ot_hours_150": ["ot_hours_150", "שעות 150", "שעות נוספות 150"],
    "bonus": ["bonus", "בונוס"],
    "credit_points": ["credit_points", "נקודות זיכוי"],
    "year": ["year", "שנה"],
    "month": ["month", "חודש"],
    "tax_exempt": ["tax_exempt", "פטור ממס", "החזר הוצאות פטור"],
    "imputation": ["imputation", "זקיפה", "זקיפה ידנית"],
    "pension_base_override": ["pension_base_override", "בסיס פנסיה", "שכר מבוטח"],
    "pension_employee_rate": ["pension_employee_rate", "אחוז פנסיה עובד"],
    "study_fund_employee_rate": ["study_fund_employee_rate", "אחוז קרן השתלמות עובד"],
    "life_insurance": ["life_insurance", "ביטוח חיים"],
    "tax_mode": ["tax_mode", "שיטת מס"],
    "manual_income_tax": ["manual_income_tax", "מס הכנסה ידני"],
    # מצטבר מתחילת השנה עד החודש הקודם (למעבר באמצע שנה ממערכת אחרת). אופציונלי; בלעדיו נדרש שהחודש הקודם יחושב כאן
    "prev_cum_taxable": ["prev_cum_taxable", "מצטבר קודם: הכנסה חייבת"],
    "prev_cum_tax": ["prev_cum_tax", "מצטבר קודם: מס"],
    "prev_cum_deposits": ["prev_cum_deposits", "מצטבר קודם: הפקדות"],
    "prev_cum_life": ["prev_cum_life", "מצטבר קודם: ביטוח חיים"],
    "prev_cum_ni_base": ["prev_cum_ni_base", "מצטבר קודם: שכר לביטוח לאומי"],
}


def read_rows(filename: str, content: bytes) -> List[dict]:
    name = filename.lower()
    if name.endswith(".csv"):
        text_data = content.decode("utf-8-sig", errors="replace")
        return list(csv.DictReader(io.StringIO(text_data)))
    if name.endswith(".xlsx"):
        from openpyxl import load_workbook
        ws = load_workbook(io.BytesIO(content), read_only=True, data_only=True).active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        header = [str(h).strip() if h is not None else "" for h in rows[0]]
        return [dict(zip(header, r)) for r in rows[1:] if any(v is not None for v in r)]
    raise HTTPException(400, "יש להעלות קובץ .xlsx או .csv")


def pick(row: dict, key: str, default=None):
    for alias in COLUMN_MAP[key]:
        if alias in row and row[alias] not in (None, ""):
            return row[alias]
    return default


class ProfileIn(BaseModel):
    file_no: str = Field(..., pattern=r"^9\d{8}$")          # תיק ניכויים: 9 ספרות, מתחיל ב-9 (מפרט 126, שדה 1)
    agid: int = Field(0, ge=0, le=99)
    factory_no: Optional[str] = Field(None, pattern=r"^\d{1,5}$")
    legal_status: int = Field(..., ge=1, le=5)               # 1 חברה, 2 יחיד, 3 שותפות, 4 עמותה, 5 רשות
    tax_file_no: str = Field(..., pattern=r"^\d{1,9}$")
    name: str = Field(..., min_length=1, max_length=18)      # שם המעביד: 18 תווים ברשומה 10
    phone: str = Field(..., pattern=r"^\d{1,9}$")
    employer_tax: int = Field(..., ge=1, le=2)               # 1 פטור, 2 חייב במס מעסיקים


@app.get("/companies/{company_id}/profile")
def get_profile(company_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db, "read")
    row = db.get(CompanyProfile, company_id)
    return unseal(db, company_id, row.payload_enc) if row else {}


@app.put("/companies/{company_id}/profile")
def put_profile(company_id: str, body: ProfileIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db, "write")
    data = body.model_dump(mode="json")
    row = db.get(CompanyProfile, company_id)
    if row:
        old_pen = (unseal(db, company_id, row.payload_enc) or {}).get("pension")
        if old_pen:
            data["pension"] = old_pen                       # פרטי הפנסיה נשמרים בעדכון פרטי המעביד
        row.payload_enc = seal(db, company_id, data)
    else:
        db.add(CompanyProfile(company_id=company_id, payload_enc=seal(db, company_id, data)))
    audit(db, user.id, company_id, "update_company_profile", "company", company_id)
    db.commit()
    return data


class Report126In(BaseModel):
    year: int = Field(..., ge=2000, le=2100)
    hebrew_visual: bool                                      # המפרט לא מכריע: חובה לבחור
    encoding: str = Field(..., pattern="^(cp862|cp1255)$")   # המפרט מתיר ASCII NEW CODE או ASCII WINDOWS


def _report126(db: Session, company_id: str, body: Report126In):
    import report126_data
    row = db.get(CompanyProfile, company_id)
    if not row:
        raise HTTPException(422, "יש להגדיר קודם את פרטי החברה לדיווח")
    profile = unseal(db, company_id, row.payload_enc)
    emps, by_emp_id = [], {}
    for e in db.query(Employee).filter(Employee.company_id == company_id).all():
        d = unseal(db, company_id, e.payload_enc)
        emps.append(d)
        by_emp_id[e.id] = d["id_number"]
    f101 = {}
    for y in db.query(EmployeeYear).filter(EmployeeYear.company_id == company_id, EmployeeYear.year == body.year).all():
        if y.employee_id in by_emp_id:
            f101[by_emp_id[y.employee_id]] = unseal(db, company_id, y.payload_enc)
    stubs = [unseal(db, company_id, s.payload_enc) for s in
             db.query(PaystubV2).filter(PaystubV2.company_id == company_id, PaystubV2.year == body.year)
             .order_by(PaystubV2.created_at).all()]
    try:
        return report126_data.run(profile, body.year, emps, f101, stubs,
                                  hebrew_visual=body.hebrew_visual, encoding=body.encoding)
    except Exception as ex:                                  # שגיאת נתונים/מפרט: מציגים, לא קורסים
        raise HTTPException(422, f"לא ניתן לבנות את הקובץ: {ex}")


@app.post("/companies/{company_id}/reports/126/check")
def report126_check(company_id: str, body: Report126In, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db, "read")
    _, issues, records, ok = _report126(db, company_id, body)
    audit(db, user.id, company_id, "report126_check", "report", None, f"year={body.year} issues={len(issues)}")
    db.commit()
    return {"issues": issues, "records": records, "submittable": ok}


@app.post("/companies/{company_id}/reports/126/file")
def report126_file(company_id: str, body: Report126In, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db, "write")
    data, issues, records, ok = _report126(db, company_id, body)
    audit(db, user.id, company_id, "report126_download", "report", None,
          f"year={body.year} records={records} draft={not ok}")
    db.commit()
    name = f"126-{body.year}{'' if ok else '-DRAFT'}.txt"
    return Response(content=data, media_type="text/plain",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "X-Report-Draft": "false" if ok else "true"})


class Report106In(BaseModel):
    year: int = Field(..., ge=2000, le=2100)


def _report106(db: Session, company_id: str, body: Report106In):
    import form106
    row = db.get(CompanyProfile, company_id)
    profile = unseal(db, company_id, row.payload_enc) if row else {}
    emps = [unseal(db, company_id, e.payload_enc)
            for e in db.query(Employee).filter(Employee.company_id == company_id).all()]
    stubs = [unseal(db, company_id, s.payload_enc) for s in
             db.query(PaystubV2).filter(PaystubV2.company_id == company_id, PaystubV2.year == body.year)
             .order_by(PaystubV2.created_at).all()]
    try:
        return form106.run(profile, body.year, emps, stubs)
    except Exception as ex:
        raise HTTPException(422, f"לא ניתן להפיק את טופס 106: {ex}")


@app.post("/companies/{company_id}/reports/106/check")
def report106_check(company_id: str, body: Report106In, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db, "read")
    _, issues, n, ok = _report106(db, company_id, body)
    audit(db, user.id, company_id, "report106_check", "report", None, f"year={body.year} issues={len(issues)}")
    db.commit()
    return {"issues": issues, "records": n, "submittable": ok}


@app.post("/companies/{company_id}/reports/106/file")
def report106_file(company_id: str, body: Report106In, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """יוצר קובץ PDF בלבד. המערכת לא שולחת דבר לרשות המסים ולא לעובד."""
    require_company(company_id, user, db, "write")
    data, issues, n, ok = _report106(db, company_id, body)
    if not data:
        raise HTTPException(422, "אין תלושים לשנה הזו")
    audit(db, user.id, company_id, "report106_download", "report", None, f"year={body.year} employees={n} draft={not ok}")
    db.commit()
    name = f"106-{body.year}{'' if ok else '-DRAFT'}.pdf"
    return Response(content=data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "X-Report-Draft": "false" if ok else "true"})


class ReportPensionIn(BaseModel):
    year: int = Field(..., ge=2000, le=2100)
    month: int = Field(..., ge=1, le=12)
    env: str = Field("test", pattern="^(test|production)$")        # TEST כברירת מחדל: בדיקה מול המסלקה לפני ייצור
    value_date: Optional[datetime.date] = None                     # תאריך ערך ההפקדה: נקבע בידי חשבת השכר
    asmachta: Optional[str] = Field(None, max_length=50)           # אסמכתא של ההעברה בבנק


def _report_pension(db: Session, company_id: str, body: ReportPensionIn):
    import pension_data
    row = db.get(CompanyProfile, company_id)
    if not row:
        raise HTTPException(422, "יש להגדיר קודם את פרטי החברה (גיליון 'מעביד')")
    profile = unseal(db, company_id, row.payload_enc)
    emps, rows = [], []
    for e in db.query(Employee).filter(Employee.company_id == company_id).all():
        d = unseal(db, company_id, e.payload_enc)
        emps.append(d)
        for pr in d.get("pension_funds") or []:
            rows.append(pr)
    stubs = [unseal(db, company_id, s.payload_enc) for s in
             db.query(PaystubV2).filter(PaystubV2.company_id == company_id, PaystubV2.year == body.year,
                                        PaystubV2.month == body.month).order_by(PaystubV2.created_at).all()]
    try:
        return pension_data.run(profile, body.year, body.month, emps, rows, stubs, env=body.env,
                                value_date=body.value_date, asmachta=body.asmachta)
    except Exception as ex:
        raise HTTPException(422, f"לא ניתן להפיק את קובץ הפנסיה: {ex}")


@app.post("/companies/{company_id}/reports/pension/check")
def report_pension_check(company_id: str, body: ReportPensionIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db, "read")
    files, issues, ok = _report_pension(db, company_id, body)
    audit(db, user.id, company_id, "report_pension_check", "report", None, f"{body.year}-{body.month:02d} issues={len(issues)}")
    db.commit()
    return {"issues": issues, "records": sum(f["employees"] for f in files), "submittable": ok and bool(files),
            "files": [{"name": f["name"], "employees": f["employees"], "total": f["total"]} for f in files]}


@app.post("/companies/{company_id}/reports/pension/file")
def report_pension_file(company_id: str, body: ReportPensionIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """יוצר קובץ XML (או ZIP כשיש כמה גופים נמענים). לא שולח דבר לגוף המוסדי ולא למסלקה."""
    require_company(company_id, user, db, "write")
    files, issues, ok = _report_pension(db, company_id, body)
    if not files:
        raise HTTPException(422, "אין נתונים להפקה: בדקי את גיליון 'פנסיה' ואת התלושים של החודש")
    audit(db, user.id, company_id, "report_pension_download", "report", None,
          f"{body.year}-{body.month:02d} files={len(files)} draft={not ok}")
    db.commit()
    hdr = {"X-Report-Draft": "false" if ok else "true"}
    if len(files) == 1:
        hdr["Content-Disposition"] = f'attachment; filename="{files[0]["name"]}"'
        return Response(content=files[0]["xml"].encode("utf-8"), media_type="application/xml", headers=hdr)
    import io, zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in files:
            z.writestr(f["name"], f["xml"].encode("utf-8"))
    hdr["Content-Disposition"] = f'attachment; filename="pension-{body.year}{body.month:02d}.zip"'
    return Response(content=buf.getvalue(), media_type="application/zip", headers=hdr)


class AccountingExportIn(BaseModel):
    year: int = Field(..., ge=2000, le=2100)
    month: int = Field(..., ge=1, le=12)
    software: str = Field("", max_length=60)            # שם תוכנת הנהלת החשבונות (נכנס לקובץ ולשמו)
    template: str = Field("xlsx", pattern="^(xlsx|csv_utf8|csv_1255)$")
    per_employee: bool = False
    accounts: Dict[str, str] = Field(default_factory=dict)   # מפתח שורה -> מספר חשבון


def _export_rows(db, company_id, body):
    stubs = [unseal(db, company_id, s.payload_enc) for s in
             db.query(PaystubV2).filter(PaystubV2.company_id == company_id, PaystubV2.year == body.year,
                                        PaystubV2.month == body.month).order_by(PaystubV2.created_at).all()]
    latest = {}
    for st in stubs:                       # התלוש האחרון לכל עובד בחודש
        latest[st.get("emp_id_number")] = st
    accounts = {k: v.strip()[:30] for k, v in body.accounts.items() if k in accounting_export.LABEL}
    rows, issues = accounting_export.build_rows(list(latest.values()), accounts, body.per_employee)
    return rows, issues, len(latest)


@app.post("/companies/{company_id}/reports/accounting/check")
def accounting_check(company_id: str, body: AccountingExportIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require_company(company_id, user, db, "read")
    rows, issues, n = _export_rows(db, company_id, body)
    audit(db, user.id, company_id, "accounting_check", "report", None, f"{body.year}-{body.month:02d} stubs={n}")
    db.commit()
    return {"stubs": n, "rows": len(rows), "issues": issues,
            "debit": float(sum(r["debit"] for r in rows)), "credit": float(sum(r["credit"] for r in rows)),
            "ready": bool(rows) and not any(i["level"] == "block" for i in issues),
            "lines": [{"key": k, "label": t} for k, t, side in accounting_export.LINES if side != "x"]}


@app.post("/companies/{company_id}/reports/accounting/file")
def accounting_file(company_id: str, body: AccountingExportIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """קובץ פקודת יומן להנהלת חשבונות. לא נשלח לשום מקום; חשבת השכר מעלה אותו לתוכנה בעצמה."""
    require_company(company_id, user, db, "write")
    rows, issues, n = _export_rows(db, company_id, body)
    if not rows:
        raise HTTPException(422, "אין תלושים תקינים לחודש הזה (תלושים עם סעיף ידני לא נכללים)")
    name = db.query(Company).filter(Company.id == company_id).first()
    data, fname, mime = accounting_export.build_file(rows, body.template, body.software, body.year, body.month,
                                                      getattr(name, "name", "") or "")
    audit(db, user.id, company_id, "accounting_download", "report", None,
          f"{body.year}-{body.month:02d} rows={len(rows)} tpl={body.template}")
    db.commit()
    return Response(content=data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{fname}"'})


class MonthlyPackageIn(BaseModel):
    year: int = Field(..., ge=2000, le=2100)
    month: int = Field(..., ge=1, le=12)
    employee_ids: List[str] = Field(..., min_length=1, max_length=500)   # רק עובדים שחשבת השכר אישרה
    template: Optional[str] = Field(None, pattern="^[a-z0-9_]{1,40}$")
    employer_address: Optional[str] = None
    env: str = Field("test", pattern="^(test|production)$")
    value_date: Optional[datetime.date] = None
    asmachta: Optional[str] = Field(None, max_length=50)


@app.post("/companies/{company_id}/reports/monthly-package")
def monthly_package(company_id: str, body: MonthlyPackageIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """חבילה חודשית אחת אחרי אישור: תלושים, קובץ פנסיה, סיכום העברות ותשלומים לרשויות, והסבר. לא שולח ולא משלם דבר."""
    require_company(company_id, user, db, "write")
    import io, zipfile, monthly_package
    zbuf = io.BytesIO()
    drafts, skipped, stubs = [], [], []
    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as z:
        for i, eid in enumerate(body.employee_ids, 1):
            try:
                emp, d = get_employee(db, company_id, eid)
                pin = PayslipIn(year=body.year, month=body.month, employer_address=body.employer_address,
                                approve=True, template=body.template)
                resp = payslip_pdf(company_id, eid, pin, user, db)
            except HTTPException as e:
                skipped.append(f"עובד {i}: {e.detail}")
                continue
            if resp.headers.get("X-Payslip-Draft") == "true":
                drafts.append(d["full_name"])
            z.writestr(f"payslips/{i:03d}-{body.year}-{body.month:02d}.pdf", resp.body)
            key = emp_key(company_id, d["id_number"])
            row = (db.query(PaystubV2).filter(PaystubV2.company_id == company_id, PaystubV2.emp_key == key,
                                              PaystubV2.year == body.year, PaystubV2.month == body.month)
                   .order_by(PaystubV2.created_at.desc()).first())
            if row:
                stubs.append(unseal(db, company_id, row.payload_enc))
        if not stubs:
            raise HTTPException(422, "אין תלושים מאושרים להפקה בחודש הזה. " + "; ".join(skipped))
        xlsx, info = monthly_package.build_workbook(body.year, body.month, stubs)
        z.writestr("summary.xlsx", xlsx)
        try:
            files, issues, ok = _report_pension(db, company_id, ReportPensionIn(year=body.year, month=body.month, env=body.env,
                                                                               value_date=body.value_date, asmachta=body.asmachta))
            for f in files:
                z.writestr("pension/" + f["name"], f["xml"].encode("utf-8"))
            pen = (f"{len(files)} קבצים" + ("" if ok else " (טיוטה: חסרים שדות חובה, ראו בדיקה במסך הדיווחים)")) if files else "לא הופק (אין נתוני פנסיה)"
        except HTTPException as e:
            pen = "לא הופק: " + str(e.detail)
        z.writestr("README.txt", monthly_package.build_readme(body.year, body.month, info, drafts, pen, skipped).encode("utf-8"))
    audit(db, user.id, company_id, "monthly_package", "report", None,
          f"{body.month:02d}/{body.year} employees={info['employees']} drafts={len(drafts)} skipped={len(skipped)}")
    db.commit()
    return Response(content=zbuf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="package-{body.year}-{body.month:02d}.zip"',
                             "X-Package-Drafts": str(len(drafts)), "X-Package-Skipped": str(len(skipped))})


@app.get("/companies/{company_id}/payments-summary")
def payments_summary_view(company_id: str, year: int = Query(..., ge=2000, le=2100),
                          user: User = Depends(current_user), db: Session = Depends(get_db)):
    """סיכום העברות לתשלום לפי חודש מהתלושים השמורים. המערכת לא משלמת: החשב מעביר בעצמו."""
    require_company(company_id, user, db, "read")
    import payments_summary
    stubs = [unseal(db, company_id, s.payload_enc) for s in
             db.query(PaystubV2).filter(PaystubV2.company_id == company_id, PaystubV2.year == year)
             .order_by(PaystubV2.created_at).all()]
    audit(db, user.id, company_id, "payments_summary", "report", None, f"year={year}")
    db.commit()
    return {"year": year, "months": payments_summary.summarize(year, stubs)}


class MasavIn(BaseModel):
    year: int = Field(..., ge=2020, le=2100)
    month: int = Field(..., ge=1, le=12)
    institution_code: str = Field(..., pattern=r"^\d{1,8}$")   # קוד מוסד שהוקצה ע"י מס"ב
    sending_code: str = Field(..., pattern=r"^\d{1,5}$")       # מוסד שולח, מס"ב
    pay_date: datetime.date
    institution_name: str = Field(..., min_length=1, max_length=30)


@app.post("/companies/{company_id}/intake")
async def intake_file(company_id: str, file: UploadFile = File(...),
                      user: User = Depends(current_user), db: Session = Depends(get_db)):
    """תיבת העלאה אחת: מזהה את סוג הקובץ ומחזיר לאן להמשיך. לא שומר, לא מחשב ולא שולח לספק חיצוני."""
    require_company(company_id, user, db, "write")
    data = await file.read(proposals.MAX_FILE_BYTES + 1)
    if len(data) > proposals.MAX_FILE_BYTES:
        raise HTTPException(400, "הקובץ גדול מדי")
    c = intake.classify(data, file.filename or "")
    nxt = {"form101": "POST /companies/{id}/proposals/form101 (נדרש employee_id; קריאה אוטומטית רק עם ALLOW_EXTERNAL_AI, אחרת הזנה ידנית)",
           "attendance": "POST /companies/{id}/parse-hours-pdf (תצוגה מקדימה עם אימות מול שורת הסיכום)",
           "image": "נא לבחור את סוג המסמך ידנית",
           "unknown": "נא לבחור את סוג המסמך ידנית"}
    out = {"kind": c["kind"], "reason": c["reason"], "next": nxt.get(c["kind"])}
    if c["kind"] == "excel":
        x = intake.inspect_excel(data)
        out.update(kind=x["kind"], reason=x["reason"], sheets=x["sheets"], headers=x["headers"])
        out["next"] = {"employees_workbook": "POST /companies/{id}/employees/upload-excel (חוברת הקמת עובדים)",
                       "attendance_candidate": "POST /companies/{id}/parse-hours-excel (תצוגה מקדימה עם אימות מול שורת הסיכום; אם הכותרות לא מוכרות: מיפוי עמודות ידני)",
                       "unknown": "נא לבחור את סוג המסמך ידנית"}.get(x["kind"])
    audit(db, user.id, company_id, "intake", "file", None, f"kind={out['kind']}")
    db.commit()
    return out


@app.post("/companies/{company_id}/masav")
def masav_file(company_id: str, body: MasavIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """קובץ זיכוי שכר במבנה מס"ב מהתלושים השמורים של החודש. המערכת לא משדרת: החשב מעלה את הקובץ בעצמו."""
    require_company(company_id, user, db, "read")
    import base64
    stubs = [unseal(db, company_id, s.payload_enc) for s in
             db.query(PaystubV2).filter(PaystubV2.company_id == company_id, PaystubV2.year == body.year,
                                        PaystubV2.month == body.month).order_by(PaystubV2.created_at).all()]
    if not stubs:
        raise HTTPException(404, "אין תלושים שמורים לחודש הזה")
    emps = {e.id_hash: unseal(db, company_id, e.payload_enc) for e in
            db.query(Employee).filter(Employee.company_id == company_id).all()}
    pays, missing = [], []
    for i, st in enumerate(stubs, 1):
        e = emps.get(emp_key(company_id, st["emp_id_number"]))
        if st.get("net") is None or Decimal(str(st["net"])) <= 0:
            missing.append(f"{st.get('emp_name')}: אין נטו חיובי לתשלום")
            continue
        if not e or not (e.get("bank_code") and e.get("bank_branch") and e.get("bank_account_no")):
            missing.append(f"{st.get('emp_name')}: חסרים בנק/סניף/חשבון בכרטיס העובד")
            continue
        pays.append({"bank": e["bank_code"], "branch": e["bank_branch"], "account": e["bank_account_no"],
                     "id_number": st["emp_id_number"], "name": st["emp_name"], "amount": str(st["net"]), "ref": i})
    if missing:
        raise HTTPException(422, "לא ניתן לייצר קובץ: " + "; ".join(missing))
    try:
        data, summary = masav.build(pays, body.institution_code, body.sending_code, body.institution_name, body.pay_date)
    except ValueError as e:
        raise HTTPException(422, str(e))
    problems = masav.verify(data)
    if problems:
        raise HTTPException(500, "בדיקת האיזון העצמית נכשלה: " + "; ".join(problems))
    audit(db, user.id, company_id, "masav_file", "report", None, f"{body.month:02d}/{body.year} count={summary['count']}")
    db.commit()
    return {"filename": f"masav-{body.year}-{body.month:02d}.txt", "file_b64": base64.b64encode(data).decode("ascii"),
            "count": summary["count"], "total": float(summary["total"]), "encoding": summary["encoding"],
            "status": summary["status"], "notes": summary["notes"]}


class Form102TaxIn(BaseModel):
    year: int = Field(..., ge=2020, le=2100)
    month: int = Field(..., ge=1, le=12)
    represent_number: str
    taxpayer_number: str
    register_number: str
    payment_method: int = 9
    payment_date: Optional[str] = None
    non_employment: bool = False


@app.post("/companies/{company_id}/form102-tax")
def form102_tax_data(company_id: str, body: Form102TaxIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """נתוני דיווח 102 למס הכנסה (סוג ניכוי 00) לפי מפרט ה-API של רשות המסים. המערכת לא משדרת: החשב בודק ומשדר בעצמו."""
    require_company(company_id, user, db, "read")
    import form102_tax
    stubs = [unseal(db, company_id, s.payload_enc) for s in
             db.query(PaystubV2).filter(PaystubV2.company_id == company_id, PaystubV2.year == body.year,
                                        PaystubV2.month == body.month).order_by(PaystubV2.created_at).all()]
    try:
        out = form102_tax.build(body.year, body.month, stubs, body.represent_number, body.taxpayer_number,
                                body.register_number, body.payment_method, body.payment_date, body.non_employment)
    except ValueError as e:
        raise HTTPException(422, str(e))
    audit(db, user.id, company_id, "form102_tax", "report", None, f"{body.month:02d}/{body.year} status={out['status']}")
    db.commit()
    return out


def _plain(o):
    if isinstance(o, Decimal):
        return float(o)
    if isinstance(o, dict):
        return {k: _plain(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_plain(v) for v in o]
    return o


@app.get("/companies/{company_id}/reports/employer-cost")
def employer_cost_report(company_id: str, year: int = Query(..., ge=2020, le=2100),
                         user: User = Depends(current_user), db: Session = Depends(get_db)):
    """דוח עלות מעביד לפי עובד וחודש מהתלושים השמורים (דוח ניהולי פנימי, לא דוח רשמי)."""
    require_company(company_id, user, db, "read")
    stubs = [unseal(db, company_id, s.payload_enc) for s in
             db.query(PaystubV2).filter(PaystubV2.company_id == company_id, PaystubV2.year == year)
             .order_by(PaystubV2.created_at).all()]
    audit(db, user.id, company_id, "employer_cost", "report", None, f"year={year}")
    db.commit()
    return _plain(cost_report.employer_cost(year, stubs))


@app.get("/companies/{company_id}/month-status")
def month_status(company_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """מצב החודש האחרון שחושב: כמה עובדים וכמה תלושים חושבו, ומי חסר. בלי ת.ז ובלי סכומים."""
    require_company(company_id, user, db)
    emps = db.query(Employee).filter(Employee.company_id == company_id).all()
    out = {"employees": len(emps), "latest": None, "next": None}
    last = db.query(PaystubV2).filter(PaystubV2.company_id == company_id, PaystubV2.year.isnot(None), PaystubV2.month.isnot(None)) \
             .order_by(PaystubV2.year.desc(), PaystubV2.month.desc()).first()
    if last:
        done = {r.emp_key for r in db.query(PaystubV2).filter(PaystubV2.company_id == company_id, PaystubV2.year == last.year,
                                                              PaystubV2.month == last.month).all()}
        missing = sorted(unseal(db, company_id, e.payload_enc)["full_name"] for e in emps if e.id_hash not in done)
        out["latest"] = {"year": last.year, "month": last.month, "calculated": len(emps) - len(missing), "missing": missing}
        out["next"] = {"year": last.year + 1, "month": 1} if last.month == 12 else {"year": last.year, "month": last.month + 1}
        import monthly_package, payments_summary
        out["deadlines"] = [
            {"label": "תשלום שכר לעובדים", "date": monthly_package.wage_deadline(last.year, last.month), "source": "חוק הגנת השכר"},
            {"label": "דיווח ותשלום ביטוח לאומי (102)", "date": payments_summary.btl_deadline(last.year, last.month), "source": "אתר ביטוח לאומי"},
            {"label": "מס הכנסה, פנסיה והשתלמות", "date": None, "source": "נדרש טיפול ידני (אין מקור ראשוני)"}]
    else:
        t = datetime.date.today()
        out["next"] = {"year": t.year, "month": t.month}
    audit(db, user.id, company_id, "month_status", "report", None, f"employees={len(emps)}")
    db.commit()
    return out


@app.get("/companies/{company_id}/month-sheet")
def month_sheet(company_id: str, year: Optional[int] = None, month: Optional[int] = None,
                user: User = Depends(current_user), db: Session = Depends(get_db)):
    """קובץ 'חודש חדש מוכן': שורה לכל עובד רשום. ברירת מחדל: החודש שאחרי התלוש האחרון שחושב (או החודש הנוכחי)."""
    require_company(company_id, user, db)
    if year is None or month is None:
        last = db.query(PaystubV2).filter(PaystubV2.company_id == company_id, PaystubV2.year.isnot(None)) \
                 .order_by(PaystubV2.year.desc(), PaystubV2.month.desc()).first()
        if last and last.year and last.month:
            year, month = (last.year + 1, 1) if last.month == 12 else (last.year, last.month + 1)
        else:
            t = datetime.date.today()
            year, month = t.year, t.month
    if not (2000 <= year <= 2100 and 1 <= month <= 12):
        raise HTTPException(400, "שנה או חודש לא תקינים")
    rows = db.query(Employee).filter(Employee.company_id == company_id).all()
    emps = sorted(((d["id_number"], d["full_name"]) for d in (unseal(db, company_id, e.payload_enc) for e in rows)),
                  key=lambda x: x[1])
    if not emps:
        raise HTTPException(404, "אין עובדים רשומים. יש להקים עובדים קודם")
    import upload_template
    audit(db, user.id, company_id, "month_sheet", "file", None, f"{month:02d}/{year} employees={len(emps)}")
    db.commit()
    return Response(content=upload_template.build_month_sheet(emps, year, month),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="month-{year}-{month:02d}.xlsx"'})


@app.get("/upload-template")
def upload_template_file():
    """תבנית אקסל ריקה להעלאה. בלי נתונים של משתמשים, ולכן פתוחה לכולם."""
    import upload_template
    return Response(content=upload_template.build_template(),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="payroll-template.xlsx"'})


@app.post("/companies/{company_id}/upload-excel")
async def upload_excel(
    company_id: str,
    file: UploadFile = File(...),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    require_company(company_id, user, db, "write")
    content = await file.read(5 * 1024 * 1024 + 1)      # קריאה חסומה: לא טוענים לזיכרון קובץ ענק
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(400, "הקובץ גדול מדי (מעל 5MB)")
    rows = read_rows(file.filename or "", content)
    if len(rows) > 2000:
        raise HTTPException(400, "יותר מדי שורות (מעל 2000)")

    results, errors = [], []
    for i, row in enumerate(rows, start=2):
        try:
            _req_mode, _req_points, _req_pension = upload_rules.required_for_row(row)
            p = PaystubIn(
                emp_id_number=str(pick(row, "emp_id_number", "")),
                emp_name=str(pick(row, "emp_name", "")),
                base_salary=float(pick(row, "base_salary", 0)),
                ot_hours_125=float(pick(row, "ot_hours_125", 0)),
                ot_hours_150=float(pick(row, "ot_hours_150", 0)),
                bonus=float(pick(row, "bonus", 0)),
                credit_points=_req_points,
                year=int(pick(row, "year", 0)),
                month=int(pick(row, "month", 0)),
                tax_exempt=float(pick(row, "tax_exempt", 0)),
                imputation=float(pick(row, "imputation", 0)),
                pension_base_override=(float(pick(row, "pension_base_override")) if pick(row, "pension_base_override") is not None else None),
                pension_employee_rate=_req_pension,
                study_fund_employee_rate=float(pick(row, "study_fund_employee_rate", 0)),
                life_insurance=float(pick(row, "life_insurance", 0)),
                tax_mode=_req_mode,
                manual_income_tax=(float(pick(row, "manual_income_tax"))
                                   if pick(row, "manual_income_tax") is not None else None),
            )
            if not p.emp_id_number or not p.emp_name:
                raise ValueError("חסרים ת.ז או שם")
            res = compute(p, db, company_id)
            save_stub(db, company_id, res)
            results.append(public_res(res))
        except Exception as e:
            errors.append({"row": i, "error": str(e), **_row_who(row)})
    audit(db, user.id, company_id, "upload_excel", "file", None,
          f"rows={len(rows)} ok={len(results)} errors={len(errors)}")
    db.commit()
    return {"processed": len(results), "errors": errors, "paystubs": results}


COLUMN_MAP["other_deductions"] = ["other_deductions", "ניכויים אחרים", "ניכוי אחר"]
COLUMN_MAP["worked"] = ["worked", "ימי עבודה בחודש", "עבודה בחודש"]
COLUMN_MAP["vacation"] = ["vacation", "חופשה (ניצול/יתרה)", "חופשה"]
COLUMN_MAP["sick"] = ["sick", "מחלה (ניצול/יתרה)", "מחלה"]
COLUMN_MAP["payment"] = ["payment", "אופן תשלום"]
COLUMN_MAP["regular_hour_value"] = ["regular_hour_value", "ערך שעת עבודה רגילה", "ערך שעה"]


def _row_who(row) -> dict:
    """שם ות.ז של העובד מתוך שורת אקסל, כדי שהודעת שגיאה תציג את העובד ולא רק מספר שורה."""
    out = {}
    for key, aliases in (("name", ("שם עובד", "שם מלא", "emp_name", "full_name")),
                         ("id", ("תעודת זהות", "ת.ז", "id_number", "emp_id_number"))):
        for a in aliases:
            v = row.get(a) if hasattr(row, "get") else None
            if v not in (None, ""):
                out[key] = str(v).strip()
                break
    return out


def _card_row_who(db, company_id, row) -> dict:
    """כמו _row_who, ואם בשורה אין שם: השם מכרטיס העובד (לפי ת.ז)."""
    who = _row_who(row)
    if "name" not in who and who.get("id"):
        try:
            emp = db.query(Employee).filter(Employee.company_id == company_id,
                                            Employee.id_hash == emp_key(company_id, who["id"])).first()
            if emp:
                name = unseal(db, company_id, emp.payload_enc).get("full_name")
                if name:
                    who["name"] = name
        except Exception:
            pass
    return who


def _card_error_ctx(db, company_id, row) -> dict:
    """הקשר לטיפול ידני בשורה שלא חושבה: מזהה עובד ונתוני החודש מהשורה, כדי שאפשר יהיה לחשב מחדש בלי להעלות שוב."""
    who = _card_row_who(db, company_id, row)
    try:
        id_number = str(pick(row, "emp_id_number", "")).strip() or who.get("id", "")
        emp = db.query(Employee).filter(Employee.company_id == company_id,
                                        Employee.id_hash == emp_key(company_id, id_number)).first() if id_number else None
        if emp is not None:
            def num(key):
                v = pick(row, key)
                return float(v) if v not in (None, "") else None
            calc = {"year": int(pick(row, "year", 0)), "month": int(pick(row, "month", 0)),
                    "ot_hours_125": num("ot_hours_125") or 0, "ot_hours_150": num("ot_hours_150") or 0,
                    "bonus": num("bonus") or 0, "tax_exempt": num("tax_exempt") or 0,
                    "other_deductions": num("other_deductions") or 0}
            base = num("base_salary")
            if base:
                calc["base_salary"] = base
            who["employee_id"] = emp.id
            who["calc"] = calc
            yr = db.query(EmployeeYear).filter(EmployeeYear.employee_id == emp.id, EmployeeYear.year == calc["year"]).first()
            if yr:
                yd = unseal(db, company_id, yr.payload_enc)
                who["family"] = {k: yd.get(k) for k in ("marital", "custody_birth_years", "noncustody_birth_years", "family_flags",
                                                         "worker_type", "months_in_israel", "origin_country")}
                who["family"]["year"] = calc["year"]
            try:
                _e, _d = get_employee(db, company_id, emp.id)
                who["missing"] = [{"key": k, "label": l} for k, l in card.missing_inputs(
                    _d.get("gender"), _d.get("is_resident", True), (yd if yr else None))]
            except Exception:
                pass
    except Exception:
        pass
    return who


def _txt(v):
    return None if v is None or str(v).strip() == "" else str(v).strip()


@app.post("/companies/{company_id}/upload-excel-card")
async def upload_excel_card(
    company_id: str,
    file: UploadFile = File(...),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """
    העלאת Excel לפי כרטיס העובד: בקובץ רק ת.ז, שנה, חודש ונתונים משתנים (שעות 125/150, בונוס, פטור ממס, ניכויים אחרים,
    ואופציונלית שכר יסוד לחודש). נקודות זיכוי ושיטת המס נגזרות מטופס 101 של העובד, והפנסיה וההפרשות מכרטיס העובד.
    העובד חייב להיות קיים עם אותה ת.ז. כל שורה עוברת בדיוק את אותו חישוב של /employees/{id}/calculate.
    """
    require_company(company_id, user, db, "write")
    content = await file.read(5 * 1024 * 1024 + 1)
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(400, "הקובץ גדול מדי (מעל 5MB)")
    rows = read_rows(file.filename or "", content)
    if len(rows) > 2000:
        raise HTTPException(400, "יותר מדי שורות (מעל 2000)")

    results, errors = [], []

    def _ym(item):                      # מצטבר דורש סדר כרונולוגי: ממיינים לפי שנה וחודש (שורות לא תקינות נשארות בסוף)
        try:
            return (int(pick(item[1], "year", 0)), int(pick(item[1], "month", 0)))
        except (TypeError, ValueError):
            return (9999, 99)
    for i, row in sorted(enumerate(rows, start=2), key=_ym):
        try:
            id_number = str(pick(row, "emp_id_number", "")).strip()
            if not id_number:
                raise ValueError("חסרה תעודת זהות")
            emp = db.query(Employee).filter(Employee.company_id == company_id,
                                            Employee.id_hash == emp_key(company_id, id_number)).first()
            if not emp:
                raise ValueError("עובד עם ת.ז הזו לא קיים במשרד. יש להוסיף אותו קודם")
            base = pick(row, "base_salary")
            body = CalcFromCardIn(
                year=int(pick(row, "year", 0)), month=int(pick(row, "month", 0)),
                ot_hours_125=float(pick(row, "ot_hours_125", 0)),
                ot_hours_150=float(pick(row, "ot_hours_150", 0)),
                bonus=float(pick(row, "bonus", 0)),
                tax_exempt=float(pick(row, "tax_exempt", 0)),
                imputation=float(pick(row, "imputation", 0)),
                pension_base_override=(float(pick(row, "pension_base_override")) if pick(row, "pension_base_override") is not None else None),
                other_deductions=float(pick(row, "other_deductions", 0)),
                base_salary=float(base) if base is not None else None,
                worked=_txt(pick(row, "worked")), vacation=_txt(pick(row, "vacation")),
                sick=_txt(pick(row, "sick")), payment=_txt(pick(row, "payment")),
                regular_hour_value=float(pick(row, "regular_hour_value")) if pick(row, "regular_hour_value") is not None else None,
                **{k: float(pick(row, k)) for k in ("prev_cum_taxable", "prev_cum_tax", "prev_cum_deposits",
                                                    "prev_cum_life", "prev_cum_ni_base") if pick(row, k) is not None})
            out = calculate_from_card(company_id, emp.id, body, user, db)
            results.append(out)
        except HTTPException as e:
            db.rollback()
            errors.append({"row": i, "error": str(e.detail), **_card_error_ctx(db, company_id, row)})
        except Exception as e:
            db.rollback()
            errors.append({"row": i, "error": str(e), **_card_error_ctx(db, company_id, row)})
    audit(db, user.id, company_id, "upload_excel_card", "file", None,
          f"rows={len(rows)} ok={len(results)} errors={len(errors)}")
    db.commit()
    return {"processed": len(results), "errors": errors, "paystubs": results}


@app.post("/companies/{company_id}/intake/classify")
async def intake_classify(company_id: str, file: UploadFile = File(...),
                          user: User = Depends(current_user), db: Session = Depends(get_db)):
    """תיבת העלאה אחת: מזהה אם הקובץ הוא טופס 101, דוח נוכחות או אקסל. זיהוי בלבד: לא קורא נתונים ולא שומר דבר."""
    require_company(company_id, user, db, "write")
    content = await file.read(10 * 1024 * 1024 + 1)
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(400, "הקובץ גדול מדי (מעל 10MB)")
    r = intake.classify(content, file.filename or "")
    audit(db, user.id, company_id, "intake_classify", "file", None, f"kind={r['kind']}")
    db.commit()
    return {"filename": file.filename, **r}


@app.post("/companies/{company_id}/parse-hours-excel")
async def parse_hours_excel(
    company_id: str,
    file: UploadFile = File(...),
    mapping: Optional[str] = Form(None),
    sheet: Optional[str] = Form(None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """
    קריאת דוח נוכחות באקסל לתצוגה מקדימה בלבד: אינה מחשבת שכר ואינה שומרת דבר.
    כותרות מוכרות מזוהות לבד; אחרת החשבת שולחת mapping (JSON: {"date":"A","entry":"B","exit":"C","total":"D"}). לא מנחשים.
    """
    require_company(company_id, user, db, "write")
    content = await file.read(5 * 1024 * 1024 + 1)
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(400, "הקובץ גדול מדי (מעל 5MB)")
    if not (file.filename or "").lower().endswith((".xlsx", ".xlsm")):
        raise HTTPException(400, "יש להעלות קובץ אקסל (xlsx)")
    mp = None
    if mapping:
        try:
            mp = json.loads(mapping)
            if not isinstance(mp, dict):
                raise ValueError
        except ValueError:
            raise HTTPException(400, "המיפוי חייב להיות JSON של שדה: כותרת או אות עמודה")
    try:
        result = attendance_excel.parse_workbook(content, mp, sheet)
    except ValueError as e:
        raise HTTPException(400, str(e))
    for e in result["employees"]:
        emp = None
        if e.get("id") and secure.valid_israeli_id(str(e["id"])):
            emp = db.query(Employee).filter(Employee.company_id == company_id,
                                            Employee.id_hash == emp_key(company_id, str(e["id"]).zfill(9))).first()
        e["employee_found"] = bool(emp)
        e["employee_id"] = emp.id if emp else None
    audit(db, user.id, company_id, "parse_hours_excel", "file", None, f"employees={len(result['employees'])}")
    db.commit()
    return result


@app.post("/companies/{company_id}/parse-hours-pdf")
async def parse_hours_pdf(
    company_id: str,
    file: UploadFile = File(...),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    """
    קריאת דוח שעות (כרטיס עובד, PDF) לתצוגה מקדימה בלבד: אינה מחשבת שכר ואינה שומרת דבר.
    מחזירה ימים, שעות לפי עמודות, סיכום, ואימות מול שורת הסיכום של הדוח. אזהרות = דברים שלא נקלטו ודורשים בדיקה.
    """
    require_company(company_id, user, db, "write")
    content = await file.read(5 * 1024 * 1024 + 1)
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(400, "הקובץ גדול מדי (מעל 5MB)")
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(400, "יש להעלות קובץ PDF")
    try:
        result = attendance_pdf.parse_pdf(content)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception:
        raise HTTPException(400, "לא ניתן לקרוא את ה-PDF")
    emp = None
    if result.get("id_number"):
        emp = db.query(Employee).filter(Employee.company_id == company_id,
                                        Employee.id_hash == emp_key(company_id, result["id_number"])).first()
    result["employee_found"] = bool(emp)
    result["employee_id"] = emp.id if emp else None
    result["id_number"] = None            # ת.ז לא מוחזרת ללקוח אחרי ההתאמה
    audit(db, user.id, company_id, "parse_hours_pdf", "file", None, f"warnings={len(result['warnings'])}")
    db.commit()
    return result
