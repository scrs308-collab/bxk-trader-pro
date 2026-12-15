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
