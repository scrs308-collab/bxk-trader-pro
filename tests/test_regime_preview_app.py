import unittest

from fastapi.testclient import TestClient
from bxk_app.regime_preview_app import COOKIE, create_preview_app
from bxk_app.regime_staging import StagingShadowSettings

OWNER = "11111111-2222-3333-4444-555555555555"
GOOD = {"user_id": OWNER, "role": "OWNER", "auth_source": "DATABASE",
        "must_change_password": False}
SESSIONS = {
    "good": GOOD,
    "viewer": {**GOOD, "role": "VIEWER"},
    "other": {**GOOD, "user_id": "aaaaaaaa-2222-3333-4444-555555555555"},
    "legacy": {**GOOD, "auth_source": "CONFIG"},
    "reset": {**GOOD, "must_change_password": True},
}


class DedicatedPreviewTest(unittest.TestCase):
    def app(self, enabled=True, environment="staging"):
        return create_preview_app(
            settings=StagingShadowSettings(True, environment, True, True, False, OWNER),
            standalone_enabled=enabled, session_verifier=SESSIONS.get)

    def test_exact_read_only_route_inventory(self):
        app = self.app()
        routes = [r for entry in app.routes for r in (entry.original_router.routes if hasattr(entry, "original_router") else [entry])]
        self.assertEqual({r.path for r in routes},
                         {"/health", "/", "/static/{filename}", "/api/regime-shadow/snapshot", "/api/regime/closing-pressure"})
        self.assertTrue(all(r.methods == {"GET"} for r in routes))

    def test_disabled_and_production(self):
        for app in (self.app(False), self.app(environment="production")):
            with TestClient(app) as c:
                self.assertEqual(c.get("/health").status_code, 503)
                c.cookies.set(COOKIE, "good")
                self.assertEqual(c.get("/").status_code, 404)
                self.assertEqual(c.get("/api/regime-shadow/snapshot").status_code, 404)
                self.assertEqual(c.get("/api/regime/closing-pressure").status_code, 404)

    def test_scope_and_private_assets(self):
        with TestClient(self.app()) as c:
            paths = ["/", "/api/regime-shadow/snapshot", "/static/regime-shadow-chart.js", "/api/regime/closing-pressure"]
            c.cookies.set("bxk_session", "good")
            for path in paths:
                self.assertEqual(c.get(path).status_code, 401)
            for token in ("viewer", "other", "legacy", "reset"):
                c.cookies.set(COOKIE, token)
                for path in paths:
                    self.assertEqual(c.get(path).status_code, 403)
            c.cookies.set(COOKIE, "good")
            page = c.get("/")
            self.assertEqual(page.status_code, 200)
            self.assertIn('id="regime-shadow-panel"', page.text)
            self.assertEqual(page.headers["cache-control"], "no-store, private")
            snapshot = c.get(paths[1]).json()
            self.assertEqual(snapshot["reason"], "SHADOW_FEED_NOT_CONNECTED")
            self.assertEqual(snapshot["entry_permission"], "NOT_AUTHORIZED")
            self.assertEqual(c.get(paths[2]).status_code, 200)
            self.assertEqual(c.get("/static/production-dashboard.html").status_code, 404)
            self.assertEqual(c.post(paths[1]).status_code, 405)
            self.assertEqual(c.get(paths[3]).json(), {"status":"disabled"})
            self.assertEqual(c.post(paths[3]).status_code, 405)
            self.assertEqual(c.post("/api/orders/submit").status_code, 404)
