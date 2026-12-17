"""Provider-independent shadow snapshot builder. No application wiring.

Accept only explicitly completed, authorized historical candle windows.
Research results never authorize a trade or replace existing market gates.
"""
from dataclasses import asdict,dataclass
from datetime import datetime,timedelta,timezone
from hashlib import sha256
import json
from math import isfinite,sqrt

from bxk_app.regime_engine import ET,replay
from bxk_app.regime_models import MODEL_VERSION,RegimeBar,RegimeConfig

FIVE=timedelta(minutes=5)
REQUIRED=("SPX","VIX","VIX1D")
PROFILE="INTEGRATED_0930_SHADOW_DRAFT"


def utc(t):
    if not isinstance(t,datetime) or t.tzinfo is None or t.utcoffset() is None:
        raise ValueError("Timezone-aware timestamps required")
    return t.astimezone(timezone.utc)


def digest(obj):
    return sha256(json.dumps(obj,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


@dataclass(frozen=True)
class Candle:
    symbol:str
    start:datetime
    open:float
    high:float
    low:float
    close:float
    volume:float|None=None

    def __post_init__(self):
        t=utc(self.start)
        if self.symbol not in REQUIRED or t.minute%5 or t.second or t.microsecond:
            raise ValueError("Invalid symbol or timeframe")
        values=(self.open,self.high,self.low,self.close)
        if not all(isfinite(x) and x>0 for x in values) or not self.low<=min(self.open,self.close)<=max(self.open,self.close)<=self.high:
            raise ValueError("Invalid OHLC")
        if self.volume is not None and (not isfinite(self.volume) or self.volume<0):
            raise ValueError("Invalid candle volume")


@dataclass(frozen=True)
class SessionWindow:
    start:datetime
    end:datetime

    def __post_init__(self):
        start,end=utc(self.start).astimezone(ET),utc(self.end).astimezone(ET)
        if start.date()!=end.date() or start.weekday()>=5 or (start.hour,start.minute,start.second,start.microsecond)!=(9,30,0,0) or (end.hour,end.minute,end.second,end.microsecond) not in ((13,0,0,0),(16,0,0,0)):
            raise ValueError("Explicit cash session calendar required")


@dataclass(frozen=True)
class CandleBatch:
    candles:tuple[Candle,...]
    provider:str
    captured_at:datetime
    # True only when the provider adapter validated completed snapshot delivery.
    complete:bool
    # Must be explicitly granted by operator/provider contract; no inference.
    authorized:bool
    # None = legacy cash history; a tuple opts into the separately verified
    # technical-only SPX post-close profile (empty/incomplete fails closed).
    technical_candles:tuple[Candle,...]|None=None


def postclose_starts(windows, cutoff):
    """Two observed full-session post-close bars, never guessed on half days."""
    starts=[]
    for w in windows:
        end=utc(w.end)
        if end >= cutoff:
            continue
        if end.astimezone(ET).hour != 16:
            raise ValueError("POSTCLOSE_EARLY_SESSION_UNVERIFIED")
        if end+2*FIVE > cutoff:
            raise ValueError("POSTCLOSE_HISTORY_NOT_SETTLED")
        starts.extend((end,end+FIVE))
    return tuple(starts)


def unavailable(reason,as_of):
    return {"schema_version":"bxk-regime-shadow-1","model_version":PROFILE,"observation_only":True,
            "entry_permission":"NOT_AUTHORIZED","status":"WAIT / NO DATA","reason":reason,
            "as_of":utc(as_of).isoformat(),"snapshot_id":None,"score":None,"rows":[]}


def build_shadow_snapshot(batch, sessions, *, as_of, config=RegimeConfig(), event_dates=frozenset(), close_delay_seconds=10, final_capture=False):
    """Strict full-session backfill, exact timestamp match across all feeds.

    Caller supplies the calendar and access policy. This function never
    calls a broker, stores market data, or uses legacy score as fallback.
    End-of-bar delay prevents consuming a candle on its closing boundary;
    feed completeness must be independently certified by the adapter.
    """
    now=utc(as_of)
    if not batch.authorized:
        return unavailable("DATA_ENTITLEMENT_UNVERIFIED",now)
    if not batch.complete:
        return unavailable("PROVIDER_SNAPSHOT_INCOMPLETE",now)
    if not batch.provider or not 0<=close_delay_seconds<=60:
        raise ValueError("Invalid source or closing delay")
    captured=utc(batch.captured_at)
    if captured>now or now-captured>timedelta(seconds=60):
        return unavailable("STALE_OR_FUTURE_CAPTURE",now)
    cutoff=captured-timedelta(seconds=close_delay_seconds)
    windows=sorted(sessions,key=lambda s:utc(s.start))
    if not windows:
        return unavailable("NO_VERIFIED_SESSION_CALENDAR",now)
    if len(windows)>10:
        raise ValueError("Shadow replay restricted to ten supplied sessions")
    expected={}
    last_end=None
    for w in windows:
        t,end=utc(w.start),utc(w.end)
        if last_end is not None and t<=last_end:
            raise ValueError("Overlapping session calendar")
        last_end=end
        while t+FIVE<=min(end,cutoff):
            expected[t]=end
            t+=FIVE
    if not expected:
        return unavailable("NO_CONFIRMED_BARS",now)
    data={}
    for c in batch.candles:
        t=utc(c.start)
        if t not in expected:
            continue # out of session and provisional bars cannot enter state
        key=(c.symbol,t)
        old=data.get(key)
        if old is not None and old!=c:
            return unavailable("CONFLICTING_CANDLE_REVISION",now)
        data[key]=c
    if any((symbol,t) not in data for t in expected for symbol in REQUIRED):
        return unavailable("MISSING_SYNCHRONIZED_CANDLES",now)
    latest=max(expected)+FIVE
    active=next((w for w in windows if utc(w.start)<=now<utc(w.end)),None)
    if final_capture:
        active=windows[-1]
        end=utc(active.end)
        if not end+timedelta(seconds=close_delay_seconds)<=captured<=now<end+timedelta(minutes=2) or latest!=end:
            return unavailable("FINAL_CAPTURE_WINDOW_CLOSED_OR_INCOMPLETE",now)
    elif active is None:
        return unavailable("MARKET_CLOSED",now)
    if latest<=utc(active.start):
        return unavailable("NO_CONFIRMED_CURRENT_SESSION_BAR",now)
    if now-latest > FIVE+timedelta(seconds=close_delay_seconds+60):
        return unavailable("LATEST_CANDLE_STALE",now)
    bars=[]
    for t,end in sorted(expected.items()):
        s,v,v1=[data[(symbol,t)] for symbol in REQUIRED]
        bars.append(RegimeBar(t,t+FIVE,end,s.open,s.high,s.low,s.close,s.volume,v.close,v1.close,t,t,
                              t.astimezone(ET).date() in event_dates))
    technical={}
    technical_identity=[]
    if batch.technical_candles is not None:
        try:
            required_post=set(postclose_starts(windows[:-1] if final_capture else windows,cutoff))
        except ValueError as exc:
            return unavailable(str(exc),now)
        technical_by_time={}
        for c in batch.technical_candles:
            t=utc(c.start)
            if c.symbol != "SPX" or t not in required_post:
                return unavailable("UNEXPECTED_TECHNICAL_CANDLE",now)
            if t in technical_by_time and technical_by_time[t]!=c:
                return unavailable("CONFLICTING_TECHNICAL_CANDLE",now)
            technical_by_time[t]=c
        if set(technical_by_time)!=required_post:
            return unavailable("MISSING_POSTCLOSE_TECHNICAL_CANDLES",now)
        for t,c in sorted(technical_by_time.items()):
            technical.setdefault(t.astimezone(ET).date(),[]).append(c)
            technical_identity.append([t.isoformat(),c.open,c.high,c.low,c.close,c.volume])
    snapshots=replay(bars,config,technical_postclose=technical)
    # Identity covers ordered source values, configuration and source scope,
    # independent of repeated request timestamps.
    canonical=[]
    for t in sorted(expected):
        for symbol in REQUIRED:
            c=data[(symbol,t)]
            canonical.append([symbol,t.isoformat(),c.open,c.high,c.low,c.close,c.volume])
    calculation_version=MODEL_VERSION if batch.technical_candles is None else MODEL_VERSION+"_POSTCLOSE_TECHNICAL"
    identity=[PROFILE,calculation_version,batch.provider,asdict(config),canonical,
                        sorted(str(d) for d in event_dates),
                        [[utc(w.start).isoformat(),utc(w.end).isoformat()] for w in windows]]
    if batch.technical_candles is not None:
        identity.append(technical_identity)
    fingerprint=digest(identity)
    result=[]
    last_day=None
    so=None
    opening_bar=reference_bar=None
    ref_high=ref_low=None
    for b,s in zip(bars,snapshots,strict=True):
        day=b.start.astimezone(ET).date().isoformat()
        if last_day!=day:
            so=b.open;last_day=day
            opening_bar=b
            reference_bar=None
            ref_high=ref_low=None
        # Observation-only comparison: reproduce the second opening reset
        # observed on the supplied TVC:SPX exports, never change model inputs.
        # No future bar enters a historical cursor row.
        if (b.start.astimezone(ET).hour,b.start.astimezone(ET).minute)==(9,35):
            reference_bar=b
            ref_high,ref_low=b.high,b.low
        elif reference_bar is not None:
            ref_high=max(ref_high,b.high)
            ref_low=min(ref_low,b.low)
        m=s.metrics
        ref_em=reference_bar.open*reference_bar.vix1d/100/sqrt(252) if reference_bar is not None else None
        ref_used=max(abs(ref_high-reference_bar.open),abs(ref_low-reference_bar.open))/ref_em if ref_em is not None else None
        lag_time=b.start-3*FIVE
        # The strict live join requires an exact synchronized source candle
        # for both ends; never pull the 15-minute comparison across sessions.
        lag=data.get(("VIX1D",lag_time)) if lag_time>=opening_bar.start else None
        diagnostics={
            "fixed_open":{"bar_start":opening_bar.start.isoformat(),"price":opening_bar.open,
                          "vix1d":opening_bar.vix1d,"vix1d_bar_start":opening_bar.vix1d_time.isoformat(),
                          "expected_move":m.opening_em,"used":m.opening_em_used},
            "chart_0935_comparison":None if reference_bar is None else {
                "bar_start":reference_bar.start.isoformat(),"price":reference_bar.open,
                "vix1d":reference_bar.vix1d,"vix1d_bar_start":reference_bar.vix1d_time.isoformat(),
                "expected_move":ref_em,"used":ref_used},
            "vix1d":{"bar_start":b.vix1d_time.isoformat(),"close":b.vix1d,
                     "prior_bar_start":utc(lag.start).isoformat() if lag else None,
                     "prior_close":lag.close if lag else None},
            "vix":{"bar_start":b.vix_time.isoformat(),"close":b.vix},
            "remaining":{"spx_close":b.close,"minutes":m.remaining_minutes,"session_close":b.session_close.isoformat()}
        }
        result.append({"snapshot_id":digest([fingerprint,b.start.isoformat()]),
            "bar_start":b.start.isoformat(),"bar_end":b.end.isoformat(),"session_date":day,
            "ohlc":{"open":b.open,"high":b.high,"low":b.low,"close":b.close,"volume":b.volume},
            "source_times":{"vix":b.vix_time.isoformat(),"vix1d":b.vix1d_time.isoformat()},
            "score":s.score,"regime":s.regime,"reasons":s.reasons,"points":s.points,
            "confirmation":s.state.streak,"duration_minutes":s.state.duration_minutes,"metrics":asdict(m),
            "parity_diagnostics":diagnostics,
            "overlays":{"mean":m.session_mean,"opening_upper":so+m.opening_em if m.opening_em is not None else None,
                       "opening_lower":so-m.opening_em if m.opening_em is not None else None,
                       "remaining_upper":b.close+m.remaining_em if m.remaining_em is not None else None,
                       "remaining_lower":b.close-m.remaining_em if m.remaining_em is not None else None,
                       "put_screen":m.put_screen,"call_screen":m.call_screen}})
    final=result[-1]
    return {"schema_version":"bxk-regime-shadow-1","model_version":PROFILE,"calculation_version":calculation_version,
            "technical_history":"POSTCLOSE_SPX" if batch.technical_candles is not None else "CASH_ONLY",
            "observation_only":True,"entry_permission":"NOT_AUTHORIZED","status":final["regime"],
            "reason":final["reasons"],"score":final["score"],"snapshot_id":final["snapshot_id"],"dataset_id":fingerprint,
            "as_of":now.isoformat(),"captured_at":captured.isoformat(),"source":batch.provider,"symbol":"SPX",
            "dte_context":"0DTE_PROXY_ONLY","bar_minutes":5,"config":asdict(config),"rows":result}

