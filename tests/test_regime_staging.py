import unittest
from dataclasses import replace
from datetime import datetime,date,timedelta,timezone

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse
from fastapi.testclient import TestClient

from bxk_app.regime_cash_calendar import (CALENDAR_VERSION, CalendarReview,
    CalendarUnavailable, scheduled_window, capture_windows)
from bxk_app.regime_staging import StagingShadowSettings, create_staging_runtime
from bxk_app.regime_engine import ET
from test_regime_dxlink_capture import NOW, SYMBOLS, MockStreamer, history, OWNER, allowed
from types import SimpleNamespace

SETTINGS=StagingShadowSettings(True,"staging",True,True,False,OWNER)
HTML="<html><body><main><button id='trade-control'>Legacy control</button></main></body></html>"


class CalendarTest(unittest.TestCase):
    def review(self,now):
        return CalendarReview(CALENDAR_VERSION,now,True)

    def test_holiday_early_close_and_dst(self):
        self.assertIsNone(scheduled_window(date(2026,12,25)))
        self.assertIsNone(scheduled_window(date(2027,6,18)))
        self.assertEqual(scheduled_window(date(2026,11,27)).end.hour,13)
        self.assertEqual(scheduled_window(date(2026,12,24)).end.hour,13)
        self.assertEqual(scheduled_window(date(2027,11,26)).end.hour,13)
        self.assertEqual(scheduled_window(date(2026,3,6)).start.astimezone(timezone.utc).hour,14)
        self.assertEqual(scheduled_window(date(2026,3,9)).start.astimezone(timezone.utc).hour,13)

    def test_consecutive_sessions_skip_holiday_and_weekend(self):
        n=datetime(2026,11,30,10,tzinfo=ET)
        windows=capture_windows(n,review=self.review(n))
        self.assertEqual([w.start.day for w in windows],[25,27,30])
        self.assertEqual(windows[1].end.hour,13)
        n=datetime(2027,1,4,10,tzinfo=ET)
        self.assertEqual([w.start.date().isoformat() for w in capture_windows(n,review=self.review(n))],
                         ["2026-12-30","2026-12-31","2027-01-04"])

    def test_no_silent_calendar_fallback(self):
        with self.assertRaisesRegex(CalendarUnavailable,"OUT_OF_RANGE"):
            scheduled_window(date(2028,1,3))
        for review in (None,CalendarReview(CALENDAR_VERSION,NOW-timedelta(days=1),True),
                       CalendarReview(CALENDAR_VERSION,NOW,False),
                       CalendarReview("wrong",NOW,True),
                       CalendarReview(CALENDAR_VERSION,NOW+timedelta(seconds=1),True)):
            with self.assertRaisesRegex(CalendarUnavailable,"REVIEW_REQUIRED"):
                capture_windows(NOW,review=review)
        early=datetime(2026,12,24,13,tzinfo=ET)
        with self.assertRaisesRegex(CalendarUnavailable,"MARKET_CLOSED"):
            capture_windows(early,review=self.review(early))


def _synthetic_owner(request):
    token=request.headers.get("x-test-owner")
    if token is None:
        raise HTTPException(403)
    return {"user_id":OWNER if token!="other" else "00000000-0000-4000-8000-000000000043",
            "role":"VIEWER" if token=="viewer" else "OWNER",
            "auth_source":"CONFIG" if token=="config" else "DATABASE"}


class StagingRuntimeTest(unittest.IsolatedAsyncioTestCase):
    def make(self,settings=SETTINGS):
        runtime=create_staging_runtime(settings,owner_dependency=_synthetic_owner,clock=lambda:NOW)
        app=FastAPI()
        if runtime:
            app.include_router(runtime.router())

        @app.get("/")
        def home(request: Request):
            return HTMLResponse(runtime.dashboard_html(HTML,request) if runtime else HTML)

        return runtime,TestClient(app)

    def test_default_off_and_every_environment_gate(self):
        for setting in (replace(SETTINGS,enabled=False),replace(SETTINGS,environment="production"),
                        replace(SETTINGS,environment=""),replace(SETTINGS,auth_enabled=False),
                        replace(SETTINGS,preview_mode=False),replace(SETTINGS,live_trading_enabled=True),
                        replace(SETTINGS,owner_user_id=None)):
            runtime,c=self.make(setting)
            self.assertIsNone(runtime)
            self.assertEqual(c.get("/").text,HTML)
            self.assertEqual(c.get("/api/regime-shadow/snapshot").status_code,404)

    def test_scoped_owner_only_markup_and_snapshot(self):
        runtime,c=self.make()
        for token in (None,"other","viewer","config"):
            headers={} if token is None else {"x-test-owner":token}
            self.assertEqual(c.get("/",headers=headers).text,HTML)
            self.assertEqual(c.get("/api/regime-shadow/snapshot",headers=headers).status_code,403)
        owner={"x-test-owner":"owner"}
        body=c.get("/",headers=owner).text
        self.assertIn('id="regime-shadow-panel"',body)
        self.assertIn('id=\'trade-control\'',body)
        self.assertEqual(body.count("regime-shadow-mount.js"),1)
        self.assertEqual(c.get("/api/regime-shadow/snapshot",headers=owner).json()["reason"],"SHADOW_FEED_NOT_CONNECTED")
        self.assertEqual(c.post("/api/regime-shadow/snapshot",headers=owner).status_code,405)

    async def test_explicit_refresh_validated_end_to_end(self):
        runtime,c=self.make()
        stream=MockStreamer(history())
        opts=dict(permission_check=allowed,streamer_factory=lambda:stream,
                  candle_event_type=SimpleNamespace,symbols=SYMBOLS)
        blocked=await runtime.refresh_once(review=None,**opts)
        self.assertEqual(blocked["reason"],"CALENDAR_REVIEW_REQUIRED")
        self.assertFalse(stream.entered)
        review=CalendarReview(CALENDAR_VERSION,NOW,True)
        # Equal timestamp revocation prevents republishing a different
        # snapshot; fresh independent runtime models a later reviewed call.
        runtime,c=self.make()
        out=await runtime.refresh_once(review=review,**opts)
        self.assertIsNotNone(out["score"])
        self.assertTrue(stream.closed)
        api=c.get("/api/regime-shadow/snapshot",headers={"x-test-owner":"owner"}).json()
        self.assertEqual(api["snapshot_id"],out["snapshot_id"])
        self.assertEqual(api["entry_permission"],"NOT_AUTHORIZED")


if __name__=="__main__":
    unittest.main()
