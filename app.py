import io
import csv
import json
import time
import uuid
import datetime as dt
from functools import wraps

import pandas as pd
from flask import (Flask, render_template, request, redirect, url_for,
                    session, send_file, flash, jsonify, Response,
                    send_from_directory, stream_with_context)
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash

import db as dbmod
from db import (db, User, District, Family, Child, Employment, Survey,
                 RiskScore, Alert, ActivityLog, RISK_BANDS, Organization,
                 Case, CaseNote, CASE_TYPES, CASE_STATUSES, CASE_PRIORITIES, NOTE_TYPES,
                 ChildInfoEntry, FieldChangeLog, INFO_CATEGORIES,
                 CustomFieldDefinition, ChildCustomFieldValue,
                 Document, Message, Complaint, next_complaint_code,
                 COMPLAINT_TYPES, COMPLAINT_STATUSES, COMPLAINT_PRIORITIES,
                 EmergencyContact, EMERGENCY_CONTACT_TYPES,
                 Scheme, SCHEME_CATEGORIES, match_schemes_for_child,
                 Inspection, INSPECTION_STATUSES, INSPECTION_SITE_TYPES,
                 PredictionFeedback,
                 log_field_change, build_child_timeline,
                 score_dataframe, explain_child, model_probability, load_dataframe_into_db,
                 log_activity)

import os

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-secret-key-change-this-before-any-real-deployment")
os.makedirs("uploads", exist_ok=True)
os.makedirs("uploads/documents", exist_ok=True)
app.config["SQLALCHEMY_DATABASE_URI"] = dbmod.DATABASE_URL
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 60 * 60 * 24 * 7  # fonts/vendor/js are fingerprint-free; cache a week
db.init_app(app)


@app.url_defaults
def _version_static_assets(endpoint, values):
    """Append ?v=<mtime> to /static URLs so a changed JS/CSS file is always
    re-downloaded, even though static files are otherwise cached for a week."""
    if endpoint == "static" and "v" not in values and values.get("filename"):
        try:
            values["v"] = int(os.path.getmtime(os.path.join(app.static_folder, values["filename"])))
        except OSError:
            pass


with app.app_context():
    db.create_all()
    dbmod.seed_database_if_empty()

RISK_COLORS = {"Low": "#4C8B6B", "Medium": "#E3A63D", "High": "#B24A3C", "Critical": "#8C3627"}

# Display name for the "nodal_officer" role. The underlying role key in
# the database/session stays "nodal_officer" (so nothing about accounts,
# permissions, or district-scoping changes) -- this is purely the label
# shown to people in the UI. Change this one string to rename the role
# everywhere it appears (login, sidebar, badges, error messages).
NODAL_OFFICER_LABEL = "District Child Protection Officer"
NODAL_OFFICER_LABEL_SHORT = "DCPO"

# The 10 districts the system ships knowledge of, independent of what
# survey data happens to be loaded right now. Signup/assignment dropdowns
# should always offer the full list (plus anything unusual actually in
# the data) -- otherwise, right after a reset or a partial upload, they'd
# only show whichever one or two districts happen to have rows already,
# which is confusing rather than useful.
TELANGANA_DISTRICTS = [
    "Hyderabad", "Rangareddy", "Warangal", "Nizamabad", "Karimnagar",
    "Khammam", "Nalgonda", "Adilabad", "Medak", "Mahbubnagar",
]


def all_known_districts():
    """Canonical district list, unioned with any non-standard district
    names that actually exist in uploaded data (e.g. a custom district
    someone typed into a CSV), sorted for display."""
    uploaded = {d[0] for d in db.session.query(Family.district).distinct().all() if d[0]}
    return sorted(set(TELANGANA_DISTRICTS) | uploaded)


# ---------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user"):
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


# Endpoints a "viewer" (the catch-all "Other" signup, unclassified until
# an admin assigns a real role) is allowed to reach. Everything else
# would just render an all-zero table -- scope_districts() gives them
# no districts on purpose -- which reads as broken rather than
# "pending", so we redirect them to the waiting-room dashboard instead.
VIEWER_ALLOWED_ENDPOINTS = {
    "dashboard", "messages", "settings", "logout", "static",
    "login", "index", "impact", "request_access",
    "raise_complaint", "complaint_submitted", "complaints_list",
    "emergency_contacts", "schemes_list", "acts_and_laws",
    "web_manifest", "service_worker", "offline_page",
}


@app.before_request
def gate_unclassified_viewers():
    if session.get("role") == "viewer" and request.endpoint not in VIEWER_ALLOWED_ENDPOINTS:
        flash("Your account is pending role classification by an admin -- you'll get full access once that's done.", "error")
        return redirect(url_for("dashboard"))


def scope_district():
    """Returns the district a non-admin/non-researcher user is restricted
    to, or None if they can see every district (admin, researcher, or
    an ngo_user somehow without an assignment)."""
    if session.get("role") == "ngo_user":
        return session.get("assigned_district")
    return None


def scope_districts():
    """Returns the list of districts a user is restricted to, or None if
    they can see every district.
      - admin -> None (everything, full control)
      - researcher / government -> None (everything, read-only -- their
        whole purpose is cross-district oversight/analysis)
      - ngo_user (legacy field officer role) -> their own single assigned_district
      - nodal_officer -> their own single assigned_district (district-level
        government enforcement contact -- same single-district shape as
        ngo_user, different job: complaints/cases/rescue coordination)
      - coordinator / ngo_admin with a personal assigned_district (this is
        the normal case for a field worker signed up today -- they're
        granted "coordinator" directly but still pick one district) ->
        that single district
      - coordinator / ngo_admin WITHOUT a personal district (a pure
        supervisor account) -> every district assigned to anyone in
        their organization (their "operational area" as a group)
      - viewer (catch-all "Other" signups) -> nothing, until an admin
        explicitly reassigns their role -- safest default when we don't
        know what the account is actually for
    """
    role = session.get("role")
    if role in ("ngo_user", "nodal_officer"):
        d = session.get("assigned_district")
        return [d] if d else []
    if role in ("coordinator", "ngo_admin"):
        own_district = session.get("assigned_district")
        if own_district:
            return [own_district]
        org_id = session.get("organization_id")
        if not org_id:
            return []
        rows = (
            db.session.query(User.assigned_district)
            .filter(User.organization_id == org_id,
                    User.assigned_district.isnot(None))
            .distinct().all()
        )
        return [r[0] for r in rows]
    if role == "viewer":
        return []
    return None


def coordinator_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user"):
            return redirect(url_for("login", next=request.path))
        if session.get("role") not in ("coordinator", "ngo_admin", "admin"):
            return render_template("error.html", active="", code=403,
                                    message="This page is for NGO coordinators and admins only."), 403
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    """Platform-wide admin only. Use for global settings that touch every
    organization at once (custom field schema, the shared admin inbox,
    the system-wide activity log) -- not for anything an org-scoped NGO
    Administrator should also be able to do."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user"):
            return redirect(url_for("login", next=request.path))
        if session.get("role") != "admin":
            return render_template("error.html", active="", code=403,
                                    message="This page is for admins only."), 403
        return view(*args, **kwargs)
    return wrapped


def admin_or_ngo_admin_required(view):
    """Platform admin OR an org-scoped NGO Administrator. Use for routes
    that manage-all-users, but where the view itself is responsible for
    scoping what an ngo_admin can see/touch to their own organization."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user"):
            return redirect(url_for("login", next=request.path))
        if session.get("role") not in ("admin", "ngo_admin"):
            return render_template("error.html", active="", code=403,
                                    message="This page is for admins only."), 403
        return view(*args, **kwargs)
    return wrapped


# Roles that can view data (per their scope, same as everyone else) but
# can never create/edit a child, case, document, or dataset. Chosen for
# "Researcher" and "Government / child protection department" signups,
# whose whole point is oversight/analysis rather than field casework --
# and for "Other", as a safe default when we don't know their purpose.
READ_ONLY_ROLES = {"researcher", "government", "viewer"}


def write_required(view):
    """Blocks the whole route for read-only roles. Use on routes that are
    entirely about creating/editing something (the add-child form, edit
    forms, document/dataset uploads) -- as opposed to routes that mix a
    read view with an occasional write action, which should instead call
    block_if_read_only() inside just the POST branch."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user"):
            return redirect(url_for("login", next=request.path))
        if session.get("role") in READ_ONLY_ROLES:
            return render_template("error.html", active="", code=403,
                                    message="Your role has read-only access to this system. "
                                            "Contact an admin if you need to add or edit records."), 403
        return view(*args, **kwargs)
    return wrapped


def block_if_read_only():
    """Call at the top of a POST branch on a mixed read/write route
    (e.g. a detail page with an inline reply/status-change form). Returns
    a 403 response to return immediately, or None if the request may
    proceed."""
    if session.get("role") in READ_ONLY_ROLES:
        return render_template("error.html", active="", code=403,
                                message="Your role has read-only access to this system. "
                                        "Contact an admin if you need to add or edit records."), 403
    return None


@app.context_processor
def inject_message_badge():
    """Makes 'unread_messages', 'is_read_only', and role display names
    available in every template without touching every single route."""
    base = {"nodal_officer_label": NODAL_OFFICER_LABEL, "nodal_officer_label_short": NODAL_OFFICER_LABEL_SHORT}
    if not session.get("user"):
        return base
    role = session.get("role")
    if role == "admin":
        count = Message.query.filter(Message.channel == "admin", Message.recipient.is_(None),
                                      Message.is_read == False).count()  # noqa: E712
    elif role in ("coordinator", "ngo_admin"):
        # Unread messages sitting in the "district coordinator" pool for
        # any District Child Protection Officer this coordinator covers,
        # plus any reply addressed to them personally.
        districts = scope_districts()
        pool_count = 0
        if districts:
            officer_usernames = [u.username for u in User.query.filter(
                User.role == "nodal_officer", User.assigned_district.in_(districts)).all()]
            if officer_usernames:
                pool_count = Message.query.filter(Message.channel == "coordinator",
                                                    Message.thread_user.in_(officer_usernames),
                                                    Message.recipient.is_(None),
                                                    Message.is_read == False).count()  # noqa: E712
        personal_count = Message.query.filter_by(recipient=session.get("user"), is_read=False).count()
        count = pool_count + personal_count
        base["unread_messages_pool"] = pool_count
        base["unread_messages_personal"] = personal_count
    else:
        count = Message.query.filter_by(thread_user=session.get("user"),
                                         recipient=session.get("user"), is_read=False).count()
    return {**base, "unread_messages": count, "is_read_only": role in READ_ONLY_ROLES}


# ---------------------------------------------------------------
# Public pages
# ---------------------------------------------------------------

@app.route("/")
def index():
    # Aggregate-only public figures (no individual records) for the hero impact card.
    try:
        total = db.session.query(db.func.count(Child.child_id)).scalar() or 0
        flagged = db.session.query(db.func.count(RiskScore.score_id)).filter(
            RiskScore.risk_label.in_(("High", "Critical"))).scalar() or 0
        districts = db.session.query(db.func.count(db.func.distinct(Family.district))).scalar() or 0
        hero_stats = {"children": total, "flagged": flagged, "districts": districts,
                      "pct": round(100 * flagged / total, 1) if total else 0}
    except Exception:
        hero_stats = None
    return render_template("index.html", active="home", nodal_officer_label=NODAL_OFFICER_LABEL,
                            nodal_officer_label_short=NODAL_OFFICER_LABEL_SHORT, hero_stats=hero_stats)


@app.route("/impact")
def impact():
    return render_template("impact.html", active="impact")


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    # "portal" is purely cosmetic (which heading/copy to show + which
    # button was clicked on the landing page) -- actual access is always
    # decided by the account's real role, never by this query param.
    portal = request.values.get("portal", "user")
    if portal not in ("admin", "user", "officer"):
        portal = "user"
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        account = User.query.filter(db.or_(User.username == username, User.email == username)).first()
        if account and check_password_hash(account.password_hash, password):
            if not account.is_active:
                error = "Your account is awaiting admin approval."
            elif portal == "admin" and account.role != "admin":
                error = "That account doesn't have admin access. Use the User login instead."
            elif portal == "officer" and account.role != "nodal_officer":
                error = f"That account isn't a {NODAL_OFFICER_LABEL} account. Use the User login instead."
            else:
                session["user"] = account.username
                session["role"] = account.role
                session["name"] = account.full_name
                session["assigned_district"] = account.assigned_district
                session["organization_id"] = account.organization_id
                session["organization_name"] = account.organization.name if account.organization else None
                account.last_login_at = dt.datetime.utcnow()
                db.session.commit()
                log_activity(account.username, "login")
                default_home = url_for("enforcement_console") if account.role == "nodal_officer" else url_for("dashboard")
                next_url = request.args.get("next") or default_home
                return redirect(next_url)
        else:
            error = "That username or password isn't right."
    return render_template("login.html", active="login", error=error, portal=portal,
                            nodal_officer_label=NODAL_OFFICER_LABEL,
                            nodal_officer_label_short=NODAL_OFFICER_LABEL_SHORT)


@app.route("/logout")
def logout():
    if session.get("user"):
        log_activity(session["user"], "logout")
    session.clear()
    return redirect(url_for("index"))


@app.route("/request-access", methods=["GET", "POST"])
def request_access():
    districts = all_known_districts()

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        org = request.form.get("org", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        role_choice = request.form.get("role", "NGO field worker")
        # SECURITY: a public signup form must never be able to grant real
        # admin access on its own. There's now a single NGO-side self-signup
        # tier -- "NGO field worker" -- which is granted the "coordinator"
        # role directly (full read/write, not district-locked). The old
        # separate "NGO Coordinator" / "NGO Administrator" self-signup tiers
        # were removed; an existing admin can still promote someone to
        # ngo_admin or admin from /admin/users after review if a role that
        # senior is genuinely warranted.
        role_map = {
            "NGO field worker": "coordinator",
            "Government / child protection department": "government",
            "Researcher": "researcher",
        }
        role = role_map.get(role_choice, "viewer")  # "Other" (or anything unrecognized) -> read-only, no district scope, until an admin classifies them
        assigned_district = request.form.get("assigned_district") or None
        if role not in ("ngo_user", "coordinator"):
            assigned_district = None  # admins/researchers/government see everything by default

        if len(password) < 6:
            flash("Password must be at least 6 characters.")
            return render_template("request_access.html", active="login", submitted=False, districts=districts)
        if not name or not email:
            flash("Name and email are required.")
            return render_template("request_access.html", active="login", submitted=False, districts=districts)
        if role in ("ngo_user", "coordinator") and not assigned_district:
            flash("NGO field workers must select the district they work in.")
            return render_template("request_access.html", active="login", submitted=False, districts=districts)
        if role in ("ngo_user", "coordinator") and not org:
            flash("Field workers and coordinators must enter their organization name.")
            return render_template("request_access.html", active="login", submitted=False, districts=districts)
        if email and User.query.filter_by(email=email).first():
            flash("That email already has a pending or active account. Try logging in, or use a different email.")
            return render_template("request_access.html", active="login", submitted=False, districts=districts)

        organization_id = None
        if org:
            organization = Organization.query.filter(db.func.lower(Organization.name) == org.lower()).first()
            if not organization:
                organization = Organization(name=org)
                db.session.add(organization)
                db.session.flush()
            organization_id = organization.org_id

        username = (email.split("@")[0] if email else name.lower().replace(" ", "")) or f"user{uuid.uuid4().hex[:6]}"
        while User.query.filter_by(username=username).first():
            username = f"{username}{uuid.uuid4().hex[:4]}"

        db.session.add(User(username=username, password_hash=generate_password_hash(password),
                             full_name=name or username, email=email or None,
                             role=role, requested_role=role_choice, organization_id=organization_id,
                             assigned_district=assigned_district, is_active=False))
        db.session.commit()
        log_activity(username, "request_access", f"requested={role_choice} -> granted={role}, org={org}, district={assigned_district}")
        return render_template("request_access.html", active="login", submitted=True, name=name, username=username)

    return render_template("request_access.html", active="login", submitted=False, districts=districts)


# ---------------------------------------------------------------
# Public complaints ("Raise a Complaint") -- no login required
# ---------------------------------------------------------------

COMPLAINT_UPLOAD_DIR = os.path.join("uploads", "complaints")

# Reference material for the public "Acts & Laws" page. Summaries are ours;
# always point to the actual government source for the authoritative text
# rather than hosting/reproducing it ourselves.
ACTS_AND_LAWS = [
    {
        "title": "The Child Labour (Prohibition and Regulation) Amendment Act, 2016",
        "year": "2016",
        "summary": "Bans employing children under 14 in any occupation (with narrow family-business "
                    "exceptions), introduces the 14-18 'adolescent' category barred from hazardous work, "
                    "and funds district-level rehabilitation for rescued children.",
        "link": "https://labour.gov.in/sites/default/files/the_child_labour_prohibition_and_regulation_amendment_act_2016_0.pdf",
    },
    {
        "title": "The Child and Adolescent Labour (Prohibition and Regulation) Act, 1986",
        "year": "1986",
        "summary": "The original Act this platform is built to help enforce -- prohibits child labour in "
                    "hazardous occupations/processes and regulates working conditions elsewhere.",
        "link": "https://labour.gov.in/childlabour/legislative-provisions",
    },
    {
        "title": "Child Labour (Prohibition & Regulation) Amendment Rules, 2017",
        "year": "2017",
        "summary": "Procedural rules under the 1986/2016 Act -- how rescues, rehabilitation fund "
                    "payments, and penalties are actually administered at district level.",
        "link": "https://labour.gov.in/childlabour/legislative-provisions",
    },
    {
        "title": "Right of Children to Free and Compulsory Education (RTE) Act, 2009",
        "year": "2009",
        "summary": "Guarantees free, compulsory education for children aged 6-14 -- the legal basis for "
                    "treating school dropout as an early-warning sign of child labour risk.",
        "link": "https://dsel.education.gov.in/rte",
    },
    {
        "title": "Juvenile Justice (Care and Protection of Children) Act, 2015",
        "year": "2015",
        "summary": "Governs how a rescued or at-risk child is cared for and rehabilitated, including the "
                    "role of Child Welfare Committees this platform's complaints ultimately feed into.",
        "link": "https://cara.wcd.gov.in/PDF/JJ%20act%202015.pdf",
    },
    {
        "title": "Protection of Children from Sexual Offences (POCSO) Act, 2012",
        "year": "2012",
        "summary": "Relevant where a labour situation involves abuse -- defines offences and mandatory "
                    "reporting obligations for anyone aware of such a case.",
        "link": "https://cara.wcd.gov.in/PDF/POCSO%20Act,%202012.pdf",
    },
]


def save_complaint_attachment(file):
    if not file or file.filename == "":
        return None, None
    safe = secure_filename(file.filename)
    stored_name = f"{uuid.uuid4().hex[:12]}_{safe}"
    os.makedirs(COMPLAINT_UPLOAD_DIR, exist_ok=True)
    path = os.path.join(COMPLAINT_UPLOAD_DIR, stored_name)
    file.save(path)
    return path, safe


@app.route("/complaint", methods=["GET", "POST"])
def raise_complaint():
    """Public, no-login complaint intake. Anyone -- a neighbour, a teacher,
    the child themselves -- can report a suspected child labour situation
    and gets back a tracking code, without ever needing an account."""
    if request.method == "POST":
        is_anonymous = request.form.get("is_anonymous") == "on"
        description = request.form.get("description", "").strip()
        complaint_type = request.form.get("complaint_type") or "Other"
        if not description:
            flash("Please describe the situation before submitting.", "error")
            return render_template("raise_complaint.html", active="complaint",
                                    complaint_types=COMPLAINT_TYPES, form=request.form)

        attachment_path, attachment_name = save_complaint_attachment(request.files.get("attachment"))

        age_raw = request.form.get("child_age", "").strip()
        child_age = int(age_raw) if age_raw.isdigit() else None

        complaint = Complaint(
            complaint_code=next_complaint_code(),
            is_anonymous=is_anonymous,
            complainant_name=None if is_anonymous else request.form.get("complainant_name", "").strip(),
            complainant_contact=None if is_anonymous else request.form.get("complainant_contact", "").strip(),
            state=request.form.get("state", "").strip(),
            district=request.form.get("district", "").strip(),
            village_area=request.form.get("village_area", "").strip(),
            address=request.form.get("address", "").strip(),
            child_name=request.form.get("child_name", "").strip(),
            child_age=child_age,
            child_gender=request.form.get("child_gender", "").strip(),
            complaint_type=complaint_type,
            description=description,
            attachment_path=attachment_path,
            attachment_name=attachment_name,
            source="staff" if session.get("user") else "public",
            submitted_by=session.get("user"),
        )
        db.session.add(complaint)
        db.session.commit()
        log_activity(session.get("user") or "public", "complaint_raised",
                     f"code={complaint.complaint_code} type={complaint_type}")
        contacts = EmergencyContact.query.filter(
            db.or_(EmergencyContact.district == complaint.district, EmergencyContact.district.is_(None)),
            EmergencyContact.is_active == True,  # noqa: E712
        ).order_by(EmergencyContact.contact_type).all()
        return render_template("complaint_submitted.html", active="complaint", complaint=complaint, contacts=contacts)

    return render_template("raise_complaint.html", active="complaint",
                            complaint_types=COMPLAINT_TYPES, form={})


@app.route("/complaints")
@login_required
def complaints_list():
    """Read view for logged-in staff. Every complaint is a potential
    child-protection lead, so unlike children/cases this is deliberately
    NOT district-scoped -- everyone with an account can see the full
    queue and pick up a lead outside their usual area."""
    status_filter = request.args.get("status", "All")
    q = Complaint.query
    if status_filter != "All":
        q = q.filter(Complaint.status == status_filter)
    complaints = q.order_by(Complaint.created_at.desc()).limit(200).all()
    counts = {s: Complaint.query.filter_by(status=s).count() for s in COMPLAINT_STATUSES}
    return render_template("complaints_list.html", active="complaints", complaints=complaints,
                            status_filter=status_filter, counts=counts, is_admin=session.get("role") == "admin")


@app.route("/admin/complaints", methods=["GET", "POST"])
@login_required
def admin_complaints():
    role = session.get("role")
    if role not in ("admin", "ngo_admin", "nodal_officer"):
        return render_template("error.html", active="", code=403,
                                message=f"This page is for admins and {NODAL_OFFICER_LABEL}s only."), 403
    my_district = session.get("assigned_district") if role == "nodal_officer" else None

    if request.method == "POST":
        blocked = block_if_read_only()
        if blocked:
            return blocked
        complaint = Complaint.query.get(request.form.get("complaint_id", type=int))
        if complaint and my_district and complaint.district != my_district:
            return render_template("error.html", active="", code=403,
                                    message="That complaint isn't in your district."), 403
        if complaint:
            complaint.status = request.form.get("status", complaint.status)
            complaint.priority = request.form.get("priority", complaint.priority)
            complaint.assigned_to = request.form.get("assigned_to", "").strip() or None
            complaint.resolution_notes = request.form.get("resolution_notes", "").strip() or None
            db.session.commit()
            log_activity(session.get("user"), "complaint_updated",
                         f"code={complaint.complaint_code} status={complaint.status}")
            flash(f"Complaint {complaint.complaint_code} updated.", "success")
        return redirect(url_for("admin_complaints", status=request.args.get("status", "All")))

    status_filter = request.args.get("status", "All")
    q = Complaint.query
    if my_district:
        q = q.filter(Complaint.district == my_district)
    if status_filter != "All":
        q = q.filter(Complaint.status == status_filter)
    complaints = q.order_by(Complaint.created_at.desc()).all()
    count_base = Complaint.query.filter(Complaint.district == my_district) if my_district else Complaint.query
    counts = {s: count_base.filter(Complaint.status == s).count() for s in COMPLAINT_STATUSES}
    counts["All"] = count_base.count()
    officers = [u.username for u in User.query.filter(User.role.in_(("ngo_user", "coordinator", "ngo_admin", "admin", "nodal_officer")),
                                                        User.is_active == True).all()]  # noqa: E712
    return render_template("admin_complaints.html", active="complaints", complaints=complaints,
                            status_filter=status_filter, counts=counts, my_district=my_district,
                            complaint_statuses=COMPLAINT_STATUSES, complaint_priorities=COMPLAINT_PRIORITIES,
                            officers=officers)


# ---------------------------------------------------------------
# Enforcement Console -- the District Child Protection Officer's (DCPO,
# role key "nodal_officer") own workspace. Deliberately its own thing
# rather than a filtered copy of the NGO dashboard: a DCPO's job is
# verifying complaints, ordering and logging inspections, coordinating
# rescue/rehabilitation, and following up on their own assigned cases
# for their district -- not running surveys or reading model analytics.
# ---------------------------------------------------------------

def nodal_officer_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user"):
            return redirect(url_for("login", next=request.path))
        if session.get("role") not in ("nodal_officer", "admin"):
            return render_template("error.html", active="", code=403,
                                    message=f"This page is for {NODAL_OFFICER_LABEL}s only."), 403
        return view(*args, **kwargs)
    return wrapped


@app.route("/enforcement")
@nodal_officer_required
def enforcement_console():
    district = session.get("assigned_district") if session.get("role") == "nodal_officer" else request.args.get("district")
    if not district:
        return render_template("error.html", active="", code=400,
                                message="No district is assigned to this account yet -- ask an admin to set one."), 400

    complaint_q = Complaint.query.filter(Complaint.district == district)
    open_complaints = complaint_q.filter(Complaint.status.in_(("New", "Under Review"))).count()
    verified_complaints = complaint_q.filter(Complaint.status == "Verified").count()

    inspection_q = Inspection.query.filter(Inspection.district == district)
    scheduled_inspections = inspection_q.filter(Inspection.status == "Scheduled").count()
    this_month_start = dt.date.today().replace(day=1)
    children_rescued_month = db.session.query(db.func.coalesce(db.func.sum(Inspection.children_rescued), 0)) \
        .filter(Inspection.district == district, Inspection.status == "Completed",
                Inspection.conducted_date >= this_month_start).scalar() or 0

    case_q = db.session.query(Case).join(Child, Case.child_id == Child.child_id) \
        .join(Family, Child.family_id == Family.family_id).filter(Family.district == district)
    open_cases = case_q.filter(Case.status.in_(("Open", "Follow-up"))).count()

    # Cases specifically assigned to this officer (by username), separate
    # from the district-wide open-case count above -- this is their own
    # personal follow-up queue, not everything happening in the district.
    my_cases_q = case_q.filter(Case.assigned_to == session.get("user"))
    my_open_cases = my_cases_q.filter(Case.status.in_(("Open", "Follow-up"))).count()
    my_recent_cases = my_cases_q.order_by(Case.priority.desc(), Case.opened_at.desc()).limit(6).all()

    recent_complaints = complaint_q.order_by(Complaint.created_at.desc()).limit(6).all()
    upcoming_inspections = inspection_q.filter(Inspection.status == "Scheduled") \
        .order_by(Inspection.scheduled_date.asc()).limit(6).all()

    district_contacts = EmergencyContact.query.filter(
        db.or_(EmergencyContact.district == district, EmergencyContact.district.is_(None)),
        EmergencyContact.is_active == True,  # noqa: E712
    ).order_by(EmergencyContact.contact_type).all()

    # NGO coordinators/administrators who cover this district -- the
    # officer's point of contact for handing off or following up on a
    # case with the NGO side, surfaced right on their console.
    district_coordinators = User.query.filter(
        User.role.in_(("coordinator", "ngo_admin")), User.is_active == True,  # noqa: E712
        db.or_(User.assigned_district == district,
               User.user_id.in_(
                   db.session.query(User.user_id).join(
                       Organization, User.organization_id == Organization.org_id
                   ).filter(User.role == "ngo_admin", User.assigned_district.is_(None))
               ))
    ).order_by(User.full_name).all()

    return render_template("enforcement_console.html", active="enforcement", district=district,
                            open_complaints=open_complaints, verified_complaints=verified_complaints,
                            scheduled_inspections=scheduled_inspections, children_rescued_month=children_rescued_month,
                            open_cases=open_cases, my_open_cases=my_open_cases, my_recent_cases=my_recent_cases,
                            recent_complaints=recent_complaints, upcoming_inspections=upcoming_inspections,
                            district_contacts=district_contacts, district_coordinators=district_coordinators)


@app.route("/enforcement/inspections", methods=["GET", "POST"])
@nodal_officer_required
def enforcement_inspections():
    district = session.get("assigned_district") if session.get("role") == "nodal_officer" else request.args.get("district")
    if not district:
        return render_template("error.html", active="", code=400,
                                message="No district is assigned to this account yet -- ask an admin to set one."), 400

    if request.method == "POST":
        action = request.form.get("action")
        if action == "update":
            insp = Inspection.query.get(request.form.get("inspection_id", type=int))
            if insp and insp.district == district:
                insp.status = request.form.get("status", insp.status)
                insp.children_found = request.form.get("children_found", type=int) or 0
                insp.children_rescued = request.form.get("children_rescued", type=int) or 0
                insp.findings = request.form.get("findings", "").strip() or None
                if insp.status == "Completed" and not insp.conducted_date:
                    insp.conducted_date = dt.date.today()
                db.session.commit()
                log_activity(session.get("user"), "inspection_updated", f"id={insp.inspection_id} status={insp.status}")
                flash("Inspection updated.", "success")
        else:
            scheduled = request.form.get("scheduled_date")
            db.session.add(Inspection(
                district=district,
                site_name=request.form.get("site_name", "").strip(),
                site_type=request.form.get("site_type", "Other"),
                linked_complaint_id=request.form.get("linked_complaint_id", type=int) or None,
                scheduled_date=dt.datetime.strptime(scheduled, "%Y-%m-%d").date() if scheduled else dt.date.today(),
                officer=session.get("user"),
            ))
            db.session.commit()
            log_activity(session.get("user"), "inspection_scheduled", f"site={request.form.get('site_name')}")
            flash("Inspection scheduled.", "success")
        return redirect(url_for("enforcement_inspections"))

    inspections = Inspection.query.filter_by(district=district).order_by(Inspection.scheduled_date.desc()).all()
    open_complaints = Complaint.query.filter(Complaint.district == district,
                                              Complaint.status.in_(("New", "Under Review", "Verified"))).all()
    return render_template("enforcement_inspections.html", active="enforcement", district=district,
                            inspections=inspections, open_complaints=open_complaints,
                            statuses=INSPECTION_STATUSES, site_types=INSPECTION_SITE_TYPES)


# ---------------------------------------------------------------
# Emergency contacts -- police, Childline, hospitals, CWC
# ---------------------------------------------------------------

@app.route("/acts-and-laws")
def acts_and_laws():
    """Public reference page -- no login needed. Purely informational: we
    summarize, we never reproduce the full text, and every entry links to
    the actual government source."""
    return render_template("acts_and_laws.html", active="acts", acts=ACTS_AND_LAWS)


@app.route("/emergency-contacts")
def emergency_contacts():
    """Public -- anyone in immediate danger, or reporting on someone
    else's behalf, needs this without needing to log in first."""
    district = request.args.get("district", "").strip()
    national = EmergencyContact.query.filter_by(district=None, is_active=True).order_by(EmergencyContact.contact_type).all()
    local = []
    if district:
        local = EmergencyContact.query.filter_by(district=district, is_active=True).order_by(EmergencyContact.contact_type).all()
    all_districts = all_known_districts()
    return render_template("emergency_contacts.html", active="emergency", national=national,
                            local=local, district=district, all_districts=all_districts)


