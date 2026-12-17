"""Isolated GET-only shadow endpoint factory; not mounted in production.

A separately authorized acquisition worker may publish validated snapshots
to this process-local cache. The endpoint never calls a provider, broker,
trade builder, order API, or legacy market refresh.
"""
import json
from datetime import datetime, timedelta, timezone
from threading import Lock
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse

from bxk_app.regime_shadow_service import PROFILE, unavailable, utc


def parse_stamp(value):
    if not isinstance(value, str):
        raise ValueError("Missing timestamp")
    return utc(datetime.fromisoformat(value.replace("Z", "+00:00")))


def owner_uuid(value):
    if isinstance(value, UUID):
        return value if value.int else None
    if isinstance(value, str):
        try:
            parsed = UUID(value)
            return parsed if parsed.int else None
        except ValueError:
            pass
    return None


class ShadowSnapshotCache:
    """Single explicitly designated owner; no persistence or cross-user data.

    Cache publication is an internal operation, not an HTTP route. The
    caller must enforce provider permission for the configured owner, and
    call only with responses from build_shadow_snapshot.
    """

    def __init__(self, owner_user_id, *, clock=lambda: datetime.now(timezone.utc)):
        if owner_uuid(owner_user_id) is None:
            raise ValueError("Explicit database owner ID required")
        self.owner_user_id = owner_uuid(owner_user_id)
        self.clock = clock
        self._lock = Lock()
        self._payload = None
        self._watermark = None
        self._review_enabled = False
        self._last_good = None
        self._archive = None
        self._observation = None
        self._archive_engine = None

    def enable_review(self, database_url=None):
        """Internal staging startup only; no provider calls from HTTP."""
        self._review_enabled = True
        if database_url is None:
            return
        try:
            from sqlalchemy import create_engine, text
            # The caller has already validated the exact private staging DB.
            url = database_url
            if url.startswith("postgres://"):
                url = "postgresql+psycopg://" + url[len("postgres://"):]
            elif url.startswith("postgresql://"):
                url = "postgresql+psycopg://" + url[len("postgresql://"):]
            self._archive_engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout":5})
            with self._archive_engine.begin() as conn:
                conn.execute(text("CREATE TABLE IF NOT EXISTS bxk_regime_session_review (owner_id UUID NOT NULL, session_date DATE NOT NULL, payload TEXT NOT NULL, observation TEXT, PRIMARY KEY (owner_id, session_date))"))
                row = conn.execute(text("SELECT payload, observation FROM bxk_regime_session_review WHERE owner_id=:owner ORDER BY session_date DESC LIMIT 1"),
                    {"owner":str(self.owner_user_id)}).first()
                if row:
                    snapshot=json.loads(row[0])
                    if self._valid_archive(snapshot):
                        self._archive=snapshot
                        self._observation=json.loads(row[1]) if row[1] else None
        except Exception:
            self._archive_engine=None
            import logging
            logging.getLogger("uvicorn.error").warning("REGIME_SESSION_ARCHIVE_STORAGE_UNAVAILABLE")

    def _valid_archive(self, snapshot):
        try:
            from bxk_app.regime_cash_calendar import scheduled_window
            from bxk_app.regime_engine import ET
            from datetime import date
            review=snapshot["session_review"]
            tail=snapshot["rows"][-1]
            window=scheduled_window(date.fromisoformat(review["session_date"]))
            close=parse_stamp(review["close_at"])
            end=parse_stamp(tail["bar_end"])
            captured=parse_stamp(snapshot["captured_at"])
            return (window is not None and close==utc(window.end)
                    and snapshot["observation_only"] is True and snapshot["entry_permission"]=="NOT_AUTHORIZED"
                    and snapshot["model_version"]==PROFILE and snapshot["schema_version"]=="bxk-regime-shadow-1"
                    and 0<len(snapshot["rows"])<=780 and tail["session_date"]==review["session_date"]
                    and type(review["complete"]) is bool and end<=close and end<=captured<=parse_stamp(snapshot["as_of"])
                    and (end==close if review["complete"] else end<close))
        except (KeyError, TypeError, ValueError, IndexError):
            return False

    def retained_observation(self):
        return self._observation if self._closed_review(utc(self.clock())) is not None else None

    def _closed_review(self, now):
        from bxk_app.regime_cash_calendar import scheduled_window, CalendarUnavailable
        from bxk_app.regime_engine import ET
        archive=self._archive
        if archive is None or not self._valid_archive(archive):
            return None
        review=archive["session_review"]
        close=parse_stamp(review["close_at"])
        if now<close or now-close>timedelta(days=7):
            return None
        try:
            w=scheduled_window(now.astimezone(ET).date())
        except CalendarUnavailable:
            return None
        if w is not None and utc(w.start)<=now<utc(w.end):
            return None
        # Never show an older day as today's completed session.
        if w is not None and now>=utc(w.end) and now.astimezone(ET).date().isoformat()!=review["session_date"]:
            return None
        return archive

    def finish_session(self, owner_user_id, window, observation=None):
        if not self._authorized_owner(owner_user_id):
            raise PermissionError("Owner scope mismatch")
        if not self._review_enabled or utc(self.clock())<utc(window.end):
            return
        day=window.start.date().isoformat()
        with self._lock:
            archive=self._archive
            if archive is None or archive["session_review"]["session_date"]!=day:
                if self._last_good is None:
                    return
                archive=json.loads(self._last_good)
                if archive["rows"][-1]["session_date"]!=day:
                    return
                archive["session_review"]={"session_date":day,"close_at":utc(window.end).isoformat(),"complete":False}
            if not self._valid_archive(archive):
                return
            self._archive=archive
            self._observation=observation if observation and observation.get("session")==day else None
        if self._archive_engine is not None:
            try:
                from sqlalchemy import text
                with self._archive_engine.begin() as conn:
                    conn.execute(text("INSERT INTO bxk_regime_session_review (owner_id,session_date,payload,observation) VALUES (:owner,:day,:payload,:obs) ON CONFLICT (owner_id,session_date) DO UPDATE SET payload=EXCLUDED.payload,observation=EXCLUDED.observation"),
                        {"owner":str(self.owner_user_id),"day":day,"payload":json.dumps(archive,allow_nan=False),
                         "obs":json.dumps(self._observation,allow_nan=False) if self._observation else None})
            except Exception:
                import logging
                logging.getLogger("uvicorn.error").warning("REGIME_SESSION_ARCHIVE_WRITE_UNAVAILABLE")

    def _authorized_owner(self, owner_user_id):
        return owner_uuid(owner_user_id) == self.owner_user_id

    def publish(self, owner_user_id, snapshot, *, final_capture=False):
        if not self._authorized_owner(owner_user_id):
            raise PermissionError("Owner scope mismatch")
        if (not isinstance(snapshot, dict)
                or snapshot.get("schema_version") != "bxk-regime-shadow-1"
                or snapshot.get("model_version") != PROFILE
                or snapshot.get("observation_only") is not True
                or snapshot.get("entry_permission") != "NOT_AUTHORIZED"
                or not isinstance(snapshot.get("rows"), list)
                or len(snapshot["rows"]) > 780):
            raise ValueError("Invalid shadow snapshot")
        as_of = parse_stamp(snapshot.get("as_of"))
        now = utc(self.clock())
        if as_of > now or now - as_of > timedelta(seconds=60):
            raise ValueError("Snapshot analysis timestamp is not current")
        if not snapshot["rows"]:
            if (snapshot.get("status") != "WAIT / NO DATA"
                    or snapshot.get("score") is not None
                    or snapshot.get("snapshot_id") is not None
                    or not isinstance(snapshot.get("reason"), str)):
                raise ValueError("Invalid unavailable snapshot")
        else:
            last = snapshot["rows"][-1]
            capture = parse_stamp(snapshot.get("captured_at"))
            bar_end = parse_stamp(last.get("bar_end"))
            if (snapshot.get("symbol") != "SPX" or snapshot.get("bar_minutes") != 5
                    or snapshot.get("dte_context") != "0DTE_PROXY_ONLY"
                    or bar_end > capture or capture > as_of
                    or now - capture > timedelta(seconds=60)
                    or now - bar_end > timedelta(seconds=420)
                    or last.get("snapshot_id") != snapshot.get("snapshot_id")
                    or last.get("regime") != snapshot.get("status")
                    or last.get("score") != snapshot.get("score")):
                raise ValueError("Invalid snapshot identity or freshness")
        if final_capture:
            from bxk_app.regime_cash_calendar import final_window
            window=final_window(now)
            if not self._review_enabled or not snapshot["rows"] or bar_end!=utc(window.end):
                raise ValueError("Final session review requires settled closing candle")
            snapshot=dict(snapshot,session_review={"session_date":window.start.date().isoformat(),
                "close_at":utc(window.end).isoformat(),"complete":True})
            if not self._valid_archive(snapshot):
                raise ValueError("Invalid final review")
        payload = json.dumps(snapshot, allow_nan=False, separators=(",", ":"))
        if len(payload.encode("utf-8")) > 5_000_000:
            raise ValueError("Snapshot exceeds cache bound")
        with self._lock:
            if self._watermark is not None and as_of < self._watermark:
                return False
            if final_capture:
                self._archive=json.loads(payload)
                self._watermark=as_of
                return True
            # Equal time may be republished identically, or an unavailable
            # state may revoke current data. A conflict otherwise fails closed.
            if self._watermark == as_of and self._payload != payload:
                if snapshot["rows"]:
                    self._payload = json.dumps(unavailable("CONFLICTING_SNAPSHOT", now))
                    return False
            self._payload = payload
            self._watermark = as_of
            if self._review_enabled and snapshot["rows"]:
                self._last_good=payload
        return True

    def read(self, owner_user_id):
        if not self._authorized_owner(owner_user_id):
            raise PermissionError("Owner scope mismatch")
        now = utc(self.clock())
        if self._review_enabled:
            from bxk_app.regime_cash_calendar import scheduled_window, CalendarUnavailable
            from bxk_app.regime_engine import ET
            try:
                w=scheduled_window(now.astimezone(ET).date())
                if w is None or not utc(w.start)<=now<utc(w.end):
                    archive=self._closed_review(now)
                    # During the short final capture window the validated last
                    # intraday bar remains visible, explicitly incomplete.
                    if archive is None and w is not None and now>=utc(w.end) and self._last_good:
                        candidate=json.loads(self._last_good)
                        candidate["session_review"]={"session_date":w.start.date().isoformat(),
                            "close_at":utc(w.end).isoformat(),"complete":False}
                        if self._valid_archive(candidate):
                            archive=candidate
                    if archive is not None:
                        return json.loads(json.dumps(archive))
                    return unavailable("MARKET_CLOSED_NO_SESSION_REVIEW",now)
            except CalendarUnavailable:
                return unavailable("CALENDAR_DATE_OUT_OF_RANGE",now)
        with self._lock:
            raw = self._payload
        if raw is None:
            return unavailable("SHADOW_FEED_NOT_CONNECTED", now)
        snapshot = json.loads(raw)
        as_of = parse_stamp(snapshot["as_of"])
        if as_of > now or now - as_of > timedelta(seconds=60):
            return unavailable("SHADOW_SNAPSHOT_EXPIRED", now)
        if snapshot["rows"]:
            capture = parse_stamp(snapshot["captured_at"])
            end = parse_stamp(snapshot["rows"][-1]["bar_end"])
            if (capture > now or now - capture > timedelta(seconds=60)
                    or end > now or now - end > timedelta(seconds=420)):
                return unavailable("SHADOW_SNAPSHOT_EXPIRED", now)
        return snapshot


