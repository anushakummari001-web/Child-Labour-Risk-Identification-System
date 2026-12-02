"""
Database layer for CLRI System.

Uses SQLAlchemy so the exact same model code runs against SQLite
(zero-setup, used by default so the project runs immediately after
`pip install -r requirements.txt`) or a real MySQL server -- just set
the DATABASE_URL environment variable, e.g.:

    export DATABASE_URL="mysql+pymysql://user:password@localhost/child_labour_risk"

The table layout mirrors database/schema.sql. One simplification vs.
that file: each child gets its own 1:1 family row here (real survey
data would group siblings under one family_id) -- fine for this stage,
easy to change once real multi-child households are being imported.
"""

import os
import datetime as dt

import joblib
from werkzeug.security import generate_password_hash
import numpy as np
import pandas as pd
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func

db = SQLAlchemy()

_BASEDIR = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_SQLITE_PATH = os.path.join(_BASEDIR, "clri.db")
DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{_DEFAULT_SQLITE_PATH}")

RISK_BANDS = ["Low", "Medium", "High", "Critical"]


def masked_database_url(url=None):
    """Returns the DB connection string with any embedded credentials
    ('mysql+pymysql://user:password@host/db') replaced by '***'. SQLite
    URLs have no credentials and pass through unchanged. Shown to every
    logged-in user on /settings, so the raw password must never appear
    there -- read-only roles (researcher, government, viewer) see this
    same page and have no other reason to be trusted with DB secrets.
    """
    url = url or DATABASE_URL
    if "://" not in url or "@" not in url:
        return url
    scheme, rest = url.split("://", 1)
    creds, host_part = rest.split("@", 1)
    if ":" in creds:
        user = creds.split(":", 1)[0]
        creds = f"{user}:***"
    return f"{scheme}://{creds}@{host_part}"


# ---------------------------------------------------------------
# Models
# ---------------------------------------------------------------

class Organization(db.Model):
    __tablename__ = "organizations"
    org_id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), unique=True, nullable=False)
    description = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)


class User(db.Model):
    __tablename__ = "users"
    user_id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)  # werkzeug-hashed (generate_password_hash), never plain text
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(150), unique=True)
    role = db.Column(db.String(20), nullable=False, default="ngo_user")  # admin, coordinator, ngo_user, researcher, government, viewer
    requested_role = db.Column(db.String(60), nullable=True)  # raw label picked on the signup form (e.g. "NGO administrator") -- kept for the reviewing admin, never trusted for actual access
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.org_id"), nullable=True)
    assigned_district = db.Column(db.String(100), nullable=True)  # NULL = sees all districts (admin/researcher/government default)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)
    last_login_at = db.Column(db.DateTime, nullable=True)

    organization = db.relationship("Organization", backref="members")


class District(db.Model):
    __tablename__ = "districts"
    district_id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    state = db.Column(db.String(100), default="Telangana")
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)


class Family(db.Model):
    __tablename__ = "families"
    family_id = db.Column(db.Integer, primary_key=True)
    district = db.Column(db.String(100), nullable=False)
    village = db.Column(db.String(120), nullable=False)
    family_size = db.Column(db.Integer, default=4)
    monthly_income = db.Column(db.Float, default=0)
    poverty_index = db.Column(db.Float, default=50)
    house_type = db.Column(db.String(20))
    water_source = db.Column(db.String(60))
    has_electricity = db.Column(db.Boolean, default=True)
    has_internet = db.Column(db.Boolean, default=False)
    government_scheme = db.Column(db.Boolean, default=False)
    ngo_support = db.Column(db.Boolean, default=False)
    mother_education = db.Column(db.String(40))
    father_education = db.Column(db.String(40))
    parents_occupation = db.Column(db.String(80))
    migration_status = db.Column(db.String(20), default="Non-Migrant")


class Child(db.Model):
    __tablename__ = "children"
    child_id = db.Column(db.String(20), primary_key=True)
    family_id = db.Column(db.Integer, db.ForeignKey("families.family_id"), nullable=False)
    age = db.Column(db.Integer, nullable=False)
    gender = db.Column(db.String(10), nullable=False)
    disability = db.Column(db.Boolean, default=False)
    health_status = db.Column(db.String(10), default="Fair")
    nutrition_score = db.Column(db.Float)
    education_score = db.Column(db.Float)
    previous_employment = db.Column(db.Boolean, default=False)
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)


class Employment(db.Model):
    __tablename__ = "employment"
    employment_id = db.Column(db.Integer, primary_key=True)
    child_id = db.Column(db.String(20), db.ForeignKey("children.child_id"), nullable=False)
    industry = db.Column(db.String(60), default="None")
    type_of_work = db.Column(db.String(60), default="Not Working")
    working_hours = db.Column(db.Float, default=0)
    is_hazardous = db.Column(db.Boolean, default=False)
    dropout = db.Column(db.Boolean, default=False)


class Survey(db.Model):
    __tablename__ = "survey"
    survey_id = db.Column(db.Integer, primary_key=True)
    child_id = db.Column(db.String(20), db.ForeignKey("children.child_id"), nullable=False)
    school_attendance_pct = db.Column(db.Float)
    distance_to_school_km = db.Column(db.Float)
    survey_date = db.Column(db.Date, default=dt.date.today)
    source = db.Column(db.String(60), default="seed")


class RiskScore(db.Model):
    __tablename__ = "risk_scores"
    score_id = db.Column(db.Integer, primary_key=True)
    child_id = db.Column(db.String(20), db.ForeignKey("children.child_id"), nullable=False)
    risk_score = db.Column(db.Float, nullable=False)
    risk_label = db.Column(db.String(10), nullable=False)
    model_at_risk_probability = db.Column(db.Float)
    model_version = db.Column(db.String(60))
    computed_at = db.Column(db.DateTime, default=dt.datetime.utcnow)


