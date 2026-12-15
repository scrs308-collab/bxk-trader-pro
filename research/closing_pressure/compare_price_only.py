"""Compare SPX-only breaks with price-only ES confirmation on identical sessions."""
import argparse
import csv
from collections import Counter
from datetime import datetime, time, timedelta
from decimal import Decimal
import json
from statistics import median
from zoneinfo import ZoneInfo

ET=ZoneInfo("America/New_York")
SETUP=[time(15,m) for m in range(41,51)]
SIGNAL=[time(15,m) for m in range(51,56)]
END=time(16)
NEEDED=set(SETUP+SIGNAL+[END])

def read(path):
    by_day={}
    with open(path,newline="") as f:
        reader=csv.DictReader(f)
        volume_headers=[h for h in reader.fieldnames or [] if h.strip().lower()=="volume"]
        for row in reader:
            end=datetime.fromtimestamp(int(row["time"]), ET)+timedelta(minutes=1)
            if end.time() not in NEEDED:
                continue
            day=by_day.setdefault(end.date().isoformat(),{})
            if end.time() in day:
                raise ValueError(f"Duplicate bar end: {end}")
            values=tuple(Decimal(row[c]) for c in ("high","low","close"))
            if not values[1] <= values[2] <= values[0]:
                raise ValueError(f"Invalid bar: {end}")
            day[end.time()]=values
    return by_day, volume_headers

def summarize(rows, key):
    by=Counter((r[key],r["actual"]) for r in rows)
    return {"calls":sum(r[key]!="neutral" for r in rows),
            "correct_big_direction":sum(r[key]==r["actual"] and r[key]!="neutral" for r in rows),
            "wrong_big_direction":sum(r[key]!="neutral" and r["actual"] not in (r[key],"neither") for r in rows),
            "calls_on_neither":sum(r[key]!="neutral" and r["actual"]=="neither" for r in rows),
            "missed_big_moves":sum(r[key]=="neutral" and r["actual"]!="neither" for r in rows),
            "counts":{f"{a}/{b}":n for (a,b),n in sorted(by.items())}}

def evaluate(spx,es,holdout):
    rows=[]; available=[]; past=[]
    for day,b in sorted(spx.items()):
        if not NEEDED.issubset(b): continue
        available.append(day)
        h=max(b[k][0] for k in SETUP)
        l=min(b[k][1] for k in SETUP)
        at=b[SIGNAL[-1]][2]
        final=b[END][2]
        diff=final-at
        direction="up" if at>h else "down" if at<l else "neutral"
        actual="up" if diff>=20 else "down" if diff<=-20 else "neither"
        previous=b[SETUP[-1]][2]
        ranges=[]
        for k in SIGNAL:
            bh,bl,bc=b[k]
            ranges.append(max(bh-bl,abs(bh-previous),abs(bl-previous)))
            previous=bc
        spread=median(ranges)
        baseline=median(past) if len(past)>=10 else None
        if day<holdout:
            past=(past+[spread])[-20:]
        f=es.get(day,{})
        if not set(SETUP+SIGNAL).issubset(f): continue
        es_diff=f[SIGNAL[-1]][2]-f[SETUP[-1]][2]
        confirms=(direction=="up" and es_diff>0) or (direction=="down" and es_diff<0)
        rows.append(dict(date=day,spx_only=direction,es_price="neutral" if not confirms else direction,
                         actual=actual,points=float(diff),risk_ratio=round(float(spread/baseline),4) if baseline else None))
    earlier=[r for r in rows if r["date"]<holdout]
    known_risk=[r for r in earlier if r["risk_ratio"] is not None]
    elevated=[r for r in known_risk if r["risk_ratio"]>=1.5]
    normal=[r for r in known_risk if r["risk_ratio"]<1.5]
    return dict(spx_complete_windows=len(available),matched_n=len(rows),earlier_n=len(earlier),
                earlier_from=earlier[0]["date"] if earlier else None,earlier_to=earlier[-1]["date"] if earlier else None,
                outcomes=Counter(r["actual"] for r in earlier),spx_only=summarize(earlier,"spx_only"),
                es_price=summarize(earlier,"es_price"),
                risk_elevated_outcomes=Counter(r["actual"] for r in elevated),
                risk_normal_outcomes=Counter(r["actual"] for r in normal),
                holdout=[r for r in rows if r["date"]>=holdout])

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("spx"); p.add_argument("es")
    p.add_argument("--holdout-from",required=True)
    a=p.parse_args()
    s,sv=read(a.spx); e,ev=read(a.es)
    print(json.dumps(dict(es_volume_columns=ev,**evaluate(s,e,a.holdout_from)),indent=2))