@app.route("/complaints/<int:complaint_id>/attachment")
@login_required
def complaint_attachment(complaint_id):
    """Serves an uploaded complaint photo/document to logged-in staff only
    (never publicly) -- a nodal officer is further restricted to
    attachments on complaints filed in their own district."""
    complaint = Complaint.query.get_or_404(complaint_id)
    if not complaint.attachment_path or not os.path.exists(complaint.attachment_path):
        return render_template("error.html", active="", code=404,
                                message="That attachment is no longer available."), 404
    if session.get("role") == "nodal_officer" and complaint.district != session.get("assigned_district"):
        return render_template("error.html", active="", code=403,
                                message="That complaint isn't in your district."), 403
    return send_file(complaint.attachment_path, download_name=complaint.attachment_name or "attachment")


@app.route("/admin/emergency-contacts", methods=["GET", "POST"])
@admin_required
def admin_emergency_contacts():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "delete":
            c = EmergencyContact.query.get(request.form.get("contact_id", type=int))
            if c:
                db.session.delete(c)
                db.session.commit()
                flash("Contact removed.", "success")
        else:
            db.session.add(EmergencyContact(
                contact_type=request.form.get("contact_type", "Other"),
                name=request.form.get("name", "").strip(),
                phone=request.form.get("phone", "").strip(),
                district=request.form.get("district", "").strip() or None,
                address=request.form.get("address", "").strip() or None,
                notes=request.form.get("notes", "").strip() or None,
            ))
            db.session.commit()
            flash("Emergency contact added.", "success")
        log_activity(session.get("user"), "emergency_contact_update")
        return redirect(url_for("admin_emergency_contacts"))

    contacts = EmergencyContact.query.order_by(db.nulls_first(EmergencyContact.district), EmergencyContact.contact_type).all()
    all_districts = all_known_districts()
    return render_template("admin_emergency_contacts.html", active="emergency", contacts=contacts,
                            contact_types=EMERGENCY_CONTACT_TYPES, all_districts=all_districts)


# ---------------------------------------------------------------
# Government schemes
# ---------------------------------------------------------------

@app.route("/schemes")
@login_required
def schemes_list():
    category = request.args.get("category", "All")
    q = Scheme.query.filter_by(is_active=True)
    if category != "All":
        q = q.filter_by(category=category)
    schemes = q.order_by(Scheme.category, Scheme.name).all()
    return render_template("schemes_list.html", active="schemes", schemes=schemes,
                            categories=SCHEME_CATEGORIES, category=category)


@app.route("/admin/schemes", methods=["GET", "POST"])
@admin_required
def admin_schemes():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "delete":
            s = Scheme.query.get(request.form.get("scheme_id", type=int))
            if s:
                db.session.delete(s)
                db.session.commit()
                flash("Scheme removed.", "success")
        elif action == "toggle":
            s = Scheme.query.get(request.form.get("scheme_id", type=int))
            if s:
                s.is_active = not s.is_active
                db.session.commit()
        else:
            db.session.add(Scheme(
                name=request.form.get("name", "").strip(),
                description=request.form.get("description", "").strip(),
                category=request.form.get("category", "Other"),
                min_age=request.form.get("min_age", type=int) or 0,
                max_age=request.form.get("max_age", type=int) or 18,
                max_monthly_income=request.form.get("max_monthly_income", type=float) or None,
                target_group=request.form.get("target_group", "").strip() or None,
                state=request.form.get("state", "").strip() or "All India",
                official_link=request.form.get("official_link", "").strip() or None,
            ))
            db.session.commit()
            flash("Scheme added.", "success")
        log_activity(session.get("user"), "scheme_update")
        return redirect(url_for("admin_schemes"))

    schemes = Scheme.query.order_by(Scheme.category, Scheme.name).all()
    return render_template("admin_schemes.html", active="schemes", schemes=schemes,
                            categories=SCHEME_CATEGORIES)


# ---------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------

_ADV_CACHE = {}


def _dash_days():
    d = request.args.get("days", type=int)
    return d if d in (7, 14, 30, 90) else None


def load_advanced_analytics(districts, days=None):
    """Extra, real-data chart payloads for the dashboard (attendance vs
    risk, income vs risk scatter, risk factors, age x risk band, alert
    severity, risk trend, daily activity). Everything is scoped the same
    way as the rest of the dashboard -- district-limited users only ever
    see their own area; the activity series is limited to the user's own
    actions unless they are an admin."""
    def scoped(q):
        q = q.join(Family, Child.family_id == Family.family_id)
        if districts is not None:
            q = q.filter(Family.district.in_(districts))
        return q

    key = (tuple(districts) if districts is not None else None, days,
           None if session.get("role") == "admin" else session.get("user"))
    hit = _ADV_CACHE.get(key)
    if hit and time.time() - hit[0] < 60 and not request.args.get("refresh"):
        return hit[1]
    out = {}

    # 1. School attendance vs risk: avg risk score per attendance band
    att_bucket = db.case(
        (Survey.school_attendance_pct < 50, "<50%"),
        (Survey.school_attendance_pct < 70, "50-69%"),
        (Survey.school_attendance_pct < 85, "70-84%"),
        else_="85%+",
    )
    att_q = scoped(
        db.session.query(att_bucket.label("b"), db.func.avg(RiskScore.risk_score), db.func.count(Child.child_id))
        .select_from(Child)
        .join(Survey, Survey.child_id == Child.child_id)
        .join(RiskScore, RiskScore.child_id == Child.child_id)
        .filter(Survey.school_attendance_pct.isnot(None))
    ).group_by("b")
    att = {b: (round(a or 0, 1), c) for b, a, c in att_q.all()}
    order = ["<50%", "50-69%", "70-84%", "85%+"]
    out["attendance_risk_json"] = json.dumps({
        "labels": order,
        "risk": [att.get(b, (0, 0))[0] for b in order],
        "count": [att.get(b, (0, 0))[1] for b in order],
    })

    # 2. Income vs risk scatter (random sample so the plot stays readable)
    sc_q = scoped(
        db.session.query(Family.monthly_income, RiskScore.risk_score, RiskScore.risk_label, Child.child_id)
        .select_from(Child).join(RiskScore, RiskScore.child_id == Child.child_id)
        .filter(Family.monthly_income.isnot(None))
    ).order_by(db.func.random()).limit(400)
    pts = {l: [] for l in RISK_BANDS}
    for inc, risk, label, cid in sc_q.all():
        if label in pts:
            pts[label].append({"x": round(inc or 0), "y": round(risk, 1), "id": cid})
    out["income_scatter_json"] = json.dumps(pts)

    # 3. Age group x risk band (stacked)
    age_bucket = db.case((Child.age <= 9, "5-9"), (Child.age <= 13, "10-13"), else_="14-17")
    ar_q = scoped(
        db.session.query(age_bucket.label("b"), RiskScore.risk_label, db.func.count(Child.child_id))
        .select_from(Child).join(RiskScore, RiskScore.child_id == Child.child_id)
    ).group_by("b", RiskScore.risk_label)
    ar = {}
    for b, label, c in ar_q.all():
        ar.setdefault(label, {})[b] = c
    ages = ["5-9", "10-13", "14-17"]
    out["age_risk_json"] = json.dumps({
        "labels": ages,
        "series": {l: [ar.get(l, {}).get(b, 0) for b in ages] for l in RISK_BANDS},
    })

    # 4. Risk-factor analysis: avg risk with vs without each household factor
    factors = [
        ("Migrant family", Family.migration_status == "Migrant"),
        ("Dropped out of school", Employment.dropout == True),  # noqa: E712
        ("No govt. scheme", Family.government_scheme == False),  # noqa: E712
        ("No internet", Family.has_internet == False),  # noqa: E712
        ("Disability", Child.disability == True),  # noqa: E712
        ("Previously employed", Child.previous_employment == True),  # noqa: E712
    ]
    fac_labels, fac_with, fac_without, fac_n = [], [], [], []
    for label, cond in factors:
        row = scoped(
            db.session.query(
                db.func.avg(db.case((cond, RiskScore.risk_score))),
                db.func.avg(db.case((db.not_(cond), RiskScore.risk_score))),
                db.func.sum(db.case((cond, 1), else_=0)),
            ).select_from(Child)
            .join(RiskScore, RiskScore.child_id == Child.child_id)
            .outerjoin(Employment, Employment.child_id == Child.child_id)
        ).one()
        if row[0] is None:
            continue
        fac_labels.append(label)
        fac_with.append(round(row[0], 1))
        fac_without.append(round(row[1] or 0, 1))
        fac_n.append(int(row[2] or 0))
    out["factor_json"] = json.dumps({"labels": fac_labels, "with": fac_with, "without": fac_without, "n": fac_n})

    # 5. Alerts by severity
    sev_q = scoped(
        db.session.query(Alert.severity, db.func.count(Alert.alert_id))
        .select_from(Alert).join(Child, Child.child_id == Alert.child_id)
    ).group_by(Alert.severity)
    if days:
        sev_q = sev_q.filter(Alert.created_at >= dt.datetime.utcnow() - dt.timedelta(days=days))
    sev = dict(sev_q.all())
    sev_order = ["Low", "Medium", "High", "Critical"]
    out["alert_sev_json"] = json.dumps({"labels": sev_order, "values": [sev.get(x, 0) for x in sev_order]})

    # 6. Risk trend: avg score + count of High/Critical scored per month
    m = db.func.strftime("%Y-%m", RiskScore.computed_at)
    tr_q = scoped(
        db.session.query(
            m.label("m"), db.func.avg(RiskScore.risk_score),
            db.func.sum(db.case((RiskScore.risk_label.in_(("High", "Critical")), 1), else_=0)),
        ).select_from(Child).join(RiskScore, RiskScore.child_id == Child.child_id)
    ).group_by("m").order_by("m")
    rows = tr_q.all()
    out["risk_trend_json"] = json.dumps({
        "labels": [r[0] for r in rows], "avg": [round(r[1] or 0, 1) for r in rows],
        "high": [int(r[2] or 0) for r in rows],
    })

    # 7. Daily activity, last 30 days (own actions unless admin)
    span = days or 30
    since = dt.datetime.utcnow() - dt.timedelta(days=span - 1)
    d = db.func.strftime("%Y-%m-%d", ActivityLog.created_at)
    act_q = db.session.query(d.label("d"), db.func.count(ActivityLog.log_id)).filter(ActivityLog.created_at >= since)
    if session.get("role") != "admin":
        act_q = act_q.filter(ActivityLog.username == session.get("user"))
    act = dict(act_q.group_by("d").all())
    day_keys = [(since + dt.timedelta(days=i)).strftime("%Y-%m-%d") for i in range(span)]
    out["activity_json"] = json.dumps({"labels": [x[5:] for x in day_keys], "values": [act.get(x, 0) for x in day_keys]})
    _ADV_CACHE[key] = (time.time(), out)
    return out


