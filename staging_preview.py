"""Isolated staging UI with its own login; never imports trading, DB or broker modules."""
import base64
import asyncio
from contextlib import asynccontextmanager
import hashlib
import hmac
import os
import secrets
import time
from pathlib import Path

from fastapi import FastAPI, Request, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pydantic import StrictBool

ROOT = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def reconciliation_lifespan(application):
    # This ledger contains synthetic attempts only; startup never contacts a broker.
    preview_ok = os.getenv("BXK_PREVIEW_MODE", "").strip().lower() == "true"
    live_off = os.getenv("BXK_LIVE_TRADING_ENABLED", "").strip().lower() == "false"
    print(f"STAGING_SAFETY preview_enabled={preview_ok} live_trading_disabled={live_off} submission_route_available=False", flush=True)
    from staging_reconciliation import Ledger
    try:
        Ledger().recover_inflight()
        application.state.reconciliation_ready = True
    except HTTPException:
        application.state.reconciliation_ready = False
    from staging_certification_worker import CertificationWorker, run_worker
    worker, stop = CertificationWorker(), asyncio.Event()
    application.state.certification_worker = worker
    task = asyncio.create_task(run_worker(worker, stop))
    try:
        yield
    finally:
        stop.set()
        try:
            await asyncio.wait_for(task, timeout=20)
        except asyncio.TimeoutError:
            task.cancel()


app = FastAPI(title="BXK Trade Workbench Staging", lifespan=reconciliation_lifespan)
COOKIE = "bxk_staging_session"
TTL = 43200


def _configured():
    return bool(os.getenv("BXK_APP_USERNAME") and os.getenv("BXK_APP_PASSWORD_HASH")
                and os.getenv("BXK_SESSION_SECRET") and os.getenv("BXK_AUTH_ENABLED", "").lower() == "true")


def _verify_password(password):
    try:
        scheme, count, salt, digest = os.environ["BXK_APP_PASSWORD_HASH"].split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        rounds = int(count)
        if not 100000 <= rounds <= 2000000:
            return False
        raw_salt = base64.urlsafe_b64decode(salt)
        expected = base64.urlsafe_b64decode(digest)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), raw_salt, rounds)
        return hmac.compare_digest(actual, expected)
    except (KeyError, ValueError, TypeError):
        return False


def _token():
    expiry = int(time.time()) + TTL
    nonce = secrets.token_urlsafe(18)
    payload = f"{expiry}:{nonce}"
    signature = hmac.new(os.environ["BXK_SESSION_SECRET"].encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}:{signature}"


def _authorized(request):
    token = request.cookies.get(COOKIE, "")
    try:
        expiry, nonce, signature = token.split(":", 2)
        if int(expiry) <= time.time():
            return False
        payload = f"{expiry}:{nonce}"
        expected = hmac.new(os.environ["BXK_SESSION_SECRET"].encode(), payload.encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature, expected)
    except (KeyError, ValueError):
        return False


@app.middleware("http")
async def staging_auth(request: Request, call_next):
    path = request.url.path
    if path == "/health":
        return await call_next(request)
    if not _configured():
        return JSONResponse({"detail": "Staging authentication is not fully configured."}, status_code=503)
    if path in {"/login", "/api/auth/login"}:
        return await call_next(request)
    if not _authorized(request):
        if path.startswith("/api/") or path.startswith("/static/"):
            return JSONResponse({"detail": "Sign in required."}, status_code=401)
        return RedirectResponse("/login", status_code=303)
    if path == "/static/index.html" and _closing_pressure_enabled():
        return RedirectResponse("/", status_code=303, headers={"Cache-Control": "no-store"})
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


app.mount("/static", StaticFiles(directory=str(ROOT)), name="static")


@app.get("/health")
def health():
    return {"status": "ok", "mode": "isolated-staging", "auth_configured": _configured(), "market_data_configured": bool(os.getenv("TASTYTRADE_CLIENT_SECRET") and os.getenv("TASTYTRADE_REFRESH_TOKEN"))}


@app.get("/api/workbench/runtime-safety")
def runtime_safety():
    """Authenticated read-only safety flags. Never returns credentials or identifiers."""
    preview = os.getenv("BXK_PREVIEW_MODE", "").strip().lower() == "true"
    disabled = os.getenv("BXK_LIVE_TRADING_ENABLED", "").strip().lower() == "false"
    return {"environment": "isolated-staging", "preview_enabled": preview,
            "live_trading_disabled": disabled, "safety_ready": preview and disabled,
            "order_submission_available": False}


@app.get("/login")
def login_page():
    return FileResponse(ROOT / "login.html", headers={"Cache-Control": "no-store"})


class Credentials(BaseModel):
    username: str
    password: str


