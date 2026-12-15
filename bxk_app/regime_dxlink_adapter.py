"""Read-only candle event normalization for the shadow engine.

No SDK session creation, subscription, credentials, order APIs, or network
access. The caller must certify the exact event-symbol mapping and completed
history delivery; raw streaming updates are not completed snapshots.
"""
from datetime import datetime, timezone
from math import isnan

from bxk_app.regime_shadow_service import Candle, CandleBatch, REQUIRED, utc


def normalize_settled_candles(events, *, event_symbols, captured_at,
                              authorized=False, history_complete=False):
    """Convert certified, settled DXLink Candle objects into a batch.

    event_symbols maps provider event_symbol strings to canonical symbols.
    Only the configured three exact symbols are admitted. Never guess ticker
    aliases. Provider snapshot transactions/revisions must be resolved before
    calling this function; nonzero event_flags fail closed.
    """
    captured = utc(captured_at)
    if not authorized or not history_complete:
        return CandleBatch((), "DXLINK", captured, False, bool(authorized))
    if (len(event_symbols) != len(REQUIRED)
            or set(event_symbols.values()) != set(REQUIRED)
            or any(not isinstance(k, str) or not k.strip() for k in event_symbols)):
        raise ValueError("Explicit one-to-one provider symbol mapping required")
    candles = []
    for event in events:
        sym = getattr(event, "event_symbol", None)
        if sym not in event_symbols:
            raise ValueError("Unexpected provider candle symbol")
        if getattr(event, "event_flags", None) != 0:
            raise ValueError("Unresolved provider event flags")
        epoch_ms = getattr(event, "time", None)
        if type(epoch_ms) is not int or epoch_ms <= 0:
            raise ValueError("Invalid provider millisecond timestamp")
        stamp = datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc)
        if stamp > captured:
            raise ValueError("Future provider candle")
        volume = getattr(event, "volume", None)
        # Index data can omit volume; NaN is a missing-data sentinel.
        if volume is not None:
            volume = float(volume)
            if isnan(volume):
                volume = None
        candles.append(Candle(event_symbols[sym], stamp,
                              float(event.open), float(event.high),
                              float(event.low), float(event.close), volume))
    return CandleBatch(tuple(candles), "DXLINK", captured, True, True)