class PredictionFeedback(db.Model):
    """Human-in-the-loop feedback on a risk prediction: did a field
    officer/coordinator who actually knows the family agree with what
    the model said? This is deliberately simple (no automatic
    retraining) -- it just builds a labelled record over time so model
    accuracy can be reviewed and future retraining can be targeted at
    where the model is getting it wrong."""
    __tablename__ = "prediction_feedback"
    feedback_id = db.Column(db.Integer, primary_key=True)
    child_id = db.Column(db.String(20), db.ForeignKey("children.child_id"), nullable=False)
    score_id = db.Column(db.Integer, db.ForeignKey("risk_scores.score_id"), nullable=True)
    risk_label_at_feedback = db.Column(db.String(10))
    verdict = db.Column(db.String(12), nullable=False)  # "Accurate" | "Inaccurate" | "Unsure"
    note = db.Column(db.String(500))
    submitted_by = db.Column(db.String(50), nullable=False)
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)


class Alert(db.Model):
    __tablename__ = "alerts"
    alert_id = db.Column(db.Integer, primary_key=True)
    child_id = db.Column(db.String(20), db.ForeignKey("children.child_id"), nullable=False)
    alert_type = db.Column(db.String(60), nullable=False)
    severity = db.Column(db.String(10), nullable=False, default="Medium")
    message = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(15), nullable=False, default="New")
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)
    resolved_at = db.Column(db.DateTime, nullable=True)


class CustomFieldDefinition(db.Model):
    """Admin-defined extra fields (spec: 'Add Custom Information' / admin
    can define additional fields without redesigning the schema). Each
    definition becomes a field every authorized user can fill in on any
    child's profile, under the category it's assigned to.
    """
    __tablename__ = "custom_field_definitions"
    field_id = db.Column(db.Integer, primary_key=True)
    label = db.Column(db.String(100), nullable=False)
    category = db.Column(db.String(40), nullable=False, default="Custom")
    field_type = db.Column(db.String(15), nullable=False, default="text")  # text, number, date, yesno
    created_by = db.Column(db.String(50))
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)
    is_active = db.Column(db.Boolean, default=True)


class ChildCustomFieldValue(db.Model):
    """One row per (child, custom field) -- the current value. Changes
    are logged to FieldChangeLog the same way structured-field edits are,
    so custom fields get history too, not just the built-in ones.
    """
    __tablename__ = "child_custom_field_values"
    value_id = db.Column(db.Integer, primary_key=True)
    child_id = db.Column(db.String(20), db.ForeignKey("children.child_id"), nullable=False)
    field_id = db.Column(db.Integer, db.ForeignKey("custom_field_definitions.field_id"), nullable=False)
    value = db.Column(db.String(255))
    updated_by = db.Column(db.String(50))
    updated_at = db.Column(db.DateTime, default=dt.datetime.utcnow)

    __table_args__ = (db.UniqueConstraint("child_id", "field_id", name="uq_child_field"),)


INFO_CATEGORIES = ["Education", "Family & Living Situation", "Health & Well-being",
                    "Risk & Protection", "Visit", "Support / Intervention",
                    "Document", "General"]


class ChildInfoEntry(db.Model):
    """Free-form '+ Add Information' entries. Lets a field user attach new,
    unanticipated information to a child's profile at any time without
    needing a new column or a redesign of the schema -- it just becomes
    another dated entry under a category, and shows up on the child's
    timeline. This is deliberately separate from the structured
    Family/Survey/Employment tables, which hold the single current
    snapshot used for risk scoring.
    """
    __tablename__ = "child_info_entries"
    entry_id = db.Column(db.Integer, primary_key=True)
    child_id = db.Column(db.String(20), db.ForeignKey("children.child_id"), nullable=False)
    category = db.Column(db.String(40), nullable=False, default="General")
    title = db.Column(db.String(150), nullable=False)
    content = db.Column(db.Text, nullable=False)
    author = db.Column(db.String(50))
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)


class FieldChangeLog(db.Model):
    """Generic audit trail for edits to structured profile fields (family,
    education, health, employment). Every edit made through /children/<id>/edit
    writes one row per changed field here -- old value, new value, who,
    when, and why -- so nothing is silently overwritten.
    """
    __tablename__ = "field_change_log"
    log_id = db.Column(db.Integer, primary_key=True)
    child_id = db.Column(db.String(20), db.ForeignKey("children.child_id"), nullable=False)
    section = db.Column(db.String(40), nullable=False)
    field_label = db.Column(db.String(80), nullable=False)
    old_value = db.Column(db.String(255))
    new_value = db.Column(db.String(255))
    changed_by = db.Column(db.String(50))
    reason = db.Column(db.String(255))
    changed_at = db.Column(db.DateTime, default=dt.datetime.utcnow)


def log_field_change(child_id, section, field_label, old_value, new_value, changed_by, reason=None):
    db.session.add(FieldChangeLog(
        child_id=child_id, section=section, field_label=field_label,
        old_value="—" if old_value in (None, "") else str(old_value),
        new_value="—" if new_value in (None, "") else str(new_value),
        changed_by=changed_by, reason=reason or None,
    ))


