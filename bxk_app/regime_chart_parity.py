"""Research-only reproduction of the observed TradingView SPX chart export.

This profile intentionally reproduces the observed 09:35 second session reset
and uses every chart candle (including post-RTH candles) for ATR/ADX. It is
not the intended 09:30 anchored production regime, nor a universal Pine
behavior. No broker, routes, order interfaces, or production changes.
"""
import csv
from bisect import bisect_right
from collections import Counter
from dataclasses import asdict
from datetime import timedelta
from math import log,sqrt
from pathlib import Path
from types import SimpleNamespace

from bxk_app.regime_engine import ET,transition
from bxk_app.regime_metrics import atr_adx,positive,realized_volatility,score_factors,strike_screen
from bxk_app.regime_models import RegimeConfig,RegimeMetrics,RegimeState
from bxk_app.regime_replay_data import parse_stamp,number,_schedule

PROFILE="PINE_V1_2_OBSERVED_TVC_SPX_0935_CHART_HISTORY"


def read_chart(path,required=("time","open","high","low","close")):
    """Collapse duplicate indicator columns only if every occurrence agrees."""
    with Path(path).open(encoding="utf-8-sig",newline="") as handle:
        reader=csv.reader(handle)
        header=next(reader)
        if not set(required).issubset(header):
            raise ValueError("Missing chart columns")
        columns={key:[i for i,k in enumerate(header) if k==key] for key in set(header)}
        rows={}
        for values in reader:
            if len(values)!=len(header):
                raise ValueError("Malformed chart row")
            row={}
            for key,indices in columns.items():
                vals=[values[i] for i in indices]
                if any(value!=vals[0] for value in vals):
                    raise ValueError(f"Conflicting duplicate column: {key}")
                row[key]=vals[0]
            stamp=parse_stamp(row["time"])
            if stamp in rows or stamp.minute%5 or stamp.second or stamp.microsecond:
                raise ValueError("Duplicate or misaligned chart candle")
            rows[stamp]=row
    return rows


def volatility_series(path,as_of):
    source=read_chart(path,("time","close"))
    values={}
    for t,r in source.items():
        if t+timedelta(minutes=5)<=as_of:
            value=number(r["close"],optional=True)
            if positive(value):
                values[t]=value
    return sorted(values),values


def asof_value(stamp,series):
    keys,values=series
    i=bisect_right(keys,stamp)-1
    if i<0:
        return None
    t=keys[i]
    if stamp-t>timedelta(minutes=10) or t.astimezone(ET).date()!=stamp.astimezone(ET).date():
        return None
    return values[t]


