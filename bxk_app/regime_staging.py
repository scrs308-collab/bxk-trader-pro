"""Staging-only dashboard wiring, off by default. Never starts market capture."""
from dataclasses import dataclass

from fastapi import HTTPException

from bxk_app.regime_cash_calendar import CalendarUnavailable, capture_windows
from bxk_app.regime_shadow_http import ShadowSnapshotCache, create_shadow_router, owner_uuid
from bxk_app.regime_shadow_worker import ShadowRefreshWorker
from bxk_app.regime_shadow_service import unavailable, utc

# All content fixed. No user identity, data, credentials or dynamic HTML inserted.
PANEL = '''
<details id="regime-shadow-panel" data-owner-only="true" style="margin:16px 0;">
  <summary style="cursor:pointer;font-weight:700;padding:10px 0">SPX Integrated Regime · Staging observation</summary>
  <bxk-regime-shadow-chart id="regime-shadow-chart"></bxk-regime-shadow-chart>
</details>
<details id="closing-pressure-panel" data-owner-only="true" style="margin:16px 0;">
  <summary style="cursor:pointer;font-weight:700;padding:10px 0">SPX Closing Pressure · Experimental replay</summary>
  <div style="margin:8px 0 14px;padding:12px 16px;border:1px solid currentColor;border-radius:8px;background:#111c28;color:#e5ecf5">
    <p style="margin:0 0 4px;">Live observation · 3:55 p.m. ET</p>
    <div role="status" aria-live="polite">
      <p style="margin:0;font-size:1.6rem;font-weight:750" id="cp-live-headline">Checking feed…</p>
      <p id="cp-live-result" style="margin:4px 0 0;">Waiting for server status.</p>
    </div>
  </div>
  <div style="margin:8px 0 14px;padding:12px 16px;border:1px solid currentColor;border-radius:8px;">
    <p style="margin:0 0 4px;">Historical replay · 3:55 p.m. ET</p>
    <div role="status" aria-live="polite" aria-atomic="true">
      <p style="margin:0;font-size:1.6rem;font-weight:750;"><span id="cp-arrow" aria-hidden="true">—</span> <span id="cp-headline">Not run yet</span></p>
      <p id="cp-result" style="margin:4px 0 0;">Select both CSVs and a session date.</p>
    </div>
  </div>
  <p>Replay 3:55 p.m. ET on a full trading day with 1-minute TradingView exports. Use SPX and ES; include ES Volume for context. ES1! roll periods can distort the volume comparison.</p>
  <p>Your files stay in this browser. Research only; does not affect orders or trade rules.</p>
  <p><label>SPX CSV <input type="file" accept=".csv,text/csv" id="cp-spx"></label></p>
  <p><label>ES CSV <input type="file" accept=".csv,text/csv" id="cp-es"></label></p>
  <p><label>Session date (Eastern) <input type="date" id="cp-day"></label></p>
  <button type="button" id="cp-run">Run replay</button>
</details>
'''
SCRIPTS = '''
<script src="/static/closing-pressure-replay.js" defer></script>
<script src="/static/regime-shadow-chart.js" defer></script>
<script src="/static/regime-shadow-host.js" defer></script>
<script src="/static/regime-shadow-mount.js" defer></script>
'''


@dataclass(frozen=True)
class StagingShadowSettings:
    enabled: bool
    environment: str
    auth_enabled: bool
    preview_mode: bool
    live_trading_enabled: bool
    owner_user_id: str | None

    @classmethod
    def from_environment(cls, env, *, auth_enabled, preview_mode, live_trading_enabled):
        return cls(env.get("BXK_REGIME_SHADOW_ENABLED") == "true",
                   env.get("RAILWAY_ENVIRONMENT_NAME", ""),
                   auth_enabled, preview_mode, live_trading_enabled,
                   env.get("BXK_REGIME_SHADOW_OWNER_UUID"))

    @property
    def allowed(self):
        # Require the actual platform environment AND independent safeguards.
        # No local/production name, no auth bypass, no live-trading flag.
        return (self.enabled is True and self.environment == "staging"
                and self.auth_enabled is True and self.preview_mode is True
                and self.live_trading_enabled is False
                and owner_uuid(self.owner_user_id) is not None)


