# CLRI System — Child Labour Risk Identification

A B.Sc. Data Science capstone project: predicts child labour risk from
household survey data using ML, explains predictions with SHAP, and
runs the whole thing as a real, working Flask web app with a real
database behind it.

## Everything below is actually working, not a placeholder

- **Landing page** (`/`) — hero illustration, sourced stats, module overview
- **Impact report** (`/impact`) — global + India child labour statistics with charts, sourced (ILO/UNICEF)
- **Login** (`/login`) — real session auth backed by the database, passwords hashed with `werkzeug.security` (demo account: `admin` / `admin123`)
- **Request access** (`/request-access`) — creates a real, *inactive* user row in the database; an admin has to activate it from `/admin/users` before that person can log in
- **Dashboard** (`/dashboard`) — KPI cards, risk-band distribution, district ranking, 9-model comparison, SHAP feature importance, industry breakdown, gender/attendance chart — all live queries against the database
- **Children directory** (`/children`) — search by ID/district/village, filter by risk band/gender/district/age/dropout, paginated
- **Child detail** (`/children/<id>`) — full profile, **live per-child model explanation** (real SHAP/linear-coefficient contributions computed on the fly, not cached), related alerts
- **Risk heatmap** (`/heatmap`) — Leaflet map, every geo-located child plotted and colored by risk band, click for details
- **Alerts** (`/alerts`) — auto-generated from rules (risk > 80, attendance < 40%, income below threshold, working hours > 8/day, dropout, migration), with a real New → Reviewed → Resolved workflow
- **Survey upload** (`/survey/upload`) — upload your own CSV/Excel, map its columns to the system's schema (auto-suggested), validates required fields, **scores every row with the live trained model**, and inserts real rows into the database
- **Reports** (`/reports`) — CSV export, Excel export, and a generated PDF summary report (KPIs, district ranking, recommendations) — all real file downloads
- **Admin** (`/admin/users`, `/admin/logs`) — activate/deactivate users, promote to admin, view a full activity log of logins, uploads, exports, and status changes
- **Settings** (`/settings`) — system info: child count, open alerts, active model, DB connection string
- **Cases** (`/cases`, `/cases/new/<child_id>`, `/cases/<id>`) — full case-management workflow on top of the risk data: field workers open a case against a child (Risk Follow-up, School Dropout, Child Labour, Missing Child, Abuse/Neglect, Trafficking Risk, or Emergency), log home/school visits and phone calls with a running notes timeline, schedule the next visit date, and move the case through Open → Follow-up → Closed. A **"Report emergency"** shortcut on the child profile opens a Critical-priority case *and* immediately raises a Critical alert visible org-wide in `/alerts` — the emergency-escalation path from the design doc, wired end-to-end.
- **NGO/area role separation** — seven roles, split into three groups: **write-access, org-scoped** roles `ngo_user` (NGO Field Worker, scoped to one `assigned_district`) → `coordinator` (NGO Coordinator, scoped to every district worked by a field officer in their `Organization`, computed live) → `ngo_admin` (NGO Administrator, same org-wide data scope as coordinator, plus user management -- but only for people in their *own* organization); **write-access, platform-wide** role `admin` (sees and can edit everything, across every organization, plus system-wide settings); and **read-only** roles `researcher` and `government` (see everything, cross-district, for analysis/oversight, but every create/edit/upload route 403s them server-side) and `viewer` ("Other" -- the safe default for a signup we can't classify -- sees nothing until an admin assigns them a real role). `scope_districts()` decides *what* each role can see; the `READ_ONLY_ROLES` set + the `write_required` decorator / `block_if_read_only()` guard decide *whether* they can change anything. Both are enforced in `app.py`, not just hidden in the templates.
- **Organizations, coordinators & NGO Administrators** (`/admin/users`) — signing up as an "NGO field worker" or "NGO coordinator" via `/request-access` auto-creates or links an `Organization` by name. A platform admin's role dropdown can move anyone between all seven roles (reassigning district/org scope automatically), reassign anyone's organization or district, and activate/deactivate accounts. An `ngo_admin` gets a scoped version of the same page (`admin_or_ngo_admin_required`) restricted to their own organization's members: they can activate/deactivate, promote/demote between Field Worker / Coordinator / NGO Administrator, and set district -- but can't move a user to a different organization, can't grant platform-wide `admin`, and can't touch anyone outside their own NGO (enforced in the `admin_users` view, not just hidden in the template). **Signing up can never grant real elevated access by itself** -- picking "NGO administrator" on the public form still lands the request as `coordinator` (with the original label kept in `requested_role` so a reviewing admin has context); only an existing platform admin can promote someone to `ngo_admin` or `admin`, and nobody can change their own role (avoids locking everyone out).
- **Case reassignment** — coordinators and admins can reassign any case in scope to a specific field officer from the case detail page (`/cases/<id>`); the reassignment is logged as a case note and shows up immediately in that officer's own case list.
- **Case activity & officer performance reports** (on `/reports`) — cases opened/closed/still-open/critical, average days-to-close by district, and (for coordinators/admins) a per-officer breakdown — all scoped the same way as everything else.

- **Add a new child manually** (`/children/new`) — for a child who isn't in any dataset. One full-profile form (location, child, family, education, employment) runs through the exact same defaulting/derivation/scoring pipeline as a bulk upload row, so it gets a real live model risk score immediately. District is locked to the field officer's own assignment (enforced server-side, not just hidden in the form), a coordinator can pick among their org's districts, and an admin can enter any district including a brand-new one. Blocked entirely for read-only roles.
- **Supporting documents** — upload a file (photo, scanned letter, report, anything) to a child's profile or to a specific case, from `/children/<id>#documents` or `/cases/<id>#documents`. Tracked in a `documents` table, shown on the child's timeline, download-scoped the same way as everything else (a user can't download a document for a child outside their district). Uploading is blocked for read-only roles; downloading/viewing is not.
- **User <-> admin messaging** (`/messages`, `/admin/messages`) — a field officer, coordinator, or read-only user can send a message to the admin team, optionally linked to a specific child or case ("Ask admin for help" / "Message admin about this case" shortcuts on those pages). Admins see one thread per person in `/admin/messages`, reply inline, and both sides get an unread badge in the nav.

## Premium UI (navy/gold glass design)
See `docs/PREMIUM_REDESIGN.md` — separate Admin and User dashboards, live KPIs, heatmap, drill-down, notifications, exports.

## The ML pipeline (`ml/`)

Generates a 15,000-row synthetic dataset with realistic feature correlations,
cleans it, trains and compares **9 classifiers** (Logistic Regression, Decision
Tree, Random Forest, Gradient Boosting, XGBoost, SVM, Naive Bayes, KNN, Neural
Network/MLP) on a binary "at-risk" target, auto-selects the best by ROC-AUC
(currently Logistic Regression, ~90% accuracy, 0.94 ROC-AUC), and computes
SHAP explanations (global importance + example local explanations).

## The database

Two things exist and serve different purposes:

- **`database/schema.sql`** — a hand-written, fully-normalized MySQL schema
  (11 tables, foreign keys, indexes) matching the original project spec.
  Load it into a real MySQL server with `mysql -u root -p < database/schema.sql`
  if you want to inspect or build against the "textbook" schema directly.
- **`db.py`** — the schema the *running app* actually uses, defined once in
  SQLAlchemy so the identical model code works against either backend:
  - **SQLite** (`clri.db`, created automatically) — the default, zero setup.
  - **A real MySQL server** — set `DATABASE_URL`, e.g.
    `export DATABASE_URL="mysql+pymysql://user:password@localhost/child_labour_risk"`
    then run the app again. Same tables, same code, no app changes needed.

On first run, the app auto-creates all tables and seeds them from the ML
pipeline's dataset (15,000 children) plus the admin account.

## Not built yet
- Retrain-from-the-dashboard button (retraining is currently `python ml/train_models.py` from the command line)
- Email delivery for access-request approvals (the request itself is real; the notification isn't)
- Time-series risk forecasting / anomaly detection (listed as "bonus" in the original spec)
- Full documentation set (report, diagrams, PPT, viva questions)
- **Deliberately left out**, from the full "multi-NGO platform" design doc — these are real subsystems, not quick additions, and each deserves its own scoping pass rather than being bolted on:
  - Case approval workflow (Draft → Submitted → Under Review → Approved) — a second state machine layered on top of the case status one; the case status workflow alone already covers "is this case actively being worked"
  - Notifications engine (overdue follow-ups, unusual case-volume alerts, inactive-area detection) — this is background-job infrastructure, not a feature toggle
  - Real-time/live chat between admin and NGO users (websockets or polling) -- the async `/messages` inbox above covers "communicate with the admin"; it's request/reply, not live typing
  - Broadcast announcements to multiple NGOs/districts at once
  - Photo upload, Aadhaar/birth-certificate storage, or any other real PII beyond what's already in the synthetic dataset — if this ever holds real children's data, it needs encryption at rest, per-record access logging, and a DPDP Act-compliant legal basis first
  - Rescue-team dispatch / third-party authority escalation (the Emergency case + Critical alert path exists as the workflow demonstration; actually notifying outside agencies is a real integration, not a UI button)

## Run it

```bash
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
python app.py
```
Open http://127.0.0.1:5000 — log in at `/login` with `admin` / `admin123`.

The database (`clri.db`) is created and seeded automatically on first run,
so it is not included in the repo. The demo admin password is for local use
only — change it, and set a `SECRET_KEY`, before hosting this anywhere public.

Run the tests with `pytest`.

## Regenerate the dataset / retrain models

```bash
python ml/generate_dataset.py     # writes data/children_survey_raw.csv
python ml/train_models.py         # cleans, trains 9 models, writes models/best_model.pkl,
                                   # reports/model_comparison.json, reports/shap_explanations.json
```
Then delete `clri.db` and restart the app to reseed from the new dataset.

## Security note

Passwords are hashed with `werkzeug.security.generate_password_hash`
(PBKDF2-SHA256, salted) and checked with `check_password_hash` — nothing
is ever stored or compared as plain text. Existing databases created
before this change are handled automatically: `migrate_plaintext_passwords()`
runs on every startup and hashes any row that still looks like plain text
(no admin action or manual migration needed).

Still worth doing before this touches real NGO data: rate-limiting login
attempts, a "forgot password" flow, and setting a strong `SECRET_KEY` environment variable
(`app.py` reads it, and falls back to a dev-only default if it isn't set).

## Frontend upgrade notes
- `static/css/ds.css` – design-system layer (states, palette, command palette, sidebar, map, what-if).
- `static/js/app.js` – Ctrl+K command palette, collapsible sidebar, breadcrumbs, column chooser, saved views, offline form queue, service-worker registration.
- `static/js/i18n.js` – Telugu / Hindi UI strings (have a native speaker review before launch).
- `/api/stream` is Server-Sent Events; under gunicorn use `--worker-class gthread --threads 8` (or gevent) so streams don't starve workers. The dashboard falls back to polling automatically.
- Fonts and Leaflet (+ markercluster, heat) are self-hosted under `static/`. Map *tiles* still come from OpenStreetMap and need internet.

## Data note

All data in `data/`, `datasets/` and the seeded database is **synthetic**,
generated by `ml/generate_dataset.py`. It contains no real children's or
families' information.

## License

MIT — see [LICENSE](LICENSE).
