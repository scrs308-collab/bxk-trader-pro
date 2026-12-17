"""Separately authorized, read-only market feed for the dedicated preview.

No trading Session, account endpoints, order methods, production credentials,
or HTTP refresh route. Never enable until the owner has verified the dedicated
read-only grant, entitlement, exact quote URL/symbols and cash-session review.
"""
import asyncio
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from bxk_app.regime_cash_calendar import CALENDAR_VERSION, CalendarReview, CalendarUnavailable, ProviderCalendarReview, scheduled_history, scheduled_window, final_window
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


async def _read_access(client, secret, refresh):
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
    return data


async def _request_quote(*, secret, refresh, client_factory=None):
    """Two fixed REST calls. Never return or log the OAuth access token."""
    if not secret or not refresh:
        raise ValueError("Dedicated quote configuration incomplete")
    if client_factory is None:
        from httpx2 import AsyncClient
        client_factory = AsyncClient
    async with client_factory(timeout=8, follow_redirects=False,
                              trust_env=False, headers={"User-Agent": USER_AGENT}) as client:
        data = await _read_access(client, secret, refresh)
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



class ProviderCalendar:
    """Only two fixed read-only market-session endpoints; no trading client."""
    def __init__(self, *, secret, refresh, clock, client_factory=None):
        self._secret, self._refresh, self._clock = secret, refresh, clock
        if client_factory is None:
            from httpx2 import AsyncClient
            client_factory = AsyncClient
        self._factory = client_factory
        self.clear()

    def clear(self):
        self._access = self._access_at = self._history = None
        self.failure_stage = "LOCAL_CALENDAR"

    @staticmethod
    def _bounds(row):
        if not isinstance(row, dict) or row.get("instrument-collection") != "Equity":
            raise CalendarUnavailable("PROVIDER_CALENDAR_MISMATCH")
        return _stamp(row["open-at"]), _stamp(row["close-at"])

    async def review(self, *, final_capture=False):
        self.failure_stage = "LOCAL_CALENDAR"
        now = utc(self._clock())
        reference = utc(final_window(now).end)-timedelta(seconds=1) if final_capture else now
        windows = scheduled_history(reference)
        expected = tuple((utc(w.start), utc(w.end)) for w in windows)
        async with self._factory(timeout=8, follow_redirects=False,
                                 trust_env=False, headers={"User-Agent": USER_AGENT}) as client:
            # OAuth access tokens expire after 15 minutes; refresh early.
            if (self._access is None or not self._access_at <= now
                    < self._access_at + timedelta(minutes=10)):
                self._access = None
                self.failure_stage = "OAUTH_READ"
                data = await _read_access(client, self._secret, self._refresh)
                self._access = data["access_token"]
                self._access_at = now
            headers = {"Authorization": "Bearer " + self._access}
            if self._history != expected:
                self.failure_stage = "PROVIDER_HISTORY"
                response = await client.get(BASE + "/market-time/sessions", headers=headers,
                    params={"instrument-collection": "Equity",
                            "from-date": windows[0].start.astimezone(ET).date().isoformat(),
                            "to-date": windows[-1].start.astimezone(ET).date().isoformat()})
                response.raise_for_status()
                items = response.json()["data"]["items"]
                # The live provider can include one preceding session beyond
                # the requested from-date. Accept only the exact reviewed
                # preceding session plus all requested windows; never accept
                # missing, duplicate, shortened, unexpected or future rows.
                if not isinstance(items, list):
                    raise CalendarUnavailable("PROVIDER_CALENDAR_MISMATCH")
                actual = tuple(sorted(self._bounds(x) for x in items))
                if actual != expected:
                    extended = tuple((utc(w.start), utc(w.end)) for w in
                                     scheduled_history(reference, session_count=len(windows)+1))
                    if actual != extended:
                        raise CalendarUnavailable("PROVIDER_CALENDAR_MISMATCH")
                self._history = expected
            self.failure_stage = "PROVIDER_CURRENT"
            response = await client.get(BASE + "/market-time/equities/sessions/current", headers=headers)
            response.raise_for_status()
            current = response.json()["data"]
            bounds = self._bounds(current)
            previous = self._bounds(current["previous-session"])
            if final_capture:
                # A provider may retain the ended cash session or advance to
                # the next scheduled one. Never accept a different close.
                if not ((bounds == expected[-1] and previous == expected[-2]
                         and current.get("state") == "Closed")
                        or (previous == expected[-1] and bounds[0] >= expected[-1][1]
                            and current.get("state") in ("Closed", "Open"))):
                    raise CalendarUnavailable("PROVIDER_MARKET_CLOSE_UNVERIFIED")
            elif bounds != expected[-1] or current.get("state") != "Open" or previous != expected[-2]:
                raise CalendarUnavailable("PROVIDER_MARKET_NOT_VERIFIED_OPEN")
        self.failure_stage = "CALENDAR_FRESHNESS"
        checked = utc(self._clock())
        if (scheduled_history(utc(final_window(checked).end)-timedelta(seconds=1) if final_capture else checked) != windows
                or checked-now > timedelta(seconds=60)):
            raise CalendarUnavailable("PROVIDER_CALENDAR_REVIEW_STALE")
        self.failure_stage = "VERIFIED"
        return ProviderCalendarReview(CALENDAR_VERSION, now, windows)


