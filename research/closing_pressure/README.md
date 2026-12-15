# BXK Closing Pressure: offline replay prototype

Run with Python 3.10 or later. No installed dependencies, account access, network calls, or orders.

```sh
cd research/closing_pressure
python3 -m unittest -v
python3 closing_pressure.py bars.csv --outcomes outcomes.csv > replay.json
```

Input `bars.csv`: `bar_end,spx_high,spx_low,spx_close,es_close,es_volume`.
Join authorized one-minute SPX and active ES bars on the **end** of the bar. Include the UTC offset; e.g., Dec. 15 at 3:55 p.m. ET is 20:55Z. Supply regular sessions only, consistent ES roll rules, and no partial bars or forward fills. Optional `received_at` is the later receipt time of the joined inputs, in ISO 8601 with offset. If that column is provided, late bars are excluded from the frozen input. Without it, results are event-time-only research and do not establish what was observable live. The signal needs all 15 closes from 3:41 to 3:55 ET. Early closes and missing windows produce no signal. Exclude canceled/corrupt source sessions before analysis.

Separate input `outcomes.csv`: `date,spx_close,put_strike,put_bid_1555`.
Use the final cash SPX close on that exact date. The last two fields are optional as a pair; use the contemporaneous valid bid of the actual long SPXW put at 3:55, expressed in option points. Leave blank if no reliable bid; do not use the displayed mark. A bid is a sell benchmark, not a guaranteed execution. The gross hold-minus-bid difference is for one contract, before fees/slippage, and the original premium cancels out of the comparison.

At 3:55 ET, freeze the following:
- **Move risk:** latest five one-minute SPX true ranges (median), divided by the median of the same statistic in the prior 20 valid sessions. Elevated at 1.5×, otherwise normal.
- **Pressure:** closing SPX outside the 3:40–3:50 range, net ES price movement in the same direction from 3:50, and ES volume from 3:50–3:55 at least 1.25× its prior same-window median. Otherwise no clear direction. Require at least 10 valid prior sessions; unavailable is distinct from neutral.

These are provisional test thresholds, not probabilities or rules to hold a trade. The scorecard reports the unconditional 20-point outcome counts beside each signal group, retaining neutral and false positives. Evaluate on a contiguous chronological dataset with ordinary and volatile days, report coverage and false alerts, benchmark against always-neutral and simple SPX-only breakout, then confirm any changes on held-out sessions. Twenty points is a test yardstick, not a forecast. Licensed auction imbalance data is intentionally not included. No connection to ADX/ATR, Regime v2, production/staging UI, or execution paths.

## Price-only smoke check

`spx_5m_baseline.py` accepts TradingView's SPX five-minute CSV with Unix-second **bar-open** timestamps; uses the close of the candle starting 15:50 as the 15:55 snapshot, and the candle starting 15:55 as the 16:00 proxy (not an official settlement). Use `--holdout-from YYYY-MM-DD` to separate motivating examples. A 15:55 close outside the prior 15:40–15:50 range is the only direction input. This is not the one-minute SPX/ES replay.

Initial user-export check: 17 complete windows from Nov. 17 through Dec. 11, 2026; 3 of 17 moved at least 20 points (2 up, 1 down). The simple down-break signal flagged 7 of those days; none finished 20+ points down. The export contained Dec. 14 (held out, −22.97 points) but did not cover the Dec. 15 closing window. No raw market data included in the branch.

V1 excludes shortened sessions. If they are later supported, use the actual published product close minus five minutes, maintain separate baselines, and verify event and receipt times before displaying a live panel.

## One-minute pilot and continuous-contract caveat

Run `python3 compare_with_volume.py SPX.csv ES.csv --holdout-from 2026-12-14` with volumes present in the ES file. No raw market data is included here. The Dec. 15 pilot matched 15 sessions: 13 before the held-out dates, but only 3 with the required ten prior ES volume observations. On those three, volume confirmation blocked two false alarms and one correct 20-point directional call. It also blocked both held-out downside moves: the five-minute ES volume ratios were 0.40× and 1.20× versus the unchanged 1.25× threshold. These are chart-close outcomes, not verified option settlement or fill results.

[CME's customary equity-index roll date](https://www.cmegroup.com/trading/equity-index/rolldates.html) is Dec. 14, 2026. The ES1! export does not identify the constituent contract month. Verify [TradingView switch markers](https://www.tradingview.com/support/solutions/43000689313-switching-continuous-futures-contracts/) or provider contract metadata before interpreting volume across the roll. Report roll exposure as unverified if metadata is absent; compare non-roll or same-contract observations separately and do not infer the roll caused either move. Retain ES volume as context in the next test, without retuning this pilot or deploying it.
