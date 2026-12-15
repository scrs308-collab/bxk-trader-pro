"""Separately authorized, read-only market feed for the dedicated preview.

No trading Session, account endpoints, order methods, production credentials,
or HTTP refresh route. Never enable until the owner has verified the dedicated
read-only grant, entitlement, exact quote URL/symbols and cash-session review.
"""
import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from bxk_app.regime_cash_calendar import CALENDAR_VERSION, CalendarReview, scheduled_window
from bxk_app.regime_dxlink_capture import CandleSymbol
from bxk_app.regime_engine import ET
from bxk_app.regime_preview_boundary import hosted_boundary
from bxk_app.regime_shadow_http import owner_uuid
from bxk_app.regime_shadow_service import REQUIRED, unavailable, utc

BASE = "https://api.tastyworks.com"
USER_AGENT = "BXK-Regime-Preview/2.0"
REVIEWED_QUOTE_URL = "wss://tasty-openapi-dxlink-md-ws.dxfeed.com/realtime"


def _stamp(value):
    return utc(datetime.fromisoformat(value.replace("Z", "+00:00")))


def _safe_quote_url(value):
    try:
        p = urlsplit(value)
        return (p.scheme == "wss" and p.hostname and p.netloc == p.hostname
                and re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", p.hostname)
                and value == "wss://" + p.hostname + "/realtime"
                and p.path == "/realtime" and not p.query and not p.fragment)
    except (ValueError, TypeError):
        return False


async def _request_quote(*, secret, refresh, client_factory=None):
    """Two fixed REST calls. Never return or log the OAuth access token."""
    if not secret or not refresh:
        raise ValueError("Dedicated quote configuration incomplete")
    if client_factory is None:
        from httpx2 import AsyncClient
        client_factory = AsyncClient
    async with client_factory(timeout=8, follow_redirects=False,
                              trust_env=False, headers={"User-Agent": USER_AGENT}) as client:
        token = await client.post(BASE + "/oauth/token", json={
            "grant_type": "refresh_token", "refresh_token": refresh,
            "client_secret": secret, "scope": "read"})
        token.raise_for_status()
        data = token.json()
        if (not isinstance(data, dict) or
                str(data.get("token_type", "")).lower() != "bearer" or
                not isinstance(data.get("access_token"), str) or
                not data["access_token"] or
                ("scope" in data and data["scope"] != "read")):
            raise PermissionError("Read-only token not verified")
        response = await client.get(BASE + "/api-quote-tokens",
                    headers={"Authorization": "Bearer " + data["access_token"]})
        response.raise_for_status()
        quote = response.json().get("data", {})
        if (not isinstance(quote, dict) or quote.get("level") != "api" or
                not _safe_quote_url(quote.get("dxlink-url")) or
                not isinstance(quote.get("token"), str) or not quote["token"]):
            raise PermissionError("Expected realtime quote entitlement not verified")
        return quote, "echoed_read" if "scope" in data else "not_echoed"


class QuoteOnlySession:
    """Minimal SDK interface; fixed REST paths and independently reviewed URL."""
    client_kwargs = {"follow_redirects": False, "trust_env": False}

    def __init__(self, *, secret, refresh, quote_url, client_factory=None):
        if not secret or not refresh or not _safe_quote_url(quote_url):
            raise ValueError("Dedicated quote configuration incomplete")
        self._secret, self._refresh, self._quote_url = secret, refresh, quote_url
        self._client_factory = client_factory

    async def _get(self, path):
        if path != "/api-quote-tokens":
            raise PermissionError("Quote-only path required")
        quote, _ = await _request_quote(secret=self._secret, refresh=self._refresh,
                                         client_factory=self._client_factory)
        if quote["dxlink-url"] != self._quote_url:
            raise PermissionError("Expected realtime quote endpoint not verified")
        return {"dxlink-url": self._quote_url, "token": quote["token"]}


class TemporaryQuoteSession:
    """Staging trial: a preissued market-data token only; no OAuth/REST calls."""
    client_kwargs = {"follow_redirects": False, "trust_env": False}

    def __init__(self, *, token, quote_url, issued_at, expires_at, clock):
        self._clock = clock
        self._issued, self._expires = utc(issued_at), utc(expires_at)
        if (quote_url != REVIEWED_QUOTE_URL or not isinstance(token, str)
                or not 1 <= len(token) <= 16000
                or any(c.isspace() or not c.isascii() for c in token)
                or not timedelta(0) < self._expires-self._issued <= timedelta(hours=24)
                or not self.valid()):
            raise ValueError("Invalid or expired temporary quote configuration")
        self._quote_url, self._token = quote_url, token

    def valid(self):
        now = utc(self._clock())
        return self._issued <= now < self._expires-timedelta(seconds=60)

    async def _get(self, path):
        if path != "/api-quote-tokens" or not self.valid():
            raise PermissionError("Temporary quote token unavailable")
        return {"dxlink-url": self._quote_url, "token": self._token}


