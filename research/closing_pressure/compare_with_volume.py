"""Replay matched TradingView one-minute SPX and ES bars, with ES volume."""
import argparse
import csv
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from io import StringIO
import json
from collections import Counter
from closing_pressure import ET, WINDOW, read_bars, replay

def read_export(path, columns):
    values = {}
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        needed = {"time", *columns}
        if not needed.issubset(reader.fieldnames or ()):
            raise ValueError(f"{path}: missing {needed-set(reader.fieldnames or ())}")
        for row in reader:
            start = datetime.fromtimestamp(int(row["time"]),ET)
            if start.second:
                raise ValueError(f"{path}: non-minute timestamp {start}")
            end = start + timedelta(minutes=1)
            if end.time() not in (*WINDOW,time(16)):
                continue
            key=(end.date(),end.time())
            if key in values:
                raise ValueError(f"{path}: duplicate minute {end}")
            if all(row[c].strip() for c in columns):
                values[key]=(end,[row[c] for c in columns])
    return values

def metrics(rows, key):
    totals=Counter((r[key],r["outcome"]) for r in rows)
    is_directional=lambda x:x in ("upside pressure","downside pressure")
    return dict(calls=sum(is_directional(r[key]) for r in rows),
          correct=sum((r[key]=="upside pressure" and r["outcome"]=="20+ up") or
                      (r[key]=="downside pressure" and r["outcome"]=="20+ down") for r in rows),
          counts={f"{a}/{b}":n for (a,b),n in sorted(totals.items())})

def run(spx_path, es_path, holdout_from):
    spx=read_export(spx_path,("high","low","close"))
    es=read_export(es_path,("close","Volume"))
    by_day=sorted({d for d,t in spx if t==time(16)})
    joined=StringIO()
    writer=csv.writer(joined)
    writer.writerow(["bar_end","spx_high","spx_low","spx_close","es_close","es_volume"])
    outcomes={}
    vols={}
    for day in by_day:
        if not all((day,t) in spx and (day,t) in es for t in WINDOW): continue
        for t in WINDOW:
            stamp,s=spx[day,t]
            _,e=es[day,t]
            writer.writerow([stamp.isoformat(),*s,*e])
        final=Decimal(spx[day,time(16)][1][2])
        outcomes[day]=(float(final),None,None)
        vols[day.isoformat()]=int(sum(Decimal(es[day,t][1][1]) for t in WINDOW[-5:]))
    joined.seek(0)
    bars=read_bars(joined)
    rows=replay(bars,outcomes)
    for row in rows:
        row["es_window_volume"]=vols[row["date"]]
        at=row["spx_at_cutoff"]
        h,l=row["setup_high"],row["setup_low"]
        row["spx_only"]="upside pressure" if at>h else "downside pressure" if at<l else "no clear direction"
        x=bars[date.fromisoformat(row["date"])]
        es_change=x[WINDOW[-1]][3]-x[WINDOW[9]][3]
        row["es_price_only"]=(row["spx_only"] if (at>h and es_change>0) or (at<l and es_change<0)
                              else "no clear direction")
    nonholdout=[r for r in rows if r["date"]<holdout_from]
    warmed=[r for r in nonholdout if r["direction"]!="unavailable"]
    return dict(matched=len(rows),earlier=len(nonholdout),earlier_warmed=len(warmed),
        warmed_comparison={k:metrics(warmed,k) for k in ("spx_only","es_price_only","direction")},
        holdout=[r for r in rows if r["date"]>=holdout_from],sessions=rows)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("spx"); p.add_argument("es")
    p.add_argument("--holdout-from",required=True)
    args=p.parse_args()
    print(json.dumps(run(args.spx,args.es,args.holdout_from),indent=2))
