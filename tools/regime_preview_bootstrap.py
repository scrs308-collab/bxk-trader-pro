"""One-time operator-run isolated owner provisioning. Never auto-run on boot.

Run only inside the verified dedicated Railway app service, after the separate
private DB exists. Password is entered interactively, never a CLI argument.
"""
import getpass
import os
import uuid

from bxk_app import config
from bxk_app.regime_preview_boundary import hosted_boundary


def main():
    if not (hosted_boundary(os.environ, config.DATABASE_URL)
            and config.BXK_PREVIEW_MODE and not config.BXK_LIVE_TRADING_ENABLED
            and os.environ.get("BXK_REGIME_ISOLATED_STAGING") == "true"
            and os.environ.get("BXK_REGIME_SIGNIN_ENABLED") != "true"):
        raise SystemExit("Not an approved isolated bootstrap environment")
    import sys
    if not sys.stdin.isatty():
        raise SystemExit("Interactive terminal required")
    from sqlalchemy import select
    from bxk_app.database import get_engine, get_session_factory
    from bxk_app.db_models.user import User, UserRole
    from bxk_app.db_models.subscription import UserSubscription
    from bxk_app.services.system_settings_service import hash_app_password
    owner_id = uuid.UUID(os.environ["BXK_REGIME_SHADOW_OWNER_UUID"])
    if not owner_id.int:
        raise SystemExit("Invalid owner UUID")
    username = input("Dedicated staging username: ").strip()
    email = input("Dedicated staging email: ").strip()
    password = getpass.getpass("New unique staging password: ")
    confirm = getpass.getpass("Confirm staging password: ")
    if not (0 < len(username) <= 100 and 0 < len(email) <= 320
            and 16 <= len(password) <= 512 and password == confirm):
        raise SystemExit("Invalid or mismatched staging credentials")
    engine = get_engine()
    User.__table__.create(engine, checkfirst=True)
    UserSubscription.__table__.create(engine, checkfirst=True)
    with get_session_factory()() as db:
        if db.scalar(select(User.id).limit(1)) is not None:
            raise SystemExit("Database already contains an identity; refusing to modify")
        db.add(User(id=owner_id, username=username, email=email,
                    password_hash=hash_app_password(password), role=UserRole.OWNER,
                    is_active=True, must_change_password=False, broker_oauth_enabled=False))
        db.commit()
    print("Dedicated staging owner created; sign-in remains disabled.")


if __name__ == "__main__":
    main()
