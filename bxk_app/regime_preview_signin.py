"""Optional dedicated owner-only sign-in; no broker or account management."""
from collections import deque
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs, urlsplit

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from bxk_app.regime_shadow_http import owner_uuid

MAX_BODY = 4096
LOGIN_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>BXK Regime Preview · Owner sign-in</title>
<style>body{font:16px system-ui;max-width:420px;margin:10vh auto;padding:24px}
label,input,button{display:block;width:100%;box-sizing:border-box;margin:12px 0}
input,button{font:inherit;padding:12px}button{cursor:pointer}</style></head>
<body><h1>BXK Regime Preview</h1><p>Dedicated staging owner access only.</p>
<form method="post" action="/login">
<label>Username<input name="username" autocomplete="username" required maxlength="100"></label>
<label>Password<input name="password" type="password" autocomplete="current-password" required maxlength="512"></label>
<button type="submit">Sign in</button></form></body></html>"""


def valid_origin(origin):
    try:
        p = urlsplit(origin or "")
        return (p.scheme == "https" and bool(p.hostname) and p.netloc == p.hostname
                and not p.path and not p.query and not p.fragment)
    except ValueError:
        return False


def add_owner_signin(app, *, origin, owner_id, authenticate, issue, cookie,
                     ttl_seconds, clock=monotonic):
    """Mount optional login only with explicit HTTPS origin and verified scope.

    Global bounded per-process login-attempt window (single staging replica).
    No proxy-supplied IP trust, account enumeration response, or credential logs.
    """
    if not (valid_origin(origin) and owner_uuid(owner_id)
            and callable(authenticate) and callable(issue)
            and type(ttl_seconds) is int and 0 < ttl_seconds <= 3600):
        raise ValueError("Invalid preview login configuration")
    attempts = deque()
    lock = Lock()

    def require_origin(request):
        if request.headers.get("origin") != origin:
            raise HTTPException(403, "Preview origin denied")

    def admit():
        with lock:
            now = clock()
            while attempts and now - attempts[0] >= 60:
                attempts.popleft()
            if len(attempts) >= 5:
                raise HTTPException(429, "Try again later", headers={"Retry-After": "60"})
            attempts.append(now)

    @app.get("/login")
    def form():
        return HTMLResponse(LOGIN_HTML)

    @app.post("/login")
    async def login(request: Request):
        require_origin(request)
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/x-www-form-urlencoded":
            raise HTTPException(415, "Unsupported form")
        admit()
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BODY:
                raise HTTPException(413, "Form too large")
            body.extend(chunk)
        try:
            fields = parse_qs(body.decode("utf-8"), strict_parsing=True,
                              keep_blank_values=True, max_num_fields=2)
            if set(fields) != {"username", "password"} or any(len(v) != 1 for v in fields.values()):
                raise ValueError
            username, password = fields["username"][0], fields["password"][0]
            if not (0 < len(username) <= 100 and 0 < len(password) <= 512):
                raise ValueError
        except (ValueError, UnicodeError):
            raise HTTPException(400, "Invalid form") from None

        def sign_in():
            result = authenticate(username, password)
            if (not isinstance(result, dict) or result.get("authenticated") is not True
                    or owner_uuid(result.get("user_id")) != owner_uuid(owner_id)
                    or result.get("role") != "OWNER"
                    or result.get("must_change_password") is not False
                    or type(result.get("session_version")) is not int
                    or result["session_version"] < 0):
                return None
            return issue(str(owner_uuid(owner_id)), expected_session_version=result["session_version"])

        try:
            token = await run_in_threadpool(sign_in)
        except Exception:
            token = None
        if not isinstance(token, str) or not token:
            raise HTTPException(401, "Invalid username or password")
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(cookie, token, max_age=ttl_seconds, path="/",
                            secure=True, httponly=True, samesite="strict")
        return response

    @app.post("/logout")
    def logout(request: Request):
        require_origin(request)
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(cookie, path="/", secure=True, httponly=True, samesite="strict")
        return response
