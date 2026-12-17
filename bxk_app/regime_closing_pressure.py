"""Owner-only closing-pressure experiment; independent of regime scoring."""
import asyncio
import math
import re
from datetime import timedelta
from types import SimpleNamespace

from bxk_app.regime_dxlink_capture import CandleSnapshotAssembler, _Series
from bxk_app.regime_engine import ET
from bxk_app.regime_shadow_service import utc


class ClosingAssembler(CandleSnapshotAssembler):
    """Reuse the vetted indexed-event transaction handling, not the 5m normalizer."""
    def __init__(self, spx, es):
        self.series = {spx: _Series(), es: _Series()}
        if len(self.series) != 2:
            raise ValueError("Distinct candle mappings required")
        self.event_count = 0
        self.max_events = 2000
        self.failed = False
        # dxFeed normalizes unit aggregation "1m" to "m". Accept precisely
        # these equivalent spellings, keeping the base and session identical.
        self.aliases = {s.replace("{=1m", "{=m"):s for s in self.series}

    def _accept(self, event):
        symbol = getattr(event, "event_symbol", None)
        if isinstance(symbol, str) and symbol in self.aliases:
            event = SimpleNamespace(**{k:getattr(event,k,None) for k in
                ("event_flags","index","time","open","high","low","close","volume")},
                event_symbol=self.aliases[symbol])
        super()._accept(event)


def select_es(items, now, end):
    if not isinstance(items, list):
        raise ValueError("Missing futures metadata")
    matches = [x for x in items if isinstance(x, dict)
               and x.get("product-code") == "ES" and x.get("active") is True
               and x.get("active-month") is True and x.get("exchange") == "CME"]
    if len(matches) != 1:
        raise ValueError("Active ES contract ambiguous")
    row = matches[0]
    symbol = row.get("streamer-symbol")
    from datetime import datetime
    if (not isinstance(symbol, str) or not re.fullmatch(r"/ES[HMUZ][0-9]{2}:XCME", symbol)
            or row.get("streamer-exchange-code") != "XCME"
            or utc(datetime.fromisoformat(row["stops-trading-at"].replace("Z", "+00:00"))) <= end):
        raise ValueError("Active ES streamer mapping unavailable")
    return symbol


def decide(series, spx, es, start):
    """Only 15 complete aligned minute bars, ending at 15:55 ET."""
    required = [int((start + timedelta(minutes=i)).timestamp()*1000) for i in range(15)]
    def rows(symbol):
        result = {}
        for e in series[symbol].events.values():
            if e.time not in required:
                continue
            if e.time in result:
                raise ValueError("Duplicate minute")
            prices = tuple(float(getattr(e, k)) for k in ("open", "high", "low", "close"))
            o,h,l,c = prices
            if not all(math.isfinite(p) and p > 0 for p in prices) or not l <= min(o,c) <= max(o,c) <= h:
                raise ValueError("Invalid candle")
            result[e.time] = (h,l,c,e.volume)
        if set(result) != set(required):
            raise ValueError("Missing aligned minute")
        return [result[t] for t in required]
    s,e = rows(spx),rows(es)
    move = e[14][2] - e[9][2]
    high,low = max(x[0] for x in s[:10]),min(x[1] for x in s[:10])
    close = s[14][2]
    direction = ("Upward pressure" if close > high and move > 0 else
                 "Downward pressure" if close < low and move < 0 else "No signal")
    try:
        volumes = [float(x[3]) for x in e[10:]]
        vol = sum(volumes) if all(math.isfinite(v) and v >= 0 for v in volumes) else None
        if vol is not None and not math.isfinite(vol):
            vol = None
    except (ValueError, TypeError, OverflowError):
        vol = None
    return dict(direction=direction, es_move=move, setup_high=high, setup_low=low,
                spx_close=close, es_volume=vol)


def decision_time(window):
    local = utc(window.end).astimezone(ET)
    if (local.hour, local.minute, local.second) != (16,0,0):
        return None
    return utc(window.end)-timedelta(minutes=5)


async def capture_closing(*, window, clock, spx_mapping, resolve_es, permitted,
                          streamer_factory, candle_type, preflight=False):
    cutoff = decision_time(window)
    now = utc(clock())
    if cutoff is None:
        return None
    if preflight:
        # Verify the same symbols and settled one-minute data before the
        # actual decision window, without publishing any early direction.
        if not utc(window.start)+timedelta(minutes=15,seconds=10) <= now < cutoff-timedelta(minutes=15):
            return None
        cutoff = (now-timedelta(seconds=10)).replace(second=0,microsecond=0)
    elif not cutoff+timedelta(seconds=10) <= now < cutoff+timedelta(minutes=2):
        return None
    if (spx_mapping.event_symbol != spx_mapping.subscription+"{=5m,tho=true}"
            or any(c in spx_mapping.subscription for c in "{}")):
        raise ValueError("SPX mapping unverified")
    start = cutoff-timedelta(minutes=15)
    async with asyncio.timeout(25):
        if await permitted() is not True:
            raise PermissionError("Calendar review required")
        contract = await resolve_es(now, utc(window.end))
        spx = spx_mapping.subscription+"{=1m,tho=true}"
        # Futures session is extended; only the approved cash-window minutes are used.
        es = contract+"{=1m}"
        assembler = ClosingAssembler(spx, es)
        async with streamer_factory() as stream:
            await stream.subscribe_candle([spx_mapping.subscription], "1m",
                                          start_time=start, extended_trading_hours=False)
            await stream.subscribe_candle([contract], "1m", start_time=start,
                                          extended_trading_hours=True)
            while not assembler.ready:
                assembler.accept(await stream.get_event(candle_type))
            result = decide(assembler.series, spx, es, start)
        if await permitted() is not True or utc(clock()) >= cutoff+timedelta(minutes=2):
            raise PermissionError("Capture no longer current")
    if preflight:
        return {"status":"verified", "volume_available":result["es_volume"] is not None}
    return dict(result, contract=contract, status="observed",
                session=cutoff.astimezone(ET).date().isoformat(),
                captured_at=utc(clock()).isoformat(), decision_at=cutoff.isoformat())
