"""Separately authorized, read-only market feed for the dedicated preview.

No trading Session, account endpoints, order methods, production credentials,
or HTTP refresh route. Never enable until the owner has verified the dedicated
read-only grant, entitlement, exact quote URL/symbols and cash-session review.
"""
import asyncio
import json
from datetime import datetime, timezone
from urllib.parse import urlsplit

from bxk_app.regime_cash_calendar import CALENDAR_VERSION, CalendarReview
from bxk_app.regime_dxlink_capture import CandleSymbol
from bxk_app.regime_preview_boundary import hosted_boundary
from bxk_app.regime_shadow_http import owner_uuid
from bxk_app.regime_shadow_service import REQUIRED, unavailable, utc

BASE = "https://api.tastyworks.com"
USER_AGENT = "BXK-Regime-Preview/2.0"


def _stamp(value):
    return utc(datetime.fromisoformat(value.replace("Z", "+00:00")))


def _safe_quote_url(value):
    try:
        p = urlsplit(value)
        return (p.scheme == "wss" and p.hostname and p.netloc == p.hostname
                and p.path == "/realtime" and not p.query and not p.fragment)
    except (ValueError, TypeError):
        return False


class QuoteOnlySession:
    """Minimal SDK DXLink session interface. No general REST session.

    Exact OAuth request scope is read, independently verified dedicated grant.
    Even if its provider token were unexpectedly broader, this interface can
    only exchange tokens and GET api-quote-tokens. No credentials logged.
    """
    client_kwargs = {"follow_redirects": False, "trust_env": False}

    def __init__(self, *, secret, refresh, quote_url, client_factory=None):
        if not secret or not refresh or not _safe_quote_url(quote_url):
            raise ValueError("Dedicated quote configuration incomplete")
        self._secret, self._refresh, self._quote_url = secret, refresh, quote_url
        if client_factory is None:
            from httpx2 import AsyncClient
            client_factory = AsyncClient
        self._client_factory = client_factory

    async def _get(self, path):
        if path != "/api-quote-tokens":
            raise PermissionError("Quote-only path required")
        async with self._client_factory(timeout=8, follow_redirects=False,
                                        trust_env=False, headers={"User-Agent": USER_AGENT}) as client:
            token = await client.post(BASE + "/oauth/token", json={
                "grant_type": "refresh_token", "refresh_token": self._refresh,
                "client_secret": self._secret, "scope": "read"})
            token.raise_for_status()
            data = token.json()
            if (data.get("token_type", "").lower() != "bearer" or
                    not isinstance(data.get("access_token"), str) or
                    not data["access_token"] or
                    ("scope" in data and data["scope"] != "read")):
                raise PermissionError("Read-only token not verified")
            response = await client.get(BASE + path,
                        headers={"Authorization": "Bearer " + data["access_token"]})
            response.raise_for_status()
            quote = response.json().get("data", {})
            if (quote.get("level") != "api" or
                    quote.get("dxlink-url") != self._quote_url or
                    not isinstance(quote.get("token"), str) or not quote["token"]):
                raise PermissionError("Expected realtime quote entitlement not verified")
            return {"dxlink-url": self._quote_url, "token": quote["token"]}


def build_feed_runner(env, database_url, *, clock=lambda: datetime.now(timezone.utc),
                      client_factory=None, streamer_type=None, candle_type=None):
    """No calls at construction; default disabled, fail unavailable on bad settings.

    Review expires at ET midnight or 12h. Data acquisition is never initiated
    from an HTTP request. A single process runs one bounded capture every
    explicitly reviewed period during a verified cash session.
    """
    if env.get("BXK_REGIME_FEED_ENABLED") != "true":
        return None
    if not hosted_boundary(env, database_url) or env.get("BXK_LIVE_TRADING_ENABLED") != "false":
        raise ValueError("Dedicated staging feed boundary required")
    if env.get("BXK_REGIME_FEED_READ_GRANT_VERIFIED") != "true" or env.get("BXK_REGIME_FEED_ENTITLEMENT_VERIFIED") != "true":
        raise ValueError("Read grant and owner entitlement review required")
    owner = owner_uuid(env.get("BXK_REGIME_SHADOW_OWNER_UUID"))
    if owner is None:
        raise ValueError("Owner scope required")
    review = CalendarReview(CALENDAR_VERSION, _stamp(env["BXK_REGIME_FEED_REVIEWED_AT"]), True)
    period = int(env["BXK_REGIME_FEED_PERIOD_SECONDS"])
    if not 30 <= period <= 60:
        raise ValueError("Explicit reviewed refresh interval required")
    raw = json.loads(env["BXK_REGIME_FEED_SYMBOLS_JSON"])
    if not isinstance(raw, list) or len(raw) != len(REQUIRED):
        raise ValueError("Three reviewed candle symbols required")
    symbols = tuple(CandleSymbol(**item) for item in raw)
    if ({s.canonical for s in symbols} != set(REQUIRED)
            or len({s.subscription for s in symbols}) != len(REQUIRED)
            or len({s.event_symbol for s in symbols}) != len(REQUIRED)):
        raise ValueError("Verified one-to-one symbol mapping required")
    session = QuoteOnlySession(secret=env.get("BXK_REGIME_FEED_CLIENT_SECRET"),
        refresh=env.get("BXK_REGIME_FEED_REFRESH_TOKEN"),
        quote_url=env.get("BXK_REGIME_FEED_QUOTE_URL"), client_factory=client_factory)
    if streamer_type is None:
        from tastytrade import DXLinkStreamer
        streamer_type = DXLinkStreamer
    if candle_type is None:
        from tastytrade.dxfeed import Candle
        candle_type = Candle

    async def run(runtime):
        if runtime.cache.owner_user_id != owner:
            raise PermissionError("Feed owner mismatch")

        async def permitted():
            return review.valid(clock())

        while True:
            started = asyncio.get_running_loop().time()
            await runtime.refresh_once(review=review, permission_check=permitted,
                streamer_factory=lambda: streamer_type(session), candle_event_type=candle_type,
                symbols=symbols)
            elapsed = asyncio.get_running_loop().time()-started
            await asyncio.sleep(max(1, period-elapsed))
    return run
