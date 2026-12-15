"""Opt-in isolated smoke test of the actual server entrypoint.

Uses synthetic verified-session results at the existing middleware boundary.
No database or broker credentials, no external I/O, no order route calls.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SMOKE = r"""
import socket
import os
from unittest.mock import patch

attempts = []
def reject(*args, **kwargs):
    attempts.append(1)
    raise AssertionError("Network access forbidden in full app smoke")
original_connect = socket.socket.connect
original_connect_ex = socket.socket.connect_ex
def guarded_connect(sock, target):
    if sock.family == socket.AF_UNIX:
        return original_connect(sock, target)
    return reject()
def guarded_connect_ex(sock, target):
    if sock.family == socket.AF_UNIX:
        return original_connect_ex(sock, target)
    return reject()
socket.getaddrinfo = reject
socket.create_connection = reject
socket.socket.connect = guarded_connect
socket.socket.connect_ex = guarded_connect_ex

from fastapi.testclient import TestClient
from bxk_app import config
from bxk_app import auth_middleware
from server import app
assert config.BXK_PREVIEW_MODE and not config.BXK_LIVE_TRADING_ENABLED
assert not config.DATABASE_URL
owner_id = os.environ["BXK_REGIME_SHADOW_OWNER_UUID"]
sessions = {
    "owner": {"role": "OWNER", "user_id": owner_id, "auth_source": "DATABASE"},
    "other": {"role": "OWNER", "user_id": "aaaaaaaa-1111-2222-3333-bbbbbbbbbbbb", "auth_source": "DATABASE"},
    "viewer": {"role": "VIEWER", "user_id": owner_id, "auth_source": "DATABASE"},
    "beta": {"role": "BETA", "user_id": owner_id, "auth_source": "DATABASE"},
    "legacy": {"role": "OWNER", "auth_source": "CONFIG"},
    "reset": {"role": "OWNER", "user_id": owner_id, "auth_source": "DATABASE", "must_change_password": True},
}
enabled = (os.environ["BXK_REGIME_SHADOW_ENABLED"] == "true" and os.environ["RAILWAY_ENVIRONMENT_NAME"] == "staging")
path = "/api/regime-shadow/snapshot"
panel = 'id="regime-shadow-panel"'
with patch.object(auth_middleware, "verify_session_token", side_effect=sessions.get):
    with TestClient(app, follow_redirects=False) as client:
        assert client.get("/").status_code == 303
        assert client.get(path).status_code == 401
        for token in sessions:
            client.cookies.set(auth_middleware.SESSION_COOKIE_NAME, token)
            page = client.get("/")
            snapshot = client.get(path)
            if token == "reset":
                assert page.status_code == 303 and snapshot.status_code == 403
                continue
            assert page.status_code == 200, (token, page.status_code)
            assert (panel in page.text) == (enabled and token == "owner")
            assert page.headers["cache-control"] == "no-store"
            if enabled and token == "owner":
                assert snapshot.status_code == 200, snapshot.text
                body = snapshot.json()
                assert body["status"] == "WAIT / NO DATA"
                assert body["reason"] == "SHADOW_FEED_NOT_CONNECTED"
                assert body["entry_permission"] == "NOT_AUTHORIZED"
                assert snapshot.headers["cache-control"] == "no-store"
                assert client.post(path).status_code == 405
                for asset in ("chart", "host", "mount"):
                    assert client.get("/static/regime-shadow-" + asset + ".js").status_code == 200
            else:
                assert snapshot.status_code == (403 if enabled else 404), (token, snapshot.status_code)
        assert not hasattr(app.state, "market_heartbeat_task")
        assert not hasattr(app.state, "stop_audit_task")
assert not attempts
"""


@unittest.skipUnless(os.environ.get("BXK_TEST_FULL_APP") == "1", "Opt-in full dependency smoke")
class FullApplicationSmoke(unittest.TestCase):
    def smoke(self, feature, environment):
        with tempfile.TemporaryDirectory() as tmp:
            env = {key: os.environ[key] for key in ("PATH", "HOME", "SYSTEMROOT") if key in os.environ}
            env.update(PYTHONPATH=str(ROOT), BXK_ENV_PATH=str(Path(tmp) / "no-env"),
                       BXK_PREVIEW_MODE="true", BXK_LIVE_TRADING_ENABLED="false",
                       BXK_AUTH_ENABLED="true", BXK_SESSION_SECRET="synthetic-smoke-secret-not-for-production",
                       BXK_REGIME_SHADOW_ENABLED=feature, RAILWAY_ENVIRONMENT_NAME=environment,
                       BXK_REGIME_SHADOW_OWNER_UUID="11111111-2222-3333-4444-555555555555")
            result = subprocess.run([sys.executable, "-c", SMOKE], cwd=ROOT, env=env,
                                    capture_output=True, text=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_staging_owner_only(self):
        self.smoke("true", "staging")

    def test_disabled_default(self):
        self.smoke("false", "staging")

    def test_production_never_mounts_even_if_enabled(self):
        self.smoke("true", "production")
