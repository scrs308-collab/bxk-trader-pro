import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler

from bxk_app import config
from bxk_app.auth_middleware import (
    enforce_bxk_authentication,
)
from bxk_app.routes import router
from bxk_app.services.market_heartbeat_service import (
    run_market_heartbeat,
)
from bxk_app.services.overnight_alert_service import (
    run_overnight_alert_monitor,
)
from bxk_app.services.position_alert_service import (
    run_daytime_alert_monitor,
)
from bxk_app.services.sms_consent_service import (
    provision_sms_phones_from_environment,
)


from bxk_app.services.stop_audit_service import run_stop_audit_monitor

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Log configuration state without exposing any credential values.
    from bxk_app.services.auth_service import auth_configuration_status
    auth_state = auth_configuration_status()
    logger.warning(
        "BXK staging startup configuration: auth_enabled=%s, auth_configured=%s, "
        "username_configured=%s, password_configured=%s, session_secret_configured=%s, "
        "preview_mode=%s, live_trading_enabled=%s",
        auth_state["enabled"], auth_state["configured"],
        auth_state["username_configured"], auth_state["password_configured"],
        auth_state["session_secret_configured"], config.BXK_PREVIEW_MODE,
        config.BXK_LIVE_TRADING_ENABLED,
    )
    if config.BXK_PREVIEW_MODE:
        logger.info(
            "BXK preview mode enabled. Background "
            "market/SMS monitors are disabled."
        )
        yield
        return

    try:
        pending_sms = (
            provision_sms_phones_from_environment()
        )

        if pending_sms:
            logger.info(
                "Provisioned %s pending SMS phone "
                "assignment(s).",
                len(pending_sms),
            )
    except Exception:
        logger.exception(
            "Pending SMS phone provisioning failed."
        )

    heartbeat_task = asyncio.create_task(
        run_market_heartbeat(),
        name="bxk-market-heartbeat",
    )

    app.state.market_heartbeat_task = (
        heartbeat_task
    )

    overnight_alert_task = (
        asyncio.create_task(
            run_overnight_alert_monitor(),
            name="bxk-overnight-sms-alerts",
        )
    )

    app.state.overnight_alert_task = (
        overnight_alert_task
    )

    daytime_alert_task = asyncio.create_task(
        run_daytime_alert_monitor(),
        name="bxk-daytime-sms-alerts",
    )

    app.state.daytime_alert_task = (
        daytime_alert_task
    )

    stop_audit_task = asyncio.create_task(run_stop_audit_monitor(), name="bxk-stop-audit")
    app.state.stop_audit_task = stop_audit_task

    try:
        yield
    finally:
        stop_audit_task.cancel()
        try:
            await stop_audit_task
        except asyncio.CancelledError:
            pass
        daytime_alert_task.cancel()
        overnight_alert_task.cancel()
        heartbeat_task.cancel()

        try:
            await daytime_alert_task
        except asyncio.CancelledError:
            pass

        try:
            await overnight_alert_task
        except asyncio.CancelledError:
            pass

        try:
            await heartbeat_task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="BXK Trader Pro",
    version="6.1",
    lifespan=lifespan,
)


