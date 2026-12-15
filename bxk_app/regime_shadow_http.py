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

    def _authorized_owner(self, owner_user_id):
        return owner_uuid(owner_user_id) == self.owner_user_id

    def publish(self, owner_user_id, snapshot):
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
        payload = json.dumps(snapshot, allow_nan=False, separators=(",", ":"))
        if len(payload.encode("utf-8")) > 5_000_000:
            raise ValueError("Snapshot exceeds cache bound")
        with self._lock:
            if self._watermark is not None and as_of < self._watermark:
                return False
            # Equal time may be republished identically, or an unavailable
            # state may revoke current data. A conflict otherwise fails closed.
            if self._watermark == as_of and self._payload != payload:
                if snapshot["rows"]:
                    self._payload = json.dumps(unavailable("CONFLICTING_SNAPSHOT", now))
                    return False
            self._payload = payload
            self._watermark = as_of
        return True

    def read(self, owner_user_id):
        if not self._authorized_owner(owner_user_id):
            raise PermissionError("Owner scope mismatch")
        now = utc(self.clock())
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
