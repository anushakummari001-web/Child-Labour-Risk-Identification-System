"""Premium redesign: separate admin/user dashboards, scoped JSON APIs, branding."""
import json
from conftest import admin_client, create_user, login


def _scoped_client(app_module, dbm, role="ngo_user"):
    with app_module.app.app_context():
        dist = dbm.db.session.query(dbm.Family.district).first()[0]
    user, pw = create_user(app_module, dbm, name=f"Px {role}", role=role, district=dist)
    c = app_module.app.test_client()
    login(c, user, pw)
    return c, dist


def test_admin_and_user_dashboards_are_separate(client, app_module, dbm):
    admin_client(client)
    html = client.get("/dashboard").data.decode()
    for needle in ("Command centre", "areaRiskChart", "System health", "rocChart", "riskMap", "px-kpi", "dash.js"):
        assert needle in html
    c2, dist = _scoped_client(app_module, dbm)
    page = c2.get("/dashboard").data.decode()
    assert "My tasks" in page and dist in page and "at a glance" in page
    assert "System health" not in page and "rocChart" not in page and "Partner organisations" not in page


def test_read_only_role_gets_user_dashboard(app_module, dbm):
    c, _ = _scoped_client(app_module, dbm, role="researcher")
    page = c.get("/dashboard").data.decode()
    assert "Watch-list" in page and "Read-only access" in page


def test_branding_on_every_layout(client):
    for url in ("/", "/login", "/impact"):
        html = client.get(url).data.decode()
        assert "clri-mark-sym" in html and "premium.css" in html


def test_notifications_timeline_geo_are_scoped(client, app_module, dbm):
    admin_client(client)
    n = client.get("/api/notifications").get_json()
    assert {"count", "items"} <= set(n)
    assert client.get("/api/timeline").get_json()["items"] is not None
    all_geo = client.get("/api/dashboard/geo").get_json()
    assert all_geo["points"] and all_geo["districts"]
    c2, dist = _scoped_client(app_module, dbm)
    geo = c2.get("/api/dashboard/geo?district=SomewhereElse").get_json()
    assert geo["points"] and all(p[6] == dist for p in geo["points"])      # filter can't widen scope
    other = next(d["name"] for d in all_geo["districts"] if d["name"] != dist)
    assert c2.get(f"/api/dashboard/drill?district={other}").status_code == 403
    ok = c2.get(f"/api/dashboard/drill?district={dist}").get_json()
    assert ok["ok"] and ok["total"] == sum(ok["bands"].values()) and ok["top"]


def test_drill_matches_database_and_requires_login(client, app_module, dbm):
    assert client.get("/api/notifications").status_code in (302, 401)
    admin_client(client)
    with app_module.app.app_context():
        dist, n = dbm.db.session.query(dbm.Family.district, dbm.db.func.count(dbm.Child.child_id)) \
            .join(dbm.Child, dbm.Child.family_id == dbm.Family.family_id).group_by(dbm.Family.district).first()
    assert client.get(f"/api/dashboard/drill?district={dist}").get_json()["total"] == n


def test_date_filter_and_model_metrics_are_real(client):
    admin_client(client)
    html = client.get("/dashboard?days=30").data.decode()
    assert 'aria-current="true">30d' in html
    rep = json.load(open("reports/model_comparison.json"))
    assert str(rep["results"][rep["best_model"]]["roc_auc"]) in html