def compare_chart(spx,vix,vix1d,manifest,config=RegimeConfig()):
    """Compare independent score calculations to exported visible score.

    Manifest supplies verified cash-session schedule; actual chart candles
    outside RTH must be retained for technical history. An incomplete first
    RTH session is rejected; trim it explicitly. No future inputs or
    inferred prices. Score reference is used only after computation.
    """
    schedule,as_of=_schedule(manifest)
    source=read_chart(spx)
    vix_series=volatility_series(vix,as_of)
    vix1d_series=volatility_series(vix1d,as_of)
    five=timedelta(minutes=5)
    expected=set()
    for start,end in schedule.values():
        t=start
        while t+five<=min(as_of,end):
            expected.add(t)
            t+=five
    if not expected or not expected.issubset(source):
        raise ValueError("Missing confirmed RTH candle(s) in chart history")
    history=[]; returns=[]; results=[]; day=None; previous=None; state=RegimeState()
    prev_regime="WAIT / NO DATA"
    so=sh=sl=ov=None; mean_total=0; total_volume=weighted=0; count=0
    day_vol=[]
    events=set(manifest.get("event_risk_dates",[]))
    for t,row in sorted(source.items()):
        if t+five>as_of:
            continue
        et=t.astimezone(ET)
        if et.date() not in schedule:
            continue
        o,h,l,c=[number(row[key]) for key in ("open","high","low","close")]
        vol=number(row.get("volume"),optional=True) or 0
        if min(o,h,l,c)<=0 or not l<=min(o,c)<=max(o,c)<=h or vol<0:
            raise ValueError("Invalid chart price or volume")
        b=SimpleNamespace(open=o,high=h,low=l,close=c)
        history.append(b)
        if t not in expected:
            # Chart-level technical studies still consume these bars.
            previous=b
            state=RegimeState()
            prev_regime="WAIT / NO DATA"
            continue
        new_day=day!=et.date()
        reset=new_day or (et.hour,et.minute)==(9,35)
        iv=asof_value(t,vix1d_series)
        vi=asof_value(t,vix_series)
        if reset:
            so=o;sh=h;sl=l;ov=iv
            mean_total=total_volume=weighted=0;count=0;day_vol=[]
            state=RegimeState()
        elif previous:
            returns.append(log(c/previous.close))
        day=et.date();previous=b
        sh=max(sh,h);sl=min(sl,l)
        typical=(h+l+c)/3
        mean_total+=typical;weighted+=typical*vol;total_volume+=vol;count+=1
        mean=weighted/total_volume if total_volume else mean_total/count
        day_vol.append(iv)
        atrs,adxs=atr_adx(history,config.atr_len,config.adx_len)
        atr,adx=atrs[-1],adxs[-1];recent=[a for a in atrs if a is not None][-20:]
        avg=sum(recent)/20 if len(recent)==20 else None
        rv=realized_volatility(returns,config.rv_len)
        em=so*ov/100/sqrt(252) if positive(ov) else None
        used=max(abs(sh-so),abs(sl-so))/em if positive(em) else None
        minutes=max(0,int((schedule[day][1]-(t+five)).total_seconds()//60))
        remaining,put,call=strike_screen(c,iv,minutes,config)
        change=(iv/day_vol[-4]-1)*100 if len(day_vol)>3 and positive(iv) and positive(day_vol[-4]) else None
        metrics=RegimeMetrics(rv,iv/rv if positive(iv) and positive(rv) else None,
            iv/vi if positive(iv) and positive(vi) else None,adx,atr,
            atr/avg if positive(atr) and positive(avg) else None,mean,
            abs(c-mean)/atr if positive(atr) else None,em,used,remaining,put,call,change,minutes)
        points=score_factors(metrics)
        score=sum(points) if points is not None else None
        blocked=score is None or et.hour*60+et.minute<590
        risk=bool((change is not None and change>=10)
                  or (adx is not None and adx>=30 and metrics.atr_ratio is not None and metrics.atr_ratio>1.15)
                  or (used is not None and used>=1)
                  or (metrics.vix_ratio is not None and metrics.vix_ratio>=1.1)
                  or str(day) in events)
        state=transition(state,score,blocked,risk,config)
        regime=("WAIT / NO DATA" if blocked else "UNFAVORABLE" if risk else
                "FAVORABLE" if state.favorable else "CAUTION" if score>=config.caution_score else "UNFAVORABLE")
        green=regime=="FAVORABLE" and (prev_regime!="FAVORABLE" or reset)
        red=regime=="UNFAVORABLE" and prev_regime!="UNFAVORABLE"
        prev_regime=regime
        ref=number(row.get("Regime score"),optional=True)
        comparison=("not_compared" if "Regime score" not in row else "both_unavailable" if ref is None and score is None else
                    "availability_mismatch" if ref is None or score is None else "matched" if ref==score else "mismatched")
        results.append({"bar_start":t.isoformat(),"bar_end":(t+five).isoformat(),"session_date":str(day),"score":score,"reference_score":ref,
          "comparison":comparison,"regime":regime,"reference_green":number(row.get("Confirmed favorable"),optional=True),
          "reference_red":number(row.get("Unfavorable"),optional=True),"green":green,"red":red,
          "anchor":so,"mean":mean,"opening_em":em,"remaining_em":remaining if score is not None else None,
          "put_screen":put if score is not None else None,"call_screen":call if score is not None else None,
          "points":points,"metrics":asdict(metrics),"technical_history_bars":len(history),"observation_only":True})
    return {"profile":PROFILE,"observation_only":True,"comparison_counts":dict(Counter(r["comparison"] for r in results)),"rows":results}
