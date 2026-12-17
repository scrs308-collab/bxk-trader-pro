"""Bounded, read-only DXLink Candle snapshot acquisition.

No session construction, credentials, orders, or production integration.
An authorized caller injects a fresh dedicated DXLinkStreamer context
factory and verifies its exact subscription and returned event symbols.
"""
import asyncio
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from bxk_app.regime_dxlink_adapter import normalize_settled_candles
from bxk_app.regime_shadow_service import (REQUIRED, FIVE, SessionWindow,
                                           build_shadow_snapshot, postclose_starts, unavailable, utc)

# IndexedEvent bit positions from dxFeed documentation.
TX_PENDING = 0x01
REMOVE_EVENT = 0x02
SNAPSHOT_BEGIN = 0x04
SNAPSHOT_END = 0x08
SNAPSHOT_SNIP = 0x10
SUPPORTED = TX_PENDING | REMOVE_EVENT | SNAPSHOT_BEGIN | SNAPSHOT_END | SNAPSHOT_SNIP


class CaptureRejected(ValueError):
    """Stable non-sensitive rejection code, never raw provider messages."""


@dataclass(frozen=True)
class CandleSymbol:
    canonical: str
    subscription: str
    event_symbol: str

    def __post_init__(self):
        if (self.canonical not in REQUIRED
                or not isinstance(self.subscription, str) or not self.subscription.strip()
                or not isinstance(self.event_symbol, str) or not self.event_symbol.strip()):
            raise ValueError("Explicit verified symbol mapping required")


@dataclass
class _Series:
    started: bool = False
    ended: bool = False
    pending: bool = False
    events: dict = field(default_factory=dict)


class CandleSnapshotAssembler:
    """Resolve complete per-symbol snapshots by unique provider index.

    The initial snapshot begins at SNAPSHOT_BEGIN, ends at SNAPSHOT_END,
    and remains unavailable while TX_PENDING is set. SNIP is never a
    complete historical range. A new BEGIN discards the old generation.
    Removals (including synthetic boundary markers) delete by index
    without normalizing marker price/volume fields. Unknown flag bits or
    events preceding BEGIN fail closed. Data is never returned mid-transaction.
    """
    def __init__(self, symbols, *, max_events=12000, postclose=False):
        self.symbols = tuple(symbols)
        if (len(self.symbols) != len(REQUIRED)
                or {s.canonical for s in self.symbols} != set(REQUIRED)
                or len({s.subscription for s in self.symbols}) != len(REQUIRED)
                or len({s.event_symbol for s in self.symbols}) != len(REQUIRED)):
            raise ValueError("One-to-one verified symbol mapping required")
        if not isinstance(max_events, int) or not 1 <= max_events <= 12000:
            raise ValueError("Invalid event bound")
        self.max_events = max_events
        self.event_count = 0
        self.series = {s.event_symbol: _Series() for s in self.symbols}
        self.technical_symbol = None
        if postclose:
            spx = next(s for s in self.symbols if s.canonical == "SPX")
            # Same verified base subscription; only remove the reviewed RTH
            # attribute. Never guess a symbol or change the cash subscriptions.
            if ("{" in spx.subscription or "}" in spx.subscription
                    or spx.event_symbol != spx.subscription + "{=5m,tho=true}"):
                raise ValueError("POSTCLOSE_SYMBOL_MAPPING_UNVERIFIED")
            self.technical_symbol = spx.subscription + "{=5m}"
            self.series[self.technical_symbol] = _Series()
        self.failed = False

    @property
    def ready(self):
        return not self.failed and all(s.started and s.ended and not s.pending
                                       for s in self.series.values())

    def accept(self, event):
        if self.failed:
            raise CaptureRejected("SNAPSHOT_ALREADY_REJECTED")
        try:
            self._accept(event)
        except CaptureRejected:
            self.failed = True
            raise

    def _accept(self, event):
        self.event_count += 1
        if self.event_count > self.max_events:
            raise CaptureRejected("EVENT_LIMIT_EXCEEDED")
        symbol = getattr(event, "event_symbol", None)
        if not isinstance(symbol, str) or symbol not in self.series:
            raise CaptureRejected("UNEXPECTED_CANDLE_SYMBOL")
        flags = getattr(event, "event_flags", None)
        index = getattr(event, "index", None)
        if type(flags) is not int or flags < 0 or flags & ~SUPPORTED:
            raise CaptureRejected("UNSUPPORTED_EVENT_FLAGS")
        if flags & SNAPSHOT_SNIP:
            raise CaptureRejected("PROVIDER_SNAPSHOT_TRUNCATED")
        if type(index) is not int or index < 0:
            raise CaptureRejected("INVALID_EVENT_INDEX")
        state = self.series[symbol]
        if flags & SNAPSHOT_BEGIN:
            state = self.series[symbol] = _Series(started=True)
        if not state.started:
            raise CaptureRejected("SNAPSHOT_BEGIN_MISSING")
        if flags & SNAPSHOT_END:
            state.ended = True
        state.pending = bool(flags & TX_PENDING)
        if flags & REMOVE_EVENT:
            state.events.pop(index, None)
            return
        stamp = getattr(event, "time", None)
        if type(stamp) is not int or stamp <= 0:
            raise CaptureRejected("INVALID_CANDLE_TIMESTAMP")
        # Keep immutable scalar copy rather than a reference to a mutable SDK event.
        state.events[index] = SimpleNamespace(
            event_symbol=symbol, event_flags=0, time=stamp,
            open=getattr(event, "open", None), high=getattr(event, "high", None),
            low=getattr(event, "low", None), close=getattr(event, "close", None),
            volume=getattr(event, "volume", None))

    def finish(self, capture_started_at, *, eligible_starts, technical_starts=()):
        if not self.ready:
            raise CaptureRejected("PROVIDER_SNAPSHOT_INCOMPLETE")
        start_ms = {int(utc(t).timestamp() * 1000) for t in eligible_starts}
        events = [event for symbol, series in self.series.items() for event in series.events.values()
                  if symbol != self.technical_symbol and event.time in start_ms]
        batch = normalize_settled_candles(
            events, event_symbols={s.event_symbol: s.canonical for s in self.symbols},
            captured_at=capture_started_at, authorized=True, history_complete=True)
        if self.technical_symbol is None:
            return batch
        tech_ms = {int(utc(t).timestamp()*1000) for t in technical_starts}
        tech_events = [e for e in self.series[self.technical_symbol].events.values()
                       if e.time in tech_ms]
        # Keep the separate verified RTH OHLC untouched. Only the approved
        # post-close samples can enter this secondary, technical-only batch.
        tech_mapping = {s.event_symbol:s.canonical for s in self.symbols if s.canonical != "SPX"}
        tech_mapping[self.technical_symbol] = "SPX"
        tech = normalize_settled_candles(tech_events,event_symbols=tech_mapping,
                    captured_at=capture_started_at,authorized=True,history_complete=True)
        return replace(batch,technical_candles=tech.candles)