def load_analytics_extras(districts):
    """Extra real-data chart payloads for the Analytics page (scoped like the rest)."""
    q = (db.session.query(Child.age, Child.gender, Family.district, Family.monthly_income,
                          Family.migration_status, Employment.working_hours, Employment.dropout,
                          Survey.school_attendance_pct, RiskScore.risk_score, RiskScore.risk_label)
         .select_from(Child).join(Family, Child.family_id == Family.family_id)
         .join(RiskScore, RiskScore.child_id == Child.child_id)
         .outerjoin(Employment, Employment.child_id == Child.child_id)
         .outerjoin(Survey, Survey.child_id == Child.child_id))
    if districts is not None:
        q = q.filter(Family.district.in_(districts))
    df = pd.DataFrame(q.all(), columns=["age", "gender", "district", "income", "migration",
                                        "hours", "dropout", "attendance", "risk", "label"])
    empty = {"has_data": False}
    if df.empty:
        return {"extras_json": json.dumps(empty)}
    bands = list(RISK_BANDS)
    out = {"has_data": True}

    g = df.groupby(["gender", "label"]).size().unstack(fill_value=0).reindex(columns=bands, fill_value=0)
    out["gender_mix"] = {"labels": list(g.index), "series": {b: [int(x) for x in g[b]] for b in bands}}

    inc = pd.cut(df["income"].fillna(0), [-1, 5000, 10000, 15000, 25000, 1e9],
                 labels=["<5k", "5-10k", "10-15k", "15-25k", "25k+"])
    r = df.groupby(inc, observed=False)["risk"].agg(["mean", "count"])
    out["income"] = {"labels": [str(i) for i in r.index], "avg": [round(float(x), 1) if x == x else 0 for x in r["mean"]],
                     "count": [int(x) for x in r["count"]]}

    w = df[df["hours"].fillna(0) > 0]
    hb = pd.cut(w["hours"], [0, 2, 4, 6, 8, 24], labels=["<=2h", "2-4h", "4-6h", "6-8h", "8h+"])
    r = w.groupby(hb, observed=False)["risk"].agg(["mean", "count"])
    out["hours"] = {"labels": [str(i) for i in r.index], "avg": [round(float(x), 1) if x == x else 0 for x in r["mean"]],
                    "count": [int(x) for x in r["count"]]}

    ab = pd.cut(df["attendance"].dropna(), [-1, 40, 60, 80, 101], labels=["<40%", "40-60%", "60-80%", "80%+"])
    out["attendance"] = {"labels": ["<40%", "40-60%", "60-80%", "80%+"],
                         "values": [int(x) for x in ab.value_counts().reindex(["<40%", "40-60%", "60-80%", "80%+"]).fillna(0)]}

    d = df.groupby("age")["dropout"].apply(lambda x: round(100 * float(x.fillna(False).astype(bool).mean()), 1))
    out["dropout_age"] = {"labels": [int(a) for a in d.index], "values": [float(v) for v in d.values]}

    dd = df.assign(hi=df["label"].isin(["High", "Critical"])).groupby("district")["hi"].agg(["mean", "count"])
    dd = dd[dd["count"] >= 5].sort_values("mean", ascending=False).head(10)
    out["district_hi"] = {"labels": list(dd.index), "values": [round(100 * float(x), 1) for x in dd["mean"]]}

    m = df.groupby(df["migration"].fillna("Unknown"))["risk"].agg(["mean", "count"])
    out["migration"] = {"labels": list(m.index), "avg": [round(float(x), 1) for x in m["mean"]],
                        "count": [int(x) for x in m["count"]]}
    return {"extras_json": json.dumps(out)}


def load_dashboard_data(advanced=False):
    with open("reports/model_comparison.json") as f:
        model_report = json.load(f)
    with open("reports/shap_explanations.json") as f:
        shap_report = json.load(f)

    districts = scope_districts()
    # Dashboard district filter: only ever narrows what the user may already see.
    requested_district = request.args.get("district", "").strip()
    if requested_district and (districts is None or requested_district in districts):
        districts = [requested_district]

    total_children_q = db.session.query(db.func.count(Child.child_id)).join(Family, Child.family_id == Family.family_id)
    district_count_q = db.session.query(db.func.count(db.distinct(Family.district)))
    risk_rows_q = (
        db.session.query(RiskScore.risk_label, db.func.count(RiskScore.child_id))
        .join(Child, Child.child_id == RiskScore.child_id)
        .join(Family, Child.family_id == Family.family_id)
        .group_by(RiskScore.risk_label)
    )
    district_q = (
        db.session.query(Family.district, db.func.avg(RiskScore.risk_score), db.func.count(Child.child_id))
        .join(Child, Child.family_id == Family.family_id)
        .join(RiskScore, RiskScore.child_id == Child.child_id)
        .group_by(Family.district)
        .order_by(db.func.avg(RiskScore.risk_score).desc())
    )
    industry_q = (
        db.session.query(Employment.industry, db.func.count(Employment.employment_id))
        .join(Child, Child.child_id == Employment.child_id)
        .join(Family, Child.family_id == Family.family_id)
        .filter(Employment.industry != "None")
        .group_by(Employment.industry)
        .order_by(db.func.count(Employment.employment_id).desc())
    )
    gender_q = (
        db.session.query(Child.gender, db.func.avg(Survey.school_attendance_pct), db.func.avg(RiskScore.risk_score))
        .join(Family, Child.family_id == Family.family_id)
        .join(Survey, Survey.child_id == Child.child_id)
        .join(RiskScore, RiskScore.child_id == Child.child_id)
        .group_by(Child.gender)
    )
    alert_q = db.session.query(db.func.count(Alert.alert_id)).join(Child, Child.child_id == Alert.child_id).join(
        Family, Child.family_id == Family.family_id).filter(Alert.status == "New")
    case_q = db.session.query(db.func.count(Case.case_id)).join(Child, Child.child_id == Case.child_id).join(
        Family, Child.family_id == Family.family_id).filter(Case.status != "Closed")

    if districts is not None:
        total_children_q = total_children_q.filter(Family.district.in_(districts))
        district_count_q = district_count_q.filter(Family.district.in_(districts))
        risk_rows_q = risk_rows_q.filter(Family.district.in_(districts))
        district_q = district_q.filter(Family.district.in_(districts))
        industry_q = industry_q.filter(Family.district.in_(districts))
        gender_q = gender_q.filter(Family.district.in_(districts))
        alert_q = alert_q.filter(Family.district.in_(districts))
        case_q = case_q.filter(Family.district.in_(districts))

    total_children = total_children_q.scalar() or 0
    district_count = district_count_q.scalar() or 0

    risk_counts = {label: 0 for label in RISK_BANDS}
    for label, count in risk_rows_q.all():
        if label in risk_counts:
            risk_counts[label] = count

    district_ranking = []
    for name, avg, count in district_q.limit(10).all():
        avg = round(avg, 1)
        color = (RISK_COLORS["Low"] if avg <= 30 else RISK_COLORS["Medium"] if avg <= 60
                 else RISK_COLORS["High"] if avg <= 80 else RISK_COLORS["Critical"])
        district_ranking.append({"district": name, "count": count, "avg_risk": avg, "color": color})

    # A ranking across districts is only meaningful once you can see more
    # than one -- a single-district field worker just gets one row and a
    # 100%-full bar, which tells them nothing. For that case, rank their
    # own villages instead so the panel is actually useful to them.
    village_ranking = None
    if districts is not None and len(districts) == 1:
        village_q = (
            db.session.query(Family.village, db.func.avg(RiskScore.risk_score), db.func.count(Child.child_id))
            .join(Child, Child.family_id == Family.family_id)
            .join(RiskScore, RiskScore.child_id == Child.child_id)
            .filter(Family.district == districts[0])
            .group_by(Family.village)
            .order_by(db.func.avg(RiskScore.risk_score).desc())
            .limit(10)
        )
        village_ranking = []
        for name, avg, count in village_q.all():
            avg = round(avg, 1)
            color = (RISK_COLORS["Low"] if avg <= 30 else RISK_COLORS["Medium"] if avg <= 60
                     else RISK_COLORS["High"] if avg <= 80 else RISK_COLORS["Critical"])
            village_ranking.append({"village": name, "count": count, "avg_risk": avg, "color": color})

    results = model_report["results"]
    best_model = model_report["best_model"]
    model_labels = list(results.keys())
    model_chart = {"labels": model_labels,
                   "accuracy": [results[m]["accuracy"] for m in model_labels],
                   "auc": [results[m]["roc_auc"] for m in model_labels]}

    industry_rows = industry_q.limit(6).all()
    industry_chart = {"labels": [r[0] for r in industry_rows], "values": [r[1] for r in industry_rows]}

    shap_top = shap_report["global_importance"][:8]
    shap_chart = {"labels": [s["feature"].replace("cat__", "").replace("num__", "").replace("_", " ")[:26] for s in shap_top],
                  "values": [s["mean_abs_shap"] for s in shap_top]}

    gender_labels, gender_attendance, gender_risk = [], [], []
    for gender, attendance, risk in gender_q:
        gender_labels.append(gender)
        gender_attendance.append(round(attendance or 0, 1))
        gender_risk.append(round(risk or 0, 1))
    gender_chart = {"labels": gender_labels, "attendance": gender_attendance, "risk": gender_risk}

    alert_open = alert_q.scalar() or 0
    cases_open = case_q.scalar() or 0
    complaints_new = Complaint.query.filter(Complaint.status.in_(("New", "Under Review"))).count()

    # Registrations over time -- when children were added to the system,
    # grouped by month. Gives the dashboard a sense of momentum/growth
    # instead of only a single point-in-time snapshot.
    month_expr = db.func.strftime("%Y-%m", Child.created_at)
    trend_q = (
        db.session.query(month_expr.label("month"), db.func.count(Child.child_id))
        .join(Family, Child.family_id == Family.family_id)
        .group_by("month").order_by("month")
    )
    if districts is not None:
        trend_q = trend_q.filter(Family.district.in_(districts))
    trend_rows = trend_q.all()
    trend_chart = {"labels": [r[0] for r in trend_rows], "values": [r[1] for r in trend_rows]}

    # Age distribution -- a quick read on who's actually in the system
    # (are these mostly teenagers close to working age, or younger kids
    # at risk of being pulled out of school early?).
    age_bucket = db.case(
        (Child.age <= 9, "5-9"), (Child.age <= 13, "10-13"), else_="14-17",
    )
    age_q = (
        db.session.query(age_bucket.label("bucket"), db.func.count(Child.child_id))
        .join(Family, Child.family_id == Family.family_id)
        .group_by("bucket")
    )
    if districts is not None:
        age_q = age_q.filter(Family.district.in_(districts))
    age_counts = dict(age_q.all())
    age_chart = {"labels": ["5-9", "10-13", "14-17"],
                 "values": [age_counts.get(b, 0) for b in ["5-9", "10-13", "14-17"]]}

    # Admin-only: a cross-organization roster overview. Not district-
    # scoped like everything else above (an org's staff can be spread
    # across several districts) -- this is specifically "how is each
    # NGO we work with staffed right now", which only makes sense for
    # someone who can see every organization at once.
    org_overview = None
    if session.get("role") == "admin":
        org_overview = []
        for org in Organization.query.order_by(Organization.name).all():
            members = User.query.filter_by(organization_id=org.org_id).all()
            org_overview.append({
                "name": org.name,
                "total": len(members),
                "active": sum(1 for m in members if m.is_active),
                "field_workers": sum(1 for m in members if m.role == "ngo_user"),
                "coordinators": sum(1 for m in members if m.role == "coordinator"),
                "ngo_admins": sum(1 for m in members if m.role == "ngo_admin"),
                "districts": sorted({m.assigned_district for m in members if m.assigned_district}),
            })
        unassigned_pending = User.query.filter_by(is_active=False).count()

    # Case & complaint pipeline breakdowns -- how work is actually
    # distributed across stages, not just a single "open" count. Scoped
    # the same way everything else on this dashboard is.
    case_status_q = (
        db.session.query(Case.status, db.func.count(Case.case_id))
        .join(Child, Child.child_id == Case.child_id)
        .join(Family, Child.family_id == Family.family_id)
        .group_by(Case.status)
    )
    if districts is not None:
        case_status_q = case_status_q.filter(Family.district.in_(districts))
    case_status_counts = dict(case_status_q.all())
    case_pipeline_chart = {"labels": CASE_STATUSES,
                            "values": [case_status_counts.get(s, 0) for s in CASE_STATUSES]}

    complaint_status_counts = dict(
        db.session.query(Complaint.status, db.func.count(Complaint.complaint_id)).group_by(Complaint.status).all()
    )
    complaint_pipeline_chart = {"labels": COMPLAINT_STATUSES,
                                 "values": [complaint_status_counts.get(s, 0) for s in COMPLAINT_STATUSES]}

    return {
        "total_children": total_children, "district_count": district_count,
        "risk_counts": risk_counts, "risk_counts_json": json.dumps(risk_counts),
        "district_ranking": district_ranking, "village_ranking": village_ranking, "best_model": best_model,
        "best_accuracy": round(results[best_model]["accuracy"] * 100, 1),
        "best_auc": results[best_model]["roc_auc"],
        "model_chart_json": json.dumps(model_chart),
        "industry_chart_json": json.dumps(industry_chart),
        "shap_chart_json": json.dumps(shap_chart),
        "gender_chart_json": json.dumps(gender_chart),
        "trend_chart_json": json.dumps(trend_chart),
        "age_chart_json": json.dumps(age_chart),
        "case_pipeline_json": json.dumps(case_pipeline_chart),
        "complaint_pipeline_json": json.dumps(complaint_pipeline_chart),
        "alert_open": alert_open,
        "cases_open": cases_open,
        "complaints_new": complaints_new,
        "recent_activity": ActivityLog.query.order_by(ActivityLog.log_id.desc()).limit(8).all(),
        "dashboard_updated_at": dt.datetime.utcnow().strftime("%H:%M:%S UTC"),
        "org_overview": org_overview,
        "pending_accounts": unassigned_pending if session.get("role") == "admin" else None,
        "scope_district": districts[0] if districts and len(districts) == 1 else None,
        "scope_districts": districts,
        "organization_name": session.get("organization_name"),
        "district_chart_json": json.dumps({
            "labels": [r["district"] for r in district_ranking],
            "values": [r["avg_risk"] for r in district_ranking],
            "colors": [r["color"] for r in district_ranking],
            "counts": [r["count"] for r in district_ranking],
            "kind": "district",
        } if not village_ranking else {
            "labels": [r["village"] for r in village_ranking],
            "values": [r["avg_risk"] for r in village_ranking],
            "colors": [r["color"] for r in village_ranking],
            "counts": [r["count"] for r in village_ranking],
            "kind": "village", "district": districts[0],
        }),
        **(load_advanced_analytics(districts, days=_dash_days()) if advanced else {}),
        **(load_role_home(districts) if advanced else {}),
    }


# ---------------------------------------------------------------
# Progressive-web-app shell (installable, works offline)
# ---------------------------------------------------------------

@app.route("/manifest.webmanifest")
def web_manifest():
    resp = jsonify({
        "name": "CLRI — Child Labour Risk Identification",
        "short_name": "CLRI",
        "start_url": "/dashboard",
        "scope": "/",
        "display": "standalone",
        "background_color": "#0E1B2E",
        "theme_color": "#16233A",
        "icons": [{"src": "/static/img/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any maskable"}],
    })
    resp.mimetype = "application/manifest+json"
    return resp


@app.route("/sw.js")
def service_worker():
    resp = send_from_directory(os.path.join(app.root_path, "static"), "sw.js", mimetype="application/javascript")
    resp.headers["Service-Worker-Allowed"] = "/"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.route("/offline")
def offline_page():
    return render_template("offline.html", active="")


# ---------------------------------------------------------------
# Command-palette search, live stream, what-if, filtered export
# ---------------------------------------------------------------

@app.route("/api/search")
@login_required
def api_search():
    q = request.args.get("q", "").strip()
    if len(q) < 2:
        return {"children": []}
    like = f"%{q}%"
    rows = (children_base_query()
            .filter(db.or_(Child.child_id.like(like), Family.village.like(like), Family.district.like(like)))
            .order_by(RiskScore.risk_score.desc()).limit(8).all())
    return {"children": [{
        "id": c.child_id, "label": f"{c.child_id} · age {c.age}, {c.gender}",
        "place": f"{f.village}, {f.district}", "score": round(r.risk_score, 1), "band": r.risk_label,
        "color": RISK_COLORS.get(r.risk_label, "#888"), "url": url_for("child_detail", child_id=c.child_id),
    } for c, f, r, _s, _e in rows]}


def _live_snapshot(districts, is_admin):
    """Headline counts + newest alert + recent activity. Used by both the
    poll endpoint and the server-sent-events stream."""
    total_q = db.session.query(db.func.count(Child.child_id)).join(Family, Child.family_id == Family.family_id)
    alert_q = db.session.query(db.func.count(Alert.alert_id)).join(Child, Alert.child_id == Child.child_id) \
        .join(Family, Child.family_id == Family.family_id).filter(Alert.status == "New")
    case_q = db.session.query(db.func.count(Case.case_id)).join(Child, Case.child_id == Child.child_id) \
        .join(Family, Child.family_id == Family.family_id).filter(Case.status.in_(("Open", "Follow-up")))
    newest_q = db.session.query(Alert).join(Child, Alert.child_id == Child.child_id) \
        .join(Family, Child.family_id == Family.family_id).filter(Alert.status == "New")
    if districts is not None:
        total_q = total_q.filter(Family.district.in_(districts))
        alert_q = alert_q.filter(Family.district.in_(districts))
        case_q = case_q.filter(Family.district.in_(districts))
        newest_q = newest_q.filter(Family.district.in_(districts))
    newest = newest_q.order_by(Alert.alert_id.desc()).first()
    recent = ActivityLog.query.order_by(ActivityLog.log_id.desc()).limit(8).all() if is_admin else []
    return {
        "ok": True,
        "updated_at": dt.datetime.utcnow().strftime("%H:%M:%S UTC"),
        "total_children": total_q.scalar() or 0,
        "alert_open": alert_q.scalar() or 0,
        "cases_open": case_q.scalar() or 0,
        "complaints_new": Complaint.query.filter(Complaint.status.in_(("New", "Under Review"))).count(),
        "latest_alert": ({"id": newest.alert_id, "severity": newest.severity, "child_id": newest.child_id,
                          "message": newest.message} if newest else None),
        "activity": [{"username": a.username, "action": a.action.replace("_", " "), "details": a.details or "",
                      "time": a.created_at.strftime("%H:%M:%S") if a.created_at else ""} for a in recent],
    }