def build_child_timeline(child_id):
    """Merges every dated event touching a child -- registration, risk
    assessments, alerts, cases, case log entries, free-form info entries,
    and field edits -- into one chronological list so a user can see the
    child's whole journey without hopping between modules (spec #33).
    """
    events = []

    child = Child.query.get(child_id)
    if child:
        events.append({"date": child.created_at, "kind": "registration",
                        "label": "Child registered", "detail": f"Child ID {child_id} created."})

    for s in RiskScore.query.filter_by(child_id=child_id).order_by(RiskScore.computed_at).all():
        events.append({"date": s.computed_at, "kind": "risk",
                        "label": f"Risk assessed: {s.risk_label}",
                        "detail": f"Score {s.risk_score} ({s.model_version or 'model'})."})

    for a in Alert.query.filter_by(child_id=child_id).order_by(Alert.created_at).all():
        events.append({"date": a.created_at, "kind": "alert",
                        "label": f"Alert raised: {a.alert_type}", "detail": a.message})
        if a.resolved_at:
            events.append({"date": a.resolved_at, "kind": "alert",
                            "label": f"Alert resolved: {a.alert_type}", "detail": ""})

    for c in Case.query.filter_by(child_id=child_id).order_by(Case.opened_at).all():
        events.append({"date": c.opened_at, "kind": "case",
                        "label": f"Case #{c.case_id} opened ({c.case_type})",
                        "detail": c.description or ""})
        if c.closed_at:
            events.append({"date": c.closed_at, "kind": "case",
                            "label": f"Case #{c.case_id} closed", "detail": ""})
        for n in CaseNote.query.filter_by(case_id=c.case_id).order_by(CaseNote.created_at).all():
            events.append({"date": n.created_at, "kind": "case_note",
                            "label": f"Case #{c.case_id} · {n.note_type}", "detail": n.note})

    for e in ChildInfoEntry.query.filter_by(child_id=child_id).order_by(ChildInfoEntry.created_at).all():
        events.append({"date": e.created_at, "kind": "info",
                        "label": f"{e.category}: {e.title}", "detail": e.content})

    for f in FieldChangeLog.query.filter_by(child_id=child_id).order_by(FieldChangeLog.changed_at).all():
        events.append({"date": f.changed_at, "kind": "edit",
                        "label": f"{f.section} · {f.field_label} updated",
                        "detail": f"{f.old_value} → {f.new_value}" + (f" ({f.reason})" if f.reason else "")})

    for doc in Document.query.filter_by(child_id=child_id).order_by(Document.uploaded_at).all():
        events.append({"date": doc.uploaded_at, "kind": "document",
                        "label": f"Document uploaded: {doc.filename}",
                        "detail": doc.description or ""})

    events = [e for e in events if e["date"] is not None]
    events.sort(key=lambda e: e["date"], reverse=True)
    return events


CASE_TYPES = ["Risk Follow-up", "School Dropout", "Child Labour", "Missing Child",
              "Abuse / Neglect", "Trafficking Risk", "Emergency"]
CASE_STATUSES = ["Open", "Follow-up", "Closed"]
CASE_PRIORITIES = ["Normal", "High", "Critical"]
NOTE_TYPES = ["Note", "Home Visit", "School Visit", "Phone Call", "Office Visit"]

COMPLAINT_TYPES = ["Child Labour", "School Dropout", "Trafficking Risk", "Abuse / Neglect",
                    "Hazardous Work", "Bonded Labour", "Begging", "Other"]
COMPLAINT_STATUSES = ["New", "Under Review", "Verified", "Action Taken", "Closed", "Dismissed"]
COMPLAINT_PRIORITIES = ["Low", "Normal", "High", "Urgent"]


class Case(db.Model):
    __tablename__ = "cases"
    case_id = db.Column(db.Integer, primary_key=True)
    child_id = db.Column(db.String(20), db.ForeignKey("children.child_id"), nullable=False)
    case_type = db.Column(db.String(30), nullable=False, default="Risk Follow-up")
    status = db.Column(db.String(15), nullable=False, default="Open")
    priority = db.Column(db.String(10), nullable=False, default="Normal")
    description = db.Column(db.String(500))
    opened_by = db.Column(db.String(50))
    assigned_to = db.Column(db.String(50))
    next_visit_date = db.Column(db.Date, nullable=True)
    opened_at = db.Column(db.DateTime, default=dt.datetime.utcnow)
    closed_at = db.Column(db.DateTime, nullable=True)


class CaseNote(db.Model):
    __tablename__ = "case_notes"
    note_id = db.Column(db.Integer, primary_key=True)
    case_id = db.Column(db.Integer, db.ForeignKey("cases.case_id"), nullable=False)
    note_type = db.Column(db.String(20), nullable=False, default="Note")
    note = db.Column(db.String(1000), nullable=False)
    author = db.Column(db.String(50))
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)


class ActivityLog(db.Model):
    __tablename__ = "activity_logs"
    log_id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50))
    action = db.Column(db.String(100), nullable=False)
    details = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)


class Document(db.Model):
    """A supporting file (photo, scanned letter, report, etc.) attached to
    a child's profile and/or a specific case. Stored on disk under
    uploads/documents/; this row just tracks the pointer + who put it
    there, so it shows up on the child's profile and timeline.
    """
    __tablename__ = "documents"
    doc_id = db.Column(db.Integer, primary_key=True)
    child_id = db.Column(db.String(20), db.ForeignKey("children.child_id"), nullable=True)
    case_id = db.Column(db.Integer, db.ForeignKey("cases.case_id"), nullable=True)
    filename = db.Column(db.String(255), nullable=False)
    stored_path = db.Column(db.String(300), nullable=False)
    description = db.Column(db.String(255))
    uploaded_by = db.Column(db.String(50))
    uploaded_at = db.Column(db.DateTime, default=dt.datetime.utcnow)


