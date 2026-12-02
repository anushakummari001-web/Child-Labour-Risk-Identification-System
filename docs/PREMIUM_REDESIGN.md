# CLRI Premium Redesign — Technical Documentation

## 1. Scope
A front-end and analytics upgrade of the existing Flask/Jinja/SQLAlchemy app. **No routes, models, authentication, permissions or database connections were removed or renamed.** The stack is unchanged (Flask, Jinja, Chart.js 4.4, Leaflet 1.9 + leaflet-heat, vendored locally).
Baseline: 18 existing tests passed before and after; 6 new tests were added (24 total).

## 2. Design system (`static/css/premium.css`)
Loaded last, so every existing page inherits it through the shared tokens (`--bg`, `--surface`, `--gold`, …).
| Element | Decision |
|---|---|
| Palette | Dark navy `#050A17`, gold `#E2B65A`, soft-white `#F4F1E8`. Light mode: soft-white `#F6F4EE`, navy text, deeper gold for AA contrast |
| Surfaces | Glassmorphism (`--glass`, backdrop blur), 20px radius, layered shadows |
| Typography | Fraunces (headings, gold gradient on brand/hero words), IBM Plex Sans/Mono — both already bundled locally |
| 3D | KPI cards only: pointer-driven tilt (max 9°/7°), `translateZ` depth layers, floating icon. Disabled for touch devices and `prefers-reduced-motion` |
| Motion | Staggered reveal, count-up numbers, chart draw-in, shimmer skeletons. All disabled by reduced-motion |
| Accessibility | Skip link, focus rings, ARIA labels on every chart/map, keyboard-operable lists, colour-blind palette preserved |
| Responsive | 12-column grid → 6 → 1; sidebar becomes a slide-in drawer under 980px; tables scroll; KPI grid 2-up on phones |
| Print | `@media print` produces a clean light report (nav, tools, map hidden) with the CLRI logo header |

## 3. Branding
`static/img/icon.svg`, `static/img/clri-logo.svg` and an inline SVG symbol in `base.html` (`#clri-mark-sym`): a **shield sheltering a child, held in cupped hands** (protection + care). Used in the top bar, footer, favicon, PWA icon and print header on every page.

## 4. Dashboards
| | Admin (`/dashboard`, role `admin`) | User (`/dashboard`, all other roles) |
|---|---|---|
| Template | `dashboard.html` | `dashboard_user.html` |
| Data | `load_dashboard_data` + `load_admin_extras` | `load_dashboard_data` + `load_user_extras` |
| Scope | Platform-wide (optional district filter) | Forced to the user's districts; `?district=` can only narrow |
The URL, `login_required` and role redirects (viewer → waiting room, nodal officer → enforcement console) are unchanged.

**Admin widgets:** 8 live KPI cards · risk-distribution donut (click → filtered records) · area ranking with drill-down · system health · animated risk trend · live activity timeline · geographic heatmap (Heat / Districts / Villages) · area-wise stacked comparison · risk-factor analysis · attendance-vs-risk · income-vs-risk scatter · SHAP drivers · age×band, age×gender, gender · industries · registrations · complaint KPIs, type, pipeline, monthly, by-district · case pipeline · alert severity · model comparison (AUC/F1/accuracy) · ROC curves · confusion matrix · partner organisations.

**User widgets:** assigned-area KPIs · risk predictions · "My tasks" (read-only roles see "Watch-list") · recent activity · highest-risk child records · prediction quality (real officer feedback) · local trend · village ranking · location heatmap · attendance analysis · risk factors · income scatter · complaint status/type/latest.

## 5. Real-data guarantee
No chart uses placeholder data. Every payload is a SQLAlchemy aggregate or the trained-model reports (`reports/model_comparison.json`, `shap_explanations.json`). Empty scopes show explicit empty states. Complaint figures on the user dashboard are scoped by `Complaint.district`.

## 6. New JSON APIs (all `login_required`, scoped by `scope_districts()`)
| Endpoint | Purpose |
|---|---|
| `GET /api/notifications` | Bell panel: new High/Critical alerts, new complaints, overdue visits, unread messages + total count |
| `GET /api/timeline` | Merged activity (admin: all users; others: own actions) + alerts + complaints |
| `GET /api/dashboard/geo?district=` | Heatmap points, district & village aggregates |
| `GET /api/dashboard/drill?district=&village=` | Drill-down: band mix, villages, top children, attendance, complaints. 403 outside scope |
Existing `/api/stream` (SSE) and `/api/dashboard/live` feed the live KPI cards; the client falls back to 20-second polling.

## 7. Interactions
Date filter (7/14/30/90 days/all; drives new-in-period KPIs, alerts, complaints, activity) · district filter · live KPI flash on change · interactive tooltips · click-through drill-down modals · notification panel · dark/light toggle (charts rebuild automatically) · mobile drawer · command palette (existing, restyled).
**Exports:** server-side PDF, Excel, CSV (area / high-risk / critical) via existing routes; per-chart **PNG** (branded, dated) and **CSV**; whole-dashboard print-to-PDF.
*Note:* the monthly risk-trend and registration charts show full history; the date filter applies to the period KPIs, alerts, complaints and timeline.

## 6. Files
New: `static/css/premium.css`, `static/js/premium.js`, `static/js/dash.js`, `static/img/clri-logo.svg`, `templates/_px_macros.html`, `templates/dashboard_user.html`, `tests/test_premium_dashboards.py`.
Changed: `app.py` (dashboard route split + helpers + 4 APIs), `base.html`, `dashboard.html`, `static/img/icon.svg`.

## 7. Known limits
- Map tiles load from CARTO/OpenStreetMap (internet required); heat/markers render without them.
- Premium CSS restyles other pages through shared tokens; page-specific markup (children, cases, forms) was not rewritten — review each in a browser.
- Date SQL uses SQLite `strftime` (as the original app did); MySQL would need `DATE_FORMAT`.