@app.route("/api/stream")
@login_required
def api_stream():
    """Server-sent events: pushes a snapshot whenever something changed
    (checked every 5 s server-side). Ends after ~4 min; the browser's
    EventSource reconnects automatically. ?once=1 returns one snapshot."""
    if session.get("role") == "viewer":
        return {"ok": False}, 403
    districts, is_admin = scope_districts(), session.get("role") == "admin"
    once = bool(request.args.get("once"))

    def gen():
        started, last = time.time(), None
        yield "retry: 5000\n\n"
        while True:
            snap = _live_snapshot(districts, is_admin)
            fingerprint = json.dumps({k: v for k, v in snap.items() if k != "updated_at"}, sort_keys=True)
            if fingerprint != last:
                last = fingerprint
                yield f"event: snapshot\ndata: {json.dumps(snap)}\n\n"
            else:
                yield ": ping\n\n"
            if once or time.time() - started > 240:
                return
            db.session.remove()  # don't hold a stale transaction between ticks
            time.sleep(5)

    resp = Response(stream_with_context(gen()), mimetype="text/event-stream")
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["X-Accel-Buffering"] = "no"
    return resp


WHATIF_LIMITS = {
    "school_attendance_pct": (0, 100), "monthly_income": (0, 200000),
    "working_hours_per_day": (0, 12), "distance_to_school_km": (0, 30),
}
WHATIF_FLAGS = {"government_scheme", "ngo_support", "dropout"}


@app.route("/api/children/<child_id>/whatif", methods=["POST"])
@login_required
def api_child_whatif(child_id):
    """Re-scores one child with hypothetical changes (never saved). The
    figure is the trained model's at-risk probability, shown beside the
    unchanged baseline so people see the *effect* of an intervention."""
    row = children_base_query().filter(Child.child_id == child_id).first()
    if not row:
        return {"ok": False, "error": "not found"}, 404
    child, family, _score, survey, employment = row
    base = build_explain_row(child, family, survey, employment)
    changes = request.get_json(silent=True) or {}
    scenario = dict(base)
    for key, (lo, hi) in WHATIF_LIMITS.items():
        if key in changes:
            try:
                scenario[key] = max(lo, min(hi, float(changes[key])))
            except (TypeError, ValueError):
                return {"ok": False, "error": f"bad value for {key}"}, 400
    for key in WHATIF_FLAGS:
        if key in changes:
            scenario[key] = "Yes" if changes[key] else "No"
    try:
        before, after = model_probability(base), model_probability(scenario)
    except Exception as exc:  # model bundle missing / incompatible
        return {"ok": False, "error": "model unavailable"}, 503
    band = lambda v: RISK_BANDS[0] if v <= 30 else RISK_BANDS[1] if v <= 60 else RISK_BANDS[2] if v <= 80 else RISK_BANDS[3]
    return {"ok": True, "baseline": round(before, 1), "scenario": round(after, 1),
            "delta": round(after - before, 1), "band": band(after), "color": RISK_COLORS[band(after)]}


@app.route("/children/export.csv")
@login_required
def children_export_csv():
    """CSV of exactly the rows the current filters show (not just page 1)."""
    q = apply_children_filters(children_base_query(), request.args).order_by(RiskScore.risk_score.desc()).limit(50000)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["child_id", "age", "gender", "district", "village", "risk_score", "risk_label",
                "attendance_pct", "industry"])
    for child, family, score, survey, employment in q.all():
        w.writerow([child.child_id, child.age, child.gender, family.district, family.village,
                    score.risk_score, score.risk_label,
                    survey.school_attendance_pct if survey else "", employment.industry if employment else ""])
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=clri-children-filtered.csv"})


def load_role_home(districts):
    """Role-specific 'home strip' data for the dashboard: a task queue for
    field staff/coordinators/officers, a system-health panel for admins."""
    role = session.get("role")
    if role == "admin":
        last = db.session.query(db.func.max(RiskScore.computed_at)).scalar()
        version = db.session.query(RiskScore.model_version).order_by(RiskScore.score_id.desc()).limit(1).scalar()
        crit = db.session.query(db.func.count(Alert.alert_id)).filter(Alert.status == "New", Alert.severity == "Critical").scalar() or 0
        return {"home_kind": "admin", "system_health": {
            "model_version": version or "—",
            "last_scored": last.strftime("%d %b %Y %H:%M") if last else "—",
            "active_users": User.query.filter_by(is_active=True).count(),
            "critical_alerts": crit,
        }}
    today = dt.date.today()
    cq = (db.session.query(Case, Family.district).join(Child, Child.child_id == Case.child_id)
          .join(Family, Child.family_id == Family.family_id).filter(Case.status.in_(("Open", "Follow-up"))))
    aq = (db.session.query(Alert, Family.district).join(Child, Child.child_id == Alert.child_id)
          .join(Family, Child.family_id == Family.family_id)
          .filter(Alert.status == "New", Alert.severity.in_(("Critical", "High"))))
    if districts is not None:
        cq = cq.filter(Family.district.in_(districts))
        aq = aq.filter(Family.district.in_(districts))
    pri = db.case((Case.priority == "Urgent", 0), (Case.priority == "High", 1), else_=2)
    cases = cq.order_by(pri, Case.next_visit_date.is_(None), Case.next_visit_date).limit(6).all()
    alerts = aq.order_by(Alert.alert_id.desc()).limit(5).all()
    return {"home_kind": "tasks",
            "task_cases": [{"id": c.case_id, "child_id": c.child_id, "type": c.case_type, "priority": c.priority,
                            "district": d, "visit": c.next_visit_date.strftime("%d %b") if c.next_visit_date else None,
                            "overdue": bool(c.next_visit_date and c.next_visit_date < today)} for c, d in cases],
            "task_alerts": [{"id": a.alert_id, "child_id": a.child_id, "severity": a.severity,
                             "message": a.message, "district": d} for a, d in alerts]}


@app.route("/dashboard")
@login_required
def dashboard():
    if session.get("role") == "viewer":
        account = User.query.filter_by(username=session.get("user")).first()
        return render_template("viewer_pending.html", active="dashboard",
                                requested_role=account.requested_role if account else None)
    if session.get("role") == "nodal_officer":
        return redirect(url_for("enforcement_console"))
    data = load_dashboard_data(advanced=True)
    base_scope = scope_districts()
    data["filter_districts"] = (base_scope if base_scope is not None else all_known_districts())
    data["filter_district"] = request.args.get("district", "").strip()
    data["filter_days"] = _dash_days()
    scope = _scoped_districts_param()
    if session.get("role") == "admin":
        # Admin command centre: platform-wide, with model/complaint/geo analytics.
        data.update(load_admin_extras(scope, data["filter_days"]))
        return render_template("dashboard.html", active="dashboard", **data)
    # Everyone else gets the separate, area-scoped user dashboard.
    data.update(load_user_extras(scope, data["filter_days"]))
    return render_template("dashboard_user.html", active="dashboard", **data)


@app.route("/api/dashboard/live")
@login_required
def api_dashboard_live():
    """Polling fallback for browsers/proxies where the SSE stream isn't available."""
    if session.get("role") == "viewer":
        return {"ok": False}, 403
    return _live_snapshot(scope_districts(), session.get("role") == "admin")


# ---------------------------------------------------------------
# Premium dashboards: shared helpers, admin / user data, JSON APIs
# ---------------------------------------------------------------

def _scoped_districts_param():
    """Districts the current user may see, optionally narrowed by ?district=.
    The filter can only ever narrow a user's scope, never widen it."""
    districts = scope_districts()
    requested = request.args.get("district", "").strip()
    if requested and (districts is None or requested in districts):
        return [requested]
    return districts


def _since(days, default=None):
    d = days or default
    return dt.datetime.utcnow() - dt.timedelta(days=d) if d else None


def _band_of(avg):
    return "Low" if avg <= 30 else "Medium" if avg <= 60 else "High" if avg <= 80 else "Critical"


def _child_scope(q, districts):
    """Join Family onto a query that already selects from Child, then apply district scope."""
    q = q.join(Family, Child.family_id == Family.family_id)
    return q.filter(Family.district.in_(districts)) if districts is not None else q


def _complaints_q(districts):
    q = Complaint.query
    if districts is not None:
        q = q.filter(Complaint.district.in_(districts))
    return q


def _kpi_summary(districts, days):
    """Headline numbers that sit on the 3D KPI cards. All real aggregates."""
    base = lambda *cols: _child_scope(db.session.query(*cols).select_from(Child).join(
        RiskScore, RiskScore.child_id == Child.child_id), districts)
    total = base(db.func.count(Child.child_id)).scalar() or 0
    avg_risk = base(db.func.avg(RiskScore.risk_score)).scalar()
    high = base(db.func.count(Child.child_id)).filter(RiskScore.risk_label.in_(("High", "Critical"))).scalar() or 0
    avg_att = _child_scope(db.session.query(db.func.avg(Survey.school_attendance_pct)).select_from(Child)
                           .join(Survey, Survey.child_id == Child.child_id), districts).scalar()
    dropouts = _child_scope(db.session.query(db.func.count(Employment.employment_id)).select_from(Child)
                            .join(Employment, Employment.child_id == Child.child_id)
                            .filter(Employment.dropout == True), districts).scalar() or 0  # noqa: E712
    since = _since(days, 30)
    new_children = _child_scope(db.session.query(db.func.count(Child.child_id)).select_from(Child)
                                .filter(Child.created_at >= since), districts).scalar() or 0
    new_alerts = _child_scope(db.session.query(db.func.count(Alert.alert_id)).select_from(Alert)
                              .join(Child, Child.child_id == Alert.child_id)
                              .filter(Alert.created_at >= since), districts).scalar() or 0
    new_complaints = _complaints_q(districts).filter(Complaint.created_at >= since).count()
    return {
        "total": total, "avg_risk": round(avg_risk or 0, 1), "high": high,
        "high_pct": round(100 * high / total, 1) if total else 0,
        "avg_att": round(avg_att or 0, 1),
        "dropouts": dropouts, "dropout_pct": round(100 * dropouts / total, 1) if total else 0,
        "new_children": new_children, "new_alerts": new_alerts, "new_complaints": new_complaints,
        "period_days": days or 30, "period_label": f"last {days} days" if days else "last 30 days",
    }


def _complaint_stats(districts, days):
    """Complaint analytics from the real complaints table (date + area filtered)."""
    from collections import Counter
    q = _complaints_q(districts)
    since = _since(days)
    if since:
        q = q.filter(Complaint.created_at >= since)
    rows = q.all()
    by_type, by_prio, by_status, by_month, by_district = Counter(), Counter(), Counter(), Counter(), Counter()
    resolved_days = []
    for c in rows:
        by_type[c.complaint_type or "Other"] += 1
        by_prio[c.priority or "Normal"] += 1
        by_status[c.status] += 1
        by_district[c.district or "Unspecified"] += 1
        if c.created_at:
            by_month[c.created_at.strftime("%Y-%m")] += 1
        if c.status in ("Action Taken", "Closed") and c.created_at and c.updated_at:
            resolved_days.append(max(0, (c.updated_at - c.created_at).total_seconds() / 86400))
    months = sorted(by_month)
    resolved = by_status.get("Action Taken", 0) + by_status.get("Closed", 0)
    return {
        "total": len(rows), "resolved": resolved,
        "resolved_pct": round(100 * resolved / len(rows), 1) if rows else 0,
        "pending": by_status.get("New", 0) + by_status.get("Under Review", 0),
        "urgent": by_prio.get("Urgent", 0) + by_prio.get("High", 0),
        "avg_days": round(sum(resolved_days) / len(resolved_days), 1) if resolved_days else None,
        "types": {"labels": [k for k, _ in by_type.most_common()], "values": [v for _, v in by_type.most_common()]},
        "status": {"labels": COMPLAINT_STATUSES, "values": [by_status.get(x, 0) for x in COMPLAINT_STATUSES]},
        "priority": {"labels": COMPLAINT_PRIORITIES, "values": [by_prio.get(x, 0) for x in COMPLAINT_PRIORITIES]},
        "monthly": {"labels": months, "values": [by_month[m] for m in months]},
        "districts": {"labels": [k for k, _ in by_district.most_common(8)], "values": [v for _, v in by_district.most_common(8)]},
    }


def _area_mix(districts):
    """Risk-band mix per district (or per village when a single district is in view)."""
    single = districts is not None and len(districts) == 1
    col = Family.village if single else Family.district
    q = _child_scope(db.session.query(col, RiskScore.risk_label, db.func.count(Child.child_id))
                     .select_from(Child).join(RiskScore, RiskScore.child_id == Child.child_id), districts) \
        .group_by(col, RiskScore.risk_label)
    table = {}
    for name, label, n in q.all():
        table.setdefault(name, {l: 0 for l in RISK_BANDS})[label] = n
    ranked = sorted(table.items(), key=lambda kv: -sum(kv[1].values()))[:12]
    # order by share of High+Critical so the riskiest areas lead
    ranked.sort(key=lambda kv: -((kv[1]["High"] + kv[1]["Critical"]) / max(1, sum(kv[1].values()))))
    return {"kind": "village" if single else "district", "labels": [k for k, _ in ranked],
            "series": {l: [v[l] for _, v in ranked] for l in RISK_BANDS}}


def _age_gender(districts):
    bucket = db.case((Child.age <= 9, "5-9"), (Child.age <= 13, "10-13"), else_="14-17")
    q = _child_scope(db.session.query(bucket.label("b"), Child.gender, db.func.count(Child.child_id),
                                      db.func.avg(RiskScore.risk_score))
                     .select_from(Child).join(RiskScore, RiskScore.child_id == Child.child_id), districts) \
        .group_by("b", Child.gender)
    data = {}
    for b, g, n, a in q.all():
        data.setdefault(g, {})[b] = (n, round(a or 0, 1))
    ages = ["5-9", "10-13", "14-17"]
    return {"labels": ages, "genders": {g: {"count": [v.get(a, (0, 0))[0] for a in ages],
                                           "risk": [v.get(a, (0, 0))[1] for a in ages]} for g, v in data.items()}}


def _model_performance():
    with open("reports/model_comparison.json") as f:
        rep = json.load(f)
    res = rep["results"]
    models = [{"name": k, "accuracy": v.get("accuracy"), "precision": v.get("precision"), "recall": v.get("recall"),
               "f1": v.get("f1"), "auc": v.get("roc_auc"), "cv": v.get("cv_accuracy_mean")} for k, v in res.items()]
    models.sort(key=lambda m: -(m["auc"] or 0))
    best = rep["best_model"]
    top = [m["name"] for m in models[:4]]
    if best not in top:
        top = [best] + top[:3]
    roc = {n: res[n]["roc_curve"] for n in top if res[n].get("roc_curve")}
    return {"models": models, "best": best, "roc": roc, "confusion": res[best].get("confusion_matrix"),
            "trained_at": rep.get("trained_at"), "train_rows": rep.get("train_rows"), "test_rows": rep.get("test_rows")}


def load_admin_extras(districts, days):
    return {
        "kpi": _kpi_summary(districts, days),
        "cstats": _complaint_stats(districts, days),
        "area_mix_json": json.dumps(_area_mix(districts)),
        "age_gender_json": json.dumps(_age_gender(districts)),
        "model_perf_json": json.dumps(_model_performance()),
        "complaint_stats_json": json.dumps(_complaint_stats(districts, days)),
    }


def load_user_extras(districts, days):
    """Data for the separate, area-scoped user dashboard."""
    top_q = _child_scope(
        db.session.query(Child.child_id, Child.age, Child.gender, Family.village, Family.district,
                         RiskScore.risk_score, RiskScore.risk_label, Survey.school_attendance_pct)
        .select_from(Child).join(RiskScore, RiskScore.child_id == Child.child_id)
        .outerjoin(Survey, Survey.child_id == Child.child_id), districts) \
        .order_by(RiskScore.risk_score.desc()).limit(8)
    top_children = [{"id": r[0], "age": r[1], "gender": r[2], "village": r[3], "district": r[4],
                     "score": round(r[5], 1), "band": r[6],
                     "attendance": round(r[7], 0) if r[7] is not None else None} for r in top_q.all()]

    fb_q = _child_scope(db.session.query(PredictionFeedback.verdict, db.func.count(PredictionFeedback.feedback_id))
                        .select_from(PredictionFeedback).join(Child, Child.child_id == PredictionFeedback.child_id), districts) \
        .group_by(PredictionFeedback.verdict)
    fb = dict(fb_q.all())
    prob = _child_scope(db.session.query(db.func.avg(RiskScore.model_at_risk_probability)).select_from(Child)
                        .join(RiskScore, RiskScore.child_id == Child.child_id), districts).scalar()

    cs = _complaint_stats(districts, days)
    recent_c = _complaints_q(districts).order_by(Complaint.created_at.desc()).limit(5).all()
    area_label = (districts[0] if districts and len(districts) == 1 else
                  f"{len(districts)} districts" if districts else "All districts")
    return {
        "kpi": _kpi_summary(districts, days), "cstats": cs, "top_children": top_children,
        "area_label": area_label, "area_mix_json": json.dumps(_area_mix(districts)),
        "age_gender_json": json.dumps(_age_gender(districts)),
        "complaint_stats_json": json.dumps(cs),
        "prediction_json": json.dumps({"feedback": {k: fb.get(k, 0) for k in ("Accurate", "Inaccurate", "Unsure")},
                                       "avg_prob": round((prob or 0) * 100, 1)}),
        "recent_complaints": [{"code": c.complaint_code, "type": c.complaint_type, "status": c.status,
                               "priority": c.priority, "village": c.village_area or c.district or "—",
                               "date": c.created_at.strftime("%d %b") if c.created_at else ""} for c in recent_c],
    }


@app.route("/api/notifications")
@login_required
def api_notifications():
    """Bell-icon feed: new high-severity alerts, new complaints, overdue visits, unread messages.
    Scoped exactly like the rest of the app."""
    if session.get("role") == "viewer":
        return {"count": 0, "items": []}
    districts = scope_districts()
    items = []
    aq = (db.session.query(Alert, Family.district).join(Child, Child.child_id == Alert.child_id)
          .join(Family, Child.family_id == Family.family_id)
          .filter(Alert.status == "New", Alert.severity.in_(("Critical", "High"))))
    if districts is not None:
        aq = aq.filter(Family.district.in_(districts))
    alert_total = aq.count()
    for a, d in aq.order_by(Alert.alert_id.desc()).limit(5).all():
        items.append({"kind": "alert", "severity": a.severity, "title": f"{a.severity} alert · {a.child_id}",
                      "detail": f"{a.message} ({d})", "time": a.created_at.isoformat() if a.created_at else None,
                      "url": url_for("alerts")})
    cq = _complaints_q(districts).filter(Complaint.status == "New")
    comp_total = cq.count()
    for c in cq.order_by(Complaint.created_at.desc()).limit(3).all():
        items.append({"kind": "complaint", "severity": "High" if c.priority in ("Urgent", "High") else "info",
                      "title": f"New complaint {c.complaint_code}", "detail": f"{c.complaint_type} · {c.district or 'district not given'}",
                      "time": c.created_at.isoformat() if c.created_at else None,
                      "url": url_for("admin_complaints") if session.get("role") in ("admin", "nodal_officer") else url_for("complaints_list")})
    today = dt.date.today()
    vq = (db.session.query(Case, Family.district).join(Child, Child.child_id == Case.child_id)
          .join(Family, Child.family_id == Family.family_id)
          .filter(Case.status.in_(("Open", "Follow-up")), Case.next_visit_date.isnot(None), Case.next_visit_date < today))
    if districts is not None:
        vq = vq.filter(Family.district.in_(districts))
    overdue_total = vq.count()
    for c, d in vq.order_by(Case.next_visit_date).limit(3).all():
        items.append({"kind": "case", "severity": "Medium", "title": f"Overdue visit · case #{c.case_id}",
                      "detail": f"{c.case_type} · due {c.next_visit_date.strftime('%d %b')} ({d})",
                      "time": dt.datetime.combine(c.next_visit_date, dt.time()).isoformat(),
                      "url": url_for("case_detail", case_id=c.case_id)})
    unread = inject_message_badge().get("unread_messages", 0)
    if unread:
        items.append({"kind": "message", "severity": "info", "title": f"{unread} unread message{'s' if unread != 1 else ''}",
                      "detail": "Open your inbox to read and reply", "time": None, "url": url_for("messages")})
    return {"count": alert_total + comp_total + overdue_total + unread, "items": items}


