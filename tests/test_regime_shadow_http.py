"""HTTP/cache tests use only a synthetic report and test-only owner identity."""
import unittest
from datetime import datetime, timedelta

from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from bxk_app.regime_shadow_http import ShadowSnapshotCache, create_shadow_router
from bxk_app.regime_shadow_service import unavailable
from test_regime_shadow_chart_browser import fixture


OWNER="00000000-0000-4000-8000-000000000042"
OTHER="00000000-0000-4000-8000-000000000043"


class ShadowHTTPTest(unittest.TestCase):
    def setUp(self):
        self.report = fixture()
        self.now = datetime.fromisoformat(self.report["as_of"])
        self.cache = ShadowSnapshotCache(OWNER, clock=lambda:self.now)

    def client(self, enabled=True):
        app = FastAPI()

        def test_owner(request: Request):
            token=request.headers.get("x-test-user")
            if token is None:
                raise HTTPException(403)
            if token == "local":
                return {"user_id":OWNER, "role":"OWNER","auth_source":"AUTH_DISABLED"}
            if token == "viewer":
                return {"user_id":OWNER,"role":"VIEWER"}
            if token == "legacy":
                return {"user_id":None,"role":"OWNER"}
            return {"user_id":token,"role":"OWNER","auth_source":"DB"}

        app.include_router(create_shadow_router(enabled=enabled, cache=self.cache,
                                                owner_dependency=test_owner))
        return TestClient(app)

    def test_feature_off_and_no_write_route(self):
        self.assertEqual(self.client(False).get("/api/regime-shadow/snapshot").status_code,404)
        self.assertEqual(self.client().post("/api/regime-shadow/snapshot").status_code,405)

    def test_owner_only_and_scoped(self):
        c=self.client()
        for token in (None,"viewer",OTHER,"local","legacy"):
            headers={} if token is None else {"x-test-user":token}
            self.assertEqual(c.get("/api/regime-shadow/snapshot",headers=headers).status_code,403)
        r=c.get("/api/regime-shadow/snapshot",headers={"x-test-user":OWNER})
        self.assertEqual(r.status_code,200)
        self.assertEqual(r.json()["reason"],"SHADOW_FEED_NOT_CONNECTED")
        self.assertIn("no-store",r.headers["cache-control"])
        self.assertEqual(datetime.fromisoformat(r.headers["X-BXK-Server-Time"]),self.now)

    def test_publish_read_age_and_isolation(self):
        with self.assertRaises(PermissionError):
            self.cache.publish(OTHER,self.report)
        self.assertTrue(self.cache.publish(OWNER,self.report))
        expected=self.report["score"]
        self.report["score"]=99
        self.assertEqual(self.cache.read(OWNER)["score"],expected)
        out=self.client().get("/api/regime-shadow/snapshot",headers={"x-test-user":OWNER}).json()
        self.assertEqual(out["score"],expected)
        out["score"]=100
        self.assertEqual(self.cache.read(OWNER)["score"],expected)
        self.now+=timedelta(seconds=61)
        self.assertEqual(self.cache.read(OWNER)["reason"],"SHADOW_SNAPSHOT_EXPIRED")

    def test_unavailable_revokes_and_old_snapshot_cannot_restore(self):
        self.cache.publish(OWNER,self.report)
        self.now+=timedelta(seconds=1)
        self.cache.publish(OWNER,unavailable("MARKET_CLOSED",self.now))
        self.assertFalse(self.cache.publish(OWNER,self.report))
        self.assertEqual(self.cache.read(OWNER)["reason"],"MARKET_CLOSED")

    def test_equal_time_conflict_fails_closed(self):
        self.cache.publish(OWNER,self.report)
        conflicting=dict(self.report,source="CONFLICTING SOURCE")
        self.assertFalse(self.cache.publish(OWNER,conflicting))
        self.assertEqual(self.cache.read(OWNER)["reason"],"CONFLICTING_SNAPSHOT")

    def test_no_trade_permission_and_future_rejected(self):
        with self.assertRaises(ValueError):
            self.cache.publish(OWNER,dict(self.report,entry_permission="APPROVED"))
        with self.assertRaises(ValueError):
            self.cache.publish(OWNER,dict(self.report,as_of=(self.now+timedelta(seconds=1)).isoformat()))
        self.assertEqual(self.cache.read(OWNER)["reason"],"SHADOW_FEED_NOT_CONNECTED")


if __name__=="__main__":
    unittest.main()