async def _run_automatic(runtime, *, owner, session, calendar, symbols, streamer_type,
                         candle_type, clock, period, postclose, sleep=asyncio.sleep,
                         closing_resolver=None, finalize=False):
    """One loop, one capture at a time. On failure stop until next ET day."""
    log = logging.getLogger("uvicorn.error")
    failed_day = None
    active_day = None
    attempts = 0
    closing_day = None
    closing_preflight_day = None
    aligned_day = None
    finalized_day = None

    def publish(reason):
        runtime.cache.publish(owner, unavailable(reason, utc(clock())))

    while True:
        now = utc(clock())
        day = now.astimezone(ET).date()
        try:
            window = scheduled_window(day)
        except CalendarUnavailable:
            publish("CALENDAR_DATE_OUT_OF_RANGE")
            log.warning("REGIME_AUTO_CALENDAR_EXPIRED")
            return
        in_window = window is not None and utc(window.start) <= now < utc(window.end)
        if finalize and aligned_day == day and finalized_day != day and window is not None and now >= utc(window.end):
            if now < utc(window.end)+timedelta(seconds=10):
                await sleep((utc(window.end)+timedelta(seconds=10)-now).total_seconds())
                continue
            if failed_day != day and now < utc(window.end)+timedelta(minutes=2):
                try:
                    review = await calendar.review(final_capture=True)
                    async def final_permitted():
                        n = utc(clock())
                        try:
                            return review.valid(n) and final_window(n) == window
                        except CalendarUnavailable:
                            return False
                    result = await runtime.refresh_once(review=review, permission_check=final_permitted,
                        streamer_factory=lambda: streamer_type(session), candle_event_type=candle_type,
                        symbols=symbols, postclose=postclose, final_capture=True)
                    if not result.get("rows"):
                        raise CalendarUnavailable("FINAL_CAPTURE_UNAVAILABLE")
                    observation = runtime.closing_observation
                    if observation and observation.get("status") == "observed" and observation.get("session") == day.isoformat():
                        price = result["rows"][-1]["ohlc"]["close"]
                        runtime.closing_observation = dict(observation, outcome=price-observation["spx_close"], close_price=price)
                    log.info("REGIME_FINAL_CAPTURE_OK")
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.warning("REGIME_FINAL_CAPTURE_UNAVAILABLE")
            runtime.cache.finish_session(owner, window, runtime.closing_observation)
            finalized_day = day
        if not in_window or failed_day == day:
            if active_day is not None:
                session._token = None
                calendar.clear()
                log.info("REGIME_AUTO_SESSION_STOPPED")
                active_day = None
                if failed_day != day:
                    publish("MARKET_CLOSED")
            await sleep(60)
            continue
        remaining = (utc(window.start)+timedelta(minutes=5, seconds=10)-now).total_seconds()
        if remaining > 0:
            await sleep(min(60, remaining))
            continue
        # No new capture inside the final 30 seconds, including SDK cleanup.
        if utc(window.end)-now <= timedelta(seconds=30):
            await sleep(max(1, (utc(window.end)-now).total_seconds()))
            continue
        if active_day != day:
            session._token = None
            calendar.clear()
            active_day, attempts = day, 0
        if finalize and aligned_day != day:
            aligned_day = day
            target = now.replace(second=10, microsecond=0)
            if target < now-timedelta(seconds=5):
                target += timedelta(minutes=1)
            if target > now:
                await sleep((target-now).total_seconds())
                continue
        started = asyncio.get_running_loop().time()
        stage = "CALENDAR"
        try:
            review = await calendar.review()
            stage = "CALENDAR_FRESHNESS"

            async def permitted():
                n = utc(clock())
                return (review.valid(n) and n.astimezone(ET).date() == day
                        and utc(window.start) <= n < utc(window.end))

            if not await permitted():
                raise CalendarUnavailable("PROVIDER_CALENDAR_REVIEW_STALE")
            if utc(window.end)-utc(clock()) <= timedelta(seconds=20):
                await sleep(max(1, (utc(window.end)-utc(clock())).total_seconds()))
                continue
            stage = "CAPTURE"
            result = await runtime.refresh_once(review=review, permission_check=permitted,
                streamer_factory=lambda: streamer_type(session), candle_event_type=candle_type,
                symbols=symbols, postclose=postclose)
            attempts += 1
            if not result.get("rows"):
                raise CalendarUnavailable("CAPTURE_UNAVAILABLE")
            if attempts == 1:
                log.info("REGIME_AUTO_SESSION_FIRST_CAPTURE_OK")
            # Independent, bounded, one attempt per cash session.
            if closing_resolver is not None and closing_day != day:
                from bxk_app.regime_closing_pressure import capture_closing, decision_time
                cutoff = decision_time(window)
                n = utc(clock())
                if (closing_preflight_day != day and cutoff is not None
                        and utc(window.start)+timedelta(minutes=15,seconds=10) <= n < cutoff-timedelta(minutes=15)):
                    closing_preflight_day = day
                    try:
                        preflight = await capture_closing(window=window, clock=clock,
                            spx_mapping=next(s for s in symbols if s.canonical == "SPX"),
                            resolve_es=closing_resolver, permitted=permitted,
                            streamer_factory=lambda: streamer_type(session), candle_type=candle_type,
                            preflight=True)
                        if preflight is None:
                            raise ValueError("Preflight window elapsed")
                        runtime.closing_preflight = {"session":day.isoformat(), **preflight}
                        log.info("REGIME_CLOSING_PREFLIGHT_OK volume=%s", preflight["volume_available"])
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        runtime.closing_preflight = {"session":day.isoformat(),"status":"unavailable"}
                        log.warning("REGIME_CLOSING_PREFLIGHT_UNAVAILABLE")
                if cutoff is not None and cutoff+timedelta(seconds=10) <= n < cutoff+timedelta(minutes=2):
                    closing_day = day
                    try:
                        result_closing = await capture_closing(window=window, clock=clock,
                            spx_mapping=next(s for s in symbols if s.canonical == "SPX"),
                            resolve_es=closing_resolver, permitted=permitted,
                            streamer_factory=lambda: streamer_type(session), candle_type=candle_type)
                        if result_closing is None:
                            raise ValueError("Closing window elapsed")
                        runtime.closing_observation = result_closing
                        log.info("REGIME_CLOSING_CAPTURE_OK")
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        runtime.closing_observation = {"status":"unavailable", "session":day.isoformat()}
                        log.warning("REGIME_CLOSING_CAPTURE_UNAVAILABLE")
            if attempts >= 390:
                failed_day = day
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Only allowlisted static stages and numeric HTTP statuses; never
            # include exception text, response bodies, credentials or identities.
            if stage == "CALENDAR":
                stage = getattr(calendar, "failure_stage", "CALENDAR")
            if stage not in ("LOCAL_CALENDAR", "OAUTH_READ", "PROVIDER_HISTORY",
                             "PROVIDER_CURRENT", "CALENDAR_FRESHNESS", "CAPTURE"):
                stage = "UNKNOWN"
            status = getattr(getattr(exc, "response", None), "status_code", None)
            status = status if type(status) is int and 100 <= status <= 599 else 0
            failed_day = day
            session._token = None
            calendar.clear()
            publish("AUTOMATIC_SESSION_CHECK_OR_CAPTURE_FAILED")
            log.warning("REGIME_AUTO_SESSION_FAIL_CLOSED stage=%s http_status=%d", stage, status)
        await sleep(max(1, period-(asyncio.get_running_loop().time()-started)))