@app.route("/api/timeline")
@login_required
def api_timeline():
    """Live activity timeline: system activity (admin: everyone; others: their own actions)
    merged with scoped alerts and complaints, newest first."""
    if session.get("role") == "viewer":
        return {"items": []}
    districts = scope_districts()
    items = []
    lq = ActivityLog.query
    if session.get("role") != "admin":
        lq = lq.filter(ActivityLog.username == session.get("user"))
    for a in lq.order_by(ActivityLog.log_id.desc()).limit(12).all():
        items.append({"kind": "activity", "severity": "info", "title": a.action.replace("_", " ").capitalize(),
                      "detail": f"{a.username}" + (f" · {a.details}" if a.details else ""),
                      "time": a.created_at.isoformat() if a.created_at else None, "url": None})
    aq = (db.session.query(Alert, Family.district).join(Child, Child.child_id == Alert.child_id)
          .join(Family, Child.family_id == Family.family_id))
    if districts is not None:
        aq = aq.filter(Family.district.in_(districts))
    for a, d in aq.order_by(Alert.alert_id.desc()).limit(8).all():
        items.append({"kind": "alert", "severity": a.severity, "title": f"{a.severity} alert · {a.child_id}",
                      "detail": f"{a.message} ({d})", "time": a.created_at.isoformat() if a.created_at else None,
                      "url": url_for("child_detail", child_id=a.child_id)})
    for c in _complaints_q(districts).order_by(Complaint.created_at.desc()).limit(6).all():
        items.append({"kind": "complaint", "severity": "High" if c.priority in ("Urgent", "High") else "info",
                      "title": f"Complaint {c.complaint_code} · {c.status}",
                      "detail": f"{c.complaint_type} · {c.district or '—'}",
                      "time": c.created_at.isoformat() if c.created_at else None, "url": None})
    items = [i for i in items if i["time"]]
    items.sort(key=lambda i: i["time"], reverse=True)
    return {"items": items[:16]}


@app.route("/api/dashboard/geo")
@login_required
def api_dashboard_geo():
    """Geo payload for the dashboard risk heatmap, scoped to the user's area."""
    if session.get("role") == "viewer":
        return {"points": [], "districts": [], "villages": []}, 403
    districts = _scoped_districts_param()
    q = (db.session.query(Child.child_id, Child.latitude, Child.longitude, RiskScore.risk_score, RiskScore.risk_label,
                          Family.village, Family.district)
         .select_from(Child).join(Family, Child.family_id == Family.family_id)
         .join(RiskScore, RiskScore.child_id == Child.child_id)
         .filter(Child.latitude.isnot(None), Child.longitude.isnot(None)))
    if districts is not None:
        q = q.filter(Family.district.in_(districts))
    rows = q.limit(9000).all()
    bands = list(RISK_BANDS)
    points = [[r[0], round(r[1], 4), round(r[2], 4), round(r[3], 1), bands.index(r[4]) if r[4] in bands else 0, r[5], r[6]] for r in rows]

    def agg(col, extra_filter=None):
        aq = (db.session.query(col, db.func.count(Child.child_id), db.func.avg(RiskScore.risk_score),
                               db.func.avg(Child.latitude), db.func.avg(Child.longitude),
                               db.func.sum(db.case((RiskScore.risk_label.in_(("High", "Critical")), 1), else_=0)))
              .select_from(Child).join(Family, Child.family_id == Family.family_id)
              .join(RiskScore, RiskScore.child_id == Child.child_id)
              .filter(Child.latitude.isnot(None)).group_by(col))
        if districts is not None:
            aq = aq.filter(Family.district.in_(districts))
        return [{"name": n, "count": c, "avg": round(a or 0, 1), "lat": la, "lng": ln, "high": int(h or 0)}
                for n, c, a, la, ln, h in aq.all()]
    dist = sorted(agg(Family.district), key=lambda x: -x["avg"])
    vill = sorted(agg(Family.village), key=lambda x: -x["avg"])[:60] if districts is not None and len(districts) <= 2 else []
    return {"bands": bands, "points": points, "districts": dist, "villages": vill,
            "center": [sum(p[1] for p in points) / len(points), sum(p[2] for p in points) / len(points)] if points else [17.9, 79.0]}


@app.route("/api/dashboard/drill")
@login_required
def api_dashboard_drill():
    """Drill-down for one district (or village inside it): band mix, villages, top children, complaints."""
    if session.get("role") == "viewer":
        return {"ok": False}, 403
    district = request.args.get("district", "").strip()
    village = request.args.get("village", "").strip()
    scope = scope_districts()
    if not district or (scope is not None and district not in scope):
        return {"ok": False, "error": "District not in your scope."}, 403
    base = lambda *cols: (db.session.query(*cols).select_from(Child).join(Family, Child.family_id == Family.family_id)
                          .join(RiskScore, RiskScore.child_id == Child.child_id).filter(Family.district == district))
    vf = (lambda q: q.filter(Family.village == village)) if village else (lambda q: q)
    bands = {l: 0 for l in RISK_BANDS}
    for label, n in vf(base(RiskScore.risk_label, db.func.count(Child.child_id))).group_by(RiskScore.risk_label).all():
        bands[label] = n
    total = sum(bands.values())
    avg = vf(base(db.func.avg(RiskScore.risk_score))).scalar() or 0
    villages = [{"village": v, "count": c, "avg": round(a or 0, 1), "high": int(h or 0)} for v, c, a, h in
                base(Family.village, db.func.count(Child.child_id), db.func.avg(RiskScore.risk_score),
                     db.func.sum(db.case((RiskScore.risk_label.in_(("High", "Critical")), 1), else_=0)))
                .group_by(Family.village).order_by(db.func.avg(RiskScore.risk_score).desc()).limit(12).all()]
    top_q = vf(base(Child.child_id, Child.age, Child.gender, Family.village, RiskScore.risk_score, RiskScore.risk_label)) \
        .order_by(RiskScore.risk_score.desc()).limit(6)
    top = [{"id": r[0], "age": r[1], "gender": r[2], "village": r[3], "score": round(r[4], 1), "band": r[5],
            "url": url_for("child_detail", child_id=r[0])} for r in top_q.all()]
    att = vf(base(db.func.avg(Survey.school_attendance_pct)).join(Survey, Survey.child_id == Child.child_id)).scalar()
    comp = Complaint.query.filter(Complaint.district == district)
    return {"ok": True, "district": district, "village": village or None, "total": total, "avg": round(avg, 1),
            "bands": bands, "attendance": round(att, 1) if att is not None else None, "villages": villages, "top": top,
            "complaints": comp.count(), "complaints_open": comp.filter(Complaint.status.in_(("New", "Under Review"))).count(),
            "children_url": url_for("children_list", district=district)}


# ---------------------------------------------------------------
# Children: search + filters + detail
# ---------------------------------------------------------------

def children_base_query():
    q = (
        db.session.query(Child, Family, RiskScore, Survey, Employment)
        .join(Family, Child.family_id == Family.family_id)
        .join(RiskScore, RiskScore.child_id == Child.child_id)
        .outerjoin(Survey, Survey.child_id == Child.child_id)
        .outerjoin(Employment, Employment.child_id == Child.child_id)
    )
    districts = scope_districts()
    if districts is not None:
        q = q.filter(Family.district.in_(districts))
    return q


def apply_children_filters(q, args):
    search = args.get("q", "").strip()
    if search:
        like = f"%{search}%"
        q = q.filter(db.or_(Child.child_id.like(like), Family.district.like(like), Family.village.like(like)))
    if args.get("risk"):
        q = q.filter(RiskScore.risk_label == args["risk"])
    if args.get("gender"):
        q = q.filter(Child.gender == args["gender"])
    if args.get("district"):
        q = q.filter(Family.district == args["district"])
    if args.get("age_min"):
        q = q.filter(Child.age >= int(args["age_min"]))
    if args.get("age_max"):
        q = q.filter(Child.age <= int(args["age_max"]))
    if args.get("dropout") == "Yes":
        q = q.filter(Employment.dropout == True)  # noqa: E712
    return q


# ---------------------------------------------------------------
# Family records
# ---------------------------------------------------------------