def eligible_bar_starts(sessions, captured_at, *, close_delay_seconds=10):
    """Freeze eligibility at acquisition start, not at stream completion."""
    cutoff = utc(captured_at) - timedelta(seconds=close_delay_seconds)
    res = []
    for w in sessions:
        t = utc(w.start)
        until = min(utc(w.end), cutoff)
        while t + FIVE <= until:
            res.append(t)
            t += FIVE
    return tuple(res)


async def capture_shadow_snapshot(*, streamer_factory, candle_event_type, symbols,
                                  sessions, permission_check, calendar_verified=False,
                                  event_dates=frozenset(), timeout_seconds=20,
                                  max_events=12000, postclose=False, final_capture=False, clock=lambda: datetime.now(timezone.utc)):
    """Acquire one independent history snapshot and build observation-only JSON.

    permission_check is an async callback for the separately verified owner's
    data entitlement/redisplay permission. It runs before and after the
    acquisition. A verified exchange-calendar session list (including prior
    warmup) is an explicit precondition. This function never opens a market
    data connection when permission, calendar, or active session is missing.

    The supplied context must be new and dedicated to this capture. Do not
    use a shared quote/option streamer. The deadline includes permission
    checks, subscription and awaited context cleanup. It relies on cooperative
    SDK cancellation; the caller must supervise workers and limit concurrency.
    """
    started = utc(clock())
    if calendar_verified is not True:
        return unavailable("NO_VERIFIED_SESSION_CALENDAR", started)
    windows = tuple(sorted(sessions, key=lambda w: utc(w.start)))
    if (not 3 <= len(windows) <= 10
            or not all(isinstance(w, SessionWindow) for w in windows)
            or any(utc(prev.end) >= utc(cur.start) for prev, cur in zip(windows, windows[1:]))):
        return unavailable("INSUFFICIENT_OR_INVALID_SESSION_HISTORY", started)
    active = next((w for w in windows if utc(w.start) <= started < utc(w.end)), None)
    if final_capture:
        active=windows[-1]
        end=utc(active.end)
        if not end+timedelta(seconds=10)<=started<end+timedelta(minutes=2):
            return unavailable("FINAL_CAPTURE_WINDOW_CLOSED",started)
    elif active is None:
        return unavailable("MARKET_CLOSED", started)
    if any(utc(w.start) > started for w in windows):
        return unavailable("FUTURE_SESSION_WINDOW", started)
    starts = eligible_bar_starts(windows, started)
    if not any(t >= utc(active.start) for t in starts):
        return unavailable("NO_CONFIRMED_CURRENT_SESSION_BAR", started)
    if not 0 < timeout_seconds <= 30:
        raise ValueError("Invalid capture timeout")
    try:
        try:
            technical_starts=postclose_starts(windows[:-1] if final_capture else windows,started-timedelta(seconds=10)) if postclose else ()
            assembler = CandleSnapshotAssembler(symbols, max_events=max_events,postclose=postclose)
        except ValueError as exc:
            return unavailable(str(exc) if str(exc).startswith("POSTCLOSE_") else "CANDLE_MAPPING_INVALID",started)
        async with asyncio.timeout(timeout_seconds):
            if await permission_check() is not True:
                return unavailable("DATA_ENTITLEMENT_UNVERIFIED", utc(clock()))
            async with streamer_factory() as streamer:
                await streamer.subscribe_candle(
                    [s.subscription for s in assembler.symbols], "5m",
                    start_time=utc(windows[0].start), extended_trading_hours=False)
                if postclose:
                    spx=next(s for s in assembler.symbols if s.canonical=="SPX")
                    await streamer.subscribe_candle([spx.subscription], "5m",
                        start_time=technical_starts[0],extended_trading_hours=True)
                while not assembler.ready:
                    assembler.accept(await streamer.get_event(candle_event_type))
                batch = assembler.finish(started, eligible_starts=starts,technical_starts=technical_starts)
            if await permission_check() is not True:
                return unavailable("DATA_ENTITLEMENT_UNVERIFIED", utc(clock()))
        return build_shadow_snapshot(batch, windows, as_of=utc(clock()),
                                     event_dates=event_dates,final_capture=final_capture)
    except TimeoutError:
        return unavailable("CANDLE_CAPTURE_TIMEOUT", utc(clock()))
    except CaptureRejected as exc:
        return unavailable(str(exc), utc(clock()))
    except Exception:
        return unavailable("CANDLE_CAPTURE_FAILED", utc(clock()))

