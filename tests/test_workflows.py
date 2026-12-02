from conftest import admin_client, create_user, login


def _first_child(app_module, dbm, district=None):
    with app_module.app.app_context():
        q = dbm.Child.query.join(dbm.Family, dbm.Child.family_id == dbm.Family.family_id)
        if district:
            q = q.filter(dbm.Family.district == district)
        return q.first().child_id


def test_status_change_writes_case_note(app_module, dbm):
    child_id = _first_child(app_module, dbm)
    admin = admin_client(app_module.app.test_client())
    r = admin.post(f"/cases/new/{child_id}", data={"case_type": "Risk Follow-up", "priority": "High",
                                                     "description": "audit trail test"})
    assert r.status_code == 302
    case_id = int(r.headers["Location"].rstrip("/").split("/")[-1])

    admin.post(f"/cases/{case_id}", data={"action": "set_status", "status": "Follow-up"})
    detail = admin.get(f"/cases/{case_id}")
    assert b"Status changed from Open to Follow-up" in detail.data


def test_bulk_close_respects_scope_and_leaves_out_of_scope_case_untouched(app_module, dbm):
    with app_module.app.app_context():
        districts = [r[0] for r in dbm.db.session.query(dbm.Family.district).distinct().limit(2).all()]
    dist_a, dist_b = districts[0], districts[1]
    child_a = _first_child(app_module, dbm, dist_a)
    child_b = _first_child(app_module, dbm, dist_b)

    admin = admin_client(app_module.app.test_client())
    r1 = admin.post(f"/cases/new/{child_a}", data={"case_type": "Risk Follow-up", "priority": "High",
                                                     "description": "bulk test A"})
    case_a = int(r1.headers["Location"].rstrip("/").split("/")[-1])
    r2 = admin.post(f"/cases/new/{child_b}", data={"case_type": "Risk Follow-up", "priority": "High",
                                                     "description": "bulk test B"})
    case_b = int(r2.headers["Location"].rstrip("/").split("/")[-1])

    officer_a, pw = create_user(app_module, dbm, name="Bulk Officer A", role="nodal_officer",
                                 email="bulkofficera@example.com", district=dist_a)
    officer_client = app_module.app.test_client()
    login(officer_client, officer_a, pw)

    # District-A officer bulk-closes both case IDs -- only their own
    # district's case should actually change.
    officer_client.post("/cases/bulk", data={"case_ids": [str(case_a), str(case_b)],
                                              "bulk_action": "close",
                                              "status_filter": "All", "assigned_filter": "all"})

    with app_module.app.app_context():
        ca = dbm.Case.query.get(case_a)
        cb = dbm.Case.query.get(case_b)
        assert ca.status == "Closed"
        assert cb.status != "Closed"


def test_bulk_reassign_requires_coordinator_or_admin(app_module, dbm):
    child_id = _first_child(app_module, dbm)
    admin = admin_client(app_module.app.test_client())
    r = admin.post(f"/cases/new/{child_id}", data={"case_type": "Risk Follow-up", "priority": "Normal",
                                                     "description": "reassign perms test"})
    case_id = int(r.headers["Location"].rstrip("/").split("/")[-1])

    viewer, pw = create_user(app_module, dbm, name="Bulk Viewer", role="ngo_user",
                              email="bulkviewer@example.com")
    with app_module.app.app_context():
        district = dbm.Family.query.join(dbm.Child, dbm.Child.family_id == dbm.Family.family_id) \
            .filter(dbm.Child.child_id == child_id).first().district
    viewer_client = app_module.app.test_client()
    login(viewer_client, viewer, pw)

    viewer_client.post("/cases/bulk", data={"case_ids": [str(case_id)], "bulk_action": "reassign",
                                             "bulk_assigned_to": viewer,
                                             "status_filter": "All", "assigned_filter": "all"})
    with app_module.app.app_context():
        case = dbm.Case.query.get(case_id)
        assert case.assigned_to != viewer, "an ngo_user must not be able to reassign cases"


def test_risk_feedback_recorded_and_shown_in_model_admin(app_module, dbm):
    child_id = _first_child(app_module, dbm)
    admin = admin_client(app_module.app.test_client())
    r = admin.post(f"/children/{child_id}/risk-feedback", data={"verdict": "Accurate",
                                                                  "note": "matches what I saw in the field"})
    assert r.status_code == 302

    detail = admin.get(f"/children/{child_id}")
    assert b"matches what I saw in the field" in detail.data

    models_page = admin.get("/admin/models")
    assert models_page.status_code == 200
    assert b"Feedback submitted" in models_page.data