def build_feed_runner(env, database_url, *, clock=lambda: datetime.now(timezone.utc),
                      client_factory=None, streamer_type=None, candle_type=None):
    """No calls at construction; default disabled, fail unavailable on bad settings.

    Manual review expires at ET midnight or 12h. Automatic mode requires a
    fresh provider calendar check and sleeps outside the verified cash window.
    Data acquisition is never initiated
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
    automatic = env.get("BXK_REGIME_FEED_AUTO_SESSION", "false")
    if automatic not in ("true", "false"):
        raise ValueError("Explicit automatic session setting required")
    automatic = automatic == "true"
    if automatic and env.get("BXK_REGIME_FEED_TRIAL_ONLY") != "false":
        raise ValueError("Automatic sessions require dedicated renewable mode")
    review = None if automatic else CalendarReview(CALENDAR_VERSION, _stamp(env["BXK_REGIME_FEED_REVIEWED_AT"]), True)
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

    closing = env.get("BXK_REGIME_CLOSING_LIVE_ENABLED", "false")
    closing_enabled = (closing == "true" and automatic and trial == "false"
                       and env.get("BXK_REGIME_CLOSING_ENTITLEMENT_VERIFIED") == "true")

    async def closing_resolver(now, end):
        # Dedicated exact GET only, no account/option/order endpoints.
        from bxk_app.regime_closing_pressure import select_es
        factory = client_factory
        if factory is None:
            from httpx2 import AsyncClient
            factory = AsyncClient
        async with factory(timeout=8, follow_redirects=False, trust_env=False,
                           headers={"User-Agent":USER_AGENT}) as client:
            data = await _read_access(client, env["BXK_REGIME_FEED_CLIENT_SECRET"],
                                      env["BXK_REGIME_FEED_REFRESH_TOKEN"])
            response = await client.get(BASE+"/instruments/futures",
                params={"product-code[]":"ES", "only-active-futures":"true"},
                headers={"Authorization":"Bearer "+data["access_token"]})
            response.raise_for_status()
            return select_es(response.json()["data"]["items"], now, end)

    async def run(runtime):
        if runtime.cache.owner_user_id != owner:
            raise PermissionError("Feed owner mismatch")

        if automatic:
            finalize = env.get("BXK_REGIME_SESSION_REVIEW_ENABLED") == "true"
            if finalize:
                runtime.cache.enable_review(database_url)
                runtime.closing_observation = runtime.cache.retained_observation()
            if closing_enabled:
                runtime.closing_enabled = True
            calendar = ProviderCalendar(secret=env.get("BXK_REGIME_FEED_CLIENT_SECRET"),
                refresh=env.get("BXK_REGIME_FEED_REFRESH_TOKEN"), clock=clock,
                client_factory=client_factory)
            await _run_automatic(runtime, owner=owner, session=session, calendar=calendar,
                symbols=symbols, streamer_type=streamer_type, candle_type=candle_type,
                clock=clock, period=period, postclose=postclose,
                closing_resolver=closing_resolver if closing_enabled else None, finalize=finalize)
            return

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

