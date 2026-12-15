"""Dedicated preview process entrypoint; never imports the trading application.

Do not start publicly before separate identity database and sign-in approval.
"""
import os

from bxk_app import config
from bxk_app.regime_preview_app import create_preview_app
from bxk_app.regime_staging import StagingShadowSettings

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

def verify(token):
    from bxk_app.services.auth_service import verify_session_token
    return verify_session_token(token)

app = create_preview_app(settings=settings, standalone_enabled=enabled,
                         session_verifier=verify)
