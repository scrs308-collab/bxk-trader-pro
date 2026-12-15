import unittest
from datetime import date, timedelta, time
from io import StringIO
from closing_pressure import WINDOW, read_bars, replay, scorecard

def session(direction=0, volume=100):
    bars={}
    for i,t in enumerate(WINDOW):
        close=6900 + (direction*(i-9)*2 if i>=10 else 0)
        bars[t]=(close+0.5,close-0.5,close,6000+(close-6900),volume)
    return bars

class TestReplay(unittest.TestCase):
    def setUp(self):
        first=date(2026,11,1)
        self.history={first+timedelta(days=i):session() for i in range(10)}
        self.day=first+timedelta(days=10)

    def test_downside_and_settlement_separate(self):
        self.history[self.day]=session(-1,200)
        row=replay(self.history,{self.day:(6865,6925,30.20)})[-1]
        self.assertEqual((row["direction"],row["move_risk"],row["outcome"]),
                         ("downside pressure","elevated","20+ down"))
        self.assertEqual(row["long_put_hold_minus_bid_gross_usd"],2980)
        self.assertEqual(row["baseline_n"],10)

    def test_scorecard_keeps_false_signals_and_missing_outcomes(self):
        self.history[self.day]=session(-1,200)
        rows=replay(self.history,{self.day:(6891,None,None)})
        cards=scorecard(rows)
        self.assertEqual(cards["eligible_labeled_sessions"],1)
        self.assertEqual(cards["groups"]["downside pressure"]["outcomes"]["neither"],1)
        self.assertEqual(cards["groups"]["downside pressure"]["long_put_hold_minus_bid"]["n"],0)

    def test_upside(self):
        self.history[self.day]=session(1,200)
        self.assertEqual(replay(self.history)[-1]["direction"],"upside pressure")

    def test_disagreement_or_low_volume(self):
        for bars in (session(-1),session(-1,200)):
            bars[WINDOW[-1]]=(*bars[WINDOW[-1]][:3],6001,100)
            self.history[self.day]=bars
            self.assertEqual(replay(self.history)[-1]["direction"],"no clear direction")

    def test_unavailable_on_gap_and_warmup(self):
        bars=session(-1,200); del bars[WINDOW[-2]]
        self.history[self.day]=bars
        rows=replay(self.history)
        self.assertEqual(rows[0]["direction"],"unavailable")
        self.assertEqual(rows[-1]["direction"],"unavailable")

    def test_future_bar_and_future_sessions_cannot_change_signal(self):
        self.history[self.day]=session(-1,200)
        before=replay(self.history)[-1]
        self.history[self.day][time(16,0)]=(8000,8000,8000,9999,900000)
        self.history[self.day+timedelta(days=1)]=session(1,10000)
        self.assertEqual(replay(self.history)[-2],before)

    def test_late_receipt_is_not_backfilled(self):
        head="bar_end,received_at,spx_high,spx_low,spx_close,es_close,es_volume\n"
        data="2026-12-15T20:55:00Z,2026-12-15T20:55:01Z,6901,6899,6900,6000,100\n"
        self.assertNotIn(time(15,55),read_bars(StringIO(head+data))[date(2026,12,15)])

    def test_bars_must_be_aware_and_unique(self):
        head="bar_end,spx_high,spx_low,spx_close,es_close,es_volume\n"
        utc="2026-12-15T20:55:00+00:00,6901,6899,6900,6000,100\n"
        self.assertIn(time(15,55),read_bars(StringIO(head+utc))[date(2026,12,15)])
        with self.assertRaises(ValueError):
            read_bars(StringIO(head+utc+utc))
        with self.assertRaises(ValueError):
            read_bars(StringIO(head+utc.replace("+00:00","")))

if __name__=="__main__":
    unittest.main()
