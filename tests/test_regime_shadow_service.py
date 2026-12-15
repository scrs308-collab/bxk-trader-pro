import json
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from bxk_app.regime_dxlink_adapter import normalize_settled_candles
from bxk_app.regime_shadow_service import (Candle, CandleBatch, SessionWindow,
                                           build_shadow_snapshot)

ET = ZoneInfo("America/New_York")


class ShadowTest(unittest.TestCase):
    def setUp(self):
        self.windows = tuple(SessionWindow(datetime(2026, 12, d, 9, 30, tzinfo=ET),
                                           datetime(2026, 12, d, 16, tzinfo=ET))
                             for d in (10, 11, 14))
        self.now = datetime(2026, 12, 14, 11, 0, 15, tzinfo=ET)
        rows = []
        for window in self.windows:
            t = window.start
            i = 0
            while t + timedelta(minutes=5) <= min(window.end, self.now):
                for symbol, p in (("SPX", 6000 + i % 7), ("VIX", 15), ("VIX1D", 13)):
                    rows.append(Candle(symbol, t, p, p + .2, p - .2, p, None))
                t += timedelta(minutes=5)
                i += 1
        self.batch = CandleBatch(tuple(rows), "TEST", self.now, True, True)

    def build(self, batch=None, **kwargs):
        now = kwargs.pop("as_of", self.now)
        return build_shadow_snapshot(batch or self.batch, self.windows, as_of=now, **kwargs)

    def test_complete_chart_and_stable_repeat(self):
        r = self.build()
        self.assertEqual(len(r["rows"]), 174)
        self.assertIsNotNone(r["score"])
        self.assertIsNotNone(r["rows"][-1]["overlays"]["opening_upper"])
        self.assertTrue(r["observation_only"])
        self.assertEqual(r["entry_permission"], "NOT_AUTHORIZED")
        self.assertEqual(r["snapshot_id"], self.build(as_of=self.now + timedelta(seconds=1))["snapshot_id"])
        json.dumps(r, allow_nan=False)

    def test_expected_move_diagnostics_do_not_reanchor_or_look_ahead(self):
        from math import sqrt
        start=self.windows[-1].start
        changes={start: (6000, 12), start+timedelta(minutes=5): (5990, 16),
                 start+timedelta(minutes=20): (5980, 20)}
        rows=[]
        for c in self.batch.candles:
            if c.start in changes:
                spx,iv=changes[c.start]
                if c.symbol in ("SPX","VIX1D"):
                    value=spx if c.symbol=="SPX" else iv
                    c=replace(c,open=value,high=value+1,low=value-1,close=value)
            rows.append(c)
        r=self.build(replace(self.batch,candles=tuple(rows)))
        today=[row for row in r["rows"] if row["session_date"]==str(start.date())]
        self.assertIsNone(today[0]["parity_diagnostics"]["chart_0935_comparison"])
        for row in today:
            d=row["parity_diagnostics"]
            self.assertAlmostEqual(row["metrics"]["opening_em"],6000*.12/sqrt(252))
            self.assertEqual(d["fixed_open"]["price"],6000)
        d=today[4]["parity_diagnostics"]
        self.assertAlmostEqual(d["chart_0935_comparison"]["expected_move"],5990*.16/sqrt(252))
        self.assertEqual(d["chart_0935_comparison"]["price"],5990)
        self.assertEqual(d["vix1d"]["close"],20)
        self.assertEqual(d["vix1d"]["prior_close"],16)
        self.assertEqual(datetime.fromisoformat(d["vix1d"]["bar_start"])-datetime.fromisoformat(d["vix1d"]["prior_bar_start"]),timedelta(minutes=15))
        self.assertAlmostEqual(today[4]["metrics"]["vol_change_15m"],25)
        self.assertAlmostEqual(today[4]["metrics"]["remaining_em"],5980*.20/sqrt(252)*sqrt(365/390))
        for row in today[:3]:
            self.assertIsNone(row["parity_diagnostics"]["vix1d"]["prior_close"])
        self.assertEqual(r["entry_permission"],"NOT_AUTHORIZED")

    def test_missing_candle(self):
        r = self.build(replace(self.batch, candles=self.batch.candles[:-1]))
        self.assertEqual(r["reason"], "MISSING_SYNCHRONIZED_CANDLES")
        self.assertIsNone(r["score"])
        self.assertEqual(r["rows"], [])

    def test_provider_policy(self):
        for changes, reason in [
            ({"authorized": False}, "DATA_ENTITLEMENT_UNVERIFIED"),
            ({"complete": False}, "PROVIDER_SNAPSHOT_INCOMPLETE"),
            ({"captured_at": self.now - timedelta(seconds=61)}, "STALE_OR_FUTURE_CAPTURE"),
            ({"captured_at": self.now + timedelta(seconds=1)}, "STALE_OR_FUTURE_CAPTURE")]:
            r = self.build(replace(self.batch, **changes))
            self.assertEqual(r["reason"], reason)
            self.assertEqual(r["entry_permission"], "NOT_AUTHORIZED")

    def test_duplicate_conflict_and_exact_duplicate(self):
        c = self.batch.candles[-1]
        self.assertEqual(self.build(replace(self.batch, candles=self.batch.candles + (c,)))["snapshot_id"], self.build()["snapshot_id"])
        revised = replace(c, close=c.close+.1)
        self.assertEqual(self.build(replace(self.batch, candles=self.batch.candles + (revised,)))["reason"], "CONFLICTING_CANDLE_REVISION")

    def test_provisional_bars_excluded(self):
        c = Candle("SPX", self.now.replace(second=0), 6000, 6010, 5990, 6005)
        self.assertEqual(self.build(replace(self.batch, candles=self.batch.candles + (c,)))["snapshot_id"], self.build()["snapshot_id"])

    def test_invalid_candle(self):
        with self.assertRaises(ValueError):
            Candle("SPX", self.windows[0].start, 6000, 5999, 5998, 6000)

    def test_close_delay_and_market_closed(self):
        now = self.windows[-1].start + timedelta(minutes=5, seconds=5)
        r = self.build(replace(self.batch, captured_at=now), as_of=now)
        self.assertIsNone(r["score"])
        self.assertEqual(r["reason"], "NO_CONFIRMED_CURRENT_SESSION_BAR")
        # Check weekends using complete earlier history.
        now = datetime(2026, 12, 12, 12, 0, tzinfo=ET)
        r = self.build(replace(self.batch, captured_at=now), as_of=now)
        self.assertEqual(r["reason"], "MARKET_CLOSED")

    def test_half_day(self):
        w = SessionWindow(datetime(2026, 11, 27, 9, 30, tzinfo=ET),
                          datetime(2026, 11, 27, 13, 0, tzinfo=ET))
        with self.assertRaises(ValueError):
            SessionWindow(w.start, w.end + timedelta(minutes=5))

    def test_postclose_changes_only_technical_history_and_identity(self):
        from bxk_app.regime_metrics import atr_adx
        from statistics import mean
        extras=tuple(Candle("SPX",w.end+timedelta(minutes=5*i),6050+i,6051+i,6049+i,6050+i)
                     for w in self.windows[:-1] for i in range(2))
        baseline=self.build()
        result=self.build(replace(self.batch,technical_candles=extras))
        self.assertEqual(result["technical_history"],"POSTCLOSE_SPX")
        self.assertNotEqual(result["dataset_id"],baseline["dataset_id"])
        self.assertEqual(len(result["rows"]),len(baseline["rows"]))
        all_spx=sorted([c for c in self.batch.candles if c.symbol=="SPX"]+list(extras),key=lambda c:c.start)
        atr,adx=atr_adx(all_spx,14,14)
        by_time={c.start:i for i,c in enumerate(all_spx)}
        for a,b in zip(result["rows"],baseline["rows"],strict=True):
            for key in ("bar_start","bar_end","ohlc","source_times","overlays"):
                self.assertEqual(a[key],b[key])
            for key in ("rv","ivrv","opening_em","opening_em_used","session_mean","vol_change_15m","remaining_em","remaining_minutes"):
                self.assertEqual(a["metrics"][key],b["metrics"][key])
            i=by_time[datetime.fromisoformat(a["bar_start"])]
            self.assertEqual(a["metrics"]["adx"],adx[i])
            self.assertEqual(a["metrics"]["atr"],atr[i])
            if i>=32:
                self.assertAlmostEqual(a["metrics"]["atr_ratio"],atr[i]/mean(atr[i-19:i+1]))
        self.assertNotEqual(result["rows"][-1]["metrics"]["adx"],baseline["rows"][-1]["metrics"]["adx"])
        self.assertEqual(result["entry_permission"],"NOT_AUTHORIZED")
        self.assertTrue(result["observation_only"])

    def test_postclose_missing_conflicting_or_outside_window_fails_closed(self):
        extras=tuple(Candle("SPX",w.end+timedelta(minutes=5*i),6000,6001,5999,6000)
                     for w in self.windows[:-1] for i in range(2))
        for samples,reason in ((extras[:-1],"MISSING_POSTCLOSE_TECHNICAL_CANDLES"),
                               (extras+(replace(extras[0],close=6000.5),),"CONFLICTING_TECHNICAL_CANDLE"),
                               (extras+(replace(extras[0],start=self.windows[-1].end),),"UNEXPECTED_TECHNICAL_CANDLE")):
            r=self.build(replace(self.batch,technical_candles=samples))
            self.assertEqual(r["reason"],reason)
            self.assertEqual(r["rows"],[])
            self.assertIsNone(r["score"])


class AdapterTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 14, 10, 0, tzinfo=ET)
        self.mapping = {"TESTSPX{=5m}": "SPX", "TESTVIX{=5m}": "VIX", "TESTVIX1D{=5m}": "VIX1D"}
        self.event = SimpleNamespace(event_symbol="TESTSPX{=5m}", time=int((self.now-timedelta(minutes=5)).timestamp()*1000), event_flags=0,
                                     open=6000, high=6001, low=5999, close=6000, volume=float("nan"))

    def adapt(self, **kwargs):
        args = dict(event_symbols=self.mapping, captured_at=self.now, authorized=True, history_complete=True)
        args.update(kwargs)
        return normalize_settled_candles([self.event], **args)

    def test_exact_mapping_milliseconds_missing_volume(self):
        b = self.adapt()
        self.assertEqual(b.candles[0].start, self.now - timedelta(minutes=5))
        self.assertIsNone(b.candles[0].volume)
        self.assertEqual(b.candles[0].symbol, "SPX")

    def test_no_authorization_or_completion(self):
        self.assertFalse(self.adapt(authorized=False).complete)
        self.assertFalse(self.adapt(history_complete=False).complete)

    def test_unresolved_flags_unknown_symbol_bad_mapping(self):
        with self.assertRaises(ValueError):
            self.adapt(event_symbols={"A": "SPX"})
        self.event.event_flags = 1
        with self.assertRaises(ValueError):
            self.adapt()
        self.event.event_flags = 0
        self.event.event_symbol = "UNKNOWN"
        with self.assertRaises(ValueError):
            self.adapt()

    def test_future_timestamp(self):
        self.event.time = int((self.now+timedelta(minutes=5)).timestamp()*1000)
        with self.assertRaises(ValueError):
            self.adapt()


if __name__ == "__main__":
    unittest.main()