class StagingShadowRuntime:
    """Mount only via explicit verified non-production config.

    This does not construct credentials or start any background task. The
    cache is empty until a separately authorized owner-scoped worker is
    explicitly configured and called by an isolated test host.
    """
    def __init__(self, *, settings, owner_dependency, clock=None):
        if not settings.allowed or not callable(owner_dependency):
            raise ValueError("Staging shadow configuration not authorized")
        self.settings=settings
        self.owner_dependency=owner_dependency
        self.cache=ShadowSnapshotCache(settings.owner_user_id,**({"clock":clock} if clock else {}))
        self.closing_enabled=False
        self.closing_observation=None
        self.closing_preflight=None
        self.worker=ShadowRefreshWorker(cache=self.cache,owner_user_id=settings.owner_user_id,enabled=True)

    def require_scoped_owner(self, request):
        owner=self.owner_dependency(request)
        if (not isinstance(owner,dict) or owner.get("auth_source")!="DATABASE"
                or str(getattr(owner.get("role"),"value",owner.get("role",""))).upper()!="OWNER"
                or owner_uuid(owner.get("user_id"))!=self.cache.owner_user_id):
            raise HTTPException(403,"Staging owner access required",
                                headers={"Cache-Control":"no-store"})
        return owner

    def closing_status(self):
        from datetime import timedelta
        from bxk_app.regime_engine import ET
        from bxk_app.regime_cash_calendar import scheduled_window
        from bxk_app.regime_closing_pressure import decision_time
        now = utc(self.cache.clock())
        day = now.astimezone(ET).date()
        if not self.closing_enabled:
            return {"status":"disabled"}
        try:
            window = scheduled_window(day)
        except CalendarUnavailable:
            return {"status":"unavailable"}
        retained = self.cache.retained_observation()
        if retained is not None:
            return dict(retained)
        cutoff = decision_time(window) if window else None
        if cutoff is None:
            return {"status":"no_session"}
        result = self.closing_observation
        if result and result.get("session") == day.isoformat():
            return dict(result)
        if now < cutoff:
            return {"status":"waiting", "session":day.isoformat(),
                    "preflight": self.closing_preflight if self.closing_preflight and self.closing_preflight.get("session")==day.isoformat() else None}
        if now < cutoff+timedelta(minutes=2):
            return {"status":"capturing", "session":day.isoformat()}
        return {"status":"unavailable", "session":day.isoformat()}

    def router(self):
        from fastapi import Request

        def strict_owner(request: Request):
            return self.require_scoped_owner(request)

        return create_shadow_router(enabled=True,cache=self.cache,owner_dependency=strict_owner)

    def dashboard_html(self, html, request):
        try:
            self.require_scoped_owner(request)
        except HTTPException:
            return html
        # Fail unchanged if the documented host anchors disappear. Never
        # replace unrelated controls or insert markup twice.
        if ('id="regime-shadow-panel"' in html or html.count("</main>")!=1
                or html.count("</body>")!=1):
            return html
        return html.replace("</main>","</main>"+PANEL,1).replace("</body>",SCRIPTS+"</body>",1)

    async def refresh_once(self, *, review, permission_check, streamer_factory,
                           candle_event_type, symbols, event_dates=frozenset(),postclose=False,final_capture=False):
        """Explicit internal refresh only; no HTTP trigger or scheduler."""
        now=utc(self.cache.clock())
        try:
            windows=capture_windows(now,review=review,final_capture=final_capture)
        except (CalendarUnavailable,ValueError) as exc:
            reason=str(exc) if isinstance(exc,CalendarUnavailable) else "CALENDAR_REVIEW_REQUIRED"
            result=unavailable(reason,now)
            if not final_capture:
                self.cache.publish(self.cache.owner_user_id,result)
            return result
        return await self.worker.refresh(streamer_factory=streamer_factory,
                                         candle_event_type=candle_event_type,symbols=symbols,
                                         sessions=windows,permission_check=permission_check,
                                         calendar_verified=True,event_dates=event_dates,postclose=postclose,**({"final_capture":True} if final_capture else {}))


def create_staging_runtime(settings, *, owner_dependency, clock=None):
    if not settings.allowed:
        return None
    return StagingShadowRuntime(settings=settings,owner_dependency=owner_dependency,clock=clock)

