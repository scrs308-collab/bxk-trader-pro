"""Actual signed DB session integration, isolated SQLite, no network or broker.

Use a fresh process and temporary database; no production configuration is
inherited. This is not a test of PostgreSQL provisioning or hosted sign-in.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = r"""
import os
import sys
import socket
import uuid
import time

attempts = []
def reject(*args, **kwargs):
    attempts.append(1)
    raise AssertionError("External network blocked in isolated auth test")
original_connect = socket.socket.connect
original_connect_ex = socket.socket.connect_ex
def guard(sock, address):
    if sock.family == socket.AF_UNIX:
        return original_connect(sock, address)
    return reject()
def guard_ex(sock, address):
    if sock.family == socket.AF_UNIX:
        return original_connect_ex(sock, address)
    return reject()
socket.getaddrinfo = reject
socket.create_connection = reject
socket.socket.connect = guard
socket.socket.connect_ex = guard_ex

from fastapi.testclient import TestClient
from bxk_app import config
from bxk_app.database import get_engine, get_session_factory
from bxk_app.db_models.user import User, UserRole
from bxk_app.db_models.subscription import UserSubscription
from bxk_app.services.auth_service import create_database_session_token, verify_session_token
from bxk_app.regime_preview_app import COOKIE
from regime_preview import app

assert "bxk_app.main" not in sys.modules
assert config.DATABASE_URL.startswith("sqlite:///")
assert config.BXK_AUTH_COOKIE_SECURE and not config.BXK_LIVE_TRADING_ENABLED
engine = get_engine()
User.__table__.create(engine)
UserSubscription.__table__.create(engine)
owner = uuid.UUID(os.environ["BXK_REGIME_SHADOW_OWNER_UUID"])
other = uuid.uuid4()
viewer = uuid.uuid4()
factory = get_session_factory()
with factory() as db:
    for ident, name, role in [(owner, "stage-owner", UserRole.OWNER),
                              (other, "other-owner", UserRole.OWNER),
                              (viewer, "stage-viewer", UserRole.VIEWER)]:
        db.add(User(id=ident, username=name, email=name+"@example.invalid",
                    password_hash="not-a-real-password", role=role, is_active=True,
                    must_change_password=False, broker_oauth_enabled=False))
    db.commit()

path = "/api/regime-shadow/snapshot"
def mutate(**changes):
    with factory() as db:
        row = db.get(User, owner)
        for k, v in changes.items():
            setattr(row, k, v)
        db.commit()

def issue(ident=owner, **kwargs):
    return create_database_session_token(str(ident), **kwargs)

with TestClient(app, base_url="https://testserver") as client:
    assert client.get("/health").status_code == 200
    token = issue()
    assert verify_session_token(token)["auth_source"] == "DATABASE"
    client.cookies.set("bxk_session", token)
    assert client.get(path).status_code == 401
    for invalid in (token[:-1]+("a" if token[-1] != "a" else "b") + "x",
                    issue(now=int(time.time())-7200)):
        client.cookies.set(COOKIE, invalid)
        assert client.get(path).status_code == 401
    for ident in (other, viewer):
        client.cookies.set(COOKIE, issue(ident))
        assert client.get(path).status_code == 403
    client.cookies.set(COOKIE, token)
    assert client.get("/").status_code == 200
    reply = client.get(path)
    assert reply.status_code == 200
    assert reply.json()["entry_permission"] == "NOT_AUTHORIZED"
    assert reply.json()["reason"] == "SHADOW_FEED_NOT_CONNECTED"
    assert client.get("/static/regime-shadow-chart.js").status_code == 200
    assert client.post("/api/orders/submit").status_code == 404
    mutate(must_change_password=True)
    assert client.get(path).status_code == 403
    mutate(must_change_password=False, role=UserRole.VIEWER)
    assert client.get(path).status_code == 403
    mutate(role=UserRole.OWNER, is_active=False)
    assert client.get(path).status_code == 401
    mutate(is_active=True, session_version=1)
    assert client.get(path).status_code == 401
    client.cookies.set(COOKIE, issue())
    assert client.get(path).status_code == 200
# Exercise real database credentials, token issuance and cookie transport through
# the optional login factory; no hosted boundary is simulated or bypassed.
from bxk_app.regime_preview_app import create_preview_app
from bxk_app.regime_staging import StagingShadowSettings
from bxk_app.services.auth_service import authenticate_database_credentials
from bxk_app.services.system_settings_service import hash_app_password
mutate(password_hash=hash_app_password("synthetic-staging-password"))
origin = "https://testserver"
login_app = create_preview_app(
    settings=StagingShadowSettings(True,"staging",True,True,False,str(owner)),
    standalone_enabled=True, session_verifier=verify_session_token,
    signin=dict(origin=origin, authenticate=authenticate_database_credentials,
                issue=create_database_session_token, ttl_seconds=1800))
with TestClient(login_app, base_url=origin, follow_redirects=False) as c:
    response = c.post("/login", data={"username":"stage-owner","password":"synthetic-staging-password"},
                      headers={"Origin":origin})
    assert response.status_code == 303, response.text
    assert c.get(path).status_code == 200
    mutate(session_version=2)
    assert c.get(path).status_code == 401
assert not attempts
engine.dispose()
"""


@unittest.skipUnless(os.environ.get("BXK_TEST_FULL_APP") == "1", "Opt-in full dependency smoke")
class DedicatedDatabaseSessionTest(unittest.TestCase):
    def test_actual_database_verifier_and_session_revocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {k: os.environ[k] for k in ("PATH", "HOME", "SYSTEMROOT") if k in os.environ}
            env.update(PYTHONPATH=str(ROOT), BXK_ENV_PATH=str(Path(tmp) / "no-env"),
                       DATABASE_URL="sqlite:///" + str(Path(tmp) / "isolated.sqlite"),
                       BXK_PREVIEW_MODE="true", BXK_LIVE_TRADING_ENABLED="false",
                       BXK_AUTH_ENABLED="true", BXK_AUTH_COOKIE_SECURE="true",
                       BXK_SESSION_SECRET="synthetic-dedicated-auth-test-not-for-production",
                       BXK_SESSION_TTL_SECONDS="1800", BXK_REGIME_ISOLATED_STAGING="true",
                       BXK_REGIME_SHADOW_ENABLED="true", RAILWAY_ENVIRONMENT_NAME="staging",
                       BXK_REGIME_SHADOW_OWNER_UUID="11111111-2222-3333-4444-555555555555")
            result = subprocess.run([sys.executable, "-c", SCRIPT], cwd=ROOT, env=env,
                                    capture_output=True, text=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
