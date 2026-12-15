"""Offline research replay; intentionally not imported by production routes."""
from dataclasses import replace
from datetime import timedelta
from math import isfinite, log, sqrt
from zoneinfo import ZoneInfo

from bxk_app.regime_models import RegimeBar, RegimeConfig, RegimeMetrics, RegimeSnapshot, RegimeState
from bxk_app.regime_metrics import atr_adx, positive, realized_volatility, score_factors, strike_screen

ET = ZoneInfo("America/New_York")
FIVE = timedelta(minutes=5)


def transition(state, score, blocked, risk, config):
    if blocked or risk or score is None:
        return RegimeState()
    streak = state.streak + 1 if score >= config.entry_score else 0
    favorable = score >= config.exit_score if state.favorable else streak >= config.confirm_bars
    return RegimeState(streak, favorable, state.duration_minutes + 5 if favorable else 0)


def _aware(dt):
    return dt is not None and dt.tzinfo is not None and dt.utcoffset() is not None


def _valid_price_bar(b):
    return all(positive(v) for v in (b.open, b.high, b.low, b.close)) and b.low <= min(b.open, b.close) <= max(b.open, b.close) <= b.high and (b.volume is None or isfinite(b.volume) and b.volume >= 0)


def _fresh(b):
    # Pine's absolute 10-minute check, tightened against future observations.
    return all(_aware(t) and timedelta(0) <= b.start - t <= timedelta(minutes=10) for t in (b.vix_time, b.vix1d_time)) and positive(b.vix) and positive(b.vix1d)


def _session_bar(b):
    if not all(_aware(t) for t in (b.start, b.end, b.session_close)):
        return False
    s, e, cutoff = (t.astimezone(ET) for t in (b.start, b.end, b.session_close))
    return (s.weekday() < 5 and s.date() == e.date() == cutoff.date()
            and s.hour * 60 + s.minute >= 570
            and cutoff.hour * 60 + cutoff.minute <= 960
            and s.minute % 5 == 0 and s.second == s.microsecond == 0
            and e - s == FIVE and e <= cutoff)


