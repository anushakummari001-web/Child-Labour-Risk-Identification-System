"""
Permission/scoping tests. This is the highest-risk area of the app --
a bug here means one district or one role sees another's data -- so
these are the tests that matter most.
"""
from conftest import admin_client, create_user, login


def _districts(app_module, dbm):
    with app_module.app.app_context():
        rows = dbm.db.session.query(dbm.Family.district).distinct().limit(2).all()
        return [r[0] for r in rows]


def test_admin_login_rejects_non_admin(app_module, client, dbm):
    username, password = create_user(app_module, dbm, name="Plain Viewer", role="viewer")
    r = login(client, username, password, portal="admin")
    assert b"doesn&#39;t have admin access" in r.data or b"admin access" in r.data


def test_officer_portal_only_accepts_nodal_officer(app_module, client, dbm):
    districts = _districts(app_module, dbm)
    officer_user, pw = create_user(app_module, dbm, name="Officer Test", role="nodal_officer",
                                    district=districts[0])
    coord_user, cpw = create_user(app_module, dbm, name="Coord Test", role="coordinator",
                                   district=districts[0])

    r = login(client, coord_user, cpw, portal="officer")
    assert b"isn" in r.data and b"account" in r.data  # rejection message shown, not logged in
    assert client.get("/dashboard").status_code == 302  # confirms no session was created

    # A coordinator who *is* logged in (via the normal user portal) still
    # can't reach the officer-only console -- the portal check isn't the
    # only thing standing guard, the route itself enforces the role too.
    login(client, coord_user, cpw, portal="user")
    r2 = client.get("/enforcement")
    assert r2.status_code == 403

    client2 = app_module.app.test_client()
    r3 = login(client2, officer_user, pw, portal="officer")
    assert r3.status_code == 302
    r4 = client2.get("/enforcement")
    assert r4.status_code == 200
    assert b"Enforcement Console" in r4.data


def test_nodal_officer_only_sees_own_district_cases(app_module, dbm):
    districts = _districts(app_module, dbm)
    assert len(districts) >= 2, "seed data needs at least 2 districts for this test to be meaningful"
    dist_a, dist_b = districts[0], districts[1]

    officer_a, pw_a = create_user(app_module, dbm, name="Officer A", role="nodal_officer", district=dist_a)

    with app_module.app.app_context():
        child_b = dbm.Child.query.join(dbm.Family, dbm.Child.family_id == dbm.Family.family_id) \
            .filter(dbm.Family.district == dist_b).first()
        child_b_id = child_b.child_id

    admin = admin_client(app_module.app.test_client())
    r = admin.post(f"/cases/new/{child_b_id}", data={"case_type": "Risk Follow-up", "priority": "High",
                                                       "description": "district B case"})
    assert r.status_code in (200, 302)

    officer_client = app_module.app.test_client()
    login(officer_client, officer_a, pw_a)
    r = officer_client.get("/cases?status=All")
    assert child_b_id.encode() not in r.data, "officer for district A must not see a district B case"


def test_coordinator_only_sees_officers_they_cover(app_module, dbm):
    districts = _districts(app_module, dbm)
    dist_a, dist_b = districts[0], districts[1]

    officer_a, _ = create_user(app_module, dbm, name="Officer Cov A", role="nodal_officer",
                                email="officercova@example.com", district=dist_a)
    officer_b, _ = create_user(app_module, dbm, name="Officer Cov B", role="nodal_officer",
                                email="officercovb@example.com", district=dist_b)
    coord_a, pw = create_user(app_module, dbm, name="Coord Cov A", role="coordinator",
                               email="coordcova@example.com", district=dist_a)

    officer_a_client = app_module.app.test_client()
    login(officer_a_client, officer_a, "pass123")
    officer_a_client.post("/messages", data={"channel": "coordinator", "subject": "hi",
                                              "body": "district A follow-up"})

    officer_b_client = app_module.app.test_client()
    login(officer_b_client, officer_b, "pass123")
    officer_b_client.post("/messages", data={"channel": "coordinator", "subject": "hi",
                                              "body": "district B follow-up"})

    coord_client = app_module.app.test_client()
    login(coord_client, coord_a, pw)
    r = coord_client.get("/coordinator/messages")
    assert officer_a.encode() in r.data
    assert officer_b.encode() not in r.data

    # Directly hitting another district's thread must be blocked, not just hidden from the list.
    r2 = coord_client.get(f"/coordinator/messages/{officer_b}")
    assert r2.status_code == 403


def test_admin_inbox_does_not_see_coordinator_channel_messages(app_module, dbm):
    districts = _districts(app_module, dbm)
    officer, _ = create_user(app_module, dbm, name="Officer Chan", role="nodal_officer",
                              email="officerchan@example.com", district=districts[0])

    officer_client = app_module.app.test_client()
    login(officer_client, officer, "pass123")
    officer_client.post("/messages", data={"channel": "coordinator", "subject": "coord only",
                                            "body": "should not reach admin"})
    officer_client.post("/messages", data={"channel": "admin", "subject": "admin only",
                                            "body": "should reach admin"})

    admin = admin_client(app_module.app.test_client())
    r = admin.get(f"/admin/messages/{officer}")
    assert b"should reach admin" in r.data
    assert b"should not reach admin" not in r.data
