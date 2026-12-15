import unittest
from fastapi.testclient import TestClient

from bxk_app.regime_preview_app import create_preview_app, COOKIE
from bxk_app.regime_staging import StagingShadowSettings
from bxk_app.regime_preview_boundary import hosted_boundary, PROJECT, ENVIRONMENT, SERVICE, DB_HOST

OWNER = "11111111-2222-3333-4444-555555555555"
ORIGIN = "https://preview.example.invalid"
GOOD = {"user_id": OWNER, "role": "OWNER", "auth_source": "DATABASE",
        "must_change_password": False}
SETTINGS = StagingShadowSettings(True, "staging", True, True, False, OWNER)


class PreviewSigninTest(unittest.TestCase):
    def make(self, enabled=True):
        self.calls = []
        self.now = 0
        def auth(username, password):
            self.calls.append(username)
            result = dict(GOOD, authenticated=password == "synthetic", session_version=4)
            if username == "viewer":
                result["role"] = "VIEWER"
            if username == "other":
                result["user_id"] = "aaaaaaaa-2222-3333-4444-555555555555"
            if username == "reset":
                result["must_change_password"] = True
            return result
        def issue(ident, expected_session_version):
            assert ident == OWNER and expected_session_version == 4
            return "signed-test-token"
        app = create_preview_app(settings=SETTINGS, standalone_enabled=enabled,
                                 session_verifier=lambda token: GOOD if token == "signed-test-token" else None,
                                 signin=dict(origin=ORIGIN, authenticate=auth, issue=issue,
                                             ttl_seconds=1800, clock=lambda: self.now))
        return TestClient(app, base_url=ORIGIN, follow_redirects=False)

    def test_cookie_login_logout_and_no_order_routes(self):
        with self.make() as c:
            self.assertEqual(c.get("/").status_code, 303)
            form = c.get("/login")
            self.assertEqual(form.status_code, 200)
            self.assertEqual(form.headers["referrer-policy"], "same-origin")
            data = {"username": "owner", "password": "synthetic"}
            reply = c.post("/login", data=data, headers={"Origin": ORIGIN})
            self.assertEqual(reply.status_code, 303)
            cookie = reply.headers["set-cookie"].lower()
            for expected in ("httponly", "secure", "samesite=strict", "path=/", "max-age=1800"):
                self.assertIn(expected, cookie)
            self.assertNotIn("domain=", cookie)
            self.assertEqual(c.get("/").status_code, 200)
            self.assertEqual(c.get("/api/regime-shadow/snapshot").json()["entry_permission"], "NOT_AUTHORIZED")
            self.assertEqual(c.post("/api/orders/submit").status_code, 404)
            self.assertEqual(c.post("/logout").status_code, 403)
            self.assertEqual(c.post("/logout", headers={"Origin": ORIGIN}).status_code, 303)
            self.assertEqual(c.get("/api/regime-shadow/snapshot").status_code, 401)

    def test_denial_rate_limit_and_origin(self):
        with self.make() as c:
            headers = {"Origin": ORIGIN}
            for origin in ("https://wrong.invalid", "null", None):
                reply = c.post("/login", data={"username":"owner","password":"synthetic"},
                               headers={"Origin": origin, "Referer": ORIGIN + "/login"} if origin else {"Referer": ORIGIN + "/login"})
                self.assertEqual(reply.status_code, 403)
            self.assertFalse(self.calls)
            for username, password in (("owner","wrong"),("viewer","synthetic"),
                                       ("other","synthetic"),("reset","synthetic"),("owner","wrong")):
                r = c.post("/login", data={"username":username,"password":password}, headers=headers)
                self.assertEqual(r.status_code, 401)
                self.assertNotIn("set-cookie", r.headers)
            self.assertEqual(c.post("/login", data={"username":"owner","password":"synthetic"}, headers=headers).status_code, 429)
            self.now = 60
            self.assertEqual(c.post("/login", data={"username":"owner","password":"synthetic"}, headers=headers).status_code, 303)

    def test_disabled_and_body(self):
        with self.make(False) as c:
            self.assertEqual(c.get("/login").status_code, 404)
        with self.make() as c:
            headers={"Origin": ORIGIN, "Content-Type":"application/x-www-form-urlencoded"}
            self.assertEqual(c.post("/login", content="x"*4097, headers=headers).status_code, 413)
            self.assertEqual(c.post("/login", content="username=a&username=b", headers=headers).status_code, 400)
            self.assertFalse(self.calls)

    def test_exact_hosted_boundary(self):
        env={"RAILWAY_PROJECT_ID":PROJECT,"RAILWAY_ENVIRONMENT_ID":ENVIRONMENT,
             "RAILWAY_SERVICE_ID":SERVICE,"RAILWAY_ENVIRONMENT_NAME":"staging"}
        self.assertEqual(DB_HOST, "postgres.railway.internal")
        url=f"postgresql://stage:synthetic@{DB_HOST}:5432/railway"
        self.assertTrue(hosted_boundary(env,url))
        for key in env:
            self.assertFalse(hosted_boundary({**env,key:"wrong"},url))
        for bad in ("sqlite:///test",url.replace(DB_HOST,"production.railway.internal"),
                    url.replace(DB_HOST,"regime-preview-db.railway.internal"),
                    url.replace("/railway","/production"),url+"?host=other",url.replace(":5432",":5433")):
            self.assertFalse(hosted_boundary(env,bad))
