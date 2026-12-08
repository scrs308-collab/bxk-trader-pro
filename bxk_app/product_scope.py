"""Product boundary for listed-option research and the SPX order adapter."""

import re
from datetime import date


# Tastytrade uses the equity/index option-chains endpoint for this ticker.
# Do not pass futures-style symbols, currency pairs, or path syntax to it.
_LISTED_TICKER = re.compile(r"[A-Z][A-Z0-9]{0,14}(?:[.-][A-Z0-9]{1,5})?")
_SPX_OPTION = re.compile(r"(?:SPX {3}|SPXW {2})([0-9]{6})[CP]([0-9]{8})")
_OPTION_TYPES = {"equity option", "index option"}
_CHAIN_TYPES = _OPTION_TYPES | {"equity", "index", "etf"}
_SCOPE_MESSAGE = "BXK supports listed securities options only. This product is not supported."


def listed_underlying_symbol(symbol: str) -> str:
    if not isinstance(symbol, str):
        raise ValueError(_SCOPE_MESSAGE)
    value = symbol.strip().upper().removeprefix("$")
    if not _LISTED_TICKER.fullmatch(value):
        raise ValueError(_SCOPE_MESSAGE)
    return value


def spx_order_leg_symbol(leg: dict) -> str:
    """Accept only OCC-listed SPX/SPXW legs on the existing SPX order path."""
    if not isinstance(leg, dict):
        raise ValueError(_SCOPE_MESSAGE)
    _require_types(leg, _OPTION_TYPES)
    value = leg.get("symbol")
    value = value.strip() if isinstance(value, str) else ""
    match = _SPX_OPTION.fullmatch(value)
    if not match:
        raise ValueError("Only listed SPX/SPXW option contracts are supported for orders.")
    expiry, strike = match.groups()
    try:
        date(2000 + int(expiry[:2]), int(expiry[2:4]), int(expiry[4:]))
    except ValueError:
        raise ValueError("Option contract has an invalid expiration date.") from None
    if int(strike) == 0:
        raise ValueError("Option contract has an invalid strike.")
    return value


def _require_types(record: dict, allowed: set[str]) -> None:
    # Type metadata is optional in the nested equity-option chain response,
    # but never reinterpret an explicit non-securities type as an equity option.
    for key in ("instrument-type", "instrument_type", "instrumentType",
                "underlying-instrument-type", "underlying_instrument_type", "underlyingInstrumentType"):
        if record.get(key) is not None:
            value = str(record[key]).strip().lower().replace("_", " ").replace("-", " ")
            if " ".join(value.split()) not in allowed:
                raise ValueError(_SCOPE_MESSAGE)


def validate_listed_chain(data: dict) -> dict:
    """Reject explicit out-of-scope products in the broker's listed-option feed."""
    if not isinstance(data, dict):
        raise ValueError("Invalid listed option chain.")
    _require_types(data, _CHAIN_TYPES)
    for item in data.get("items") or []:
        _require_types(item, _CHAIN_TYPES)
        for field in ("root-symbol", "underlying-symbol"):
            if item.get(field):
                listed_underlying_symbol(item[field])
        for expiration in item.get("expirations") or []:
            _require_types(expiration, _CHAIN_TYPES)
            for strike in expiration.get("strikes") or []:
                _require_types(strike, _CHAIN_TYPES)
                for field in ("call", "put", "call-streamer-symbol", "put-streamer-symbol"):
                    value = strike.get(field)
                    if isinstance(value, str) and "/" in value:
                        raise ValueError(_SCOPE_MESSAGE)
    return data
