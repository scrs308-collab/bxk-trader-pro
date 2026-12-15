import csv
from datetime import datetime,timedelta,timezone
import tempfile
import unittest
from pathlib import Path

from bxk_app.regime_replay_data import build_report,load_bars,parse_stamp


class OfflineReplayTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir=Path(self.temp.name)
        self.spx,self.vix,self.vix1d=[self.dir/x for x in ("spx.csv","vix.csv","vix1d.csv")]
        self.manifest={"symbol":"SPX","bar_minutes":5,"source":"synthetic fixture","data_kind":"SYNTHETIC",
                       "as_of":"2026-12-08T16:15:00-05:00",
                       "sessions":[{"date":"2026-12-07","close_et":"16:00"},{"date":"2026-12-08","close_et":"16:00"}]}
        self.sp_rows=[]
        self.vol_rows=[]
        for day in (7,8):
            start=datetime(2026,12,day,14,30,tzinfo=timezone.utc)
            for i in range(78):
                t=(start+timedelta(minutes=5*i)).isoformat()
                price=7000+.2*((i%3)-1)
                self.sp_rows.append([t,price,price+1,price-1,price,0])
                self.vol_rows.append([t,20])
        self.write()

    def write(self, gold=False):
        with self.spx.open("w",newline="") as f:
            writer=csv.writer(f)
            writer.writerow(["time","open","high","low","close","volume"]+(["Regime score"] if gold else []))
            writer.writerows(self.sp_rows)
        for path,rows in ((self.vix,self.vol_rows),(self.vix1d,[[t,12] for t,v in self.vol_rows])):
            with path.open("w",newline="") as f:
                writer=csv.writer(f);writer.writerow(["time","close"]);writer.writerows(rows)

    def report(self):
        return build_report(self.spx,self.vix,self.vix1d,self.manifest)

    def test_complete_report_and_stable_id(self):
        r=self.report()
        self.assertEqual(len(r["rows"]),156)
        self.assertTrue(r["observation_only"])
        self.assertEqual(r["data_kind"],"SYNTHETIC")
        self.assertEqual(r["comparison_counts"]["not_compared"],156)
        self.assertEqual(r["dataset_id"],self.report()["dataset_id"])
        self.assertTrue(all(x["entry_screen"]=="WAIT" for x in r["rows"]))
        self.assertEqual(len({x["snapshot_id"] for x in r["rows"]}),156)

    def test_golden_comparison_and_mismatch(self):
        r=self.report()
        for row,snap in zip(self.sp_rows,r["rows"]):
            row.append(snap["score"] if snap["score"] is not None else "")
        self.sp_rows[-1][-1]=(self.sp_rows[-1][-1]+1)%101
        self.write(gold=True)
        result=self.report()
        self.assertEqual(result["comparison_counts"]["mismatched"],1)
        self.assertGreater(result["comparison_counts"]["matched"],0)

    def test_missing_entire_session_is_rejected(self):
        self.sp_rows=self.sp_rows[78:]
        self.write()
        with self.assertRaisesRegex(ValueError,"Missing 78"):
            self.report()

    def test_missing_one_bar_is_rejected(self):
        self.sp_rows.pop(10)
        self.write()
        with self.assertRaisesRegex(ValueError,"Missing 1"):
            self.report()

    def test_partial_bar_excluded_by_as_of(self):
        self.manifest["as_of"]="2026-12-08T09:37:00-05:00"
        # The not-yet-closed and later rows cannot influence earlier scores.
        result=self.report()
        self.assertEqual(len(result["rows"]),79)

    def test_stale_volatility_does_not_borrow_future(self):
        self.vol_rows.pop(78)
        self.vol_rows.pop(78)
        self.vol_rows.pop(78)
        self.write()
        bars,_=load_bars(self.spx,self.vix,self.vix1d,self.manifest)
        self.assertIsNone(bars[78].vix)
        self.assertIsNone(bars[79].vix1d)
        self.assertEqual(self.report()["rows"][78]["regime"],"WAIT / NO DATA")

    def test_duplicate_timestamp_rejected(self):
        self.sp_rows.append(self.sp_rows[0])
        self.write()
        with self.assertRaisesRegex(ValueError,"Duplicate"):
            self.report()

    def test_rejects_nonfinite_price(self):
        self.sp_rows[0][1]="nan"
        self.write()
        with self.assertRaisesRegex(ValueError,"Non-finite"):
            self.report()

    def test_timestamps_normalized(self):
        self.assertEqual(parse_stamp("2026-12-07T09:30:00-05:00"),parse_stamp("2026-12-07T14:30:00Z"))
        with self.assertRaises(ValueError):
            parse_stamp("2026-12-07T09:30:00")

    def test_event_day_applied(self):
        self.manifest["event_risk_dates"]=["2026-12-08"]
        r=self.report()
        self.assertIn("ECONOMIC_EVENT",r["rows"][-2]["reasons"])
        self.assertEqual(r["rows"][-2]["regime"],"UNFAVORABLE")

    def test_wrong_symbol_rejected(self):
        self.manifest["symbol"]="SPY"
        with self.assertRaisesRegex(ValueError,"Only SPX"):
            self.report()

    def test_half_day_cutoff(self):
        self.manifest["sessions"][1]["close_et"]="13:00"
        self.sp_rows=self.sp_rows[:78+42]
        self.write()
        r=self.report()
        self.assertEqual(len(r["rows"]),120)
        self.assertEqual(r["rows"][-1]["metrics"]["remaining_minutes"],0)


if __name__=="__main__":
    unittest.main()