@app.exception_handler(RequestValidationError)
async def protect_setup_validation_inputs(request: Request, exc: RequestValidationError):
    if request.url.path == "/api/auth/setup-password":
        # Default validation errors echo input values, including secret fields.
        return JSONResponse(status_code=422, content={"detail": "Enter a setup link and a valid password.", "code": "INVALID_PASSWORD"},
                            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
    return await request_validation_exception_handler(request, exc)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://bxktraderpro.com",
        "https://www.bxktraderpro.com",
        "https://bxk-marketing-preview-production.up.railway.app",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def bxk_authentication_middleware(
    request,
    call_next,
):
    response = await enforce_bxk_authentication(
        request,
        call_next,
    )

    if request.url.path.startswith("/static/") and request.url.path.endswith(".js"):
        response.headers["Cache-Control"] = "no-store"

    if request.url.path in {"/setup-password", "/static/setup-password.html", "/api/auth/setup-password"}:
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'"

    if config.BXK_PREVIEW_MODE:
        response.headers[
            "X-Robots-Tag"
        ] = (
            "noindex, nofollow, noarchive"
        )
        response.headers[
            "Cache-Control"
        ] = "no-store"

    return response


app.include_router(router)

# Integrated regime preview is disabled unless explicitly enabled in staging.
# No broker session or refresh worker is started by mounting this route.
import os as _regime_os
_regime_shadow_runtime = None
if _regime_os.getenv("BXK_REGIME_SHADOW_ENABLED") == "true":
    from bxk_app.authorization import require_owner as _regime_require_owner
    from bxk_app.regime_staging import StagingShadowSettings, create_staging_runtime
    _regime_settings = StagingShadowSettings.from_environment(
        _regime_os.environ, auth_enabled=config.BXK_AUTH_ENABLED,
        preview_mode=config.BXK_PREVIEW_MODE,
        live_trading_enabled=config.BXK_LIVE_TRADING_ENABLED,
    )
    _regime_shadow_runtime = create_staging_runtime(
        _regime_settings, owner_dependency=_regime_require_owner,
    )
    if _regime_shadow_runtime is not None:
        app.include_router(_regime_shadow_runtime.router())

app.mount(
    "/static",
    StaticFiles(directory="static"),
    name="static",
)


@app.get("/product")
def product_page():
    return FileResponse(
        "static/product.html"
    )


@app.get("/support")
def support_page():
    return FileResponse(
        "static/support.html"
    )


@app.get("/review-demo")
def review_demo_page():
    if not config.BXK_REVIEW_DEMO_ENABLED:
        raise HTTPException(
            status_code=404,
            detail="Not found.",
        )

    return FileResponse(
        "static/review-demo.html"
    )


@app.get("/login")
def login_page():
    return FileResponse(
        "static/login.html"
    )


@app.get("/forgot-password")
def forgot_password_page():
    return FileResponse(
        "static/forgot-password.html"
    )


@app.get("/setup-password")
def setup_password_page():
    return FileResponse("static/setup-password.html")


@app.get("/application-access")
def application_access_page():
    return FileResponse(
        "static/application-access.html"
    )


@app.get("/sms-opt-in")
def sms_opt_in_page():
    return FileResponse(
        "static/sms-opt-in.html"
    )


@app.get("/privacy")
def privacy_page():
    return FileResponse(
        "static/privacy.html"
    )


@app.get("/terms")
def terms_page():
    return FileResponse(
        "static/terms.html"
    )


@app.get("/change-password")
def change_password_page():
    return FileResponse(
        "static/change-password.html"
    )


@app.get("/subscription")
def subscription_page():
    return FileResponse(
        "static/subscription.html"
    )


@app.get("/")
def home(
    request: Request,
):
    state = request.query_params.get(
        "state"
    )

    code = request.query_params.get(
        "code"
    )

    error = request.query_params.get(
        "error"
    )

    if (
        state
        and (
            code
            or error
        )
    ):
        callback_url = (
            "/api/broker-connection/"
            "schwab/callback"
        )

        query = request.url.query

        if query:
            callback_url = (
                f"{callback_url}?{query}"
            )

        return RedirectResponse(
            url=callback_url,
            status_code=303,
        )

    import os
    from pathlib import Path
    from fastapi.responses import HTMLResponse
    from bxk_app.authorization import require_owner
    html = Path("static/production-dashboard.html").read_text()
    links = '<a id="messagesLink" href="/messages" style="color:#164986;background:#e6f2ff;border:1px solid #8db9ec;border-radius:10px;padding:12px 16px;font-weight:700;text-decoration:none">Messages <span id="messagesUnread"></span></a>'
    if os.getenv("BXK_WORKBENCH_PREVIEW_ENABLED", "").strip().lower() == "true":
        try:
            require_owner(request)
        except HTTPException:
            pass
        else:
            links += '<a href="/workbench" style="color:#164986;background:#e6f2ff;border:1px solid #8db9ec;border-radius:10px;padding:12px 16px;font-weight:700;text-decoration:none">Trade Workbench · Preview</a>'
    html = html.replace("</header>", links + "</header>", 1)
    html = html.replace("</body>", '<script src="/static/messages-badge.js?v=1" defer></script></body>')
    if _regime_shadow_runtime is not None:
        html = _regime_shadow_runtime.dashboard_html(html, request)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})



@app.get("/workbench", include_in_schema=False)
def workbench_preview_page(request: Request):
    from bxk_app.workbench_preview import workbench_page
    return workbench_page(request)


from bxk_app.routes.workbench_preview import router as workbench_preview_router
app.include_router(workbench_preview_router)