class Message(db.Model):
    """A simple user <-> admin communication channel. 'thread_user' is
    always the non-admin party's username, regardless of who actually
    sent this particular message, so a whole conversation (both
    directions) can be pulled with one filter. recipient=NULL means
    'any admin' (i.e. a field worker/coordinator asking for help);
    once an admin replies, recipient is set to the field worker's
    username. Optionally linked to a child and/or case for context.
    """
    __tablename__ = "messages"
    message_id = db.Column(db.Integer, primary_key=True)
    thread_user = db.Column(db.String(50), nullable=False)
    sender = db.Column(db.String(50), nullable=False)
    recipient = db.Column(db.String(50), nullable=True)
    # Which pool this message is addressed to when recipient is NULL:
    # "admin" (any admin, the original behaviour) or "coordinator" (any
    # NGO Coordinator/Administrator who covers the sending officer's
    # district). Lets a District Child Protection Officer keep two
    # separate follow-up conversations -- one with platform admins, one
    # with their district's NGO coordinator -- inside the same inbox.
    channel = db.Column(db.String(20), nullable=False, default="admin")
    child_id = db.Column(db.String(20), db.ForeignKey("children.child_id"), nullable=True)
    case_id = db.Column(db.Integer, db.ForeignKey("cases.case_id"), nullable=True)
    subject = db.Column(db.String(150), nullable=False, default="Message")
    body = db.Column(db.Text, nullable=False)
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)


class Complaint(db.Model):
    """A child-labour complaint raised by the public (no login required)
    or logged by staff on someone's behalf. Deliberately independent of
    the Child/Family tables -- a complaint may name a child who has no
    record in the system yet, which is exactly the case this exists to
    catch. Staff triage a complaint into a formal Case once verified.
    """
    __tablename__ = "complaints"
    complaint_id = db.Column(db.Integer, primary_key=True)
    complaint_code = db.Column(db.String(20), unique=True, nullable=False)  # public-facing id, e.g. CLRI-2026-000042
    is_anonymous = db.Column(db.Boolean, default=False)
    complainant_name = db.Column(db.String(120))
    complainant_contact = db.Column(db.String(120))
    state = db.Column(db.String(100))
    district = db.Column(db.String(100))
    village_area = db.Column(db.String(150))
    address = db.Column(db.String(255))
    child_name = db.Column(db.String(120))
    child_age = db.Column(db.Integer, nullable=True)
    child_gender = db.Column(db.String(20))
    complaint_type = db.Column(db.String(60), nullable=False, default="Other")
    description = db.Column(db.Text, nullable=False)
    attachment_path = db.Column(db.String(300), nullable=True)
    attachment_name = db.Column(db.String(255), nullable=True)
    status = db.Column(db.String(20), nullable=False, default="New")  # New, Under Review, Verified, Action Taken, Closed, Dismissed
    priority = db.Column(db.String(10), nullable=False, default="Normal")  # Low, Normal, High, Urgent
    assigned_to = db.Column(db.String(50), nullable=True)
    resolution_notes = db.Column(db.Text, nullable=True)
    linked_case_id = db.Column(db.Integer, db.ForeignKey("cases.case_id"), nullable=True)
    source = db.Column(db.String(20), default="public")  # public, staff
    submitted_by = db.Column(db.String(50), nullable=True)  # username, if submitted while logged in
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=dt.datetime.utcnow, onupdate=dt.datetime.utcnow)


def next_complaint_code():
    """Generates a human-friendly, sequential public tracking code like
    CLRI-2026-000042. Sequential per calendar year so the number also
    hints at volume; falls back gracefully if the table is empty."""
    year = dt.datetime.utcnow().year
    prefix = f"CLRI-{year}-"
    last = (Complaint.query
            .filter(Complaint.complaint_code.like(f"{prefix}%"))
            .order_by(Complaint.complaint_id.desc())
            .first())
    seq = 1
    if last and last.complaint_code.startswith(prefix):
        try:
            seq = int(last.complaint_code.split("-")[-1]) + 1
        except ValueError:
            seq = (last.complaint_id or 0) + 1
    return f"{prefix}{seq:06d}"


class EmergencyContact(db.Model):
    """A phone number/address someone can act on immediately -- a police
    station, Childline, a hospital, a Child Welfare Committee. district
    is nullable: NULL means "national / always shown" (e.g. Childline
    1098), everything else is shown only when relevant to that district.
    """
    __tablename__ = "emergency_contacts"
    contact_id = db.Column(db.Integer, primary_key=True)
    contact_type = db.Column(db.String(40), nullable=False)  # Police, Childline, Hospital, CWC, NGO Helpline
    name = db.Column(db.String(150), nullable=False)
    phone = db.Column(db.String(40), nullable=False)
    district = db.Column(db.String(100), nullable=True)  # NULL = national
    address = db.Column(db.String(255))
    notes = db.Column(db.String(255))
    is_active = db.Column(db.Boolean, default=True)


EMERGENCY_CONTACT_TYPES = ["Police", "Childline", "Hospital", "CWC", "NGO Helpline", "Other"]


class Scheme(db.Model):
    """A government welfare scheme a child/family may be eligible for.
    Eligibility fields are deliberately simple (age range, income
    ceiling, an optional target-group tag) -- this is meant to surface
    a short-list for a field worker to check, not to make a legal
    determination of eligibility."""
    __tablename__ = "schemes"
    scheme_id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(60), default="Education")  # Education, Health, Nutrition, Labour Rehabilitation, Financial Aid
    min_age = db.Column(db.Integer, default=0)
    max_age = db.Column(db.Integer, default=18)
    max_monthly_income = db.Column(db.Float, nullable=True)  # NULL = no income ceiling
    target_group = db.Column(db.String(150), nullable=True)  # e.g. "Girls", "Dropout children", "Child labourers"
    state = db.Column(db.String(100), default="All India")
    official_link = db.Column(db.String(300), nullable=True)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)


