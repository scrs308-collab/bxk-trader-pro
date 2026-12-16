"""Offline-only Closing Pressure preflight. No provider or order integration.

Caller supplies a verified cash-session schedule, exact configured ES contract,
and append-only finalized observations. Do not sort, deduplicate, backfill or
substitute the provider's event time for locally observed receipt time.
"""
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from math import isfinite
from re import fullmatch
from typing import Sequence
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
MINUTE = timedelta(minutes=1)
FINAL_BAR_GRACE = timedelta(seconds=5)


@dataclass(frozen=True)
class Bar:
    symbol: str
    ends_at: datetime
    received_at: datetime
    high: float
    low: float
    close: float
    volume: float | None = None
    revised: bool = False


@dataclass(frozen=True)
class Decision:
    direction: str
    reason: str | None = None
    es_volume: float | None = None


def _aware(value):
    return isinstance(value, datetime) and value.utcoffset() is not None


def evaluate(*, now: datetime, session_open: datetime, session_close: datetime,
             es_contract: str, spx: Sequence[Bar], es: Sequence[Bar]) -> Decision:
    """Only evaluate during [15:55:00, 15:55:05] ET for a full cash session."""
    def no(reason):
        return Decision("unavailable", reason)

    if not all(map(_aware, (now, session_open, session_close))):
        return no("timestamp_not_aware")
    opening, closing = (value.astimezone(EASTERN) for value in (session_open, session_close))
    day = closing.date()
    if (opening.date() != day or opening.time() != time(9, 30)
            or closing.time() != time(16) or day.weekday() >= 5):
        return no("not_full_regular_session")
    decision = datetime.combine(day, time(15, 55), EASTERN)
    if not decision <= now <= decision + FINAL_BAR_GRACE:
        return no("outside_decision_window")
    if not isinstance(es_contract, str) or not fullmatch(r"ES[HMUZ][0-9]{1,4}", es_contract):
        return no("exact_es_contract_required")
    expected = [decision - (14 - index) * MINUTE for index in range(15)]
    for symbol, bars in (("SPX", spx), (es_contract, es)):
        if len(bars) != 15:
            return no("incomplete_or_duplicate_window")
        previous_receipt = None
        for bar, ending in zip(bars, expected):
            if bar.symbol != symbol:
                return no("symbol_or_contract_mismatch")
            if not _aware(bar.ends_at) or bar.ends_at != ending:
                return no("invalid_event_sequence")
            if bar.revised or not _aware(bar.received_at) or not (
                ending <= bar.received_at <= min(now, ending + FINAL_BAR_GRACE)
            ) or (previous_receipt is not None and bar.received_at < previous_receipt):
                return no("late_future_out_of_order_or_revised")
            previous_receipt = bar.received_at
            if not all(isinstance(x, (int, float)) and isfinite(x) and x > 0
                       for x in (bar.low, bar.high, bar.close)) or not bar.low <= bar.close <= bar.high:
                return no("invalid_price")
    direction = "neutral"
    if spx[-1].close > max(bar.high for bar in spx[:10]) and es[-1].close > es[9].close:
        direction = "up"
    elif spx[-1].close < min(bar.low for bar in spx[:10]) and es[-1].close < es[9].close:
        direction = "down"
    volumes = [bar.volume for bar in es[-5:]]
    volume = sum(volumes) if all(isinstance(v, (int, float)) and isfinite(v) and v >= 0 for v in volumes) else None
    return Decision(direction, es_volume=volume)
