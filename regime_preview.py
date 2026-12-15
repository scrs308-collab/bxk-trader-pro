"""Dedicated preview process entrypoint; never imports the trading application.

Do not start publicly before separate identity database and sign-in approval.
"""
import os

from bxk_app import config
from bxk_app.regime_preview_app import create_preview_app
from bxk_app.regime_staging import StagingShadowSettings
from bxk_app.regime_preview_boundary import hosted_boundary
from bxk_app.regime_preview_signin import valid_origin

settings = StagingShadowSettings.from_environment(
    os.environ, auth_enabled=config.BXK_AUTH_ENABLED,
    preview_mode=config.BXK_PREVIEW_MODE,
    live_trading_enabled=config.BXK_LIVE_TRADING_ENABLED,
)
enabled = (
    os.environ.get("BXK_REGIME_ISOLATED_STAGING") == "true"
    and bool(config.DATABASE_URL)
    and config.BXK_AUTH_COOKIE_SECURE
    and 0 < config.BXK_SESSION_TTL_SECONDS <= 3600
)

# On Railway enforce the dedicated project, environment, service and private
# database boundary. Local offline synthetic tests have no Railway project ID.
hosted = any(os.environ.get(k) for k in ("RAILWAY_PROJECT_ID", "RAILWAY_SERVICE_ID", "RAILWAY_ENVIRONMENT_ID"))
boundary_ok = hosted_boundary(os.environ, config.DATABASE_URL)
if hosted and not boundary_ok:
    enabled = False

signin = None
if os.environ.get("BXK_REGIME_SIGNIN_ENABLED") == "true":
    origin = os.environ.get("BXK_REGIME_PREVIEW_ORIGIN", "")
    if not (enabled and boundary_ok and valid_origin(origin)):
        enabled = False
    else:
        from bxk_app.services.auth_service import authenticate_database_credentials, create_database_session_token
        signin = dict(origin=origin, authenticate=authenticate_database_credentials,
                      issue=create_database_session_token, ttl_seconds=config.BXK_SESSION_TTL_SECONDS)

def verify(token):
    from bxk_app.services.auth_service import verify_session_token
    return verify_session_token(token)

feed_runner = None
if enabled and settings.allowed and signin is not None and os.environ.get("BXK_REGIME_FEED_ENABLED") == "true":
    from bxk_app.regime_readonly_feed import build_feed_runner
    try:
        feed_runner = build_feed_runner(os.environ, config.DATABASE_URL)
    except (ValueError, TypeError, KeyError, OverflowError):
        # Invalid or expired trial config keeps authenticated preview healthy,
        # with an unavailable snapshot. Never log credentials/config.
        from bxk_app.regime_shadow_service import unavailable, utc
        async def invalid_trial(runtime):
            runtime.cache.publish(runtime.cache.owner_user_id,
                unavailable("TRIAL_CONFIGURATION_INVALID_OR_EXPIRED", utc(runtime.cache.clock())))
        feed_runner = invalid_trial

app = create_preview_app(settings=settings, standalone_enabled=enabled,
                         session_verifier=verify, signin=signin, feed_runner=feed_runner)