@app.route("/families")
@login_required
def families_list():
    q = db.session.query(Family, db.func.count(Child.child_id).label("child_count"),
                          db.func.avg(RiskScore.risk_score).label("avg_risk")) \
        .join(Child, Child.family_id == Family.family_id) \
        .outerjoin(RiskScore, RiskScore.child_id == Child.child_id) \
        .group_by(Family.family_id)
    districts = scope_districts()
    if districts is not None:
        q = q.filter(Family.district.in_(districts))
    search = request.args.get("q", "").strip()
    if search:
        like = f"%{search}%"
        q = q.filter(db.or_(Family.village.like(like), Family.district.like(like)))
    if request.args.get("district"):
        q = q.filter(Family.district == request.args["district"])
    rows = q.order_by(db.desc("avg_risk")).limit(300).all()
    all_districts = [d[0] for d in db.session.query(Family.district).distinct().order_by(Family.district).all()]
    results = [{
        "family": f, "child_count": cc, "avg_risk": round(ar, 1) if ar else 0,
        "risk_label": (RISK_BANDS[min(int((ar or 0) // 25), 3)] if ar else "Low"),
    } for f, cc, ar in rows]
    return render_template("families_list.html", active="families", results=results,
                            districts=all_districts, filters=request.args, risk_colors=RISK_COLORS)


# ---------------------------------------------------------------
# Risk prediction (single-record, not saved) + risk results (top scores)
# ---------------------------------------------------------------

@app.route("/risk-prediction", methods=["GET", "POST"])
@login_required
def risk_prediction():
    result = None
    if request.method == "POST":
        blocked = block_if_read_only()
        if blocked:
            return blocked
        row = {
            "child_id": "PREVIEW",
            "age": request.form.get("age") or 10, "gender": request.form.get("gender", "Male"),
            "district": request.form.get("district", "").strip() or "Hyderabad",
            "village": request.form.get("village", "").strip() or "N/A",
            "monthly_income": request.form.get("monthly_income") or 0,
            "family_size": request.form.get("family_size") or 4,
            "mother_education": request.form.get("mother_education") or None,
            "father_education": request.form.get("father_education") or None,
            "parents_occupation": request.form.get("parents_occupation") or None,
            "migration_status": request.form.get("migration_status") or "Non-Migrant",
            "disability": request.form.get("disability", "No"),
            "government_scheme": request.form.get("government_scheme", "No"),
            "ngo_support": request.form.get("ngo_support", "No"),
            "distance_to_school_km": request.form.get("distance_to_school_km") or None,
            "school_attendance_pct": request.form.get("school_attendance_pct") or 0,
            "dropout": request.form.get("dropout", "No"),
            "working_hours_per_day": request.form.get("working_hours_per_day") or 0,
            "industry": request.form.get("industry") or "None",
            "type_of_work": request.form.get("type_of_work") or "Not Working",
            "previous_employment": request.form.get("previous_employment", "No"),
            "nutrition_score": request.form.get("nutrition_score") or None,
            "health_status": request.form.get("health_status") or "Fair",
            "house_type": request.form.get("house_type") or None,
            "water_source": request.form.get("water_source") or None,
        }
        df = pd.DataFrame([row])
        for col in ["age", "monthly_income", "family_size", "distance_to_school_km",
                    "school_attendance_pct", "working_hours_per_day", "nutrition_score"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        df = apply_defaults_and_derive(df)
        scored = score_dataframe(df)
        factors = explain_child(scored.iloc[0].to_dict())
        result = {
            "risk_score": round(float(scored["risk_score"].iloc[0]), 1),
            "risk_label": str(scored["risk_label"].iloc[0]),
            "probability": round(float(scored["model_at_risk_probability"].iloc[0]) * 100, 1),
            "factors": factors,
            "color": RISK_COLORS.get(str(scored["risk_label"].iloc[0]), "#5B6478"),
        }
        log_activity(session.get("user"), "risk_prediction_run", f"score={result['risk_score']}")
    all_districts = all_known_districts()
    return render_template("risk_prediction.html", active="predict", result=result,
                            all_districts=all_districts, form=request.form if request.method == "POST" else {})


@app.route("/risk-results")
@login_required
def risk_results():
    band = request.args.get("risk", "All")
    q = children_base_query()
    if band != "All":
        q = q.filter(RiskScore.risk_label == band)
    rows = q.order_by(RiskScore.risk_score.desc()).limit(150).all()
    results = [{
        "child_id": c.child_id, "age": c.age, "gender": c.gender,
        "district": fam.district, "village": fam.village,
        "risk_score": rs.risk_score, "risk_label": rs.risk_label,
        "computed_at": rs.computed_at,
    } for c, fam, rs, sv, em in rows]
    counts = {}
    base = children_base_query()
    for b in RISK_BANDS:
        counts[b] = base.filter(RiskScore.risk_label == b).count()
    return render_template("risk_results.html", active="results", results=results,
                            band=band, counts=counts, risk_colors=RISK_COLORS)


# ---------------------------------------------------------------
# Analytics (a focused subset of the dashboard's charts)
# ---------------------------------------------------------------

@app.route("/analytics")
@login_required
def analytics():
    if session.get("role") == "viewer":
        return redirect(url_for("dashboard"))
    data = load_dashboard_data()
    data.update(load_analytics_extras(scope_districts()))
    # Field workers need the on-the-ground picture (risk mix, trend, who's
    # working where) but not model internals; researchers/government/admin
    # get the full technical picture since that's precisely their job.
    tier = "full" if session.get("role") in ("admin", "researcher", "government") else \
           ("org" if session.get("role") in ("coordinator", "ngo_admin") else "basic")
    return render_template("analytics.html", active="analytics", tier=tier, **data)


@app.route("/children")
@login_required
def children_list():
    page = max(int(request.args.get("page", 1)), 1)
    per_page = 25
    q = apply_children_filters(children_base_query(), request.args)
    total = q.count()
    rows = q.order_by(RiskScore.risk_score.desc()).offset((page - 1) * per_page).limit(per_page).all()

    districts = [d[0] for d in db.session.query(Family.district).distinct().order_by(Family.district).all()]

    results = []
    for child, family, score, survey, employment in rows:
        results.append({
            "child_id": child.child_id, "age": child.age, "gender": child.gender,
            "district": family.district, "village": family.village,
            "risk_score": score.risk_score, "risk_label": score.risk_label,
            "attendance": survey.school_attendance_pct if survey else None,
            "industry": employment.industry if employment else "None",
        })

    return render_template(
        "children_list.html", active="children", results=results, total=total,
        page=page, per_page=per_page, pages=max((total - 1) // per_page + 1, 1),
        districts=districts, filters=request.args, risk_colors=RISK_COLORS,
    )


@app.route("/children/new", methods=["GET", "POST"])
@write_required
def child_new():
    """Manual single-record entry -- distinct from bulk CSV/Excel upload.
    Reuses the same defaulting/derivation/scoring pipeline as the upload
    flow (apply_defaults_and_derive + load_dataframe_into_db) so a
    hand-entered child ends up with the same derived fields and a real
    model risk score, not a stub row.
    """
    scoped = scope_districts()
    forced_district = scoped[0] if scoped is not None and len(scoped) == 1 else None
    choice_districts = scoped if scoped is not None else None

    if request.method == "POST":
        district = (forced_district or request.form.get("district", "").strip())
        if choice_districts is not None and district not in choice_districts:
            flash("You can only add children in a district you're assigned to.", "error")
            return redirect(url_for("child_new"))
        village = request.form.get("village", "").strip()
        age_raw = request.form.get("age", "").strip()
        if not district or not village or not age_raw:
            flash("District, village, and age are required.", "error")
            return redirect(url_for("child_new"))

        custom_id = request.form.get("child_id", "").strip() or None
        if custom_id and Child.query.get(custom_id):
            flash(f"Child ID '{custom_id}' already exists -- leave it blank to auto-generate one.", "error")
            return redirect(url_for("child_new"))

        # apply_defaults_and_derive's auto-ID generator is minute-precision
        # and fine for one-off bulk uploads, but two manual single-row adds
        # in the same minute would collide -- generate a uuid-based ID here
        # instead when the user didn't supply one.
        if not custom_id:
            custom_id = f"NEW{uuid.uuid4().hex[:9].upper()}"

        row = {
            "child_id": custom_id,
            "age": age_raw, "gender": request.form.get("gender", "Male"),
            "district": district, "village": village,
            "monthly_income": request.form.get("monthly_income") or 0,
            "family_size": request.form.get("family_size") or 4,
            "mother_education": request.form.get("mother_education") or None,
            "father_education": request.form.get("father_education") or None,
            "parents_occupation": request.form.get("parents_occupation") or None,
            "migration_status": request.form.get("migration_status") or "Non-Migrant",
            "disability": request.form.get("disability", "No"),
            "government_scheme": request.form.get("government_scheme", "No"),
            "ngo_support": request.form.get("ngo_support", "No"),
            "distance_to_school_km": request.form.get("distance_to_school_km") or None,
            "school_attendance_pct": request.form.get("school_attendance_pct") or 0,
            "dropout": request.form.get("dropout", "No"),
            "working_hours_per_day": request.form.get("working_hours_per_day") or 0,
            "industry": request.form.get("industry") or "None",
            "type_of_work": request.form.get("type_of_work") or "Not Working",
            "previous_employment": request.form.get("previous_employment", "No"),
            "nutrition_score": request.form.get("nutrition_score") or None,
            "health_status": request.form.get("health_status") or "Fair",
            "house_type": request.form.get("house_type") or None,
            "water_source": request.form.get("water_source") or None,
        }

        df = pd.DataFrame([row])
        for col in ["age", "monthly_income", "family_size", "distance_to_school_km",
                    "school_attendance_pct", "working_hours_per_day", "nutrition_score"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")

        df = apply_defaults_and_derive(df)
        new_child_id = str(df["child_id"].iloc[0])
        inserted, skipped = load_dataframe_into_db(df, source=f"manual:{session.get('user')}", run_alerts=True)

        if not inserted:
            flash(f"A child with ID {new_child_id} already exists. Please retry -- a new ID will be generated.", "error")
            return redirect(url_for("child_new"))

        log_activity(session.get("user"), "child_added_manually", f"child={new_child_id}")
        flash(f"Added new child {new_child_id}.", "success")
        return redirect(url_for("child_detail", child_id=new_child_id))

    all_districts = all_known_districts()
    return render_template("child_new.html", active="children",
                            forced_district=forced_district,
                            choice_districts=choice_districts, all_districts=all_districts)


def build_explain_row(child, family, survey, employment):
    """The model-feature dict for one child (shared by the profile's
    'why this score' factors and the what-if simulator)."""
    return {
        "age": child.age, "monthly_income": family.monthly_income, "family_size": family.family_size,
        "distance_to_school_km": survey.distance_to_school_km if survey else 2.0,
        "school_attendance_pct": survey.school_attendance_pct if survey else 50.0,
        "working_hours_per_day": employment.working_hours if employment else 0.0,
        "nutrition_score": child.nutrition_score or 60.0, "poverty_index": family.poverty_index or 50.0,
        "education_score": child.education_score or 50.0,
        "parents_education_score": 4,
        "gender": child.gender, "district": family.district,
        "mother_education": family.mother_education or "Secondary",
        "father_education": family.father_education or "Secondary",
        "parents_occupation": family.parents_occupation or "Unemployed",
        "migration_status": family.migration_status or "Non-Migrant",
        "disability": "Yes" if child.disability else "No",
        "government_scheme": "Yes" if family.government_scheme else "No",
        "ngo_support": "Yes" if family.ngo_support else "No",
        "industry": employment.industry if employment else "None",
        "type_of_work": employment.type_of_work if employment else "Not Working",
        "health_status": child.health_status or "Fair",
        "house_type": family.house_type or "Semi-Pucca",
        "water_source": family.water_source or "Hand Pump",
        "dropout": "Yes" if (employment and employment.dropout) else "No",
        "previous_employment": "Yes" if child.previous_employment else "No",
    }


@app.route("/children/<child_id>")
@login_required
def child_detail(child_id):
    row = children_base_query().filter(Child.child_id == child_id).first()
    if not row:
        return render_template("error.html", active="children", code=404, message="No child with that ID."), 404
    child, family, score, survey, employment = row

    explain_row = build_explain_row(child, family, survey, employment)
    try:
        factors = explain_child(explain_row)
    except Exception as e:
        factors = []

    alerts = Alert.query.filter_by(child_id=child_id).order_by(Alert.created_at.desc()).all()
    cases = Case.query.filter_by(child_id=child_id).order_by(Case.opened_at.desc()).all()
    info_entries = ChildInfoEntry.query.filter_by(child_id=child_id).order_by(ChildInfoEntry.created_at.desc()).all()
    field_changes = FieldChangeLog.query.filter_by(child_id=child_id).order_by(FieldChangeLog.changed_at.desc()).all()
    risk_history = RiskScore.query.filter_by(child_id=child_id).order_by(RiskScore.computed_at.desc()).all()
    timeline = build_child_timeline(child_id)

    custom_defs = CustomFieldDefinition.query.filter_by(is_active=True).order_by(CustomFieldDefinition.category, CustomFieldDefinition.label).all()
    custom_values = {v.field_id: v for v in ChildCustomFieldValue.query.filter_by(child_id=child_id).all()}
    documents = Document.query.filter_by(child_id=child_id).order_by(Document.uploaded_at.desc()).all()

    matched_schemes = match_schemes_for_child(
        age=child.age, monthly_income=family.monthly_income, gender=child.gender,
        dropout=bool(employment and employment.dropout),
    )
    district_contacts = EmergencyContact.query.filter(
        db.or_(EmergencyContact.district == family.district, EmergencyContact.district.is_(None)),
        EmergencyContact.is_active == True,  # noqa: E712
    ).order_by(EmergencyContact.contact_type).all()

    prediction_feedback = PredictionFeedback.query.filter_by(child_id=child_id) \
        .order_by(PredictionFeedback.created_at.desc()).all()
    my_feedback_given = any(f.score_id == (score.score_id if score else None) and f.submitted_by == session.get("user")
                             for f in prediction_feedback)

    return render_template("child_detail.html", active="children", child=child, family=family,
                            score=score, survey=survey, employment=employment, factors=factors,
                            alerts=alerts, cases=cases, risk_colors=RISK_COLORS,
                            info_entries=info_entries, field_changes=field_changes,
                            risk_history=risk_history, timeline=timeline,
                            info_categories=INFO_CATEGORIES,
                            custom_defs=custom_defs, custom_values=custom_values,
                            documents=documents, matched_schemes=matched_schemes,
                            district_contacts=district_contacts,
                            prediction_feedback=prediction_feedback, my_feedback_given=my_feedback_given,
                            whatif_base=explain_row)


@app.route("/children/<child_id>/risk-feedback", methods=["POST"])
@write_required
def child_risk_feedback(child_id):
    row = children_base_query().filter(Child.child_id == child_id).first()
    if not row:
        return render_template("error.html", active="children", code=404, message="No child with that ID."), 404
    _child, _family, score, _survey, _employment = row
    verdict = request.form.get("verdict")
    if verdict not in ("Accurate", "Inaccurate", "Unsure"):
        flash("Choose a verdict before submitting feedback.", "error")
    else:
        note = request.form.get("note", "").strip()[:500]
        db.session.add(PredictionFeedback(
            child_id=child_id, score_id=score.score_id if score else None,
            risk_label_at_feedback=score.risk_label if score else None,
            verdict=verdict, note=note, submitted_by=session.get("user")))
        db.session.commit()
        log_activity(session.get("user"), "prediction_feedback", f"child={child_id} verdict={verdict}")
        flash("Thanks — your feedback on this prediction has been logged.", "success")
    return redirect(url_for("child_detail", child_id=child_id) + "#risk-feedback")


@app.route("/children/<child_id>/add-info", methods=["POST"])
@write_required
def child_add_info(child_id):
    if not Child.query.get(child_id):
        return render_template("error.html", active="children", code=404, message="No child with that ID."), 404
    category = request.form.get("category", "General")
    title = request.form.get("title", "").strip()
    content = request.form.get("content", "").strip()
    if title and content:
        db.session.add(ChildInfoEntry(child_id=child_id, category=category, title=title,
                                       content=content, author=session.get("user")))
        db.session.commit()
        log_activity(session.get("user"), "child_info_added", f"child={child_id} category={category}")
        flash("Information added to the child's profile.", "success")
    else:
        flash("Please provide both a title and details before saving.", "error")
    return redirect(url_for("child_detail", child_id=child_id) + "#info")


# ---------------------------------------------------------------
# Supporting documents (child- and case-level attachments)
# ---------------------------------------------------------------

def save_uploaded_document(file, description, child_id=None, case_id=None):
    safe = secure_filename(file.filename)
    stored_name = f"{uuid.uuid4().hex[:12]}_{safe}"
    path = os.path.join("uploads", "documents", stored_name)
    file.save(path)
    doc = Document(child_id=child_id, case_id=case_id, filename=safe, stored_path=path,
                    description=description or None, uploaded_by=session.get("user"))
    db.session.add(doc)
    db.session.commit()
    return doc


@app.route("/children/<child_id>/documents", methods=["POST"])
@write_required
def child_document_upload(child_id):
    if not children_base_query().filter(Child.child_id == child_id).first():
        return render_template("error.html", active="children", code=404, message="No child with that ID."), 404
    file = request.files.get("file")
    if not file or file.filename == "":
        flash("Choose a file first.", "error")
        return redirect(url_for("child_detail", child_id=child_id) + "#documents")
    doc = save_uploaded_document(file, request.form.get("description", "").strip(), child_id=child_id)
    log_activity(session.get("user"), "document_uploaded", f"child={child_id} file={doc.filename}")
    flash("Document uploaded.", "success")
    return redirect(url_for("child_detail", child_id=child_id) + "#documents")


@app.route("/cases/<int:case_id>/documents", methods=["POST"])
@write_required
def case_document_upload(case_id):
    row = cases_base_query().filter(Case.case_id == case_id).first()
    if not row:
        return render_template("error.html", active="cases", code=404, message="No case with that ID."), 404
    case, child, family = row
    file = request.files.get("file")
    if not file or file.filename == "":
        flash("Choose a file first.", "error")
        return redirect(url_for("case_detail", case_id=case_id) + "#documents")
    doc = save_uploaded_document(file, request.form.get("description", "").strip(),
                                  child_id=case.child_id, case_id=case_id)
    log_activity(session.get("user"), "document_uploaded", f"case={case_id} file={doc.filename}")
    flash("Document uploaded.", "success")
    return redirect(url_for("case_detail", case_id=case_id) + "#documents")


@app.route("/documents/<int:doc_id>/download")
@login_required
def document_download(doc_id):
    doc = Document.query.get(doc_id)
    if not doc:
        return render_template("error.html", active="", code=404, message="Document not found."), 404
    if doc.child_id and not children_base_query().filter(Child.child_id == doc.child_id).first():
        return render_template("error.html", active="", code=403,
                                message="You don't have access to this document."), 403
    return send_file(doc.stored_path, as_attachment=True, download_name=doc.filename)


# Editable field map for /children/<id>/edit -- (section label, display
# label, form field name, model accessor, python type). Kept in one place
# so the edit route and the audit log stay in sync automatically.
EDITABLE_FIELDS = [
    ("Family & Living Situation", "family", [
        ("monthly_income", "Monthly income", float),
        ("family_size", "Family size", int),
        ("house_type", "House type", str),
        ("water_source", "Water source", str),
        ("migration_status", "Migration status", str),
        ("mother_education", "Mother's education", str),
        ("father_education", "Father's education", str),
        ("parents_occupation", "Parents' occupation", str),
    ]),
    ("Education", "survey", [
        ("school_attendance_pct", "School attendance %", float),
        ("distance_to_school_km", "Distance to school (km)", float),
    ]),
    ("Education", "employment", [
        ("dropout", "Dropout status", "bool"),
    ]),
    ("Health & Well-being", "child", [
        ("health_status", "Health status", str),
        ("nutrition_score", "Nutrition score", float),
        ("disability", "Disability", "bool"),
    ]),
    ("Employment", "employment", [
        ("industry", "Industry", str),
        ("type_of_work", "Type of work", str),
        ("working_hours", "Working hours / day", float),
    ]),
]


@app.route("/children/<child_id>/custom-fields", methods=["POST"])
@write_required
def child_custom_fields(child_id):
    if not Child.query.get(child_id):
        return render_template("error.html", active="children", code=404, message="No child with that ID."), 404
    defs = {d.field_id: d for d in CustomFieldDefinition.query.filter_by(is_active=True).all()}
    changed = 0
    for key, raw in request.form.items():
        if not key.startswith("field_"):
            continue
        try:
            field_id = int(key.split("_", 1)[1])
        except ValueError:
            continue
        definition = defs.get(field_id)
        if not definition:
            continue
        new_value = raw.strip() or None
        row = ChildCustomFieldValue.query.filter_by(child_id=child_id, field_id=field_id).first()
        old_value = row.value if row else None
        if new_value == old_value:
            continue
        if row:
            row.value = new_value
            row.updated_by = session.get("user")
            row.updated_at = dt.datetime.utcnow()
        else:
            db.session.add(ChildCustomFieldValue(child_id=child_id, field_id=field_id,
                                                   value=new_value, updated_by=session.get("user")))
        log_field_change(child_id, f"Custom · {definition.category}", definition.label,
                          old_value, new_value, session.get("user"))
        changed += 1
    if changed:
        db.session.commit()
        log_activity(session.get("user"), "child_custom_fields_updated", f"child={child_id} fields={changed}")
        flash(f"Updated {changed} custom field(s).", "success")
    else:
        flash("No changes to save.", "error")
    return redirect(url_for("child_detail", child_id=child_id) + "#custom")


# ---------------------------------------------------------------
# Admin: custom field definitions
# ---------------------------------------------------------------

@app.route("/admin/custom-fields", methods=["GET", "POST"])
@admin_required
def admin_custom_fields():
    if request.method == "POST":
        action = request.form.get("action", "create")
        if action == "create":
            label = request.form.get("label", "").strip()
            category = request.form.get("category", "Custom")
            field_type = request.form.get("field_type", "text")
            if label:
                db.session.add(CustomFieldDefinition(label=label, category=category, field_type=field_type,
                                                       created_by=session.get("user")))
                db.session.commit()
                log_activity(session.get("user"), "custom_field_created", label)
                flash(f"Added custom field '{label}' — now available on every child's profile.", "success")
        elif action == "deactivate":
            field_id = request.form.get("field_id")
            definition = CustomFieldDefinition.query.get(int(field_id)) if field_id else None
            if definition:
                definition.is_active = False
                db.session.commit()
                log_activity(session.get("user"), "custom_field_deactivated", definition.label)
                flash(f"Removed '{definition.label}' from new child profiles (existing values are kept).", "success")
        return redirect(url_for("admin_custom_fields"))

    fields = CustomFieldDefinition.query.order_by(CustomFieldDefinition.is_active.desc(),
                                                    CustomFieldDefinition.category).all()
    return render_template("admin_custom_fields.html", active="", fields=fields, info_categories=INFO_CATEGORIES + ["Custom"])



@app.route("/children/<child_id>/edit", methods=["GET", "POST"])
@write_required
def child_edit(child_id):
    row = children_base_query().filter(Child.child_id == child_id).first()
    if not row:
        return render_template("error.html", active="children", code=404, message="No child with that ID."), 404
    child, family, score, survey, employment = row
    model_lookup = {"family": family, "survey": survey, "employment": employment, "child": child}

    if request.method == "POST":
        reason = request.form.get("reason", "").strip()
        changed = 0
        for section, model_key, fields in EDITABLE_FIELDS:
            instance = model_lookup.get(model_key)
            if instance is None:
                continue
            for field_name, label, ftype in fields:
                if field_name not in request.form:
                    continue
                raw = request.form.get(field_name, "").strip()
                old_value = getattr(instance, field_name, None)
                try:
                    if ftype == "bool":
                        new_value = raw == "Yes"
                    elif ftype is int:
                        new_value = int(raw) if raw != "" else None
                    elif ftype is float:
                        new_value = float(raw) if raw != "" else None
                    else:
                        new_value = raw or None
                except ValueError:
                    continue
                if new_value != old_value:
                    log_field_change(child_id, section, label, old_value, new_value,
                                      session.get("user"), reason)
                    setattr(instance, field_name, new_value)
                    changed += 1
        if changed:
            db.session.commit()
            log_activity(session.get("user"), "child_profile_edited", f"child={child_id} fields={changed}")
            flash(f"Updated {changed} field(s) — previous values kept in change history.", "success")
        else:
            flash("No changes to save.", "error")
        return redirect(url_for("child_detail", child_id=child_id) + "#history")

    return render_template("child_edit.html", active="children", child=child, family=family,
                            survey=survey, employment=employment, editable_fields=EDITABLE_FIELDS)


# ---------------------------------------------------------------
# Heatmap
# ---------------------------------------------------------------

@app.route("/heatmap")
@login_required
def heatmap():
    q = (
        db.session.query(Child.child_id, Child.age, Child.gender, Family.district, Family.village,
                          Child.latitude, Child.longitude, RiskScore.risk_score, RiskScore.risk_label)
        .join(Family, Child.family_id == Family.family_id)
        .join(RiskScore, RiskScore.child_id == Child.child_id)
        .filter(Child.latitude.isnot(None), Child.longitude.isnot(None))
    )
    districts = scope_districts()
    if districts is not None:
        q = q.filter(Family.district.in_(districts))
    rows = q.limit(25000).all()
    bands = list(RISK_BANDS)
    # compact row format keeps the payload small: [id, lat, lng, score, bandIdx, age, gender, village, district]
    points = [[r[0], round(r[5], 4), round(r[6], 4), round(r[7], 1), bands.index(r[8]) if r[8] in bands else 0,
               r[1], r[2], r[4], r[3]] for r in rows]

    agg_q = (
        db.session.query(Family.district, db.func.count(Child.child_id), db.func.avg(RiskScore.risk_score),
                         db.func.avg(Child.latitude), db.func.avg(Child.longitude),
                         db.func.sum(db.case((RiskScore.risk_label.in_(("High", "Critical")), 1), else_=0)))
        .join(Child, Child.family_id == Family.family_id)
        .join(RiskScore, RiskScore.child_id == Child.child_id)
        .group_by(Family.district)
    )
    if districts is not None:
        agg_q = agg_q.filter(Family.district.in_(districts))
    district_stats = [{
        "district": d, "count": c, "avg": round(a or 0, 1), "lat": la, "lng": ln, "high": int(h or 0),
    } for d, c, a, la, ln, h in agg_q.all()]
    district_stats.sort(key=lambda x: x["avg"], reverse=True)

    center_lat = sum(p[1] for p in points) / len(points) if points else 17.9
    center_lng = sum(p[2] for p in points) / len(points) if points else 79.0
    return render_template("heatmap.html", active="heatmap", points_json=json.dumps(points, separators=(",", ":")),
                            districts_json=json.dumps(district_stats), bands_json=json.dumps(bands),
                            center_lat=center_lat, center_lng=center_lng, count=len(points))


# ---------------------------------------------------------------
# Alerts
# ---------------------------------------------------------------

@app.route("/alerts", methods=["GET", "POST"])
@login_required
def alerts():
    districts = scope_districts()

    def alerts_base():
        q = Alert.query
        if districts is not None:
            q = q.join(Child, Child.child_id == Alert.child_id).join(Family, Child.family_id == Family.family_id).filter(Family.district.in_(districts))
        return q

    if request.method == "POST":
        blocked = block_if_read_only()
        if blocked:
            return blocked
        alert_id = int(request.form["alert_id"])
        new_status = request.form["status"]
        a = alerts_base().filter(Alert.alert_id == alert_id).first()
        if a:
            a.status = new_status
            a.resolved_at = dt.datetime.utcnow() if new_status == "Resolved" else None
            db.session.commit()
            log_activity(session.get("user"), "alert_status_update", f"alert={alert_id} -> {new_status}")
        return redirect(url_for("alerts", status=request.args.get("status", "New")))

    status_filter = request.args.get("status", "New")
    q = alerts_base()
    if status_filter != "All":
        q = q.filter(Alert.status == status_filter)
    rows = q.order_by(Alert.created_at.desc()).limit(300).all()

    counts = {s: alerts_base().filter(Alert.status == s).count() for s in ["New", "Reviewed", "Resolved"]}
    return render_template("alerts.html", active="alerts", alerts=rows, status_filter=status_filter, counts=counts)


# ---------------------------------------------------------------
# Case management
# ---------------------------------------------------------------

def cases_base_query():
    q = db.session.query(Case, Child, Family).join(Child, Case.child_id == Child.child_id).join(
        Family, Child.family_id == Family.family_id)
    districts = scope_districts()
    if districts is not None:
        q = q.filter(Family.district.in_(districts))
    return q


@app.route("/cases")
@login_required
def cases_list():
    status_filter = request.args.get("status", "Open")
    assigned_filter = request.args.get("assigned", "all")
    q = cases_base_query()
    if status_filter != "All":
        q = q.filter(Case.status == status_filter)
    if assigned_filter == "me":
        q = q.filter(Case.assigned_to == session.get("user"))
    rows = q.order_by(Case.priority.desc(), Case.opened_at.desc()).limit(300).all()

    counts_base = cases_base_query()
    if assigned_filter == "me":
        counts_base = counts_base.filter(Case.assigned_to == session.get("user"))
    counts = {s: counts_base.filter(Case.status == s).count() for s in CASE_STATUSES}

    my_cases_count = cases_base_query().filter(Case.assigned_to == session.get("user")).count()

    can_bulk_reassign = session.get("role") in ("coordinator", "ngo_admin", "admin")
    officers = []
    if can_bulk_reassign:
        officers_q = User.query.filter(User.role.in_(("ngo_user", "nodal_officer")), User.is_active == True)  # noqa: E712
        if session.get("role") in ("coordinator", "ngo_admin"):
            officers_q = officers_q.filter(db.or_(User.organization_id == session.get("organization_id"),
                                                    User.role == "nodal_officer"))
        officers = officers_q.order_by(User.full_name).all()

    results = [{"case": c, "child": ch, "family": fam} for c, ch, fam in rows]
    return render_template("cases_list.html", active="cases", results=results,
                            status_filter=status_filter, counts=counts,
                            assigned_filter=assigned_filter, my_cases_count=my_cases_count,
                            can_bulk_reassign=can_bulk_reassign, officers=officers)


@app.route("/cases/bulk", methods=["POST"])
@login_required
def cases_bulk_update():
    blocked = block_if_read_only()
    if blocked:
        return blocked
    status_filter = request.form.get("status_filter", "Open")
    assigned_filter = request.form.get("assigned_filter", "all")
    redirect_to = redirect(url_for("cases_list", status=status_filter, assigned=assigned_filter))

    case_ids = [int(cid) for cid in request.form.getlist("case_ids") if cid.isdigit()]
    action = request.form.get("bulk_action")
    if not case_ids or not action:
        flash("Select at least one case and a bulk action.", "error")
        return redirect_to

    # Scoped through cases_base_query() -- a user can never bulk-touch a
    # case outside their district/organization, even by guessing IDs.
    rows = cases_base_query().filter(Case.case_id.in_(case_ids)).all()
    cases = [c for c, _ch, _fam in rows]
    if not cases:
        flash("None of the selected cases are in your scope.", "error")
        return redirect_to

    actor = session.get("name") or session.get("user")
    if action == "close":
        for c in cases:
            if c.status != "Closed":
                db.session.add(CaseNote(case_id=c.case_id, note_type="Status Change",
                                         note=f"Status changed from {c.status} to Closed by {actor} (bulk action).",
                                         author=session.get("user")))
                c.status, c.closed_at = "Closed", dt.datetime.utcnow()
        flash(f"Closed {len(cases)} case(s).", "success")
    elif action == "followup":
        for c in cases:
            if c.status != "Follow-up":
                db.session.add(CaseNote(case_id=c.case_id, note_type="Status Change",
                                         note=f"Status changed from {c.status} to Follow-up by {actor} (bulk action).",
                                         author=session.get("user")))
                c.status, c.closed_at = "Follow-up", None
        flash(f"Marked {len(cases)} case(s) as Follow-up.", "success")
    elif action == "reassign":
        if session.get("role") not in ("coordinator", "ngo_admin", "admin"):
            flash("You don't have permission to reassign cases.", "error")
            return redirect_to
        new_officer = request.form.get("bulk_assigned_to") or None
        for c in cases:
            c.assigned_to = new_officer
            db.session.add(CaseNote(case_id=c.case_id, note_type="Note",
                                     note=f"Case reassigned to {new_officer or 'unassigned'} by {actor} (bulk action).",
                                     author=session.get("user")))
        flash(f"Reassigned {len(cases)} case(s) to {new_officer or 'unassigned'}.", "success")
    else:
        flash("Unknown bulk action.", "error")
        return redirect_to

    db.session.commit()
    log_activity(session.get("user"), "cases_bulk_update", f"action={action} count={len(cases)}")
    return redirect_to


@app.route("/cases/new/<child_id>", methods=["GET", "POST"])
@write_required
def case_new(child_id):
    row = children_base_query().filter(Child.child_id == child_id).first()
    if not row:
        return render_template("error.html", active="children", code=404, message="No child with that ID."), 404
    child, family, score, survey, employment = row

    if request.method == "POST":
        case_type = request.form.get("case_type", "Risk Follow-up")
        priority = request.form.get("priority", "Normal")
        description = request.form.get("description", "").strip()
        is_emergency = request.form.get("emergency") == "1"
        if is_emergency:
            case_type, priority = "Emergency", "Critical"

        case = Case(child_id=child_id, case_type=case_type, priority=priority,
                    description=description, opened_by=session.get("user"),
                    assigned_to=session.get("user"))
        db.session.add(case)
        db.session.commit()
        log_activity(session.get("user"), "case_opened", f"case={case.case_id} child={child_id} type={case_type}")

        if is_emergency:
            db.session.add(Alert(child_id=child_id, alert_type="Emergency SOS", severity="Critical",
                                  message=f"Emergency reported by {session.get('name') or session.get('user')}: "
                                          f"{description or case_type}", status="New"))
            db.session.commit()
            log_activity(session.get("user"), "emergency_reported", f"child={child_id}")

        return redirect(url_for("case_detail", case_id=case.case_id))

    prefill_emergency = request.args.get("emergency") == "1"
    return render_template("case_new.html", active="children", child=child, family=family,
                            case_types=CASE_TYPES, priorities=CASE_PRIORITIES,
                            prefill_emergency=prefill_emergency)


@app.route("/cases/<int:case_id>", methods=["GET", "POST"])
@login_required
def case_detail(case_id):
    row = cases_base_query().filter(Case.case_id == case_id).first()
    if not row:
        return render_template("error.html", active="cases", code=404, message="No case with that ID."), 404
    case, child, family = row

    if request.method == "POST":
        blocked = block_if_read_only()
        if blocked:
            return blocked
        action = request.form.get("action")
        if action == "add_note":
            note_text = request.form.get("note", "").strip()
            if note_text:
                db.session.add(CaseNote(case_id=case_id, note_type=request.form.get("note_type", "Note"),
                                         note=note_text, author=session.get("user")))
                next_visit = request.form.get("next_visit_date")
                if next_visit:
                    case.next_visit_date = dt.datetime.strptime(next_visit, "%Y-%m-%d").date()
                db.session.commit()
                log_activity(session.get("user"), "case_note_added", f"case={case_id}")
        elif action == "set_status":
            new_status = request.form.get("status")
            if new_status in CASE_STATUSES and new_status != case.status:
                old_status = case.status
                case.status = new_status
                case.closed_at = dt.datetime.utcnow() if new_status == "Closed" else None
                db.session.add(CaseNote(case_id=case_id, note_type="Status Change",
                                         note=f"Status changed from {old_status} to {new_status} by "
                                              f"{session.get('name') or session.get('user')}.",
                                         author=session.get("user")))
                db.session.commit()
                log_activity(session.get("user"), "case_status_update", f"case={case_id} -> {new_status}")
        elif action == "reassign" and session.get("role") in ("coordinator", "ngo_admin", "admin"):
            new_officer = request.form.get("assigned_to") or None
            case.assigned_to = new_officer
            db.session.add(CaseNote(case_id=case_id, note_type="Note",
                                     note=f"Case reassigned to {new_officer or 'unassigned'} by {session.get('user')}.",
                                     author=session.get("user")))
            db.session.commit()
            log_activity(session.get("user"), "case_reassigned", f"case={case_id} -> {new_officer}")
        return redirect(url_for("case_detail", case_id=case_id))

    notes = CaseNote.query.filter_by(case_id=case_id).order_by(CaseNote.created_at.desc()).all()
    score = RiskScore.query.filter_by(child_id=case.child_id).first()
    documents = Document.query.filter_by(case_id=case_id).order_by(Document.uploaded_at.desc()).all()

    officers = []
    if session.get("role") in ("coordinator", "ngo_admin", "admin"):
        ngo_q = User.query.filter(User.role == "ngo_user", User.is_active == True)  # noqa: E712
        if session.get("role") in ("coordinator", "ngo_admin"):
            ngo_q = ngo_q.filter(User.organization_id == session.get("organization_id"))
        # Also offer the District Child Protection Officer(s) covering
        # this case's district -- a case is just as often handed to the
        # government-side DCPO as kept with an NGO field worker.
        dcpo_q = User.query.filter(User.role == "nodal_officer", User.is_active == True,  # noqa: E712
                                    User.assigned_district == family.district)
        officers = sorted(ngo_q.all() + dcpo_q.all(), key=lambda u: u.full_name)

    return render_template("case_detail.html", active="cases", case=case, child=child, family=family,
                            score=score, notes=notes, note_types=NOTE_TYPES,
                            case_statuses=CASE_STATUSES, risk_colors=RISK_COLORS, officers=officers,
                            documents=documents)


# ---------------------------------------------------------------
# Messages: user <-> admin communication / "request assistance"
# ---------------------------------------------------------------

@app.route("/messages", methods=["GET", "POST"])
@login_required
def messages():
    if session.get("role") == "admin":
        return redirect(url_for("admin_messages"))
    username = session.get("user")
    is_officer = session.get("role") == "nodal_officer"

    if request.method == "POST":
        subject = request.form.get("subject", "").strip()
        body = request.form.get("body", "").strip()
        child_id = request.form.get("child_id") or None
        case_id = request.form.get("case_id") or None
        channel = request.form.get("channel", "admin") if is_officer else "admin"
        if channel not in ("admin", "coordinator"):
            channel = "admin"
        if not subject:
            subject = "Message to district coordinator" if channel == "coordinator" else "Message to admin"
        if not body:
            flash("Write a message before sending.", "error")
        else:
            db.session.add(Message(thread_user=username, sender=username, recipient=None, channel=channel,
                                    child_id=child_id, case_id=int(case_id) if case_id else None,
                                    subject=subject, body=body))
            db.session.commit()
            log_activity(username, "message_sent", f"channel={channel} subject={subject}")
            flash("Sent to your district coordinator." if channel == "coordinator" else "Sent to the admin team.",
                  "success")
        return redirect(url_for("messages"))

    thread = Message.query.filter_by(thread_user=username).order_by(Message.created_at).all()
    unread = [m for m in thread if m.recipient == username and not m.is_read]
    for m in unread:
        m.is_read = True
    if unread:
        db.session.commit()

    default_channel = request.args.get("channel", "admin")
    if default_channel not in ("admin", "coordinator"):
        default_channel = "admin"

    prefill_child = Child.query.get(request.args.get("child_id")) if request.args.get("child_id") else None
    prefill_case = Case.query.get(request.args.get("case_id")) if request.args.get("case_id") else None
    return render_template("messages.html", active="messages", thread=thread, is_officer=is_officer,
                            default_channel=default_channel,
                            prefill_child=prefill_child, prefill_case=prefill_case)


@app.route("/admin/messages")
@admin_required
def admin_messages():
    latest_by_thread = (
        db.session.query(Message.thread_user, db.func.max(Message.created_at))
        .filter(Message.channel == "admin")
        .group_by(Message.thread_user).all()
    )
    threads = []
    for thread_user, latest_at in latest_by_thread:
        last_msg = Message.query.filter_by(thread_user=thread_user, created_at=latest_at, channel="admin").first()
        unread = Message.query.filter_by(thread_user=thread_user, recipient=None, is_read=False, channel="admin").count()
        threads.append({"thread_user": thread_user, "last": last_msg, "unread": unread})
    threads.sort(key=lambda t: t["last"].created_at, reverse=True)
    return render_template("admin_messages.html", active="admin", threads=threads)


@app.route("/admin/messages/<thread_user>", methods=["GET", "POST"])
@admin_required
def admin_message_thread(thread_user):
    if request.method == "POST":
        body = request.form.get("body", "").strip()
        if not body:
            flash("Write a reply before sending.", "error")
        else:
            db.session.add(Message(thread_user=thread_user, sender=session.get("user"), recipient=thread_user,
                                    channel="admin", subject="Re: message", body=body))
            db.session.commit()
            log_activity(session.get("user"), "message_replied", f"to={thread_user}")
        return redirect(url_for("admin_message_thread", thread_user=thread_user))

    thread = Message.query.filter_by(thread_user=thread_user, channel="admin").order_by(Message.created_at).all()
    if not thread:
        return render_template("error.html", active="admin", code=404, message="No conversation with that user."), 404
    unread = [m for m in thread if m.recipient is None and not m.is_read]
    for m in unread:
        m.is_read = True
    if unread:
        db.session.commit()
    officer = User.query.filter_by(username=thread_user).first()
    return render_template("admin_message_thread.html", active="admin", thread=thread,
                            thread_user=thread_user, officer=officer)


# ---------------------------------------------------------------
# Coordinator inbox: the "district coordinator" side of an officer's
# channel='coordinator' messages. Scoped to whichever districts this
# coordinator/ngo_admin covers (same scope_districts() rule used
# everywhere else), so a coordinator only ever sees officers in their
# own operational area -- never every district in the system.
# ---------------------------------------------------------------

def _coordinator_officer_usernames():
    districts = scope_districts()
    if not districts:
        return []
    return [u.username for u in User.query.filter(
        User.role == "nodal_officer", User.assigned_district.in_(districts)).all()]


@app.route("/coordinator/messages")
@coordinator_required
def coordinator_messages():
    officer_usernames = _coordinator_officer_usernames()
    threads = []
    if officer_usernames:
        latest_by_thread = (
            db.session.query(Message.thread_user, db.func.max(Message.created_at))
            .filter(Message.channel == "coordinator", Message.thread_user.in_(officer_usernames))
            .group_by(Message.thread_user).all()
        )
        for thread_user, latest_at in latest_by_thread:
            last_msg = Message.query.filter_by(thread_user=thread_user, created_at=latest_at,
                                                 channel="coordinator").first()
            unread = Message.query.filter_by(thread_user=thread_user, recipient=None, is_read=False,
                                               channel="coordinator").count()
            officer = User.query.filter_by(username=thread_user).first()
            threads.append({"thread_user": thread_user, "last": last_msg, "unread": unread, "officer": officer})
        threads.sort(key=lambda t: t["last"].created_at, reverse=True)
    return render_template("coordinator_messages.html", active="messages", threads=threads)


@app.route("/coordinator/messages/<thread_user>", methods=["GET", "POST"])
@coordinator_required
def coordinator_message_thread(thread_user):
    if thread_user not in _coordinator_officer_usernames():
        return render_template("error.html", active="messages", code=403,
                                message="That officer isn't in a district you cover."), 403

    if request.method == "POST":
        blocked = block_if_read_only()
        if blocked:
            return blocked
        body = request.form.get("body", "").strip()
        if not body:
            flash("Write a reply before sending.", "error")
        else:
            db.session.add(Message(thread_user=thread_user, sender=session.get("user"), recipient=thread_user,
                                    channel="coordinator", subject="Re: message", body=body))
            db.session.commit()
            log_activity(session.get("user"), "message_replied", f"to={thread_user}")
        return redirect(url_for("coordinator_message_thread", thread_user=thread_user))

    thread = Message.query.filter_by(thread_user=thread_user, channel="coordinator").order_by(Message.created_at).all()
    if not thread:
        return render_template("error.html", active="messages", code=404,
                                message="No conversation with that officer."), 404
    unread = [m for m in thread if m.recipient is None and not m.is_read]
    for m in unread:
        m.is_read = True
    if unread:
        db.session.commit()
    officer = User.query.filter_by(username=thread_user).first()
    return render_template("coordinator_message_thread.html", active="messages", thread=thread,
                            thread_user=thread_user, officer=officer)


# ---------------------------------------------------------------
# Reports / export
# ---------------------------------------------------------------

@app.route("/reports")
@login_required
def reports():
    data = load_dashboard_data()

    case_perf_q = (
        db.session.query(Family.district, db.func.count(Case.case_id),
                          db.func.sum(db.case((Case.status == "Closed", 1), else_=0)),
                          db.func.sum(db.case((Case.priority == "Critical", 1), else_=0)),
                          db.func.avg(db.func.julianday(Case.closed_at) - db.func.julianday(Case.opened_at)))
        .join(Child, Case.child_id == Child.child_id)
        .join(Family, Child.family_id == Family.family_id)
        .group_by(Family.district)
        .order_by(db.func.count(Case.case_id).desc())
    )
    districts = data["scope_districts"]
    if districts is not None:
        case_perf_q = case_perf_q.filter(Family.district.in_(districts))

    case_performance = []
    for dname, opened, closed, critical, avg_days in case_perf_q.all():
        case_performance.append({
            "district": dname, "opened": opened, "closed": closed or 0,
            "open_now": opened - (closed or 0), "critical": critical or 0,
            "avg_resolution_days": round(avg_days, 1) if avg_days else None,
        })

    officer_performance = []
    if session.get("role") in ("coordinator", "ngo_admin", "admin"):
        officer_q = (
            db.session.query(Case.assigned_to, db.func.count(Case.case_id),
                              db.func.sum(db.case((Case.status == "Closed", 1), else_=0)),
                              db.func.sum(db.case((Case.priority == "Critical", 1), else_=0)))
            .join(Child, Case.child_id == Child.child_id)
            .join(Family, Child.family_id == Family.family_id)
            .filter(Case.assigned_to.isnot(None))
            .group_by(Case.assigned_to)
            .order_by(db.func.count(Case.case_id).desc())
        )
        if districts is not None:
            officer_q = officer_q.filter(Family.district.in_(districts))
        for officer, opened, closed, critical in officer_q.all():
            officer_performance.append({
                "officer": officer, "opened": opened, "closed": closed or 0,
                "open_now": opened - (closed or 0), "critical": critical or 0,
            })

    return render_template("reports.html", active="reports", case_performance=case_performance,
                            officer_performance=officer_performance, **data)


@app.route("/reports/export.csv")
@login_required
def export_csv():
    q = apply_children_filters(children_base_query(), request.args)
    rows = q.all()
    buf = io.StringIO()
    buf.write("child_id,age,gender,district,village,risk_score,risk_label,attendance_pct,industry,working_hours\n")
    for child, family, score, survey, employment in rows:
        buf.write(f'{child.child_id},{child.age},{child.gender},"{family.district}","{family.village}",'
                   f'{score.risk_score},{score.risk_label},{survey.school_attendance_pct if survey else ""},'
                   f'"{employment.industry if employment else ""}",{employment.working_hours if employment else ""}\n')
    mem = io.BytesIO(buf.getvalue().encode("utf-8"))
    log_activity(session.get("user"), "export_csv")
    return send_file(mem, mimetype="text/csv", as_attachment=True, download_name="clri_children_export.csv")


@app.route("/reports/export.xlsx")
@login_required
def export_xlsx():
    q = apply_children_filters(children_base_query(), request.args)
    rows = q.all()
    records = [{
        "Child ID": c.child_id, "Age": c.age, "Gender": c.gender, "District": f.district, "Village": f.village,
        "Risk Score": s.risk_score, "Risk Label": s.risk_label,
        "Attendance %": sv.school_attendance_pct if sv else None,
        "Industry": e.industry if e else None, "Working Hours": e.working_hours if e else None,
    } for c, f, s, sv, e in rows]
    df = pd.DataFrame(records)
    mem = io.BytesIO()
    with pd.ExcelWriter(mem, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="Children")
    mem.seek(0)
    log_activity(session.get("user"), "export_xlsx")
    return send_file(mem, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                      as_attachment=True, download_name="clri_children_export.xlsx")


@app.route("/reports/export.pdf")
@login_required
def export_pdf():
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.units import cm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.lib.styles import getSampleStyleSheet

    data = load_dashboard_data()
    styles = getSampleStyleSheet()
    mem = io.BytesIO()
    doc = SimpleDocTemplate(mem, pagesize=A4, topMargin=2*cm, bottomMargin=2*cm)
    story = [
        Paragraph("CLRI System — Risk Summary Report", styles["Title"]),
        Paragraph(f"Generated {dt.datetime.now().strftime('%d %b %Y, %H:%M')}", styles["Normal"]),
        Spacer(1, 16),
        Paragraph(f"<b>{data['total_children']}</b> children scored across <b>{data['district_count']}</b> districts.", styles["Normal"]),
        Paragraph(f"Best-performing model: <b>{data['best_model']}</b> (accuracy {data['best_accuracy']}%, ROC-AUC {data['best_auc']}).", styles["Normal"]),
        Spacer(1, 16),
        Paragraph("Risk band distribution", styles["Heading2"]),
    ]
    band_table = [["Band", "Children"]] + [[k, str(v)] for k, v in data["risk_counts"].items()]
    t = Table(band_table, colWidths=[6*cm, 6*cm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#16233A")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
    ]))
    story.append(t)
    story.append(Spacer(1, 16))
    story.append(Paragraph("Top districts by average risk", styles["Heading2"]))
    dist_table = [["District", "Children", "Avg. risk score"]] + [
        [d["district"], str(d["count"]), str(d["avg_risk"])] for d in data["district_ranking"][:10]
    ]
    t2 = Table(dist_table, colWidths=[6*cm, 4*cm, 4*cm])
    t2.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#16233A")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
    ]))
    story.append(t2)
    story.append(Spacer(1, 16))
    story.append(Paragraph("Recommendations", styles["Heading2"]))
    for line in [
        "Prioritise field visits in the top-ranked districts above, starting with Critical-band children.",
        "Cross-check Low Attendance and Dropout Detected alerts first -- these are the fastest-moving risk signals.",
        "Districts with low government-scheme coverage alongside high average risk are candidates for outreach campaigns.",
    ]:
        story.append(Paragraph(f"- {line}", styles["Normal"]))

    doc.build(story)
    mem.seek(0)
    log_activity(session.get("user"), "export_pdf")
    return send_file(mem, mimetype="application/pdf", as_attachment=True, download_name="clri_risk_summary.pdf")


# ---------------------------------------------------------------
# Survey upload + column mapping
# ---------------------------------------------------------------

SYSTEM_FIELDS = [
    ("child_id", "Child ID", False),
    ("age", "Age", True),
    ("gender", "Gender", True),
    ("district", "District", True),
    ("village", "Village", True),
    ("latitude", "Latitude", False),
    ("longitude", "Longitude", False),
    ("monthly_income", "Monthly income", True),
    ("family_size", "Family size", True),
    ("mother_education", "Mother's education", False),
    ("father_education", "Father's education", False),
    ("parents_occupation", "Parents' occupation", False),
    ("migration_status", "Migration status", False),
    ("disability", "Disability (Yes/No)", False),
    ("government_scheme", "Government scheme (Yes/No)", False),
    ("ngo_support", "NGO support (Yes/No)", False),
    ("distance_to_school_km", "Distance to school (km)", False),
    ("school_attendance_pct", "School attendance %", True),
    ("dropout", "Dropout (Yes/No)", False),
    ("working_hours_per_day", "Working hours/day", True),
    ("industry", "Industry", False),
    ("type_of_work", "Type of work", False),
    ("previous_employment", "Previous employment (Yes/No)", False),
    ("nutrition_score", "Nutrition score (0-100)", False),
    ("health_status", "Health status", False),
    ("electricity", "Electricity (Yes/No)", False),
    ("internet", "Internet (Yes/No)", False),
    ("house_type", "House type", False),
    ("water_source", "Water source", False),
    ("poverty_index", "Poverty index (0-100)", False),
    ("education_score", "Education score (0-100)", False),
]
REQUIRED_FIELDS = [k for k, _, req in SYSTEM_FIELDS if req]

EDU_RANK = {"Illiterate": 0, "None": 0, "Primary": 1, "Secondary": 2, "Higher Secondary": 3, "Graduate": 4}
DISTRICT_FALLBACK_CENTER = (20.5, 78.9)


def _norm(s):
    return "".join(ch for ch in str(s).lower() if ch.isalnum())


def suggest_mapping(uploaded_columns):
    normed = {_norm(c): c for c in uploaded_columns}
    suggestions = {}
    for key, label, _ in SYSTEM_FIELDS:
        target = _norm(key)
        if target in normed:
            suggestions[key] = normed[target]
            continue
        hit = next((orig for n, orig in normed.items() if target in n or n in target), None)
        suggestions[key] = hit or ""
    return suggestions


def apply_defaults_and_derive(df):
    df = df.copy()
    n = len(df)

    if "child_id" not in df.columns or df["child_id"].isna().any():
        stamp = dt.datetime.now().strftime("%y%m%d%H%M")
        gen_ids = [f"UP{stamp}{i:05d}" for i in range(n)]
        if "child_id" not in df.columns:
            df["child_id"] = gen_ids
        else:
            df["child_id"] = df["child_id"].fillna(pd.Series(gen_ids))

    district_centers = {d.name: (d.latitude, d.longitude) for d in District.query.all()}
    if "latitude" not in df.columns or "longitude" not in df.columns or df.get("latitude") is None:
        lats, lngs = [], []
        for _, r in df.iterrows():
            base = district_centers.get(r.get("district"), DISTRICT_FALLBACK_CENTER)
            lats.append(round(base[0] + (hash(str(r.get("village", ""))) % 100 - 50) / 500, 5))
            lngs.append(round(base[1] + (hash(str(r.get("village", ""))) % 97 - 48) / 500, 5))
        df["latitude"] = df.get("latitude", pd.Series(lats)).fillna(pd.Series(lats)) if "latitude" in df.columns else lats
        df["longitude"] = df.get("longitude", pd.Series(lngs)).fillna(pd.Series(lngs)) if "longitude" in df.columns else lngs

    defaults = {
        "mother_education": "Secondary", "father_education": "Secondary",
        "parents_occupation": "Daily Wage Worker", "migration_status": "Non-Migrant",
        "disability": "No", "government_scheme": "No", "ngo_support": "No",
        "distance_to_school_km": 2.0, "dropout": "No", "industry": "None",
        "type_of_work": "Not Working", "previous_employment": "No",
        "health_status": "Fair", "electricity": "Yes", "internet": "No",
        "house_type": "Semi-Pucca", "water_source": "Hand Pump",
    }
    for col, val in defaults.items():
        if col not in df.columns:
            df[col] = val
        else:
            df[col] = df[col].fillna(val)

    if "working_hours_per_day" not in df.columns:
        df["working_hours_per_day"] = 0.0

    df["parents_education_score"] = (
        df["mother_education"].map(EDU_RANK).fillna(2) + df["father_education"].map(EDU_RANK).fillna(2)
    )

    if "poverty_index" not in df.columns or df["poverty_index"].isna().any():
        derived = (100 - (df["monthly_income"].clip(upper=60000) / 600)).clip(0, 100).round(1)
        df["poverty_index"] = df["poverty_index"].fillna(derived) if "poverty_index" in df.columns else derived

    if "education_score" not in df.columns or df["education_score"].isna().any():
        derived = (0.6 * df["school_attendance_pct"] + 5 * df["parents_education_score"]).clip(0, 100).round(1)
        df["education_score"] = df["education_score"].fillna(derived) if "education_score" in df.columns else derived

    if "nutrition_score" not in df.columns:
        df["nutrition_score"] = 60.0
    else:
        df["nutrition_score"] = df["nutrition_score"].fillna(60.0)

    for col in ["risk_score", "risk_label"]:
        if col not in df.columns:
            df[col] = None

    return df


@app.route("/survey/upload", methods=["GET", "POST"])
@write_required
def survey_upload():
    if request.method == "POST" and "file" in request.files:
        file = request.files["file"]
        if not file or file.filename == "":
            flash("Choose a CSV or Excel file first.")
            return redirect(url_for("survey_upload"))
        upload_id = uuid.uuid4().hex[:12]
        path = f"uploads/{upload_id}.csv"
        if file.filename.lower().endswith((".xlsx", ".xls")):
            raw = pd.read_excel(file)
        else:
            raw = pd.read_csv(file)
        raw.to_csv(path, index=False)
        session["pending_upload"] = {"path": path, "filename": file.filename, "rows": len(raw)}
        mapping = suggest_mapping(list(raw.columns))
        return render_template("upload_mapping.html", active="upload", fields=SYSTEM_FIELDS,
                                uploaded_columns=list(raw.columns), mapping=mapping,
                                filename=file.filename, row_count=len(raw))
    return render_template("upload.html", active="upload")


@app.route("/survey/upload/confirm", methods=["POST"])
@write_required
def survey_upload_confirm():
    pending = session.get("pending_upload")
    if not pending:
        flash("Upload session expired -- please upload the file again.")
        return redirect(url_for("survey_upload"))

    raw = pd.read_csv(pending["path"])
    mapped = pd.DataFrame()
    applied_map = {}
    for key, label, required in SYSTEM_FIELDS:
        chosen = request.form.get(f"map_{key}", "")
        if chosen and chosen in raw.columns:
            mapped[key] = raw[chosen]
            applied_map[key] = chosen

    missing_required = [k for k in REQUIRED_FIELDS if k not in mapped.columns]
    if missing_required:
        labels = [lbl for k, lbl, _ in SYSTEM_FIELDS if k in missing_required]
        flash(f"These required fields weren't mapped: {', '.join(labels)}. Please map them and try again.")
        mapping = suggest_mapping(list(raw.columns))
        return render_template("upload_mapping.html", active="upload", fields=SYSTEM_FIELDS,
                                uploaded_columns=list(raw.columns), mapping=mapping,
                                filename=pending["filename"], row_count=pending["rows"])

    before = len(mapped)
    mapped = mapped.dropna(subset=REQUIRED_FIELDS)
    dropped = before - len(mapped)

    mapped = apply_defaults_and_derive(mapped)

    # Scoped roles (field worker, coordinator...) can only add children in
    # their own district(s). Rows for any other district used to be saved
    # but then hidden from that user's dashboard/list, which looked like
    # "upload worked but nothing shows up". Skip them and say so clearly.
    scoped = scope_districts()
    out_of_scope = 0
    if scoped is not None:
        in_scope = mapped["district"].astype(str).str.strip().isin(scoped)
        out_of_scope = int((~in_scope).sum())
        mapped = mapped[in_scope].reset_index(drop=True)
        if out_of_scope:
            flash(f"{out_of_scope} row(s) were skipped because their district is outside your "
                  f"assigned area ({', '.join(scoped) if scoped else 'none assigned'}).", "error")
        if not len(mapped):
            flash("No rows were imported -- none of them belong to your assigned district.", "error")
            return redirect(url_for("survey_upload"))

    inserted, skipped_duplicate_ids = load_dataframe_into_db(
        mapped, source=f"upload:{pending['filename']}", run_alerts=True)
    duplicates = len(skipped_duplicate_ids)

    session.pop("pending_upload", None)
    log_activity(session.get("user"), "survey_upload",
                 f"file={pending['filename']} rows={inserted} duplicates_skipped={duplicates}")

    if duplicates:
        sample = ", ".join(skipped_duplicate_ids[:5])
        more = f" and {duplicates - 5} more" if duplicates > 5 else ""
        flash(f"{duplicates} row(s) were skipped because that child_id already exists in the "
              f"system ({sample}{more}). Everything else in the file was imported normally.", "error")

    # Band counts reflect only the rows actually inserted this run --
    # skipped duplicates were already scored the first time they came in.
    newly_inserted = mapped[~mapped["child_id"].astype(str).isin(skipped_duplicate_ids)]
    scored = score_dataframe(newly_inserted) if len(newly_inserted) else newly_inserted
    band_counts = scored["risk_label"].value_counts().to_dict() if len(scored) else {}

    return render_template("upload_result.html", active="upload", inserted=inserted, dropped=dropped,
                            duplicates=duplicates, filename=pending["filename"],
                            band_counts=band_counts, applied_map=applied_map)


# ---------------------------------------------------------------
# Admin
# ---------------------------------------------------------------

ROLE_CHOICES = [
    ("ngo_user", "NGO Field Worker"),
    ("coordinator", "NGO Coordinator"),
    ("ngo_admin", "NGO Administrator"),
    ("nodal_officer", f"{NODAL_OFFICER_LABEL} ({NODAL_OFFICER_LABEL_SHORT} — govt., district-scoped)"),
    ("admin", "Admin (platform, all organizations)"),
    ("researcher", "Researcher (read-only)"),
    ("government", "Government / Child Protection Department (read-only)"),
    ("viewer", "Other (custom, read-only until assigned)"),
]

# Roles an org-scoped NGO Administrator is allowed to hand out to members
# of their own organization. They can promote/demote within their own
# NGO's staff, but can never grant platform-wide Admin, and never touch
# the cross-org read-only roles (Researcher/Government/Other) -- those
# stay a platform-admin decision.
NGO_ADMIN_ASSIGNABLE_ROLES = [
    ("ngo_user", "NGO Field Worker"),
    ("coordinator", "NGO Coordinator"),
    ("ngo_admin", "NGO Administrator"),
]


@app.route("/admin/users", methods=["GET", "POST"])
@admin_or_ngo_admin_required
def admin_users():
    is_super = session.get("role") == "admin"
    my_org_id = session.get("organization_id")

    if request.method == "POST":
        uid = int(request.form["user_id"])
        action = request.form["action"]
        u = User.query.get(uid)

        if u and not is_super:
            # An NGO Administrator only manages people in their own
            # organization -- never another NGO's staff, and never anyone
            # with no organization at all (admins/researchers/government/
            # viewers).
            if not my_org_id or u.organization_id != my_org_id:
                flash("You can only manage users in your own organization.", "error")
                return redirect(url_for("admin_users"))
            if action == "set_organization":
                flash("Only a platform admin can move a user to a different organization.", "error")
                return redirect(url_for("admin_users"))

        if u:
            if action == "activate":
                u.is_active = True
            elif action == "deactivate":
                u.is_active = False
            elif action == "set_role":
                if u.username == session.get("user"):
                    flash("You can't change your own role from here -- have another admin do it.", "error")
                    return redirect(url_for("admin_users"))
                new_role = request.form.get("role")
                allowed_roles = dict(ROLE_CHOICES) if is_super else dict(NGO_ADMIN_ASSIGNABLE_ROLES)
                if new_role in allowed_roles:
                    u.role = new_role
                    if new_role not in ("ngo_user", "coordinator", "nodal_officer"):
                        u.assigned_district = None  # only field-level roles carry a single-district assignment
                    if new_role != "ngo_admin" and new_role not in ("ngo_user", "coordinator"):
                        u.organization_id = None  # promoted out of their NGO entirely (admin/researcher/government/viewer/nodal_officer)
                else:
                    flash("You aren't allowed to assign that role.", "error")
                    return redirect(url_for("admin_users"))
            elif action == "set_district":
                u.assigned_district = request.form.get("assigned_district") or None
            elif action == "set_organization":
                org_id = request.form.get("organization_id")
                u.organization_id = int(org_id) if org_id else None
            db.session.commit()
            log_activity(session.get("user"), "admin_users_update", f"user={u.username} action={action}")
        return redirect(url_for("admin_users"))

    users_q = User.query
    if not is_super:
        users_q = users_q.filter(User.organization_id == my_org_id) if my_org_id else users_q.filter(db.false())
    all_users = users_q.order_by(User.is_active.asc(), User.created_at.desc()).all()

    # Split into tabs so "Manage users" isn't one giant undifferentiated
    # table -- pending approvals, active NGO staff, and read-only
    # (Researcher/Government/Other) accounts are different workflows for
    # an admin and deserve to be found separately.
    pending_users = [u for u in all_users if not u.is_active]
    staff_users = [u for u in all_users if u.is_active and u.role in ("ngo_user", "coordinator", "ngo_admin", "nodal_officer", "admin")]
    readonly_users = [u for u in all_users if u.is_active and u.role in ("researcher", "government", "viewer")]

    # An NGO Administrator's query is already scoped to their own
    # organization, and read-only accounts (researcher/government/viewer)
    # never belong to an organization -- so that tab would always render
    # empty for them. Drop it rather than show a permanently-blank tab.
    tabs = [("pending", "Pending approval", len(pending_users)), ("staff", "Active NGO staff", len(staff_users))]
    if is_super:
        tabs.append(("readonly", "Read-only accounts", len(readonly_users)))
    tabs.append(("all", "All users", len(all_users)))

    tab = request.args.get("tab", "pending" if pending_users else "staff")
    if not is_super and tab == "readonly":
        tab = "staff"
    tab_users = {"pending": pending_users, "staff": staff_users, "readonly": readonly_users, "all": all_users}.get(tab, all_users)

    districts = all_known_districts()
    organizations = Organization.query.order_by(Organization.name).all()
    role_choices = ROLE_CHOICES if is_super else NGO_ADMIN_ASSIGNABLE_ROLES
    return render_template("admin_users.html", active="admin", users=tab_users, districts=districts,
                            organizations=organizations, role_choices=role_choices, is_super=is_super,
                            tab=tab, tabs=tabs, pending_count=len(pending_users), staff_count=len(staff_users),
                            readonly_count=len(readonly_users), all_count=len(all_users))


@app.route("/admin/logs")
@admin_required
def admin_logs():
    logs = ActivityLog.query.order_by(ActivityLog.created_at.desc()).limit(200).all()
    total_children = Child.query.count()
    return render_template("admin_logs.html", active="admin", logs=logs, total_children=total_children)


@app.route("/admin/models", methods=["GET", "POST"])
@admin_required
def admin_models():
    """Read-only view of the 9 trained models plus a one-click retrain
    trigger. Retraining regenerates the synthetic dataset and re-runs
    ml/train_models.py as a background process -- the page just kicks
    it off and lets the admin refresh to see updated numbers once the
    new reports/model_comparison.json lands (best_model.pkl is only
    swapped in by train_models.py itself once it's confident)."""
    if request.method == "POST":
        import subprocess, sys
        try:
            subprocess.Popen([sys.executable, "ml/train_models.py"])
            flash("Retraining started in the background. This can take a minute or two -- "
                  "refresh this page afterwards to see updated results.", "success")
            log_activity(session.get("user"), "model_retrain_triggered")
        except Exception as exc:
            flash(f"Couldn't start retraining: {exc}", "error")
        return redirect(url_for("admin_models"))

    with open("reports/model_comparison.json") as f:
        model_report = json.load(f)
    rows = []
    for name, m in model_report["results"].items():
        rows.append({
            "name": name, "is_best": name == model_report["best_model"],
            "accuracy": round(m["accuracy"] * 100, 1), "precision": round(m["precision"] * 100, 1),
            "recall": round(m["recall"] * 100, 1), "f1": round(m["f1"] * 100, 1),
            "roc_auc": m["roc_auc"],
        })
    rows.sort(key=lambda r: r["roc_auc"], reverse=True)
    model_path = os.path.join("models", "best_model.pkl")
    model_updated = None
    if os.path.exists(model_path):
        model_updated = dt.datetime.fromtimestamp(os.path.getmtime(model_path))

    # Field feedback -- how often officers/coordinators who actually know
    # the family agree with what the model predicted. This is separate
    # from the held-out test accuracy above: it's real-world agreement,
    # gathered from the "Is this prediction accurate?" widget on each
    # child's profile.
    feedback_total = PredictionFeedback.query.count()
    feedback_counts = dict(
        db.session.query(PredictionFeedback.verdict, db.func.count(PredictionFeedback.feedback_id))
        .group_by(PredictionFeedback.verdict).all()
    )
    feedback_accurate_pct = round(100 * feedback_counts.get("Accurate", 0) / feedback_total, 1) if feedback_total else None
    recent_feedback = PredictionFeedback.query.order_by(PredictionFeedback.created_at.desc()).limit(10).all()

    return render_template("admin_models.html", active="models", rows=rows,
                            best_model=model_report["best_model"], model_updated=model_updated,
                            feedback_total=feedback_total, feedback_counts=feedback_counts,
                            feedback_accurate_pct=feedback_accurate_pct, recent_feedback=recent_feedback)


@app.route("/admin/reset-survey-data", methods=["POST"])
@admin_required
def admin_reset_survey_data():
    """Wipes every child/family/case/survey record so the system can be
    reseeded from scratch. Deliberately leaves users, organizations, and
    custom field definitions untouched -- this clears the *data*, not the
    accounts or settings. Requires typing the exact confirmation phrase
    so this can't be triggered by an accidental click."""
    if request.form.get("confirm") != "DELETE ALL DATA":
        flash("Type the confirmation phrase exactly to reset the data.", "error")
        return redirect(url_for("admin_logs"))

    # Delete in FK-safe order: leaves (documents/notes/logs/custom values)
    # before their parents (cases/children), then children before families.
    CaseNote.query.delete()
    Document.query.delete()
    Case.query.delete()
    ChildCustomFieldValue.query.delete()
    ChildInfoEntry.query.delete()
    FieldChangeLog.query.delete()
    Message.query.filter(Message.child_id.isnot(None)).update({"child_id": None})
    Message.query.filter(Message.case_id.isnot(None)).update({"case_id": None})
    Alert.query.delete()
    RiskScore.query.delete()
    Survey.query.delete()
    Employment.query.delete()
    Child.query.delete()
    Family.query.delete()
    District.query.delete()
    db.session.commit()

    log_activity(session.get("user"), "admin_reset_survey_data", "wiped all children/families/cases")
    flash("All child, family, and case data has been cleared. Upload a fresh dataset to get started again.", "success")
    return redirect(url_for("survey_upload"))


@app.route("/admin/restore-demo-data", methods=["POST"])
@admin_required
def admin_restore_demo_data():
    """Reloads the bundled 15,000-row demo dataset (e.g. after a reset left the
    dashboards empty). Does nothing if children already exist."""
    if Child.query.count() > 0:
        flash("Data already exists -- reset it first if you want to reload the demo dataset.", "error")
        return redirect(url_for("admin_logs"))
    df = pd.read_csv("data/children_survey_clean.csv")
    n = dbmod.load_dataframe_into_db(df, source="seed", run_alerts=True)[0]
    log_activity(session.get("user"), "admin_restore_demo_data", f"rows={n}")
    flash(f"Demo dataset restored ({n:,} children). Dashboards are populated again.", "success")
    return redirect(url_for("dashboard"))


@app.route("/settings")
@login_required
def settings():
    districts = scope_districts()
    tc_q = db.session.query(db.func.count(Child.child_id)).join(Family, Child.family_id == Family.family_id)
    al_q = db.session.query(db.func.count(Alert.alert_id)).join(Child, Child.child_id == Alert.child_id).join(
        Family, Child.family_id == Family.family_id)
    if districts is not None:
        tc_q = tc_q.filter(Family.district.in_(districts))
        al_q = al_q.filter(Family.district.in_(districts))
    total_children = tc_q.scalar() or 0
    total_alerts = al_q.scalar() or 0
    with open("reports/model_comparison.json") as f:
        model_report = json.load(f)
    return render_template("settings.html", active="settings", total_children=total_children,
                            total_alerts=total_alerts, best_model=model_report["best_model"],
                            trained_at=model_report.get("trained_at", "unknown"),
                            db_url=dbmod.masked_database_url(), scope_districts=districts,
                            organization_name=session.get("organization_name"))


if __name__ == "__main__":
    app.run(debug=True, port=5000)