def create_shadow_router(*, enabled=False, cache=None, owner_dependency=None):
    """Build feature-disabled-by-default isolated router.

    Host must explicitly inject bxk_app.authorization.require_owner, not
    require_owner_or_auth_disabled. No anonymous, viewer, beta, legacy config
    owner without database identity, or cross-owner access.
    """
    router = APIRouter(prefix="/api/regime-shadow", tags=["Regime shadow"])
    if not enabled:
        return router
    if not isinstance(cache, ShadowSnapshotCache) or not callable(owner_dependency):
        raise ValueError("Explicit cache and strict owner authorization required")

    @router.get("/snapshot", include_in_schema=False)
    def snapshot(owner=Depends(owner_dependency)):
        headers = {"Cache-Control": "no-store, private", "Pragma": "no-cache",
                   "Vary": "Cookie", "X-Content-Type-Options": "nosniff"}
        if (not isinstance(owner, dict)
                or str(getattr(owner.get("role"), "value", owner.get("role", ""))).upper() != "OWNER"
                or owner.get("auth_source") == "AUTH_DISABLED"):
            raise HTTPException(status_code=403, detail="Owner access required", headers=headers)
        try:
            result = cache.read(owner.get("user_id"))
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="Owner data scope mismatch", headers=headers) from exc
        # Owner-scoped UTC response clock, sampled AFTER the cache read.
        # The browser bounds transfer latency using its monotonic clock.
        headers["X-BXK-Server-Time"] = utc(cache.clock()).isoformat()
        return JSONResponse(result, headers=headers)

    return router

