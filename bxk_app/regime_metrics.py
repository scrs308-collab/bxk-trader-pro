"""Pure Pine v1.2 indicator math (RTH-only replay, draft parity)."""
from math import ceil, floor, isfinite, sqrt
from statistics import pstdev
from typing import Iterable

from bxk_app.regime_models import RegimeConfig, RegimeMetrics


def positive(value):
    return value is not None and isinstance(value, (int, float)) and isfinite(value) and value > 0


def wilder(values: Iterable[float | None], length: int) -> list[float | None]:
    """RMA seeded with SMA of first length non-missing observations."""
    seed = []
    current = None
    result = []
    for value in values:
        if value is not None:
            if current is None:
                seed.append(value)
                if len(seed) == length:
                    current = sum(seed) / length
            else:
                current += (value - current) / length
        result.append(current)
    return result


def atr_adx(bars, atr_len: int, adx_len: int):
    """Return per-bar ATR and ADX, with first directional sample missing."""
    tr, dmi_tr, plus, minus = [], [], [], []
    for i, bar in enumerate(bars):
        if not i:
            tr.append(bar.high - bar.low)
            dmi_tr.append(None)
            plus.append(None)
            minus.append(None)
            continue
        prev = bars[i - 1]
        true_range = max(bar.high - bar.low, abs(bar.high - prev.close), abs(bar.low - prev.close))
        up, down = bar.high - prev.high, prev.low - bar.low
        tr.append(true_range)
        dmi_tr.append(true_range)
        plus.append(up if up > down and up > 0 else 0.0)
        minus.append(down if down > up and down > 0 else 0.0)
    atr = wilder(tr, atr_len)
    smooth_tr = wilder(dmi_tr, adx_len)
    smooth_plus, smooth_minus = wilder(plus, adx_len), wilder(minus, adx_len)
    dx = []
    for total, p, m in zip(smooth_tr, smooth_plus, smooth_minus):
        if total is None or p is None or m is None or total <= 0:
            dx.append(None)
            continue
        p_di, m_di = 100 * p / total, 100 * m / total
        dx.append(100 * abs(p_di - m_di) / (p_di + m_di) if p_di + m_di else 0.0)
    return atr, wilder(dx, adx_len)


def realized_volatility(returns, length):
    recent = [x for x in returns if x is not None][-length:]
    return pstdev(recent) * sqrt(252 * 78) * 100 if len(recent) == length else None


def strike_screen(close, vix1d, remaining_minutes, config: RegimeConfig):
    if not positive(close) or not positive(vix1d) or remaining_minutes <= 0:
        return None, None, None
    move = close * vix1d / 100 / sqrt(252) * sqrt(remaining_minutes / 390)
    distance = max(config.min_distance, move * config.strike_multiplier)
    step = config.strike_step
    return move, floor((close - distance) / step) * step, ceil((close + distance) / step) * step


def score_factors(m: RegimeMetrics) -> tuple[int, ...] | None:
    """Exact ladder; threshold comparisons are not rounded."""
    vals = (m.ivrv, m.vix_ratio, m.adx, m.atr_ratio, m.mean_distance, m.opening_em_used)
    if any(v is None or not isfinite(v) or v < 0 for v in vals):
        return None
    i, v, a, r, d, u = vals
    return (
        30 if i >= 1.4 else 24 if i >= 1.2 else 15 if i >= 1 else 7 if i >= .8 else 0,
        20 if v < .85 else 15 if v < .95 else 8 if v < 1.1 else 0,
        15 if a < 20 else 10 if a < 25 else 5 if a < 30 else 0,
        15 if r < .85 else 12 if r < 1 else 6 if r < 1.15 else 0,
        10 if d < 1 else 7 if d < 2 else 3 if d < 3 else 0,
        10 if u < .5 else 7 if u < .75 else 3 if u < 1 else 0,
    )