@app.post("/api/auth/login")
def login(credentials: Credentials):
    username = os.getenv("BXK_APP_USERNAME", "")
    # Always perform password verification before comparing username.
    password_ok = _verify_password(credentials.password)
    username_ok = hmac.compare_digest(credentials.username.encode(), username.encode())
    if not (username_ok and password_ok):
        return JSONResponse({"detail": "Invalid username or password."}, status_code=401)
    response = JSONResponse({"authenticated": True, "must_change_password": False})
    response.set_cookie(COOKIE, _token(), max_age=TTL, httponly=True, secure=True, samesite="strict", path="/")
    return response


@app.get("/api/auth/status")
def auth_status():
    return {"enabled": True, "configured": True, "authenticated": True,
            "username": os.getenv("BXK_APP_USERNAME"), "role": "OWNER"}


@app.post("/api/auth/logout")
def logout():
    response = JSONResponse({"authenticated": False})
    response.delete_cookie(COOKIE, path="/")
    return response



_CLOSING_PRESSURE_PANEL = '''<details open id="closing-pressure-panel" data-owner-only="true" style="margin:16px 0;">
  <summary style="cursor:pointer;font-weight:700;padding:10px 0">SPX Closing Pressure · Experimental replay</summary>
  <div style="margin:8px 0 14px;padding:12px 16px;border:1px solid currentColor;border-radius:8px;">
    <p style="margin:0 0 4px;">Historical replay · 3:55 p.m. ET</p>
    <div role="status" aria-live="polite" aria-atomic="true">
      <p style="margin:0;font-size:1.6rem;font-weight:750;"><span id="cp-arrow" aria-hidden="true">—</span> <span id="cp-headline">Not run yet</span></p>
      <p id="cp-result" style="margin:4px 0 0;">Select both CSVs and a session date.</p>
    </div>
  </div>
  <p>Live signal unavailable. Replay 3:55 p.m. ET on a full trading day with 1-minute TradingView exports. Use SPX and ES; include ES Volume for context. ES1! roll periods can distort the volume comparison.</p>
  <p>Your files stay in this browser. Research only; does not affect orders or trade rules.</p>
  <p><label>SPX CSV <input type="file" accept=".csv,text/csv" id="cp-spx"></label></p>
  <p><label>ES CSV <input type="file" accept=".csv,text/csv" id="cp-es"></label></p>
  <p><label>Session date (Eastern) <input type="date" id="cp-day"></label></p>
  <button type="button" id="cp-run">Run replay</button>
</details>'''
_CLOSING_PRESSURE_ASSET = Path(__file__).resolve().parent / "workbench_closing_pressure_replay.js"


def _closing_pressure_enabled():
    return (
        os.getenv("RAILWAY_ENVIRONMENT_NAME") == "staging"
        and os.getenv("RAILWAY_ENVIRONMENT_ID") == "2a6477a2-46b9-48fa-9962-4c0ae60fb52a"
        and os.getenv("RAILWAY_PROJECT_ID") == "dac1ba61-75ef-4892-b748-c1d137dbc0d9"
        and os.getenv("RAILWAY_SERVICE_ID") == "3031cca2-44d6-4608-9f06-1d3998e14dbf"
        and os.getenv("BXK_PREVIEW_MODE", "").strip().lower() == "true"
        and os.getenv("BXK_LIVE_TRADING_ENABLED", "").strip().lower() == "false"
    )


@app.get("/api/workbench/closing-pressure-replay.js", include_in_schema=False)
def closing_pressure_asset():
    if not _closing_pressure_enabled():
        raise HTTPException(404, "Not found")
    return FileResponse(_CLOSING_PRESSURE_ASSET, media_type="application/javascript")


@app.get("/")
def index():
    index_file = ROOT / "index.html"
    headers = {"Cache-Control": "no-store"}
    if _closing_pressure_enabled():
        html = index_file.read_text(encoding="utf-8")
        anchor = '<div class="card-label">TRADE WORKBENCH</div>'
        if html.count(anchor) == 1 and html.count("</body>") == 1 and 'id="closing-pressure-panel"' not in html:
            script = '<script src="/api/workbench/closing-pressure-replay.js" defer></script>'
            html = html.replace(anchor, anchor + _CLOSING_PRESSURE_PANEL, 1)
            html = html.replace("</body>", script + "</body>", 1)
            return HTMLResponse(html, headers=headers)
    return FileResponse(index_file, headers=headers)


@app.get("/api/workbench/expirations")
def workbench_expirations():
    """Owner-authenticated, read-only SPXW expiration discovery."""
    from staging_market_data import get_expirations
    return get_expirations()


@app.get("/api/workbench/spx-reference")
def workbench_spx_reference():
    """Fetch a timestamp-verified SPX index reference quote from tastytrade."""
    from staging_market_data import get_spx_reference
    return get_spx_reference()


