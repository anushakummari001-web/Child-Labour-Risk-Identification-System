"""
Shared pytest fixtures.

The app wires up its database connection and seeds demo data at import
time (see the `with app.app_context(): db.create_all(); seed_database_if_empty()`
block near the top of app.py), so the *only* way to get a clean,
disposable database per test session is to point DATABASE_URL at a
fresh temp file *before* `app` is imported anywhere -- that's why this
fixture is session-scoped and does the import itself.
"""
import os
import sys
import tempfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


@pytest.fixture(scope="session")
def app_module():
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    os.environ["DATABASE_URL"] = f"sqlite:///{db_path}"
    for mod in ("app", "db"):
        sys.modules.pop(mod, None)
    import app as _app
    _app.app.config.update(TESTING=True)
    yield _app
    try:
        os.remove(db_path)
    except OSError:
        pass


@pytest.fixture()
def client(app_module):
    return app_module.app.test_client()


@pytest.fixture()
def dbm(app_module):
    """The db module (models, db.session), usable inside an app context."""
    import db as dbmod
    return dbmod


def admin_client(client):
    """Logs the given test client in as the seeded superadmin."""
    client.post("/login?portal=admin", data={"username": "admin", "password": "admin123"})
    return client


def create_user(app_module, dbm, *, name, role, email=None, district=None, password="pass123"):
    """Signs a new account up through the real /request-access flow, then
    approves + configures it via /admin/users the way an admin would --
    this exercises the actual pipeline rather than inserting rows
    directly. Returns (username, password). Uses its own throwaway
    clients so it doesn't disturb the caller's session."""
    email = email or f"{name.lower().replace(' ', '')}@example.com"
    signup_client = app_module.app.test_client()
    signup_client.post("/request-access", data={
        "name": name, "org": "", "email": email, "password": password, "role": "Other",
    })
    with app_module.app.app_context():
        user = dbm.User.query.filter_by(email=email).first()
        username, user_id = user.username, user.user_id

    admin = admin_client(app_module.app.test_client())
    admin.post("/admin/users", data={"user_id": user_id, "action": "activate"})
    admin.post("/admin/users", data={"user_id": user_id, "action": "set_role", "role": role})
    if district:
        admin.post("/admin/users", data={"user_id": user_id, "action": "set_district",
                                          "assigned_district": district})
    return username, password


def login(client, username, password, portal="user"):
    return client.post(f"/login?portal={portal}", data={"username": username, "password": password})
