# Integrated Regime Engine v2.0 — offline Phase 1 foundation

This branch adds independent Python modules for an SPX five-minute RTH
Pine v1.2 parity **draft**. It does not connect to a broker or register a
route, change the dashboard, modify existing scoring, trade construction,
execution flags, or production settings. Default operation is entirely
unchanged. No dependency additions. Tests run with Python standard library:

    python -m unittest discover -s tests -p test_regime_phase1.py -v

The model uses six exact point ladders from Pine, population log-return RV,
Wilder RMA/ATR/DMI, a session mean with no-volume fallback, fixed opening EM,
remaining move proxy, outward screening, three closed bars, hysteresis,
risk overrides and separate manual credit screen. The research result
is explicitly observation_only, never an order decision. It is not a POP.

Known limits before Phase 1 acceptance:
- Synthetic tests validate formulas/thresholds/state but are not actual
  TradingView exported golden vectors. DMI warmup and feed differences must
  be validated against Pine on synchronized RTH data.
- Only complete confirmed five-minute RTH bars are accepted for replay;
  unconfirmed bars do not advance state. Unlike Pine's intrabar dashboard,
  the replay does not display live intrabar guard changes yet.
- Caller supplies exchange-verified session cutoff and aligned volatility
  observations; this stub does not verify feed authorization or holiday
  schedule. No historical provider, ingestion, durable storage or realtime
  quote age checks yet. The strict no-future-timestamp check intentionally
  differs from Pine's absolute timestamp check. Missing or incomplete
  session data fails closed. It is not a live entry gate.
- Replay recomputes indicator arrays for clarity, not optimized for long
  histories. Incremental state, deduplication, gaps across omitted trading
  dates, restart and multi-worker persistence remain Phase 1/2 work.
- No recovery experiment or 1DTE model yet. The displayed remaining move
  and screens reproduce the 390-minute proxy, not exact chain risk.

## Proposed chart integration (future, observation-only initially)

TradingView widgets cannot run a custom Pine script, and Advanced Charts
does not run Pine; JavaScript custom studies are supported by that library.
Use a native BXK chart with a permitted chart library (evaluate Lightweight
Charts and its license/attribution). Do not scrape TradingView, publish
the private script or expose restricted data. Use authorized SPX OHLC
and volatility feed, same confirmed snapshots as the backend, rather than
duplicating formulas in the browser.

Chart tab/panel: five-minute SPX candles, session mean, opening EM bands,
current remaining EM bands, dynamic put/call short screening, background
regime state, confirmed transition markers, compact factor card and data
age/source. Separate selection-specific proposed strikes from dynamic
research screens. Clearly label expiry, model version, confirmed vs
provisional, last bar time and stale/missing source. Only 0DTE proxy until
a separately validated 1DTE horizon is available; no actual candidate
or submission introduced by chart.

Potential implementation: read-only regime history route in market_service
and routes/market (entitlement gated), render chart in static/market.js
with isolated static/regime-chart.js and production-dashboard.html panel,
server sends historical snapshot points rather than a second score engine.
Frontend tests for candle/bar alignment, no future data, markers,
resize/zoom, stale data, no cross-expiry data mixing; compare chart and
Trade Builder snapshot IDs. Defer chart until feed/license and parity
validation. Full TradingView library integration would require a separate
license/access decision. References:
- https://my.tradingview.com/widget-docs/faq/general/
- https://my.tradingview.com/charting-library-docs/latest/custom_studies/
