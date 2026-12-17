"""Explicit single-flight refresh coordinator; no auto-start or live credentials."""
import asyncio

from bxk_app.regime_dxlink_capture import capture_shadow_snapshot
from bxk_app.regime_shadow_http import ShadowSnapshotCache, owner_uuid
from bxk_app.regime_shadow_service import unavailable, utc


class ShadowRefreshWorker:
    """One explicitly scoped worker per cache/event loop.

    No scheduler installed. Owner/entitlement/calendar verification belongs
    to the injected controls, not the user-facing dashboard. A supervised
    staging worker may call refresh no more often than approved by provider.
    """
    def __init__(self, *, cache, owner_user_id, enabled=False, clock=None):
        if not isinstance(cache, ShadowSnapshotCache) or owner_uuid(owner_user_id) != cache.owner_user_id:
            raise ValueError("Cache owner scope mismatch")
        self.cache = cache
        self.owner_id = cache.owner_user_id
        self.enabled = enabled is True
        self.clock = clock or cache.clock
        self._lock = asyncio.Lock()

    async def refresh(self, **capture_options):
        if not self.enabled:
            return unavailable("SHADOW_WORKER_DISABLED", utc(self.clock()))
        if self._lock.locked():
            return unavailable("SHADOW_CAPTURE_IN_PROGRESS", utc(self.clock()))
        async with self._lock:
            final = capture_options.get("final_capture", False)
            try:
                result = await capture_shadow_snapshot(clock=self.clock, **capture_options)
            except asyncio.CancelledError:
                if not final:
                    self.cache.publish(self.owner_id, unavailable("SHADOW_CAPTURE_CANCELLED", utc(self.clock())))
                raise
            except Exception:
                result = unavailable("SHADOW_CAPTURE_FAILED", utc(self.clock()))
            if final and not result.get("rows"):
                return result
            if not self.cache.publish(self.owner_id, result, **({"final_capture":True} if final else {})):
                return unavailable("SHADOW_SNAPSHOT_REJECTED", utc(self.clock()))
            return result