class RenewableQuoteSession:
    """Dedicated OAuth grant only; quote token cached in memory and renewed early.

    No account or order path, no persisted access or quote token. All failures
    invalidate the cache and propagate to the capture fail-closed boundary.
    """
    client_kwargs = {"follow_redirects": False, "trust_env": False}

    def __init__(self, *, secret, refresh, quote_url, clock, client_factory=None):
        if (not isinstance(secret, str) or not secret.strip()
                or not isinstance(refresh, str) or not refresh.strip()
                or quote_url != REVIEWED_QUOTE_URL):
            raise ValueError("Dedicated OAuth configuration incomplete")
        self._secret, self._refresh = secret, refresh
        self._quote_url, self._clock = quote_url, clock
        self._client_factory = client_factory
        self._token = None
        self._lock = asyncio.Lock()

    async def _get(self, path):
        if path != "/api-quote-tokens":
            raise PermissionError("Quote-only path required")
        async with self._lock:
            now = utc(self._clock())
            if self._token is not None and self._issued <= now < self._expires-timedelta(minutes=5):
                return {"dxlink-url": self._quote_url, "token": self._token}
            self._token = None
            quote, _ = await _request_quote(secret=self._secret, refresh=self._refresh,
                                            client_factory=self._client_factory)
            if quote["dxlink-url"] != self._quote_url:
                raise PermissionError("Expected realtime quote endpoint not verified")
            issued, expires = _stamp(quote["issued-at"]), _stamp(quote["expires-at"])
            if not timedelta(0) < expires-issued <= timedelta(hours=24):
                raise PermissionError("Unexpected quote lifetime")
            now = utc(self._clock())
            if not issued <= now < expires-timedelta(minutes=5):
                raise PermissionError("Quote token expired or future")
            token = quote["token"]
            if not 1 <= len(token) <= 16000 or any(c.isspace() or not c.isascii() for c in token):
                raise PermissionError("Malformed quote token")
            self._token, self._issued, self._expires = token, issued, expires
            return {"dxlink-url": self._quote_url, "token": self._token}



def build_feed_runner(env, database_url, *, clock=lambda: datetime.now(timezone.utc),
                      client_factory=None, streamer_type=None, candle_type=None):
    """No calls at construction; default disabled, fail unavailable on bad settings.

    Review expires at ET midnight or 12h. Data acquisition is never initiated
    from an HTTP request. A single process runs one bounded capture every
    explicitly reviewed period during a verified cash session. Trial up to
    three captures; renewable mode up to 390. Stop on any failed capture.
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
    trial = env.get("BXK_REGIME_FEED_TRIAL_ONLY")
    postclose_setting = env.get("BXK_REGIME_FEED_POSTCLOSE_TECHNICAL", "false")
    if postclose_setting not in ("true", "false") or (postclose_setting == "true" and trial != "false"):
        raise ValueError("Post-close technical profile requires dedicated renewable mode")
    postclose = postclose_setting == "true"
    if trial == "true":
        if any(key in env for key in ("BXK_REGIME_FEED_CLIENT_SECRET",
                                       "BXK_REGIME_FEED_REFRESH_TOKEN")):
            raise ValueError("OAuth credentials prohibited in trial")
        attempts = int(env["BXK_REGIME_FEED_TRIAL_CAPTURES"])
        if not 1 <= attempts <= 3:
            raise ValueError("Trial capture count must be 1–3")
        session = TemporaryQuoteSession(token=env.get("BXK_REGIME_FEED_QUOTE_TOKEN"),
            quote_url=env.get("BXK_REGIME_FEED_QUOTE_URL"),
            issued_at=_stamp(env["BXK_REGIME_FEED_QUOTE_ISSUED_AT"]),
            expires_at=_stamp(env["BXK_REGIME_FEED_QUOTE_EXPIRES_AT"]), clock=clock)
    elif trial == "false":
        if (env.get("BXK_REGIME_FEED_DEDICATED_CLIENT_VERIFIED") != "true"
                or env.get("BXK_REGIME_FEED_QUOTE_TOKEN")
                or period != 60):
            raise ValueError("Dedicated client, cleared trial token and reviewed cadence required")
        # One reviewed regular cash session, at most one capture per minute.
        attempts = 390
        session = RenewableQuoteSession(secret=env.get("BXK_REGIME_FEED_CLIENT_SECRET"),
            refresh=env.get("BXK_REGIME_FEED_REFRESH_TOKEN"),
            quote_url=env.get("BXK_REGIME_FEED_QUOTE_URL"), clock=clock,
            client_factory=client_factory)
    else:
        raise ValueError("Explicit feed mode required")
    if streamer_type is None:
        from tastytrade import DXLinkStreamer, logger
        # Dedicated process only: suppress SDK messages and unknown provider
        # payloads that could contain credentials or raw market data.
        logger.disabled = True
        streamer_type = DXLinkStreamer
    if candle_type is None:
        from tastytrade.dxfeed import Candle
        candle_type = Candle

    async def run(runtime):
        if runtime.cache.owner_user_id != owner:
            raise PermissionError("Feed owner mismatch")

        async def permitted():
            now = utc(clock())
            if not review.valid(now):
                return False
            if trial == "true":
                return session.valid()
            window = scheduled_window(now.astimezone(ET).date())
            return window is not None and utc(window.start) <= now < utc(window.end)

        for attempt in range(attempts):
            if trial == "false" and not await permitted():
                runtime.cache.publish(owner, unavailable("MARKET_CLOSED_OR_REVIEW_REQUIRED", utc(clock())))
                return
            if trial == "false":
                # Before the first settled 5-minute candle, wait without
                # opening a connection; never carry authorization to another day.
                window = scheduled_window(utc(clock()).astimezone(ET).date())
                remaining = (utc(window.start)+timedelta(minutes=5, seconds=10)-utc(clock())).total_seconds()
                if remaining > 0:
                    await asyncio.sleep(remaining)
                    if not await permitted():
                        return
            started = asyncio.get_running_loop().time()
            result = await runtime.refresh_once(review=review, permission_check=permitted,
                streamer_factory=lambda: streamer_type(session), candle_event_type=candle_type,
                symbols=symbols,postclose=postclose)
            # Stop at first failure. No automatic retry or degraded-data fallback.
            if not result.get("rows") or attempt+1 == attempts:
                return
            elapsed = asyncio.get_running_loop().time()-started
            await asyncio.sleep(max(1, period-elapsed))
    return run
