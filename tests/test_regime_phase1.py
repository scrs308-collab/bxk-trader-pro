"""Offline tests; no network, broker, application startup or credentials."""
import unittest
from dataclasses import replace
from datetime import datetime, timedelta
from math import sqrt
from zoneinfo import ZoneInfo

from bxk_app.regime_engine import replay, transition
from bxk_app.regime_metrics import atr_adx, realized_volatility, score_factors, strike_screen, wilder
from bxk_app.regime_models import RegimeBar, RegimeConfig, RegimeMetrics, RegimeState

ET = ZoneInfo("America/New_York")
CFG = RegimeConfig()
PERFECT = RegimeMetrics(ivrv=1.4, vix_ratio=.84, adx=19, atr_ratio=.84, mean_distance=.99, opening_em_used=.49)


def session(day, *, close_hour=16, n=None):
    start = datetime(2026, 12, day, 9, 30, tzinfo=ET)
    end = start.replace(hour=close_hour, minute=0)
    bars = []
    for i in range(n if n is not None else int((end-start).total_seconds()//300)):
        t = start + timedelta(minutes=5*i)
        price = 7000 + (-1 if i % 2 else 1) * .15
        bars.append(RegimeBar(t, t+timedelta(minutes=5), end, price, price+.7, price-.7, price, 0,
                              20, 12, t, t))
    return bars


class ScoringTests(unittest.TestCase):
    def test_max_score(self):
        self.assertEqual(score_factors(PERFECT), (30,20,15,15,10,10))

    def test_threshold_ladders(self):
        ladders = {
            "ivrv": [(0,0),(.8,7),(1,15),(1.2,24),(1.4,30)],
            "vix_ratio": [(.849999,20),(.85,15),(.95,8),(1.1,0)],
            "adx": [(19.999,15),(20,10),(25,5),(30,0)],
            "atr_ratio": [(.849999,15),(.85,12),(1,6),(1.15,0)],
            "mean_distance": [(.99999,10),(1,7),(2,3),(3,0)],
            "opening_em_used": [(.49999,10),(.5,7),(.75,3),(1,0)],
        }
        for i, (key, cases) in enumerate(ladders.items()):
            for val, expected in cases:
                with self.subTest(key=key, val=val):
                    self.assertEqual(score_factors(replace(PERFECT, **{key: val}))[i], expected)

    def test_invalid_factors(self):
        for value in (None, float("nan"), float("inf"), -1):
            self.assertIsNone(score_factors(replace(PERFECT, ivrv=value)))

    def test_wilder_seed(self):
        values = wilder([1,2,3,6],3)
        self.assertEqual(values[:3], [None,None,2])
        self.assertAlmostEqual(values[3], 10/3)

    def test_rv_population_not_sample(self):
        self.assertAlmostEqual(realized_volatility([-.01,.01]*12,24), .01*sqrt(252*78)*100)
        self.assertIsNone(realized_volatility([.01]*23,24))

    def test_atr_adx_trend(self):
        bars = [replace(b, open=7000+i, close=7000+i, high=7001+i, low=6999+i) for i,b in enumerate(session(7))]
        atr, adx = atr_adx(bars,14,14)
        self.assertAlmostEqual(atr[-1], 2)
        self.assertAlmostEqual(adx[-1], 100)

    def test_strikes_outward_and_expiration(self):
        em, put, call = strike_screen(7001,12,30,CFG)
        self.assertLessEqual(put,7001-max(15,2*em))
        self.assertGreaterEqual(call,7001+max(15,2*em))
        self.assertEqual((put%5,call%5),(0,0))
        self.assertEqual(strike_screen(7001,12,0,CFG),(None,None,None))


class StateTests(unittest.TestCase):
    def test_confirm_and_hysteresis(self):
        s = RegimeState()
        for score in (79,80,81):
            s = transition(s,score,False,False,CFG)
            self.assertFalse(s.favorable)
        s = transition(s,80,False,False,CFG)
        self.assertTrue(s.favorable)
        self.assertEqual(s.duration_minutes,5)
        s = transition(s,70,False,False,CFG)
        self.assertTrue(s.favorable)
        self.assertEqual(s.duration_minutes,10)
        self.assertFalse(transition(s,69,False,False,CFG).favorable)

    def test_hard_veto(self):
        state=RegimeState(3,True,15)
        self.assertEqual(transition(state,100,False,True,CFG),RegimeState())
        self.assertEqual(transition(state,100,True,False,CFG),RegimeState())


class ReplayTests(unittest.TestCase):
    def test_opening_wait_reset_and_late(self):
        bars=session(7)+session(8)
        out=replay(bars,manual_credit=1.2)
        self.assertIn("OPENING_WAIT",out[78].reasons)
        self.assertEqual(out[78].state.streak,0)
        self.assertEqual(out[78].metrics.opening_em, out[79].metrics.opening_em)
        self.assertIn("LATE_DAY_GAMMA",out[-1].reasons)
        self.assertEqual(out[-1].entry_screen,"WAIT")
        self.assertIsNone(out[-1].metrics.call_screen)

    def test_replay_favorable_and_credit_distinct(self):
        bars=session(7)+session(8,n=16)
        out=replay(bars)
        self.assertEqual(out[-1].regime,"FAVORABLE")
        self.assertEqual(out[-1].entry_screen,"WAIT")
        self.assertGreaterEqual(out[-1].state.streak,3)
        self.assertEqual(replay(bars,manual_credit=1.0)[-1].entry_screen,"PASS*")

    def test_breach_latches(self):
        bars=session(7)+session(8,n=20)
        i=78+10
        bars[i]=replace(bars[i],high=7200)
        out=replay(bars)
        self.assertIn("OPENING_EM_BREACH",out[i].reasons)
        self.assertIn("OPENING_EM_BREACH",out[-1].reasons)
        self.assertEqual(out[-1].regime,"UNFAVORABLE")

    def test_volatility_spike_event_stress(self):
        bars=session(7)+session(8,n=16)
        bars[-1]=replace(bars[-1],vix1d=25,event_risk=True)
        out=replay(bars)[-1]
        self.assertIn("VIX1D_SPIKE",out.reasons)
        self.assertIn("VOLATILITY_STRESS",out.reasons)
        self.assertIn("ECONOMIC_EVENT",out.reasons)
        self.assertEqual(out.state,RegimeState())

    def test_stale_and_future_quote(self):
        bars=session(7)+session(8,n=16)
        for age in (timedelta(minutes=11),timedelta(minutes=-1)):
            modified=bars[:-1]+[replace(bars[-1],vix_time=bars[-1].start-age)]
            out=replay(modified)[-1]
            self.assertEqual(out.regime,"WAIT / NO DATA")
            self.assertIsNone(out.score)
            self.assertIsNone(out.metrics.put_screen)

    def test_unconfirmed_does_not_advance(self):
        bars=session(7)+session(8,n=16)
        partial=replace(bars[-1],confirmed=False)
        out=replay(bars[:-1]+[partial,bars[-1]])
        self.assertEqual(out[-2].reasons,("UNCONFIRMED",))
        self.assertEqual(out[-1],replay(bars)[-1])

    def test_duplicate_and_out_of_order_fail(self):
        bars=session(7,n=8)
        with self.assertRaises(ValueError):
            replay(bars+[bars[-1]])
        with self.assertRaises(ValueError):
            replay(bars+[bars[-2]])

    def test_missing_bar_blocks_session(self):
        bars=session(7)+session(8,n=16)
        out=replay(bars[:84]+bars[85:])
        self.assertEqual(out[-1].reasons,("INCOMPLETE_BAR_HISTORY",))

    def test_missing_open_cannot_reanchor(self):
        bars=session(7)+session(8,n=16)[1:]
        self.assertEqual(replay(bars)[-1].regime,"WAIT / NO DATA")

    def test_missing_open_iv_cannot_reanchor(self):
        bars=session(7)+session(8,n=16)
        bars[78]=replace(bars[78],vix1d=None)
        self.assertIsNone(replay(bars)[-1].metrics.opening_em)

    def test_half_day_uses_supplied_cutoff(self):
        bars=session(7)+session(8,close_hour=13)
        out=replay(bars)
        self.assertEqual(out[-1].metrics.remaining_minutes,0)
        self.assertIn("LATE_DAY_GAMMA",out[-1].reasons)

    def test_weekend_rejected(self):
        out=replay(session(12,n=1))
        self.assertEqual(out[-1].reasons,("OUTSIDE_SESSION_OR_TIMEFRAME",))

    def test_snapshot_observation_only(self):
        self.assertTrue(replay(session(7,n=2))[-1].observation_only)


if __name__ == "__main__":
    unittest.main()
