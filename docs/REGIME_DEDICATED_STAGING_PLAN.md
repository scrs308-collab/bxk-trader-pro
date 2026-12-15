# Dedicated regime staging readiness plan

Status: branch-only; no Railway resources created or altered. Existing
Workbench staging tracks a different branch and entrypoint; do not repoint it.
The full application smoke checks use the actual `server:app` with isolated
synthetic session results, preview mode, no credentials and blocked network.

## Separate preview boundary

Proposed dedicated service: bxk-regime-preview in a distinct Railway staging
environment/project. Deploy only after explicit approval and all prerequisites.
Do not use the regular `scripts/start_runtime.py` entrypoint (it selects the
existing Workbench or main server). Do not run its regular
`scripts/prepare_runtime.py` against shared data (it may run migrations).
The dedicated service must expose no order, dry-run, scanner, webhook,
billing, broker-connect or credential collection endpoints.

Implementation sequence:
1. Use a separate allowlisted ASGI entrypoint. Default disabled; require the
   explicit standalone flag and all existing regime staging gates. Disable
   automatic deployment and public access until verified.
2. Provision a disposable, dedicated staging identity database and independent
   signing secret. Never reference the production database or shared secrets.
   Verify exact owner UUID, DATABASE auth, role, active status, session revision
   and password-change state. No legacy CONFIG fallback, anonymous access,
   shared production cookies or public account creation.
3. Reuse the existing session verification service rather than create a second
   authentication scheme. Use dedicated cookie at separate hostname, secure,
   HttpOnly, SameSite strict, short lifetime. Review stage sign-in and rate
   limiting separately before enabling internet access.
4. Start with empty snapshot cache and no acquisition credentials; verify
   WAIT / NO DATA, no polling when collapsed, private/no-store responses,
   session denial and revocation. Route inventory must prove no order paths.
5. After approval, configure only staging-scoped market-read credentials with
   provider entitlement and redisplay permission verified. Confirm actual
   DXLink SPX/VIX/VIX1D candle symbols, timestamp semantics, closed-bar
   completeness, market-calendar review and data freshness. No automated
   execution, no production account access, no account order tokens.
6. Record matched-time comparisons against TradingView and legacy BXK;
   classify divergences rather than tune for a larger score. Keep all scores
   observational and separate from 0DTE/1DTE order eligibility.

## Implemented standalone scaffold

- `regime_preview.py:app`: explicitly separate entrypoint, disabled unless
  `BXK_REGIME_ISOLATED_STAGING=true`, database configured, cookie security
  enabled, session TTL at most 3600 seconds and all regime staging gates pass.
  The staging operator must separately verify DB isolation (a configured URL
  alone does not prove isolation). No import of the main trading app.
- `bxk_app/regime_preview_app.py`: four GET-only routes: health, owner-only
  dashboard, owner-only exact chart asset allowlist, owner-only snapshot.
  Private dedicated cookie `__Host-bxk_regime_preview`, current DB session
  verifier, exact owner UUID, password-change deny; no schema UI, no POST
  routes and no sign-in or token creation. A production cookie is ignored.
- `tests/test_regime_preview_app.py`: route inventory, disabled and wrong
  environment, owner scope, private assets, no data, denied POST.
- This scaffold is intentionally **not a usable signed-in hosted service yet**:
  dedicated sign-in, real DB integration and credential provisioning are
  still pending. Do not expose or deploy it.
- Future explicit start command: `python -m uvicorn regime_preview:app --host 0.0.0.0 --port "$PORT"`.
  No automated runtime preparation.

## Acceptance/rollback

- Actual full runtime regression green with repository dependency constraints;
  browser and SDK regression green; no errors silently waived.
- Dedicated stage authentication and route inventory tested offline and
  verified separately against real stage database before enabling access.
- External provider calls disabled until entitlement and permissions approved.
- Deployment approval must identify exact commit, separate service, separate
  database and rollback target; no change to existing Workbench or production.
- Rollback: disable standalone/regime flags and stop only the dedicated service;
  no database or production rollback required. Existing trader unaffected.

## Current validation limits

The full app test boundary replaces the verified-session result, not the actual
middleware, role checks, dashboard rendering or route. It does not prove real
staging credentials, database wiring, market data entitlement or performance.
The dependency lock specifies tastytrade 13.2.3; earlier browser CI exercised
13.0.0. The new full-app CI asserts the locked SDK model surface and executes
the full offline pytest suite. Browser CI remains separate.

## Owner sign-in and default launcher protection (next milestone)

The preview sign-in is additionally gated by BXK_REGIME_SIGNIN_ENABLED=true,
an exact HTTPS BXK_REGIME_PREVIEW_ORIGIN, and fixed Railway project,
environment and service identities. The database must use its dedicated
private hostname postgres.railway.internal and database railway,
with no URL query overrides. Do not copy production credentials or data.
The dedicated managed Railway Postgres service has been provisioned with the
verified private hostname and database name above. Use the service reference
`${{Postgres.DATABASE_URL}}` on the preview app, never a copied URL or production
credential. The standalone flags remain off pending staged launch approval.

The optional sign-in routes are GET/POST /login and POST /logout only. Login
uses existing database password verification and revision-bound sessions;
no CONFIG fallback, arbitrary user, or account creation via HTTP. The
dedicated cookie remains Secure, HttpOnly, SameSite=Strict, host-only, with
30-minute configured TTL. Origin checks apply to POST login/logout. The
bounded per-process rate limit (five attempts per minute, all clients) is
intended for one private staging replica; a distributed/public rollout
requires a separate reviewed limiter. Logout clears the cookie; copied tokens
remain valid until expiration or server-side session revision revocation.
Do not expose to the public before verifying these limitations.

An operator must explicitly run `python -m tools.regime_preview_bootstrap`
in the verified dedicated staging service with sign-in disabled. It refuses
other environments and noninteractive input, creates only users and
user_subscriptions tables, refuses any existing identity, and prompts for a
unique staging password. No production migrations or automatic startup
bootstrap. The new database must be provisioned separately, and the owner UUID
and independent session signing secret configured before bootstrap. Do not
paste passwords into chat or commit secrets. No broker connection is involved.

The normal Railway launcher now selects the dedicated preview only when the
exact hosting IDs and explicit safe flags match. If any dedicated ID or flag
is present but inconsistent, it raises before normal app launch or migrations.
The regular Workbench and production launcher paths are preserved. Tests
exercise those branches and the no-predeploy behavior. This addresses the
deprecated custom config-file setting without replacing the default config
for the main application. The separate service's explicit start command
should still be retained and verified.

New tests: test_regime_preview_signin.py, test_regime_runtime_guard.py,
and extended test_regime_preview_database.py (actual DB password, signed
cookie and revocation in fresh SQLite process). They do not provision or
verify hosted PostgreSQL or real market-data access.
