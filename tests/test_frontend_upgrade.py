"""Tests for the advanced-frontend endpoints: search, live stream, what-if,
filtered export, PWA shell, dashboard filters, and role scoping."""
import json
from conftest import admin_client, create_user, login


def test_pwa_shell_is_public(client):
    assert client.get("/manifest.webmanifest").get_json()["short_name"] == "CLRI"
    sw = client.get("/sw.js")
    assert sw.status_code == 200 and sw.headers["Service-Worker-Allowed"] == "/"
    assert client.get("/offline").status_code == 200


def test_api_requires_login(client):
    for url in ("/api/search?q=ab", "/api/stream?once=1", "/children/export.csv"):
        assert client.get(url).status_code in (302, 401)


def test_search_stream_export(client):
    admin_client(client)
    found = client.get("/api/search?q=Medak").get_json()["children"]
    assert found and {"id", "url", "band", "score"} <= set(found[0])
    assert client.get("/api/search?q=a").get_json() == {"children": []}
    body = client.get("/api/stream?once=1").data.decode()
    assert "event: snapshot" in body
    payload = json.loads(body.split("data: ", 1)[1].split("\n", 1)[0])
    assert payload["total_children"] > 0 and "latest_alert" in payload
    csv_rows = client.get("/children/export.csv?risk=Critical").data.decode().splitlines()
    assert csv_rows[0].startswith("child_id") and all(",Critical," in r for r in csv_rows[1:])


def test_whatif_and_validation(client):
    admin_client(client)
    cid = client.get("/api/search?q=Medak").get_json()["children"][0]["id"]
    same = client.post(f"/api/children/{cid}/whatif", json={}).get_json()
    assert same["ok"] and same["delta"] == 0
    better = client.post(f"/api/children/{cid}/whatif",
                         json={"school_attendance_pct": 100, "working_hours_per_day": 0, "dropout": False}).get_json()
    assert better["scenario"] <= better["baseline"]
    assert client.post(f"/api/children/{cid}/whatif", json={"monthly_income": "abc"}).status_code == 400
    assert client.post("/api/children/NOPE/whatif", json={}).status_code == 404


def test_dashboard_filters_and_role_home(client, app_module, dbm):
    admin_client(client)
    html = client.get("/dashboard?days=7&district=Medak").data.decode()
    assert "areaRiskChart" in html and "System health" in html
    with app_module.app.app_context():
        dist = dbm.db.session.query(dbm.Family.district).first()[0]
    user, pw = create_user(app_module, dbm, name="Scoped Worker", role="ngo_user", district=dist)
    c2 = app_module.app.test_client()
    login(c2, user, pw)
    page = c2.get("/dashboard?district=SomewhereElse").data.decode()
    assert "My tasks" in page and "System health" not in page      # role-specific home
    assert dist in page                                             # override ignored, stays in own area
    outsider = c2.get("/api/search?q=Hyderabad").get_json()["children"]
    assert all(dist in r["place"] for r in outsider)                # search is scope-limited


def test_heatmap_payload(client):
    admin_client(client)
    html = client.get("/heatmap").data.decode()
    assert "vendor/leaflet/leaflet.js" in html and "district-list" in html


def test_band_helper_is_available_before_page_scripts(client):
    """Regression: dashboard/map inline scripts call window.CLRI.band()
    immediately, so it must be defined in the *synchronous* main.js, not
    the deferred app.js (otherwise every chart stays on its skeleton)."""
    import os, re
    root = os.path.dirname(os.path.dirname(__file__))
    main_js = open(os.path.join(root, "static/js/main.js")).read()
    assert "window.CLRI.band" in main_js
    admin_client(client)
    html = client.get("/dashboard").data.decode()
    main_tag = re.search(r'<script src="[^"]*js/main\.js[^"]*"[^>]*>', html).group(0)
    app_tag = re.search(r'<script src="[^"]*js/app\.js[^"]*"[^>]*>', html).group(0)
    assert "defer" not in main_tag and "defer" in app_tag


def test_static_assets_are_version_stamped(client):
    """Static files cache for a week, so every asset URL must carry ?v=<mtime>
    or browsers keep running stale JS after an update (blank new charts)."""
    import re
    html = client.get("/").data.decode()
    urls = re.findall(r'(?:src|href)="(/static/(?:js|css)/[^"]+)"', html)
    assert urls and all(re.search(r"\?v=\d+$", u) for u in urls), urls


def test_landing_hero_shows_aggregate_impact_and_help(client):
    html = client.get("/").data.decode()
    assert "hero-impact" in html and "data-count=" in html
    assert "tel:1098" in html and "Report now" in html
