# Integrated Regime Engine v2.0 — shadow data milestone

## Status and boundaries

The standalone observation pipeline is implemented, not wired into production.
It uses the intentional fixed 09:30 opening anchor and RTH-only indicator
history, **not** the separately labeled observed TradingView chart-parity
profile. The latter matched 468 historical scores on the discovery sample;
the live shadow profile must be evaluated independently. Neither provides
entry authorization. No order, scanner, credential, route, or deployment
changes are included.

## Source mapping

| File | Responsibility |
|---|---|
| bxk_app/regime_dxlink_adapter.py | Normalize already-settled provider candle events with exact explicitly configured symbol mapping; no session or network operations. |
| bxk_app/regime_shadow_service.py | Validate provider capture and synchronized closed candles; replay engine and emit chart-ready JSON. |
| bxk_app/regime_engine.py | Existing standalone fixed-anchor research profile, unchanged. |
| bxk_app/live_option_engine.py | Existing authenticated broker/DXLink session code; not changed. Future isolated acquisition must use authorized data access, never order endpoints. |
| bxk_app/routes/market.py | Existing market routes and authorization unchanged. Future owner-only, feature-disabled-by-default shadow read endpoint should remain independent of scanner and strategy state. |
| docs/prototypes/regime-chart.html | Existing standalone chart prototype; future native chart will consume snapshot schema and render candles, overlays and scores. Not wired yet. |
| tests/test_regime_shadow_service.py | Offline snapshot/adapter tests. |

## Data contract

- Canonical symbols SPX, VIX, VIX1D; exact provider symbol mapping must
  be verified with authorized feed, not assumed from display names.
- Five-minute bar start timestamps are timezone-aware, normalized to UTC;
  authoritative cash-market calendar supplied by caller, normal or early
  close; absence or incomplete history does not permit an entry.
- Caller must supply consecutive verified session windows, including sufficient
  prior-session warmup, and explicit permission and history completion.
  Calendar holidays, provenance, feed delay and completion certification
  are integration dependencies, not inferred by this code.
- The normalizer accepts only settled events with zero event flags. Raw
  transaction/snapshot flags and revisions must be resolved by an upstream
  acquisition layer using the actual SDK semantics before normalization.
  No stream connection or completion detector is implemented here.
- Every elapsed confirmed cash bar must exist in all three feeds. No
  forward filling; no legacy-score fallback. Minimum close delay defaults
  to ten seconds; capture age limited to sixty seconds. Capture freshness
  is not proof of exchange real-time entitlement.
- Missing index volume is represented as null, not invented volume.
- Missing, stale, unresolved or conflicting data yield WAIT / NO DATA;
  market closure and the first unfinished current-session bar cannot
  expose the previous session's score as current.
- Responses provide model/schema version, source, capture and analysis
  timestamps, dataset fingerprint, dataset-scoped snapshot IDs, reasons,
  score, state confirmation, candle OHLC, indicator metrics, mean,
  opening/remaining expected-move bounds and strike-screen proxies.
  Historical IDs are scoped to the dataset, not immutable across history
  extension or revisions. Repeated requests for unchanged data have
  stable dataset IDs. JSON contains no trade permission other than
  NOT_AUTHORIZED, and context is 0DTE_PROXY_ONLY.
- Strike levels are theoretical screens, not executable option candidates.

## Integration gates / next steps

1. Verify deployment-pinned SDK and authorized market-data entitlements for
   SPX/VIX/VIX1D historical candles, including source timing, symbol syntax,
   transaction flags, complete snapshots, data latency and redisplay rights.
   Keep credentials server-side; use synthetic/mock data until approved.
2. Implement bounded read-only acquisition using documented SDK candle
   subscription, exchange calendar and verified completion/revision handling.
   Test missing entitlement, timeout, duplicate/revision, reconnect,
   early close, market holiday, and DST; no order endpoints.
3. Add authenticated owner-only shadow route behind default-off feature flag,
   request timeout, rate limit, bounded caching and explicit schema.
   Avoid any state migration, scanner hooks or execution changes.
4. Build native chart against the snapshot contract; display provenance,
   profile, data timestamp, status/reason and score separately from
   legacy order eligibility. Test rendering, loading, no-data, mobile,
   refresh, scroll/zoom and stale responses. No approval button.
5. Compare against both TradingView diagnostic profile and legacy scores
   on unseen sessions, document vendor differences and intraday outcomes.
   Separately validate 1DTE and overnight/event exposure; do not reuse
   0DTE proxy as approval.
6. Run complete application and browser tests in isolated staging before
   requesting merge/deployment authorization. Keep execution safety
   settings and explicit user order approval unchanged.

## Local regression

    PYTHONPATH=phase1 python -m unittest discover -s phase1/tests -q

From the repository root, use its normal test invocation. Fifty offline
tests passed, including adapter and snapshot coverage; this does not
constitute live feed, full application, or browser validation.
