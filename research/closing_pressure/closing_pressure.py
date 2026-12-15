"""Offline SPX closing-pressure replay. No broker or execution dependencies."""
import argparse
import csv
import json
import math
from datetime import date, datetime, time
from statistics import median
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
CUTOFF = time(15, 55)
WINDOW = [time(15, m) for m in range(41, 56)]
BASELINE_SESSIONS = 20
MIN_BASELINE = 10


def read_bars(stream):
    sessions = {}
    reader = csv.DictReader(stream)
    timed = "received_at" in (reader.fieldnames or ())
    seen = set()
    for row in reader:
        dt = datetime.fromisoformat(row["bar_end"])
        if dt.tzinfo is None or dt.second or dt.microsecond:
            raise ValueError("bar_end must be an offset-aware, whole-minute bar END")
        dt = dt.astimezone(ET)
        session = sessions.setdefault(dt.date(), {})
        clock = dt.time()
        if dt in seen:
            raise ValueError(f"Duplicate bar: {dt}")
        seen.add(dt)
        if timed:
            receipt = datetime.fromisoformat(row["received_at"])
            if receipt.tzinfo is None or receipt < dt:
                raise ValueError(f"Invalid receipt timestamp for {dt}")
            snapshot = datetime.combine(dt.date(), CUTOFF, ET)
            if receipt > snapshot:
                continue
        values = tuple(float(row[key]) for key in
                       ("spx_high", "spx_low", "spx_close", "es_close", "es_volume"))
        h, l, close, es, vol = values
        if not all(map(math.isfinite, values)) or not (0 < l <= close <= h and es > 0 and vol >= 0):
            raise ValueError(f"Invalid bar: {dt}")
        session[clock] = values
    return sessions


def features(session):
    if not all(t in session for t in WINDOW):
        return None
    setup = [session[t] for t in WINDOW[:10]]  # 15:40–15:50 by bar end
    signal = [session[t] for t in WINDOW[10:]]  # 15:50–15:55 by bar end
    previous = setup[-1][2]
    move = []
    for h, l, close, _, _ in signal:
        move.append(max(h-l, abs(h-previous), abs(l-previous)))
        previous = close
    return (median(move), sum(row[4] for row in signal),
            max(row[0] for row in setup), min(row[1] for row in setup),
            signal[-1][2], signal[-1][3] - setup[-1][3])


def replay(sessions, outcomes=None):
    """Compute labels first from frozen features; join future outcomes separately."""
    past = []
    rows = []
    for day, session in sorted(sessions.items()):
        f = features(session)
        row = {"date": day.isoformat(), "as_of_et": "15:55", "baseline_n": len(past),
               "move_risk": "unavailable", "direction": "unavailable"}
        if f is not None:
            rng, vol, high, low, spx, es_move = f
            row.update(spx_at_cutoff=spx, setup_high=high, setup_low=low)
            if len(past) >= MIN_BASELINE:
                rng_base = median(p[0] for p in past)
                vol_base = median(p[1] for p in past)
                if rng_base > 0 and vol_base > 0:
                    rr, vr = rng/rng_base, vol/vol_base
                    row.update(range_ratio=round(rr, 3), es_volume_ratio=round(vr, 3),
                               move_risk="elevated" if rr >= 1.5 else "normal",
                               direction="no clear direction")
                    if vr >= 1.25:
                        if spx > high and es_move > 0:
                            row["direction"] = "upside pressure"
                        elif spx < low and es_move < 0:
                            row["direction"] = "downside pressure"
            past = (past + [(rng, vol)])[-BASELINE_SESSIONS:]
        rows.append(row)

    for row in rows:
        outcome = (outcomes or {}).get(date.fromisoformat(row["date"]))
        if not outcome or "spx_at_cutoff" not in row:
            continue
        final, strike, bid = outcome
        move = round(final - row["spx_at_cutoff"], 2)
        row.update(spx_close=final, final_five_minute_move=move,
                   outcome="20+ up" if move >= 20 else "20+ down" if move <= -20 else "neither")
        if strike is not None and bid is not None:
            row["long_put_hold_minus_bid_gross_usd"] = round((max(strike-final, 0) - bid) * 100, 2)
    return rows


def scorecard(rows):
    eligible = [r for r in rows if "outcome" in r and r["direction"] != "unavailable"]
    def counts(sample):
        return {k: sum(r["outcome"] == k for r in sample)
                for k in ("20+ up", "20+ down", "neither")}
    def trade_delta(sample):
        vals = [r["long_put_hold_minus_bid_gross_usd"] for r in sample
                if "long_put_hold_minus_bid_gross_usd" in r]
        return {"n": len(vals), "median_usd": median(vals) if vals else None}
    partitions = {
        "all": eligible,
        "elevated": [r for r in eligible if r["move_risk"] == "elevated"],
        "normal": [r for r in eligible if r["move_risk"] == "normal"],
        **{direction: [r for r in eligible if r["direction"] == direction]
           for direction in ("upside pressure", "downside pressure", "no clear direction")},
    }
    return {"total_sessions": len(rows), "eligible_labeled_sessions": len(eligible),
            "groups": {k: {"outcomes": counts(group), "long_put_hold_minus_bid": trade_delta(group)}
                       for k, group in partitions.items()}}


def read_outcomes(stream):
    out = {}
    for row in csv.DictReader(stream):
        day = date.fromisoformat(row["date"])
        cash = float(row["spx_close"])
        strike = float(row["put_strike"]) if row.get("put_strike") else None
        bid = float(row["put_bid_1555"]) if row.get("put_bid_1555") else None
        if (day in out or not math.isfinite(cash) or cash <= 0
            or (strike is None) != (bid is None)
            or (strike is not None and (not math.isfinite(strike) or strike <= 0
                                        or not math.isfinite(bid) or bid < 0))):
            raise ValueError(f"Invalid outcome: {day}")
        out[day] = cash, strike, bid
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bars")
    parser.add_argument("--outcomes")
    args = parser.parse_args()
    with open(args.bars, newline="") as stream:
        sessions = read_bars(stream)
    outcomes = None
    if args.outcomes:
        with open(args.outcomes, newline="") as stream:
            outcomes = read_outcomes(stream)
    rows = replay(sessions, outcomes)
    print(json.dumps({"scorecard": scorecard(rows), "sessions": rows}, indent=2))


if __name__ == "__main__":
    main()
