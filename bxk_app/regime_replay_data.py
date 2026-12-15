"""Strict, offline ingestion of authorized five-minute chart exports.

No market data retrieval, order endpoints, authentication, or trading.
Input contract: CSV time is the *opening* timestamp of a confirmed bar.
"""
from bisect import bisect_right
from dataclasses import asdict
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
import csv
import json
from math import isfinite
from pathlib import Path

from bxk_app.regime_engine import ET, FIVE, replay
from bxk_app.regime_models import MODEL_VERSION, RegimeBar, RegimeConfig

SCHEMA_VERSION = "bxk-regime-replay-1"


def parse_stamp(value):
    value = str(value).strip()
    if value.isdigit():
        # TradingView time export may be Unix seconds or milliseconds.
        if len(value) not in (10, 13):
            raise ValueError("Expected Unix seconds/milliseconds or ISO timestamp with timezone")
        dt = datetime.fromtimestamp(int(value) / (1000 if len(value) == 13 else 1), timezone.utc)
    else:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("Naive timestamp is not accepted")
    return dt.astimezone(timezone.utc)


def number(value, *, optional=False):
    if value is None or not str(value).strip():
        if optional:
            return None
        raise ValueError("Missing number")
    x = float(value)
    if not isfinite(x):
        raise ValueError("Non-finite number")
    return x


def read_csv(path, required):
    with Path(path).open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or not set(required).issubset(reader.fieldnames):
            raise ValueError(f"{Path(path).name}: missing required columns {required}")
        if len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError("Duplicate CSV headers")
        rows = {}
        for row in reader:
            stamp = parse_stamp(row["time"])
            if stamp.minute % 5 or stamp.second or stamp.microsecond:
                raise ValueError("Timestamp must be on five-minute boundary")
            if stamp in rows:
                raise ValueError(f"Duplicate bar timestamp: {stamp}")
            if None in row:
                raise ValueError("Malformed CSV row")
            rows[stamp] = row
    return rows


def _schedule(manifest):
    if manifest.get("symbol") != "SPX" or manifest.get("bar_minutes") != 5:
        raise ValueError("Only SPX five-minute RTH replay is supported")
    if manifest.get("data_kind") not in ("SYNTHETIC", "AUTHORIZED_EXPORT"):
        raise ValueError("Declare data_kind SYNTHETIC or AUTHORIZED_EXPORT")
    if not isinstance(manifest.get("source"), str) or not manifest["source"].strip():
        raise ValueError("Data source description required")
    as_of = parse_stamp(manifest["as_of"])
    schedule = {}
    for item in manifest["sessions"]:
        day = date.fromisoformat(item["date"])
        cutoff = time.fromisoformat(item["close_et"])
        if day.weekday() >= 5 or day in schedule or cutoff not in (time(13), time(16)):
            raise ValueError("Invalid or duplicate session schedule")
        start = datetime.combine(day, time(9,30), ET).astimezone(timezone.utc)
        end = datetime.combine(day, cutoff, ET).astimezone(timezone.utc)
        if start >= as_of:
            raise ValueError("Calendar contains session not begun as of replay cutoff")
        schedule[day] = (start, end)
    if not schedule:
        raise ValueError("Explicit exchange session manifest required")
    return schedule, as_of


def _vol_series(path, as_of):
    rows = read_csv(path, ("time","close"))
    out = {}
    for stamp, row in rows.items():
        if stamp + FIVE > as_of:
            continue
        value = number(row["close"], optional=True)
        if value is not None:
            if value <= 0:
                raise ValueError("Volatility close must be positive")
            out[stamp] = value
    return sorted(out), out


def _aligned(stamp, series):
    keys, values = series
    i = bisect_right(keys, stamp)-1
    if i < 0:
        return None, None
    selected = keys[i]
    # A same-opening timestamp denotes the volatility candle closed at the
    # same time as the SPX candle; no later candle or previous session used.
    if stamp-selected > timedelta(minutes=10) or selected.astimezone(ET).date() != stamp.astimezone(ET).date():
        return None, None
    return values[selected], selected