@app.get("/api/workbench/quotes")
def workbench_quotes(
    expiration: str = Query(..., pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"),
    min_strike: float = Query(..., gt=0),
    max_strike: float = Query(..., gt=0),
):
    """Read-only, bounded bid/ask retrieval. No order/account methods."""
    from staging_market_data import get_quotes
    return get_quotes(expiration, min_strike, max_strike)


class PreviewLeg(BaseModel):
    symbol: str
    action: str


class WorkbenchDryRun(BaseModel):
    legs: list[PreviewLeg]
    quantity: int = Field(1, ge=1, le=1)
    limit_price: float = Field(..., gt=0, le=100)


@app.post("/api/workbench/order-dry-run")
def workbench_order_dry_run(payload: WorkbenchDryRun):
    """Authenticated broker dry-run only; never creates or submits an order."""
    from staging_order_preview import preview
    return preview(payload)


class ConfirmationRequest(WorkbenchDryRun):
    confirmation_token: str = Field(..., min_length=20, max_length=128)


@app.post("/api/workbench/confirmation-issue")
def issue_confirmation(payload: WorkbenchDryRun):
    """Re-run broker validation and issue a short-lived simulation-only token."""
    from staging_order_preview import preview
    from staging_confirmation import issue
    result = preview(payload)
    return issue(payload, result)


@app.post("/api/workbench/confirmation-consume")
def consume_confirmation(payload: ConfirmationRequest):
    """Consume one-time token; intentionally has no broker order submission."""
    from staging_confirmation import consume
    return consume(payload, payload.confirmation_token)


@app.post("/api/workbench/confirmation-receipt")
def confirmation_receipt(payload: ConfirmationRequest):
    """Owner-authenticated persisted simulation evidence, without broker access."""
    from staging_confirmation import receipt
    return receipt(payload, payload.confirmation_token)


@app.post("/api/workbench/reconciliation-rehearsal")
def reconciliation_rehearsal():
    """Owner-authenticated synthetic fault scenarios; no external network calls."""
    from staging_reconciliation_rehearsal import run
    return run()


@app.get("/api/workbench/reconciliation-rehearsal/{intent}")
def reconciliation_rehearsal_receipt(intent: str):
    from uuid import UUID
    from staging_reconciliation_rehearsal import receipt
    try:
        UUID(intent)
    except ValueError:
        raise HTTPException(400, "Invalid rehearsal receipt") from None
    return receipt(intent)


@app.post("/api/workbench/reconciliation-rehearsal/{intent}/attempt")
def reconciliation_rehearsal_attempt(intent: str):
    """Synthetic duplicate-attempt test. Always has no broker transport."""
    from staging_reconciliation import Ledger
    Ledger().begin_attempt(intent)
    return {"synthetic_data": True, "submitted": False, "attempt_reserved": True}


@app.get("/api/workbench/reconciliation-status")
def certification_reconciliation_status():
    """Owner-only durable status. This route performs no broker requests."""
    from staging_certification_worker import CertificationWorker
    worker = getattr(app.state, "certification_worker", None)
    return (worker if worker is not None else CertificationWorker()).status()


def owner_review_service():
    from staging_certification_worker import CertificationWorker
    from staging_owner_review import OwnerReview
    worker = getattr(app.state, "certification_worker", None)
    return OwnerReview(worker if worker is not None else CertificationWorker())


def require_review_origin(request):
    from urllib.parse import urlsplit
    expected = urlsplit(os.getenv("BXK_PUBLIC_APP_URL", str(request.base_url)))
    origin = urlsplit(request.headers.get("origin", ""))
    if origin.scheme != expected.scheme or origin.netloc != expected.netloc or origin.path not in ("", "/") or origin.query or origin.fragment:
        raise HTTPException(403, "Owner review requires a same-origin request")


@app.get("/api/workbench/owner-review/{intent}")
def owner_review_detail(intent: str):
    return owner_review_service().detail(intent)


@app.post("/api/workbench/owner-review/{intent}/refresh")
def owner_review_refresh(intent: str, request: Request):
    require_review_origin(request)
    return owner_review_service().refresh(intent)


class OwnerResolution(BaseModel):
    review_id: str = Field(..., min_length=36, max_length=36)
    decision: str
    note: str = Field(..., min_length=20, max_length=500)
    acknowledged: StrictBool


@app.post("/api/workbench/owner-review/{intent}/resolve")
def owner_review_resolve(intent: str, payload: OwnerResolution, request: Request):
    require_review_origin(request)
    return owner_review_service().resolve(intent, payload.review_id, payload.decision, payload.note,
                                          payload.acknowledged, os.environ["BXK_APP_USERNAME"])


@app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
def disabled_api(path: str):
    return JSONResponse(
        {"detail": "Isolated staging: market data and trading APIs are disabled."},
        status_code=503,
    )
