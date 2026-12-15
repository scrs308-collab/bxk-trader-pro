# Shadow dashboard transport (isolated, default off)

## Mapping to repository

- `bxk_app/regime_shadow_http.py`: memory-only single-owner snapshot cache,
  strict schema/freshness/envelope validation, bounded JSON size and an
  optional authenticated GET-only router factory. No networks, broker calls,
  scanner calls, storage migrations or order routes.
- `static/regime-shadow-host.js`: opt-in dashboard refresh controller.
  Fixed same-origin GET endpoint, no-store, rejects redirect, timeout,
  one request at a time, stops on 401/403, discards canceled requests and
  clears the chart on failure. Pauses when document hidden. No automatic mount.
- `tests/test_regime_shadow_http.py`: actual FastAPI TestClient request and
  in-memory cache tests with explicitly synthetic owner dependency.
- `tests/test_regime_shadow_host.py`: actual JavaScript controller with mock
  fetch/visibility; no browser rendering claim.
- `.github/workflows/regime-shadow-browser.yml`: isolated feature-branch CI.
  No secrets or deployment; synthetic browser screenshots only.

## Integration boundary

The existing `bxk_app/routes/__init__.py` router aggregation, `bxk_app/main.py`
dashboard serving, and `static/production-dashboard.html` have not been changed.
Once acquisition/entitlement prerequisites are met, the host may explicitly
mount in a separate staging environment:

    cache = ShadowSnapshotCache(owner_user_id=<verified database OWNER UUID>)
    app.include_router(create_shadow_router(
        enabled=<default-off flag>,
        cache=cache,
        owner_dependency=require_owner,
    ))

The real `bxk_app.authorization.require_owner` must be passed (NOT
`require_owner_or_auth_disabled`). The database user ID is UUID; only the
explicitly configured owner scope can receive data. Legacy config owners
without a database ID, auth-disabled mode, viewer, beta, and other users
must not receive the cache. Cache producer must separately verify this
owner's data entitlement, redisplay rights and exact source data before
publishing; owner authorization by itself is not a data license.
No HTTP write endpoint. The cache is process-local; do not assume it
is shared among workers. Assess topology, rate limits and entitlement
revocation before real integration. Enforce scope server-side.

The server-rendered owner-only dashboard would then mount the native
chart and include the existing chart script and this host script in
order. Start only after explicit feature opt-in, stop on teardown:

    const chart = document.getElementById("regime-shadow");
    const shadow = window.BXKRegimeShadowHost.start(chart);
    // On removal: shadow.stop();

No data or cache is written to disk. Expired, absent or conflicting
snapshots fail closed. The cache has a timestamp watermark, but cannot
certify live candle delivery; the actual acquisition worker is still
unimplemented. Existing trading authorization remains independent.

## Local testing

    PYTHONPATH=. python -m unittest discover -s tests -p 'test_regime*.py'
    node --check static/regime-shadow-host.js

63 tests discovered: 58 passed, five opt-in browser checks skipped before
CI. TestClient uses mock owner identity; real authorization wiring and
full app suite not exercised. First browser CI attempt failed before
tests because ubuntu-latest resolved to Ubuntu 26.04 which the pinned
Playwright release does not support; next workflow pins Ubuntu 24.04.
Local Chromium download was blocked by network policy.

## Verified browser CI result

GitHub Actions run 49439620876, commit 85342371546f779a3a36567881367ef7af429889,
completed successfully on Ubuntu 24.04. **63 tests passed, including all five
actual Chromium browser interaction tests.** Desktop and mobile synthetic
screenshots generated as artifact 16832762657; visually inspected at original
resolution. No clipping or horizontal overflow observed. Wide expected-move
bounds compress the deliberately narrow synthetic candles; the independent
opening/remaining overlay toggles permit a closer price-focused view.
The confirmation count can exceed the three-bar threshold (e.g., 26 / 3),
which is a streak count rather than a percentage; a future display polish
can label this more directly. No real market data, provider, account, order,
production or full-app behavior was tested in this workflow.
