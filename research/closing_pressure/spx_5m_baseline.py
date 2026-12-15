"""Descriptive price-only baseline from a TradingView SPX 5-minute CSV."""
import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import datetime, time
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
NEEDED = [time(15, m) for m in (40,45,50,55)]


def run(stream, holdout_from):
    days = defaultdict(dict)
    reader = csv.DictReader(stream)
    for row in reader:
        stamp = datetime.fromtimestamp(int(row["time"]), ET)
        if stamp.time() in NEEDED:
            bars = days[stamp.date().isoformat()]
            if stamp.time() in bars:
                raise ValueError(f"Duplicate bar: {stamp}")
            bars[stamp.time()] = tuple(float(row[k]) for k in ("high","low","close"))
    samples = []
    for day, bars in sorted(days.items()):
        if not all(clock in bars for clock in NEEDED):
            continue
        opening = [bars[k] for k in NEEDED[:2]]
        snapshot, final = (bars[k][2] for k in NEEDED[2:])
        direction = ("up" if snapshot > max(bar[0] for bar in opening)
                     else "down" if snapshot < min(bar[1] for bar in opening)
                     else "neutral")
        change = round(final - snapshot, 2)
        outcome = "up" if change >= 20 else "down" if change <= -20 else "neither"
        samples.append(dict(date=day, direction=direction, outcome=outcome,
                            close_to_close_points=change))
    earlier = [s for s in samples if s["date"] < holdout_from]
    holdout = [s for s in samples if s["date"] >= holdout_from]
    return dict(earlier_sessions=len(earlier), earlier_first=earlier[0]["date"] if earlier else None,
                earlier_last=earlier[-1]["date"] if earlier else None,
                earlier_outcomes=dict(Counter(s["outcome"] for s in earlier)),
                earlier_by_signal={k:dict(Counter(s["outcome"] for s in earlier if s["direction"]==k))
                                   for k in ("up","down","neutral")},
                holdout=holdout)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("tradingview_csv")
    p.add_argument("--holdout-from", required=True, help="First held-out date, YYYY-MM-DD")
    args=p.parse_args()
    with open(args.tradingview_csv,newline="") as f:
        print(json.dumps(run(f,args.holdout_from),indent=2))
