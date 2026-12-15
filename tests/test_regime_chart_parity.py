import csv
from datetime import datetime,timedelta,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from bxk_app.regime_chart_parity import compare_chart,read_chart


class ChartParityTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.spx=self.root/"spx.csv";self.vix=self.root/"vix.csv";self.vix1d=self.root/"vix1d.csv"
        self.sp_rows=[];self.vol_rows=[]
        for day in (7,8):
            start=datetime(2026,12,day,14,30,tzinfo=timezone.utc)
            for i in range(80):
                stamp=(start+timedelta(minutes=5*i)).isoformat()
                o=7000+(i%3)*.4
                self.sp_rows.append([stamp,o,o+1,o-1,o,0])
                self.vol_rows.append([stamp,20])
        self.manifest={"symbol":"SPX","bar_minutes":5,"data_kind":"SYNTHETIC","source":"synthetic fixture",
          "as_of":"2026-12-08T16:15:00-05:00","sessions":[{"date":"2026-12-07","close_et":"16:00"},{"date":"2026-12-08","close_et":"16:00"}]}
        self.write()

    def write(self):
        with self.spx.open("w",newline="") as f:
            w=csv.writer(f);w.writerow(["time","open","high","low","close","volume"]);w.writerows(self.sp_rows)
        for p,rows in ((self.vix,self.vol_rows),(self.vix1d,[[t,12] for t,x in self.vol_rows])):
            with p.open("w",newline="") as f:
                w=csv.writer(f);w.writerow(["time","close"]);w.writerows(rows)

    def report(self):
        return compare_chart(self.spx,self.vix,self.vix1d,self.manifest)

    def test_second_reset_changes_anchor_and_mean(self):
        r=self.report()["rows"]
        self.assertEqual(len(r),156)
        self.assertEqual(r[78]["anchor"],7000)
        self.assertEqual(r[79]["anchor"],7000.4)
        self.assertAlmostEqual(r[79]["mean"],7000.4)
        self.assertEqual(r[80]["anchor"],7000.4)
        self.assertEqual(r[78]["technical_history_bars"],81)
        self.assertEqual(r[79]["bar_end"],"2026-12-08T14:40:00+00:00")
        self.assertIn("adx",r[79]["metrics"])
        self.assertEqual(r[79]["metrics"]["opening_em"],r[79]["opening_em"])
        self.assertTrue(all(x["observation_only"] for x in r))

    def test_post_session_candle_affects_technical_history_only(self):
        before=self.report()["rows"]
        for i in (78,79):
            self.sp_rows[i][1:5]=[7000,7100,6900,7000]
        self.write()
        after=self.report()["rows"]
        self.assertEqual(len(before),len(after))
        self.assertEqual(before[78]["anchor"],after[78]["anchor"])
        self.assertNotEqual(before[78]["points"],after[78]["points"])

    def test_missing_cash_bar_rejected(self):
        self.sp_rows.pop(10);self.write()
        with self.assertRaisesRegex(ValueError,"Missing confirmed"):
            self.report()

    def test_duplicate_identical_indicator_values_accepted(self):
        path=self.root/"dupes.csv"
        path.write_text("time,close,Regime score,Regime score\n1796653800,7000,80,80\n")
        self.assertEqual(len(read_chart(path,("time","close"))),1)
        path.write_text("time,close,Regime score,Regime score\n1796653800,7000,80,81\n")
        with self.assertRaisesRegex(ValueError,"Conflicting duplicate"):
            read_chart(path,("time","close"))


if __name__=="__main__":
    unittest.main()
