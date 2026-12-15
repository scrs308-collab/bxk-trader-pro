"""Generate stand-alone synthetic chart fixtures; no market-data access."""
import argparse
import csv
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path

from bxk_app.regime_replay_data import build_report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir",type=Path,required=True)
    out=parser.parse_args().out_dir
    out.mkdir(parents=True,exist_ok=True)
    paths=[out/name for name in ("spx.csv","vix.csv","vix1d.csv")]
    if any(p.exists() for p in paths+[out/"manifest.json",out/"replay.json"]):
        raise SystemExit("Refusing to overwrite files; choose an empty output directory")
    prices=[];vix=[];vix1d=[]
    for day in (7,8):
        start=datetime(2026,12,day,14,30,tzinfo=timezone.utc)
        for i in range(78):
            stamp=(start+timedelta(minutes=5*i)).isoformat()
            c=7000+(.2*((i%3)-1))+(i*0.05 if day==8 else 0)
            o=c-.08 if i%2 else c+.08
            h=max(o,c)+.25;l=min(o,c)-.25
            prices.append([stamp,o,h,l,c,0])
            vix.append([stamp,20]);vix1d.append([stamp,12 if i<45 else 14])
    for path,header,rows in zip(paths,[["time","open","high","low","close","volume"],["time","close"],["time","close"]],[prices,vix,vix1d]):
        with path.open("w",newline="") as f:
            writer=csv.writer(f);writer.writerow(header);writer.writerows(rows)
    manifest={"symbol":"SPX","bar_minutes":5,"source":"Generated demonstration candles (NOT real market data)",
              "data_kind":"SYNTHETIC","as_of":"2026-12-08T16:00:00-05:00",
              "sessions":[{"date":"2026-12-07","close_et":"16:00"},{"date":"2026-12-08","close_et":"16:00"}]}
    (out/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n")
    report=build_report(*paths,manifest)
    (out/"replay.json").write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print("Synthetic replay written:",out/"replay.json")


if __name__=="__main__":
    main()