SCHEME_CATEGORIES = ["Education", "Health", "Nutrition", "Labour Rehabilitation", "Financial Aid", "Other"]


def match_schemes_for_child(age, monthly_income, gender=None, dropout=None):
    """Simple, transparent rule match -- age range + income ceiling, with
    an optional target-group nudge -- not a legal eligibility engine.
    Meant to give a field worker a short-list worth checking manually."""
    q = Scheme.query.filter(Scheme.is_active == True)  # noqa: E712
    if age is not None:
        q = q.filter(Scheme.min_age <= age, Scheme.max_age >= age)
    matches = []
    for s in q.order_by(Scheme.name).all():
        if s.max_monthly_income is not None and monthly_income is not None and monthly_income > s.max_monthly_income:
            continue
        if s.target_group:
            tg = s.target_group.lower()
            if "girl" in tg and gender and gender.lower() != "female":
                continue
            if "dropout" in tg and dropout is not None and not dropout:
                continue
        matches.append(s)
    return matches


class Inspection(db.Model):
    """A field inspection/rescue operation carried out by a District Nodal
    Officer -- distinct from a Complaint (which is a report from the
    public) and a Case (which tracks one specific child). An inspection
    is the officer's own enforcement action: a site visit, sometimes
    triggered by a complaint, sometimes proactive, that can result in
    children being found and rescued on the spot."""
    __tablename__ = "inspections"
    inspection_id = db.Column(db.Integer, primary_key=True)
    district = db.Column(db.String(100), nullable=False)
    site_name = db.Column(db.String(200), nullable=False)
    site_type = db.Column(db.String(60), default="Other")  # Factory, Construction Site, Domestic Household, Agriculture, Shop/Retail, Other
    linked_complaint_id = db.Column(db.Integer, db.ForeignKey("complaints.complaint_id"), nullable=True)
    scheduled_date = db.Column(db.Date, nullable=False)
    conducted_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="Scheduled")  # Scheduled, Completed, Cancelled
    children_found = db.Column(db.Integer, default=0)
    children_rescued = db.Column(db.Integer, default=0)
    findings = db.Column(db.Text, nullable=True)
    officer = db.Column(db.String(50), nullable=False)
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)


INSPECTION_STATUSES = ["Scheduled", "Completed", "Cancelled"]
INSPECTION_SITE_TYPES = ["Factory", "Construction Site", "Domestic Household", "Agriculture",
                          "Shop/Retail", "Brick Kiln", "Other"]


def log_activity(username, action, details=""):
    db.session.add(ActivityLog(username=username, action=action, details=details))
    db.session.commit()


# ---------------------------------------------------------------
# Model bundle (loaded once, used for live scoring + explanations)
# ---------------------------------------------------------------

_bundle = None


def get_model_bundle():
    global _bundle
    if _bundle is None:
        try:
            _bundle = joblib.load("models/best_model.pkl")
        except Exception as exc:
            raise RuntimeError(
                "Could not load models/best_model.pkl -- this almost always means "
                "it was pickled with a different scikit-learn version than the one "
                "currently installed (see the warning/error above for details). "
                "Fix: retrain it locally so it matches your environment:\n"
                "    python ml/generate_dataset.py\n"
                "    python ml/train_models.py\n"
                "then delete clri.db (if it exists) and restart the app."
            ) from exc
    return _bundle


def score_dataframe(df):
    """Takes a dataframe with the raw survey columns and returns
    (risk_score 0-100 is NOT recomputed -- that comes from the same
    formula generate_dataset.py uses, since it's the ground-truth risk
    definition) model_at_risk_probability + risk_label from the trained
    classifier. If risk_score/risk_label are already present (e.g. from
    the synthetic generator) they're kept; otherwise this derives a
    band from the model's probability alone.
    """
    bundle = get_model_bundle()
    model, preproc = bundle["model"], bundle["preprocessor"]
    num_f, cat_f = bundle["numeric_features"], bundle["categorical_features"]

    work = df.copy()
    work["income_per_capita"] = work["monthly_income"] / work["family_size"].clip(lower=1)
    work["attendance_gap"] = 100 - work["school_attendance_pct"]

    X = work[num_f + cat_f]
    Xt = preproc.transform(X)
    if hasattr(Xt, "toarray"):
        Xt = Xt.toarray()
    proba = model.predict_proba(Xt)[:, 1]

    if "risk_score" not in work.columns or work["risk_score"].isna().all():
        work["risk_score"] = (proba * 100).round(1)
    if "risk_label" not in work.columns or work["risk_label"].isna().all():
        work["risk_label"] = pd.cut(
            work["risk_score"], bins=[-1, 30, 60, 80, 101], labels=RISK_BANDS
        ).astype(str)

    work["model_at_risk_probability"] = proba.round(4)
    return work



def model_probability(row):
    """Model at-risk probability (0-100) for a single child-shaped dict.
    Same preprocessing as explain_child; used by the what-if panel."""
    bundle = get_model_bundle()
    model, preproc = bundle["model"], bundle["preprocessor"]
    num_f, cat_f = bundle["numeric_features"], bundle["categorical_features"]
    work = pd.DataFrame([row])
    work["income_per_capita"] = work["monthly_income"] / max(work["family_size"].iloc[0], 1)
    work["attendance_gap"] = 100 - work["school_attendance_pct"]
    Xt = preproc.transform(work[num_f + cat_f])
    if hasattr(Xt, "toarray"):
        Xt = Xt.toarray()
    return float(model.predict_proba(Xt)[0, 1]) * 100.0


