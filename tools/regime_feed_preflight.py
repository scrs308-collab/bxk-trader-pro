"""One-shot, operator-run quote entitlement discovery. No WS or persistence."""
import asyncio
import getpass
import os
import sys
import warnings

from bxk_app.regime_preview_boundary import hosted_boundary
from bxk_app.regime_readonly_feed import _request_quote


def allowed(env):
    return (hosted_boundary(env, env.get("DATABASE_URL", ""))
            and env.get("BXK_PREVIEW_MODE") == "true"
            and env.get("BXK_REGIME_ISOLATED_STAGING") == "true"
            and env.get("BXK_REGIME_SIGNIN_ENABLED") == "true"
            and env.get("BXK_LIVE_TRADING_ENABLED") == "false"
            and env.get("BXK_REGIME_FEED_ENABLED", "false") == "false")


async def discovery(secret, refresh, *, client_factory=None):
    quote, scope_status = await _request_quote(secret=secret, refresh=refresh,
                                              client_factory=client_factory)
    # Explicit allowlist only; never serialize provider objects or errors.
    return {"scope": scope_status, "level": "api", "endpoint": quote["dxlink-url"]}


def main():
    if not allowed(os.environ):
        raise SystemExit("Refused: isolated preview with feed and trading disabled required.")
    if not sys.stdin.isatty():
        raise SystemExit("Refused: interactive terminal required.")
    print("This check exchanges a dedicated grant and requests one quote token.")
    print("No streaming, account endpoints, storage, or orders.")
    if input("Separate READ-only grant and permission to request quote token confirmed? Type YES: ") != "YES":
        raise SystemExit("Cancelled.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            secret = getpass.getpass("Dedicated client secret: ")
            refresh = getpass.getpass("Dedicated refresh token: ")
        result = asyncio.run(discovery(secret, refresh))
    except (Exception, KeyboardInterrupt):
        # Provider error text and tracebacks could contain secrets.
        raise SystemExit("Preflight failed or cancelled; no provider payload printed.") from None
    print("OAuth scope:", result["scope"])
    print("Quote entitlement level:", result["level"])
    print("Quote endpoint:", result["endpoint"])
    print("REST preflight passed; symbols, display rights and cadence still require review.")
    print("Feed remains disabled.")


if __name__ == "__main__":
    main()
