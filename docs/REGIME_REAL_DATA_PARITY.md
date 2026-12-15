# Real-data parity milestone (offline research)

User-provided historical chart exports were inspected locally; raw data
and per-bar outputs are intentionally not checked into Git.

SPX export covers November 17–December 14, VIX starts December 4 at 11:35
ET, VIX1D covers November 25–December 14. Six complete common cash
sessions (December 7, 8, 9, 10, 11, 14) contain 468 five-minute bars.
Earlier SPX bars warm up ADX, ATR, RV. A partial November 17 session
was excluded. Duplicated Pine columns had identical values in every row.
Final RTH comparison includes 09:30 through 15:55 bar starts.

## Measured results on shared sessions

| Profile | Exact scores | Mean absolute score difference |
|---|---:|---:|
| RTH-only history, 09:30 reset (initial) | 145 / 468 | 3.6026 |
| All chart candles, 09:30 reset | 171 / 468 | 3.5107 |
| RTH-only history, 09:30 and 09:35 reset | 373 / 468 | 1.0534 |
| All chart candles, 09:30 and 09:35 reset | 468 / 468 | 0.0000 |

Remaining expected move also matched 462/462 values where present
(77 each session); observed profile matched exported green and red
transition marker flags on all 468 bars.

The reference output shows the opening expected-move midpoint and session
mean reset to the second candle at 09:35 on the full sessions inspected.
Pine uses newSession = inSession and (not inSession[1] or
timeframe.change("D")); this behavior is consistent with a second daily
boundary on this chart feed, but should not be assumed for all TradingView
symbols or settings. Technical studies also use chart candles after the
cash cutoff (16:00 and 16:05 in this export). Both behaviors were
independently reproduced without copying the exported scores into the
calculation. The two changes were discovered on the same sample, so this
is a **matched-sample parity result**, not independent holdout validation.

## Proposed decision

Keep the intended fixed 09:30 opening anchor as the integrated model.
Add a separately labeled chart-parity observation profile reproducing
this observed chart behavior, not a silent production policy change.
The profile takes explicit, verified calendar and chart timestamp
settings, excludes incomplete cash sessions, and retains post-RTH chart
candles for indicator history only. It outputs no trading permission.
Other chart sessions/settings, partial and early-close peculiarities,
data vendor differences and the day reset require independent checks.
Real-time data integration is still pending.

## Reproduce offline

With authorized CSV exports (including all chart candles, not just RTH),
explicit session manifest as described in REGIME_REPLAY_VALIDATION.md:

    from bxk_app.regime_chart_parity import compare_chart
    result = compare_chart(spx_path, vix_path, vix1d_path, manifest)
    print(result["comparison_counts"])

Count results only inside shared sessions; earlier warmup with missing
volatility data must not be treated as score differences. Never commit
raw licensed market data to the repository. The helper rejects conflicting
duplicate columns instead of selecting one silently.

## Tests and limitations

38 offline unit tests passed locally (including four chart parity tests).
No full application suite, browser regression, live-data adapter, order
tests, deployment, or production modification. Historical numerical parity
does not establish profitability, precision on future data, or order
eligibility. Continue shadow comparison with independent dates and
separate 0DTE / 1DTE validation.