def explain_child(row):
    """Fast per-child explanation. Uses the linear coefficients directly
    if the best model is linear (exact contribution, no sampling needed);
    falls back to a TreeExplainer for tree-based models, which is fast
    for a single row. Returns the top 5 factors pushing risk up or down.
    """
    bundle = get_model_bundle()
    model, preproc = bundle["model"], bundle["preprocessor"]
    num_f, cat_f = bundle["numeric_features"], bundle["categorical_features"]

    work = pd.DataFrame([row])
    work["income_per_capita"] = work["monthly_income"] / max(work["family_size"].iloc[0], 1)
    work["attendance_gap"] = 100 - work["school_attendance_pct"]
    X = work[num_f + cat_f]
    Xt = preproc.transform(X)
    if hasattr(Xt, "toarray"):
        Xt = Xt.toarray()

    feature_names = num_f + list(
        preproc.named_transformers_["cat"].named_steps["onehot"].get_feature_names_out(cat_f)
    )

    if hasattr(model, "coef_"):
        contributions = (Xt[0] * model.coef_[0])
    else:
        import shap
        explainer = shap.TreeExplainer(model)
        sv = explainer.shap_values(Xt)
        sv = np.asarray(sv)
        if sv.ndim == 3:
            sv = sv[:, :, 1] if sv.shape[-1] > 1 else sv[:, :, 0]
        elif isinstance(sv, list):
            sv = np.asarray(sv[1] if len(sv) > 1 else sv[0])
        contributions = sv[0]

    order = np.argsort(np.abs(contributions))[::-1][:5]
    factors = []
    for i in order:
        name = feature_names[i].replace("cat__", "").replace("num__", "")
        direction = "increases" if contributions[i] > 0 else "decreases"
        factors.append({"feature": _pretty_feature(name), "direction": direction, "weight": round(float(abs(contributions[i])), 3)})
    return factors


def _pretty_feature(name):
    parts = name.split("_")
    return " ".join(p.capitalize() for p in parts).replace(" Km", " (km)").replace(" Pct", " %")


# ---------------------------------------------------------------
# Alert rules
# ---------------------------------------------------------------

def build_alerts_dataframe(df):
    """Vectorized alert generation over a scored survey dataframe --
    used for bulk loads (seed + uploads) since the row-by-row ORM
    version below would be far too slow for thousands of records at once.
    """
    rows = []
    for _, r in df.iterrows():
        cid = str(r["child_id"])
        if r["risk_score"] > 80:
            rows.append((cid, "High Risk Score", "Critical", f"Risk score {r['risk_score']} exceeds 80."))
        if pd.notna(r.get("school_attendance_pct")) and r["school_attendance_pct"] < 40:
            rows.append((cid, "Low Attendance", "High", f"School attendance at {r['school_attendance_pct']}%."))
        if pd.notna(r.get("monthly_income")) and r["monthly_income"] < 4000:
            rows.append((cid, "Low Income", "Medium", f"Household income Rs. {int(r['monthly_income'])}/month."))
        whrs = r.get("working_hours_per_day", r.get("working_hours", 0))
        if pd.notna(whrs) and whrs > 8:
            rows.append((cid, "Excess Working Hours", "High", f"Working {whrs} hours/day."))
        if str(r.get("dropout", "No")) == "Yes":
            rows.append((cid, "Dropout Detected", "Critical", "Child has dropped out of school."))
        if str(r.get("migration_status", "Non-Migrant")) == "Migrant":
            rows.append((cid, "Migration Detected", "Medium", "Family recorded as migrant."))
    df_out = pd.DataFrame(rows, columns=["child_id", "alert_type", "severity", "message"])
    if len(df_out):
        df_out["status"] = "New"
        df_out["created_at"] = dt.datetime.utcnow()
    return df_out


def generate_alerts_for_children(child_ids):
    """Row-by-row alert check against the live DB state -- used for
    re-checking a small, already-loaded set of children (e.g. from an
    admin action), not for bulk loads.
    """
    created = 0
    for cid in child_ids:
        child = Child.query.get(cid)
        if not child:
            continue
        family = Family.query.get(child.family_id)
        employment = Employment.query.filter_by(child_id=cid).first()
        survey = Survey.query.filter_by(child_id=cid).order_by(Survey.survey_id.desc()).first()
        score = RiskScore.query.filter_by(child_id=cid).order_by(RiskScore.score_id.desc()).first()

        candidates = []
        if score and score.risk_score > 80:
            candidates.append(("High Risk Score", "Critical", f"Risk score {score.risk_score} exceeds 80."))
        if survey and survey.school_attendance_pct is not None and survey.school_attendance_pct < 40:
            candidates.append(("Low Attendance", "High", f"School attendance at {survey.school_attendance_pct}%."))
        if family and family.monthly_income and family.monthly_income < 4000:
            candidates.append(("Low Income", "Medium", f"Household income Rs. {int(family.monthly_income)}/month."))
        if employment and employment.working_hours and employment.working_hours > 8:
            candidates.append(("Excess Working Hours", "High", f"Working {employment.working_hours} hours/day."))
        if employment and employment.dropout:
            candidates.append(("Dropout Detected", "Critical", "Child has dropped out of school."))
        if family and family.migration_status == "Migrant":
            candidates.append(("Migration Detected", "Medium", "Family recorded as migrant."))

        for alert_type, severity, message in candidates:
            exists = Alert.query.filter_by(child_id=cid, alert_type=alert_type, status="New").first()
            if not exists:
                db.session.add(Alert(child_id=cid, alert_type=alert_type, severity=severity, message=message))
                created += 1
    db.session.commit()
    return created