def load_bars(spx_csv, vix_csv, vix1d_csv, manifest):
    """Check complete calendar coverage and normalize closed RTH bars.

    Calendar must contain every trading date in the replay range; provider
    licensing and correctness of the supplied schedule remain caller duties.
    A missing SPX bar is a hard dataset error rather than interpolation.
    An unavailable volatility observation remains None (model must WAIT).
    """
    schedule, as_of = _schedule(manifest)
    spx = read_csv(spx_csv, ("time","open","high","low","close"))
    vol = _vol_series(vix_csv, as_of)
    vol1 = _vol_series(vix1d_csv, as_of)
    expected = {}
    for day, (start,end) in sorted(schedule.items()):
        cursor = start
        while cursor + FIVE <= min(end,as_of):
            expected[cursor] = end
            cursor += FIVE
    if not expected:
        raise ValueError("No confirmed bars in requested schedule")
    for stamp in spx:
        if stamp + FIVE <= as_of and stamp not in expected:
            raise ValueError(f"SPX bar outside declared RTH calendar: {stamp}")
    missing = sorted(set(expected)-set(spx))
    if missing:
        raise ValueError(f"Missing {len(missing)} confirmed SPX bars; first gap {missing[0]}")
    bars = []
    gold = {}
    event_dates = set(manifest.get("event_risk_dates", []))
    if any(date.fromisoformat(x) not in schedule for x in event_dates):
        raise ValueError("Event date outside schedule")
    for stamp,end in sorted(expected.items()):
        row = spx[stamp]
        prices = [number(row[k]) for k in ("open","high","low","close")]
        o,h,l,c = prices
        volume = number(row.get("volume"),optional=True)
        if min(prices) <= 0 or not l <= min(o,c) <= max(o,c) <= h or (volume is not None and volume < 0):
            raise ValueError(f"Invalid OHLC/volume at {stamp}")
        v, vt = _aligned(stamp,vol)
        v1,v1t = _aligned(stamp,vol1)
        event = stamp.astimezone(ET).date().isoformat() in event_dates
        bars.append(RegimeBar(stamp,stamp+FIVE,end,o,h,l,c,volume,v,v1,vt,v1t,event))
        if "Regime score" in row:
            value = number(row["Regime score"], optional=True)
            if value is not None and (value != int(value) or not 0 <= value <= 100):
                raise ValueError("Reference score must be integer 0..100")
            gold[stamp] = None if value is None else int(value)
    return bars,gold


def _iso(dt):
    return dt.isoformat() if dt is not None else None


def _hash(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def build_report(spx_csv, vix_csv, vix1d_csv, manifest, config=RegimeConfig()):
    bars,gold = load_bars(spx_csv,vix_csv,vix1d_csv,manifest)
    hashes = {key: sha256(Path(path).read_bytes()).hexdigest() for key,path in
              (("SPX",spx_csv),("VIX",vix_csv),("VIX1D",vix1d_csv))}
    fingerprint = _hash({"schema":SCHEMA_VERSION,"model":MODEL_VERSION,"config":asdict(config),"inputs":hashes,"manifest":manifest})
    snapshots = replay(bars,config)
    report_rows = []
    session_open = None
    last_day = None
    counts = {"matched":0,"mismatched":0,"both_unavailable":0,"availability_mismatch":0,"not_compared":0}
    mismatches = []
    for b,s in zip(bars,snapshots,strict=True):
        day = b.start.astimezone(ET).date().isoformat()
        if day != last_day:
            session_open=b.open
            last_day=day
        reference = gold.get(b.start)
        if b.start not in gold:
            comparison = "not_compared"
        elif reference is None and s.score is None:
            comparison = "both_unavailable"
        elif reference is None or s.score is None:
            comparison = "availability_mismatch"
        elif reference == s.score:
            comparison = "matched"
        else:
            comparison = "mismatched"
        counts[comparison]+=1
        if comparison in ("mismatched","availability_mismatch"):
            mismatches.append({"bar_start":_iso(b.start),"reference":reference,"computed":s.score,"reasons":s.reasons})
        m=s.metrics
        opening = m.opening_em
        remaining=m.remaining_em
        report_rows.append({
            "snapshot_id":_hash([fingerprint,_iso(b.start)]),
            "bar_start":_iso(b.start),"bar_end":_iso(b.end),"session_date":day,
            "ohlc":{"open":b.open,"high":b.high,"low":b.low,"close":b.close,"volume":b.volume},
            "source_times":{"vix":_iso(b.vix_time),"vix1d":_iso(b.vix1d_time)},
            "vix":b.vix,"vix1d":b.vix1d,
            "score":s.score,"points":s.points,"regime":s.regime,"reasons":s.reasons,
            "confirmation":s.state.streak,"duration_minutes":s.state.duration_minutes,
            "entry_screen":s.entry_screen,"metrics":asdict(m),
            "overlays":{"mean":m.session_mean,"opening_upper":session_open+opening if opening is not None else None,
                        "opening_lower":session_open-opening if opening is not None else None,
                        "remaining_upper":b.close+remaining if remaining is not None else None,
                        "remaining_lower":b.close-remaining if remaining is not None else None,
                        "put_screen":m.put_screen,"call_screen":m.call_screen},
            "reference_score":reference,"comparison":comparison,
        })
    return {"schema_version":SCHEMA_VERSION,"model_version":MODEL_VERSION,"dataset_id":fingerprint,"observation_only":True,
            "symbol":"SPX","bar_minutes":5,"dte_context":"0DTE_PROXY_ONLY","data_kind":manifest["data_kind"],
            "source":manifest["source"],"as_of":manifest["as_of"],"config":asdict(config),"input_sha256":hashes,
            "comparison_counts":counts,"mismatches":mismatches,"rows":report_rows}
