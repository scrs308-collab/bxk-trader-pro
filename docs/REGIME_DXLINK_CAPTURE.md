# Read-only DXLink acquisition and shadow refresh milestone

## Source mapping

- `bxk_app/regime_dxlink_capture.py`: bounded per-symbol historical capture
  using a caller-injected dedicated async streaming context, explicit
  subscription-to-event-symbol mapping, 5-minute cash-session candles,
  explicit history and entitlement gates and documented IndexedEvent flag
  handling.
- `bxk_app/regime_shadow_worker.py`: opt-in per-owner single-flight refresh
  coordinator publishes only observation snapshots to the existing private
  in-memory cache; cancellation/failure revokes score. No auto scheduler.
- `bxk_app/regime_dxlink_adapter.py`: unchanged settled-event normalization.
- `bxk_app/regime_shadow_service.py`: unchanged closed-candle grid, score, and
  chart-ready immutable data contract.
- `bxk_app/regime_shadow_http.py`: unchanged cached owner-only GET route factory.
- `bxk_app/live_option_engine.py`: existing option quote/streamer logic remains
  unchanged. No production session, existing streamer, broker account,
  credentials, scanner, candidate, order API or execution policy touched.
- Tests: `test_regime_dxlink_capture.py` (synthetic streaming and worker),
  `test_regime_dxlink_sdk.py` (actual installed SDK model/method compatibility
  without network, opt-in CI), existing isolated browser/HTTP/engine tests.

## Capture contract

The host must supply a verified complete exchange calendar of 3–10
consecutive sessions (including current session and warmup), with early
close/holiday handling, and explicit async entitlement/redisplay permission
for the owner. Exact settings must be verified separately per feed:
subscription ticker, returned 5-minute Candle event symbol, real-time
entitlement, index availability, aggregate semantics, trading hours and
history access. Do not infer real-time access from the existence of a token
or from receipt of a snapshot. No actual ticker aliases are assumed.

Use one newly opened, dedicated streamer context per approved capture;
never reuse the scanner's quote stream. Caller must create the SDK session
securely and inject only its authorized data-streaming context factory.
The isolated code calls only the documented Candle subscription (5m, explicit
session start, extended trading hours disabled) and the Candle get_event
method, then closes the context. No session creation or network connection
occurs in tests. Do not poll a historical service to emulate real time.
Provider review must determine a sustainable connection/reconnect strategy
and approved refresh schedule; repeated one-shot captures may be too costly
or prohibited by feed policy. No scheduling has been enabled.

Each exact symbol must complete a snapshot. Track BEGIN, END and transaction
pending independently; a new BEGIN discards the previous symbol generation,
REMOVE deletes by unique index, SNIP or unsupported flag aborts. Boundary
remove markers are not price bars. A snapshot is not certified just because
enough events have appeared or the stream has gone quiet. Conflicting
distinct-index events at the same bar timestamp are rejected downstream.
The implementation is intentionally conservative: if the SDK/feed does not
expose explicit completion flags, return WAIT rather than guess completion.
Only after all three snapshots complete and no transaction remains pending
is the batch normalized. Permission is rechecked after the session closes.
Event limit 12,000; deadline default 20 seconds, max 30; cooperative SDK
cancellation/cleanup must be tested on an authorized isolated connection.
The data capture time is conservatively set at acquisition start, not end;
so a bar still forming at acquisition start cannot become usable merely
because time elapsed while the stream was open. Exact synchronized grid
remains mandatory. No fabricated bars, no stale fallback.

## Staging integration checklist

1. Confirm owner's authorization and market-data entitlements/redisplay
   permission for all three exact symbols; no assumption of subscription.
2. Confirm deployed SDK version and actual subscription/event-symbol
   mapping, snapshot flags, calendar, provider delay, missing/duplicate
   candle and revision behavior. Check runout/early-close/DST.
3. Implement explicit authorized staging session factory and supervised
   worker lifecycle, provider-approved capture rate, exponential backoff
   and worker resource limits. Keep default-off and cache scoped to owner.
   There is no periodic scheduler or production mounting here.
4. Verify feed in an isolated environment with no order APIs; compare
   timestamps, chart and model scores against TradingView and legacy engine
   on unseen sessions. The fixed-09:30 profile differs from the observed
   TradingView diagnostic profile. Preserve 0DTE / 1DTE distinction.
5. Review full app, browser and strategy-selection regressions, safeguards,
   staging signoff before merge/deploy.

## Documentation consulted

- tastytrade SDK 13.0.0 streamer reference:
  https://tastyworks-api.readthedocs.io/en/v13.0.0/api/streamer.html
- dxFeed TimeSeriesEvent and IndexedEvent:
  https://docs.dxfeed.com/dxfeed/api/com/dxfeed/event/TimeSeriesEvent.html
  https://docs.dxfeed.com/dxfeed/api/com/dxfeed/event/IndexedEvent.html
- dxFeed candle request documentation:
  https://kb.dxfeed.com/en/data-services/aggregated-services/how-to-request-candles.html
- tastytrade market data guide:
  https://developer.tastytrade.com/docs/guides/stream-market-data/

## Verification

Local 78 discovered tests: 72 passed, 6 opt-in tests skipped (five browser
and one installed SDK). No local SDK installed. The branch-only CI workflow
installs a pinned test-only SDK 13.0.0 and requires the actual Candle model
test and browser tests. It does not authenticate or access market data.
No profitability or actual live readiness is claimed.

## Verified GitHub Actions result

Run 49440591032 at commit 1d1090d087e29f4e334909cd08eba1d1d937d5f5
completed successfully on Ubuntu 24.04: **78 tests passed**, including five
Chromium browser tests and the actual installed tastytrade 13.0.0 Candle
model/streamer-method contract test. The simulated timeout, incomplete
snapshot, cancellation, permission revocation and closing-boundary tests
passed. No authenticated SDK Session was instantiated; no live entitlement,
market connection, production app, scanner or actual order behavior was
verified. Next gate: authorized staging acquisition configuration and
exchange-calendar integration, before enabling the worker.