# ---------------------------------------------------------------
# Seeding: run once at first boot, loads the pipeline's dataset
# ---------------------------------------------------------------

def is_seeded():
    if db.session.query(func.count(Child.child_id)).scalar() > 0:
        return True
    # An admin explicitly wiped all survey data via "Reset survey data" --
    # treat that as an intentional decision to start empty, not "this
    # database has never been seeded". Otherwise the very next app
    # restart (which happens automatically under the Flask debug
    # reloader on any file save) would silently repopulate the ~15k
    # demo dataset and undo the reset.
    return ActivityLog.query.filter_by(action="admin_reset_survey_data").first() is not None


def seed_admin():
    if not User.query.filter_by(username="admin").first():
        db.session.add(User(username="admin", password_hash=generate_password_hash("admin123"),
                             full_name="Admin", email="admin@clri-system.org",
                             role="admin", is_active=True))
        db.session.commit()


def migrate_plaintext_passwords():
    """One-time upgrade path for databases created before password
    hashing was added. werkzeug hashes always look like
    "<method>[:params]$<salt>$<hash>" -- e.g. "scrypt:32768:8:1$abc$def"
    or "pbkdf2:sha256:600000$abc$def" -- so any password_hash that
    doesn't contain that ":" separator is still a plain-text password
    left over from the old build and gets hashed in place. Safe to run
    on every startup: already-hashed rows are no-ops.
    """
    changed = 0
    for user in User.query.all():
        if not user.password_hash or ":" not in user.password_hash:
            user.password_hash = generate_password_hash(user.password_hash or "")
            changed += 1
    if changed:
        db.session.commit()
    return changed


def seed_districts_from_dataframe(df):
    existing = {d.name for d in District.query.all()}
    coords = df.groupby("district")[["latitude", "longitude"]].mean()
    for name, row in coords.iterrows():
        if name not in existing:
            db.session.add(District(name=name, latitude=row["latitude"], longitude=row["longitude"]))
    db.session.commit()


def load_dataframe_into_db(df, source="upload", run_alerts=True):
    """Bulk-loads a survey dataframe (matching the raw schema) into
    families / children / employment / survey / risk_scores, scoring
    it with the trained model first if risk_score isn't already present
    or looks stale. Returns (inserted_count, skipped_duplicate_child_ids).

    Rows whose child_id already exists in the database are skipped
    rather than crashing the whole batch on a UNIQUE constraint error --
    this is what happens if the same file (or a file with overlapping
    IDs) gets uploaded twice, which is an easy real-world mistake for
    a field worker to make, not something that should 500 the request
    or discard the rest of an otherwise-good batch.
    """
    df = df.copy()
    df["child_id"] = df["child_id"].astype(str)

    existing_ids = set()
    if len(df):
        rows = (
            db.session.query(Child.child_id)
            .filter(Child.child_id.in_(df["child_id"].tolist()))
            .all()
        )
        existing_ids = {r[0] for r in rows}

    skipped_duplicate_ids = [cid for cid in df["child_id"] if cid in existing_ids]
    if existing_ids:
        df = df[~df["child_id"].isin(existing_ids)].reset_index(drop=True)

    if not len(df):
        return 0, skipped_duplicate_ids

    df = score_dataframe(df)
    seed_districts_from_dataframe(df)

    next_family_id = (db.session.query(func.max(Family.family_id)).scalar() or 0) + 1
    model_version = get_model_bundle_name()
    families, children, employments, surveys, scores = [], [], [], [], []

    for offset, (_, r) in enumerate(df.iterrows()):
        fid = next_family_id + offset
        families.append(dict(
            family_id=fid, district=r["district"], village=r["village"],
            family_size=int(r["family_size"]), monthly_income=float(r["monthly_income"]),
            poverty_index=float(r.get("poverty_index", 50) or 50),
            house_type=r.get("house_type"), water_source=r.get("water_source"),
            has_electricity=str(r.get("electricity", "No")) == "Yes",
            has_internet=str(r.get("internet", "No")) == "Yes",
            government_scheme=str(r.get("government_scheme", "No")) == "Yes",
            ngo_support=str(r.get("ngo_support", "No")) == "Yes",
            mother_education=r.get("mother_education"), father_education=r.get("father_education"),
            parents_occupation=r.get("parents_occupation"),
            migration_status=r.get("migration_status", "Non-Migrant"),
        ))
        children.append(dict(
            child_id=str(r["child_id"]), family_id=fid, age=int(r["age"]), gender=r["gender"],
            disability=str(r.get("disability", "No")) == "Yes",
            health_status=r.get("health_status", "Fair"),
            nutrition_score=float(r["nutrition_score"]) if pd.notna(r.get("nutrition_score")) else None,
            education_score=float(r["education_score"]) if pd.notna(r.get("education_score")) else None,
            previous_employment=str(r.get("previous_employment", "No")) == "Yes",
            latitude=float(r["latitude"]) if pd.notna(r.get("latitude")) else None,
            longitude=float(r["longitude"]) if pd.notna(r.get("longitude")) else None,
            is_active=True, created_at=dt.datetime.utcnow(),
        ))
        employments.append(dict(
            child_id=str(r["child_id"]), industry=r.get("industry", "None"),
            type_of_work=r.get("type_of_work", "Not Working"),
            working_hours=float(r.get("working_hours_per_day", r.get("working_hours", 0)) or 0),
            is_hazardous=r.get("industry") in {"Brick Kiln", "Mining", "Construction", "Textiles"},
            dropout=str(r.get("dropout", "No")) == "Yes",
        ))
        surveys.append(dict(
            child_id=str(r["child_id"]),
            school_attendance_pct=float(r["school_attendance_pct"]) if pd.notna(r.get("school_attendance_pct")) else None,
            distance_to_school_km=float(r["distance_to_school_km"]) if pd.notna(r.get("distance_to_school_km")) else None,
            survey_date=dt.date.today(), source=source,
        ))
        scores.append(dict(
            child_id=str(r["child_id"]), risk_score=float(r["risk_score"]), risk_label=str(r["risk_label"]),
            model_at_risk_probability=float(r["model_at_risk_probability"]),
            model_version=model_version, computed_at=dt.datetime.utcnow(),
        ))

    engine = db.engine
    pd.DataFrame(families).to_sql("families", engine, if_exists="append", index=False)
    pd.DataFrame(children).to_sql("children", engine, if_exists="append", index=False)
    pd.DataFrame(employments).to_sql("employment", engine, if_exists="append", index=False)
    pd.DataFrame(surveys).to_sql("survey", engine, if_exists="append", index=False)
    pd.DataFrame(scores).to_sql("risk_scores", engine, if_exists="append", index=False)

    if run_alerts:
        alerts_df = build_alerts_dataframe(df)
        if len(alerts_df):
            alerts_df.to_sql("alerts", engine, if_exists="append", index=False)

    return len(children), skipped_duplicate_ids


