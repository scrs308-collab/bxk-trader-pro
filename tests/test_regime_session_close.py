import unittest
from datetime import datetime, timedelta
from dataclasses import replace
from bxk_app.regime_engine import ET
from bxk_app.regime_cash_calendar import final_window, scheduled_history, CalendarUnavailable
from bxk_app.regime_shadow_service import Candle, CandleBatch, build_shadow_snapshot
from bxk_app.regime_shadow_http import ShadowSnapshotCache

OWNER="00000000-0000-4000-8000-000000000042"
class SessionCloseTest(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,12,17,15,59,15,tzinfo=ET)
        self.windows=scheduled_history(self.now)
        self.close=self.windows[-1].end
        self.candles=[]
        for w in self.windows:
            t=w.start
            while t<w.end:
                for sym,p in (("SPX",7100),("VIX",16),("VIX1D",12)):
                    self.candles.append(Candle(sym,t,p,p+1,p-1,p,None))
                t+=timedelta(minutes=5)
        self.cache=ShadowSnapshotCache(OWNER,clock=lambda:self.now)
        self.cache.enable_review()
    def report(self, final=False, missing=False):
        return build_shadow_snapshot(CandleBatch(tuple(self.candles[:-1] if missing else self.candles),"SYNTHETIC",self.now,True,True),
            self.windows,as_of=self.now,final_capture=final)
    def test_final_and_next_open(self):
        self.assertTrue(self.cache.publish(OWNER,self.report()))
        self.now=self.close
        self.assertFalse(self.cache.read(OWNER)["session_review"]["complete"])
        with self.assertRaises(CalendarUnavailable): final_window(self.now)
        self.now+=timedelta(seconds=15)
        self.assertFalse(self.report()["rows"])
        self.assertFalse(self.report(final=True,missing=True)["rows"])
        r=self.report(final=True)
        self.assertEqual(datetime.fromisoformat(r["rows"][-1]["bar_end"]),self.close)
        self.assertTrue(self.cache.publish(OWNER,r,final_capture=True))
        self.cache.finish_session(OWNER,self.windows[-1])
        self.now+=timedelta(hours=2)
        self.assertTrue(self.cache.read(OWNER)["session_review"]["complete"])
        self.now=datetime(2026,12,18,9,29,tzinfo=ET)
        self.assertTrue(self.cache.read(OWNER)["session_review"]["complete"])
        self.now+=timedelta(minutes=1)
        self.assertFalse(self.cache.read(OWNER)["rows"])
    def test_no_final_after_window(self):
        self.now=self.close+timedelta(minutes=2)
        self.assertFalse(self.report(final=True)["rows"])
    def test_unavailable_final_retains_partial(self):
        self.cache.publish(OWNER,self.report())
        self.now=self.close+timedelta(seconds=20)
        self.cache.finish_session(OWNER,self.windows[-1])
        r=self.cache.read(OWNER)
        self.assertFalse(r["session_review"]["complete"])
        self.assertEqual(datetime.fromisoformat(r["rows"][-1]["bar_end"]),self.close-timedelta(minutes=5))
        with self.assertRaises(PermissionError):
            self.cache.read("00000000-0000-4000-8000-000000000043")