def replay(bars, config=RegimeConfig(), *, manual_credit=None, technical_postclose=None):
    """Start with sufficient prior RTH warmup, sorted by bar start.

    Duplicate or out-of-order bars raise instead of silently updating state;
    unconfirmed bars yield WAIT and do not mutate state. Gap/invalid OHLC
    invalidates indicator history until a subsequent, complete session is
    replayed and warmed up. Missing first bar or opening IV invalidates that
    session; no backfill from later IV. Inputs must be obtained lawfully.
    """
    snapshots, history, returns = [], [], []
    state = RegimeState()
    session = None
    open_price = opening_iv = high = low = None
    sum_volume = pv = sp = 0.0
    count = 0
    session_bars = []
    previous_start = None
    technical_postclose = technical_postclose or {}
    gap = False
    for b in bars:
        if not _aware(b.start) or not _aware(b.end):
            raise ValueError("Timezone-aware bar timestamps required")
        if not b.confirmed:
            snapshots.append(RegimeSnapshot(b.end, reasons=("UNCONFIRMED",)))
            continue
        if previous_start is not None and b.start <= previous_start:
            raise ValueError("Duplicate or out-of-order confirmed bar")
        if not _session_bar(b):
            snapshots.append(RegimeSnapshot(b.end, reasons=("OUTSIDE_SESSION_OR_TIMEFRAME",)))
            state = RegimeState()
            continue
        start = b.start.astimezone(ET)
        day = start.date()
        new_session = day != session
        if new_session:
            if session is not None and history and history[-1].end != history[-1].session_close:
                history.clear()
                returns.clear()
            elif session is not None and history:
                # The shadow builder verifies the complete settled post-close
                # SPX pair. Technical studies alone consume it, after the prior
                # cash session and before the next cash open. Never change RV,
                # opening anchors, session extrema, confirmation or chart rows.
                history.extend(technical_postclose.get(session, ()))
            session = day
            state = RegimeState()
            gap = (start.hour, start.minute) != (9, 30)
            open_price = b.open if _valid_price_bar(b) and not gap else None
            opening_iv = b.vix1d if _fresh(b) and not gap else None
            high = low = None
            sum_volume = pv = sp = 0.0
            count = 0
            session_bars = []
        elif b.start - previous_start != FIVE or b.session_close != session_bars[0].session_close:
            gap = True
        previous_start = b.start
        session_bars.append(b)
        if not _valid_price_bar(b):
            gap = True
        if gap:
            history.clear()
            returns.clear()
            state = RegimeState()
            snapshots.append(RegimeSnapshot(b.end, reasons=("INCOMPLETE_BAR_HISTORY",)))
            continue
        if not new_session and history:
            returns.append(log(b.close / history[-1].close))
        history.append(b)
        high = b.high if high is None else max(high, b.high)
        low = b.low if low is None else min(low, b.low)
        typical = (b.high + b.low + b.close) / 3
        volume = b.volume or 0
        pv += typical * volume
        sum_volume += volume
        sp += typical
        count += 1
        mean = pv / sum_volume if sum_volume else sp / count
        rv = realized_volatility(returns, config.rv_len)
        atr_series, adx_series = atr_adx(history, config.atr_len, config.adx_len)
        atr, adx = atr_series[-1], adx_series[-1]
        recent_atr = [a for a in atr_series if a is not None][-20:]
        avg_atr = sum(recent_atr) / 20 if len(recent_atr) == 20 else None
        opening_em = open_price * opening_iv / 100 / sqrt(252) if positive(open_price) and positive(opening_iv) else None
        used = max(abs(high - open_price), abs(low - open_price)) / opening_em if positive(opening_em) else None
        minutes = max(0, int((b.session_close - b.end).total_seconds() // 60))
        remaining, put, call = strike_screen(b.close, b.vix1d, minutes, config)
        old = session_bars[-4] if len(session_bars) > 3 else None
        change = ((b.vix1d / old.vix1d - 1) * 100 if old and _fresh(old) and _fresh(b) else None)
        m = RegimeMetrics(rv, b.vix1d / rv if positive(rv) and positive(b.vix1d) else None,
                          b.vix1d / b.vix if positive(b.vix) and positive(b.vix1d) else None,
                          adx, atr, atr / avg_atr if positive(atr) and positive(avg_atr) else None,
                          mean, abs(b.close - mean) / atr if positive(atr) else None,
                          opening_em, used, remaining, put, call, change, minutes)
        points = score_factors(m) if _fresh(b) else None
        score = sum(points) if points is not None else None
        if score is None:
            m = replace(m, put_screen=None, call_screen=None, remaining_em=None)
        blocks = []
        if start.hour * 60 + start.minute < 590:
            blocks.append("OPENING_WAIT")
        if score is None:
            blocks.append("STALE_OR_INSUFFICIENT_DATA")
        risks = []
        if b.event_risk:
            risks.append("ECONOMIC_EVENT")
        if change is not None and change >= 10:
            risks.append("VIX1D_SPIKE")
        if adx is not None and adx >= 30 and m.atr_ratio is not None and m.atr_ratio > 1.15:
            risks.append("STRONG_TREND")
        if used is not None and used >= 1:
            risks.append("OPENING_EM_BREACH")
        if m.vix_ratio is not None and m.vix_ratio >= 1.1:
            risks.append("VOLATILITY_STRESS")
        state = transition(state, score, bool(blocks), bool(risks), config)
        regime = ("WAIT / NO DATA" if blocks else "UNFAVORABLE" if risks else
                  "FAVORABLE" if state.favorable else "CAUTION" if score >= config.caution_score else "UNFAVORABLE")
        reasons = blocks + risks
        if minutes <= config.late_minutes:
            reasons.append("LATE_DAY_GAMMA")
        credit_ok = positive(manual_credit) and manual_credit >= config.min_credit
        if not credit_ok:
            reasons.append("CREDIT_NOT_VERIFIED_OR_BELOW_MINIMUM")
        screen = "PASS*" if regime == "FAVORABLE" and minutes > config.late_minutes and credit_ok else "WAIT"
        snapshots.append(RegimeSnapshot(b.end, m, points, score, regime, state, tuple(reasons), screen))
    return snapshots