def get_model_bundle_name():
    try:
        import json
        with open("reports/model_comparison.json") as f:
            return json.load(f)["best_model"]
    except Exception:
        return "unknown"


def seed_emergency_contacts_if_empty():
    if EmergencyContact.query.first():
        return
    db.session.add_all([
        EmergencyContact(contact_type="Childline", name="Childline India (24x7, toll-free)",
                          phone="1098", district=None,
                          notes="National child helpline -- abuse, labour, trafficking, missing children."),
        EmergencyContact(contact_type="Police", name="Police Emergency", phone="100", district=None,
                          notes="National police emergency number."),
        EmergencyContact(contact_type="Police", name="Women & Child Helpline", phone="1091", district=None),
        EmergencyContact(contact_type="Other", name="National Human Rights Commission", phone="14433", district=None),
    ])
    db.session.commit()


def seed_schemes_if_empty():
    if Scheme.query.first():
        return
    db.session.add_all([
        Scheme(name="National Child Labour Project (NCLP)",
               description="Rehabilitation for children withdrawn from labour: bridge-course education, "
                            "vocational training, and a monthly stipend before mainstreaming into formal school.",
               category="Labour Rehabilitation", min_age=9, max_age=14, target_group="Child labourers"),
        Scheme(name="Mid-Day Meal Scheme",
               description="Free nutritious lunch provided on school days to improve enrollment, attendance, "
                            "and nutrition among school-going children.",
               category="Nutrition", min_age=6, max_age=14),
        Scheme(name="Sarva Shiksha Abhiyan (SSA)",
               description="Universal elementary education programme -- free schooling, textbooks, and "
                            "uniforms support for children aged 6-14.",
               category="Education", min_age=6, max_age=14),
        Scheme(name="Beti Bachao Beti Padhao",
               description="Support and awareness scheme improving welfare and education outcomes for girls.",
               category="Education", min_age=0, max_age=18, target_group="Girls"),
        Scheme(name="National Means-cum-Merit Scholarship",
               description="Scholarship for economically weaker students to reduce dropout after Class 8.",
               category="Financial Aid", min_age=13, max_age=18, max_monthly_income=15000,
               target_group="Dropout children"),
        Scheme(name="Integrated Child Protection Scheme (ICPS)",
               description="Government child-protection framework funding shelters, CWCs, and rehabilitation "
                            "for children in difficult circumstances, including labour and trafficking survivors.",
               category="Health", min_age=0, max_age=18),
        Scheme(name="Pradhan Mantri Jan Arogya Yojana (Ayushman Bharat)",
               description="Health insurance cover up to ₹5 lakh/year per family for hospitalization, for "
                            "families below the income threshold.",
               category="Health", min_age=0, max_age=18, max_monthly_income=12000),
    ])
    db.session.commit()


def _repair_seed_alerts():
    """If the very first start was interrupted (e.g. the dev reloader restarted
    the app mid-seed), children exist but the alerts step never ran, leaving the
    alert/case widgets empty forever. Rebuild alerts for the seeded children."""
    try:
        if Alert.query.count() or not Survey.query.filter_by(source="seed").first():
            return
        df = pd.read_csv("data/children_survey_clean.csv")
        ids = {r[0] for r in db.session.query(Child.child_id).all()}
        df = df[df["child_id"].isin(ids)]
        alerts_df = build_alerts_dataframe(df)
        if len(alerts_df):
            alerts_df.to_sql("alerts", db.engine, if_exists="append", index=False)
    except Exception as exc:  # never block startup on a repair
        print("alert repair skipped:", exc)


def seed_database_if_empty():
    seed_admin()
    migrate_plaintext_passwords()
    seed_emergency_contacts_if_empty()
    seed_schemes_if_empty()
    if is_seeded():
        _repair_seed_alerts()
        return 0
    df = pd.read_csv("data/children_survey_clean.csv")
    # children_survey_clean.csv already has risk_score/risk_label from
    # generate_dataset.py's ground-truth formula -- keep those and just
    # add the model's probability on top, rather than letting the model
    # re-derive the band (that's what happens for genuinely new uploads).
    return load_dataframe_into_db(df, source="seed", run_alerts=True)[0]
