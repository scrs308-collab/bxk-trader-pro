"""Order-free ASGI factory for a future dedicated regime preview.

No trading router, provider session, database migration, worker startup or
login by default. Optional sign-in is a separate explicitly gated release.
"""
from pathlib import Path
import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from bxk_app.regime_staging import create_staging_runtime

COOKIE = "__Host-bxk_regime_preview"
ASSETS = frozenset({
    "closing-pressure-replay.js",
    "regime-shadow-chart.js", "regime-shadow-host.js", "regime-shadow-mount.js"
})
STATIC = Path(__file__).resolve().parents[1] / "static"
HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>BXK Regime Preview</title></head><body><main>
<h1>BXK Trader Pro · SPX Regime Preview</h1>
<p>Observation only. No trading or order submission available.</p>
</main></body></html>"""


def create_preview_app(*, settings, standalone_enabled, session_verifier, signin=None, feed_runner=None):
    runtime = None

    @asynccontextmanager
    async def lifespan(_app):
        task = (asyncio.create_task(feed_runner(runtime))
                if runtime is not None and callable(feed_runner) else None)
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(title="BXK Regime Preview", docs_url=None, redoc_url=None,
                  openapi_url=None, lifespan=lifespan)

    def verified_owner(request: Request):
        token = request.cookies.get(COOKIE)
        user = session_verifier(token) if token else None
        if not isinstance(user, dict):
            raise HTTPException(401, "Preview authentication required")
        if user.get("must_change_password") is not False:
            raise HTTPException(403, "Preview access denied")
        return user

    if standalone_enabled is True and settings.allowed and callable(session_verifier):
        runtime = create_staging_runtime(settings, owner_dependency=verified_owner)

    @app.middleware("http")
    async def private_responses(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store, private"
        response.headers["Vary"] = "Cookie"
        response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
        response.headers["X-Content-Type-Options"] = "nosniff"
        # Chromium nulls Origin on native form POSTs under no-referrer.
        # Keep same-origin form requests usable without sending referrers to
        # other origins. The exact HTTPS Origin checks remain mandatory.
        response.headers["Referrer-Policy"] = (
            "same-origin" if signin is not None and runtime is not None else "no-referrer"
        )
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "connect-src 'self'; img-src 'self' data:; base-uri 'none'; " +
            ("form-action 'self'; " if signin is not None and runtime is not None else "form-action 'none'; ") +
            "frame-ancestors 'none'"
        )
        return response

    @app.get("/health")
    def health():
        return JSONResponse({"status": "ready" if runtime else "disabled"},
                            status_code=200 if runtime else 503)

    if runtime is not None:
        @app.get("/")
        def home(request: Request):
            try:
                runtime.require_scoped_owner(request)
            except HTTPException as exc:
                if signin is not None and exc.status_code == 401:
                    from fastapi.responses import RedirectResponse
                    return RedirectResponse("/login", status_code=303)
                raise
            html = HTML
            if signin is not None:
                html = html.replace("</main>", '<form action="/logout" method="post"><button>Sign out</button></form></main>')
            return HTMLResponse(runtime.dashboard_html(html, request))

        @app.get("/static/{filename}")
        def asset(filename: str, request: Request):
            runtime.require_scoped_owner(request)
            if filename not in ASSETS:
                raise HTTPException(404, "Not found")
            return FileResponse(STATIC / filename, media_type="application/javascript")

        @app.get("/api/regime/closing-pressure")
        def closing_pressure(request: Request):
            runtime.require_scoped_owner(request)
            return JSONResponse(runtime.closing_status())

        app.include_router(runtime.router())
        if signin is not None:
            from bxk_app.regime_preview_signin import add_owner_signin
            add_owner_signin(app, owner_id=settings.owner_user_id, cookie=COOKIE, **signin)

    return app
