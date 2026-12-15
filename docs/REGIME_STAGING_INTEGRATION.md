# Regime staging integration — default-off host wiring

## Source mapping

- `bxk_app/regime_cash_calendar.py`: fixed cash-market scheduled calendar,
  2026–2027 only; NYSE and Cboe equities public dates cross-checked.
  Cash session 09:30–16:00 ET, documented early closes 13:00 ET.
  Holiday/weekend exclusion, DST, warmup across calendar year, bounded
  years, same-day 12-hour explicit review attestation, no silent fallback.
  This is NOT the index-options trading session (index option RTH can
  extend to 16:15), expiration calendar, or trade permission. Do not use
  this for 1DTE, settlement, overnight exposure or execution gates.
  Emergency closures/special sessions must be verified by the operator;
  static schedules alone are not live proof. Calendar version applies
  only to dates through 2027; refresh from authoritative sources annually.
- `bxk_app/regime_staging.py`: default-off staging runtime, scoped
  DATABASE OWNER UUID, empty private cache, narrow GET route, explicit
  internal refresh only, same-day reviewed calendar required.
- `bxk_app/main.py`: branch-only conditional mount after existing router,
  and server-side insertion of a fixed collapsible SPX-only observation
  panel after the existing dashboard main grid. Existing dashboard HTML,
  scanner, selectors, broker connection, existing routes and execution
  guards unchanged. No credential loading, no worker start, no scheduler.
- `static/regime-shadow-mount.js`: starts existing read-only controller only
  when user expands the staging panel; stops/clears on collapse or pagehide,
  rechecks on pageshow. No strategy or selected-underlying hooks.
- `tests/test_regime_staging.py`: supported calendar, holidays, DST, cross-year
  warmup, staging gates/auth scope, synthetic worker-to-cache-to-HTTP response.
- `tests/test_regime_staging_browser.py`: actual Chromium test of server-
  composed staging panel, intercepted synthetic data; no requests while
  collapsed, GET after expansion, clean clear on collapse, unchanged legacy
  mock trade control. No real application or external network.

## Explicit gates (all required)

    BXK_REGIME_SHADOW_ENABLED=true
    RAILWAY_ENVIRONMENT_NAME=staging
    BXK_AUTH_ENABLED=true
    BXK_PREVIEW_MODE=true
    BXK_LIVE_TRADING_ENABLED=false
    BXK_REGIME_SHADOW_OWNER_UUID=<verified database owner UUID>

Platform-provided environment name must be exactly staging; missing,
different or production names deny. Do not override platform environment
metadata. The actual configuration booleans must be true/true/false
respectively, and the owner UUID must parse. Feature remains absent if any
gate fails. Route and markup require the existing require_owner dependency
plus DATABASE authentication and exact owner UUID; CONFIG legacy owner,
other owners, viewers, beta, anonymous and auth-disabled sessions denied.
The raw existing production dashboard HTML does not include the panel.

Stage mounting alone yields no data; the cache is intentionally empty.
Neither mount nor dashboard GET starts live acquisition. The actual
credentialed read-only streamer context, permission callbacks, provider
symbol mapping, current exchange review, and approved capture rate must
be configured separately by the authorized operator. Internal explicit
`refresh_once` requires current CalendarReview and permission callback.
No external request or public write endpoint can start acquisition.

## Calendar sources

NYSe: https://www.nyse.com/trade/hours-calendars
Cboe equities: https://www.cboe.com/about/hours/
Cboe options: https://www.cboe.com/about/hours/us-options

## Verification and remaining gates

Local 85 tests discovered: 78 passed, 7 skipped (six browser and SDK).
Branch-only CI includes all 85 checks with real Chromium and actual
SDK 13.0.0 model test. Main app syntax checked; actual full app startup,
real auth middleware session, platform staging environment, production
data or broker orders have not been tested. The synthetic host injects a
test-only owner dependency and does not import the production app.

Next: secure entitlement and redisplay verification, real authorized
staging-specific Candle subscription mapping, actual feed observation
using the explicit refresh path, then comparison against legacy and
TradingView at matched times. Validate full app in isolated staging
before any merge or deployment. No production change authorized.

## Verified final CI and Railway read-only discovery

GitHub Actions run 49441988779 at commit 6f6e0cf0ef5a69e8d743f52647303fb7e7b29f52
completed successfully: **85 tests passed**, including six actual Chromium
browser checks and one actual installed SDK test. The initial new panel-close
assertion timed out. Observing the open attribute and making the synthetic
HTML/JS responses explicitly UTF-8 resolved it; browser test now verifies
underlying snapshot cleared and score placeholder after both keyboard and
pointer collapse, plus reopening without accumulating requests.

Read-only Railway discovery confirmed the existing staging project
bxk-unified-workbench-staging, environment staging, service bxk-runtime-staging
has latest deployment SUCCESS and source branch feature/unified-trade-workbench.
It has no pending staged change and the existing auth/preview/live flag names
are present; values were deliberately not read. It is NOT the regime feature
branch. No service/config/deployment changes were made. Do not repoint the
existing workbench runtime without explicit approval; prefer an isolated
regime validation service/environment or a carefully reviewed combined branch.
Actual live-feed and full-app validation remain pending.
