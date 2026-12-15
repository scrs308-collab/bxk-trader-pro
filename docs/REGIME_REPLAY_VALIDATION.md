# Phase 1B: offline replay, comparison and native chart prototype

Branch only. Nothing is mounted in the BXK dashboard or connected to a live feed.
Do not merge, deploy or enable trading on the basis of this offline work.

## Actual parity evidence needed
Export CSV from TradingView SPX (with BXK IC v1.2 applied), CBOE:VIX and
CBOE:VIX1D, all five-minute regular-session charts covering identical dates
and at least several earlier sessions for warmup. Load the required bars
before downloading; the export may cover only loaded history. TradingView
documents the upper-toolbar Download chart data function:
https://www.tradingview.com/support/solutions/43000537255-how-to-export-chart-data/
Use an authorized export; verify permission before storage/redistribution.
Keep real exports private and outside Git; do not commit market data.

Normalize column names as needed to:
- SPX: time,open,high,low,close,volume (volume optional),Regime score
  (optional, from the plotted Pine series). Preserve missing scores as blanks.
- VIX and VIX1D: time,close.
- time is the five-minute bar opening timestamp, ISO-8601 with explicit
  timezone or Unix seconds/milliseconds. Do not shift by five minutes.
  Verify chart session, data source, Pine inputs and date range match.
- Specify all scheduled trading dates, actual ET close (13:00 or 16:00),
  data source and cutoff in a manifest. The tool cannot independently
  verify exchange holidays or guarantee the calendar is complete.
  event_risk_dates is optional and applies whole-day manual event risk,
  not a timestamped calendar. Match the original Pine event toggle.

Example manifest (illustrative, not an assertion of historical event risk):

    {
      "symbol": "SPX",
      "bar_minutes": 5,
      "data_kind": "AUTHORIZED_EXPORT",
      "source": "TradingView authorized historical exports, BXK IC v1.2",
      "as_of": "2026-12-14T16:00:00-05:00",
      "sessions": [{"date":"2026-12-14","close_et":"16:00"}],
      "event_risk_dates": []
    }

Add preceding complete sessions explicitly; one session alone may not
reproduce Pine warmup. Keep exact reference score header or comparison
will say not_compared. Actual Pine exports may use different headers or
timestamp representation; inspect before normalizing. No inference from
screenshots and no fabricated reference values.

Run (repository root, Python standard library):

    python -m tools.regime_replay --spx spx.csv --vix vix.csv --vix1d vix1d.csv --manifest manifest.json --out replay.json

The report provides SHA-256 input fingerprints, deterministic dataset
and snapshot IDs, score comparison counts, mismatches, all six factor
points, source timestamps, OHLC, session/date, risk reasons and chart
overlays. Excludes bars not closed as of cutoff. Missing SPX bars on
declared sessions invalidate the replay; no interpolation. Volatility
observations align to same or earlier same-session bar opening within
ten minutes, never future bar. Matching opening timestamp means both
volatility and SPX candle close at the same confirmed five-minute cutoff.
No current wall-clock freshness guarantee is implied by historical alignment.
The report never sets an entry PASS because executable credit is not supplied.

## Native chart proof of concept
Generate **synthetic** demonstration data with:

    python -m tools.regime_demo_data --out-dir /tmp/bxk-regime-demo

Open docs/prototypes/regime-chart.html in a browser and choose replay.json.
The prototype has a session selector, replay-through slider, color-coded
regime background, backend-computed mean/EM/screen overlays, candles,
six-factor readout, and per-bar timestamp and mismatch status.
The chart performs no market calculations, network requests, broker actions,
or trade setup requests. It is a standalone canvas prototype, not a TradingView
embed or a production dashboard tab. Synthetic and authorized data are
clearly labeled. For actual integration, add entitlement-aware endpoints,
streaming, and verify exchange calendar with an approved provider.

## Tests
- Standard library offline suite: 34 tests across Phase 1 and 1B.
- Replay tests cover complete sessions, missing bars/dates, partial cutoff,
  duplicates, invalid prices, event risk, timezones, half-days, same-session
  volatility alignment, deterministic identity, and reference comparison.
- Synthetic golden-score test uses generated values to exercise comparison
  logic; it is NOT independent Pine validation.
- JavaScript syntax checked with Node. Browser interaction/layout verification
  still pending: local Chromium binary absent in this environment.
- Full BXK app regression suite, historical Pine parity, live adapter and
  integration testing remain pending. No production behavior has changed.
