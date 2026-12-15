"""Offline SPX regime research types. No trading or broker dependencies."""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal


MODEL_VERSION = "PINE_V1_2_PARITY_DRAFT"


@dataclass(frozen=True)
class RegimeConfig:
    adx_len: int = 14
    atr_len: int = 14
    rv_len: int = 24
    entry_score: int = 80
    exit_score: int = 70
    caution_score: int = 60
    confirm_bars: int = 3
    strike_multiplier: float = 2.0
    strike_step: float = 5.0
    min_distance: float = 15.0
    late_minutes: int = 60
    min_credit: float = 1.0

    def __post_init__(self):
        from math import isfinite
        if min(self.adx_len, self.atr_len) < 2 or self.rv_len < 5:
            raise ValueError("Invalid indicator lookback")
        if not 0 <= self.caution_score <= self.exit_score <= self.entry_score <= 100:
            raise ValueError("Invalid thresholds")
        if self.confirm_bars < 1 or self.late_minutes < 5:
            raise ValueError("Invalid confirmation or late window")
        if not all(isfinite(x) for x in (self.strike_multiplier, self.strike_step, self.min_distance, self.min_credit)):
            raise ValueError("Non-finite screening setting")
        if self.strike_multiplier < .5 or self.strike_step < 1 or min(self.min_distance, self.min_credit) < 0:
            raise ValueError("Invalid screening setting")


@dataclass(frozen=True)
class RegimeBar:
    """Confirmed SPX cash-session bar and aligned volatility bar-start stamps.

    Caller supplies verified session close for this date (e.g., 13:00 on a
    half-day). Source data and exchange calendar are not acquired here.
    """
    start: datetime
    end: datetime
    session_close: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float | None
    vix: float | None
    vix1d: float | None
    vix_time: datetime | None
    vix1d_time: datetime | None
    event_risk: bool = False
    confirmed: bool = True


@dataclass(frozen=True)
class RegimeMetrics:
    rv: float | None = None
    ivrv: float | None = None
    vix_ratio: float | None = None
    adx: float | None = None
    atr: float | None = None
    atr_ratio: float | None = None
    session_mean: float | None = None
    mean_distance: float | None = None
    opening_em: float | None = None
    opening_em_used: float | None = None
    remaining_em: float | None = None
    put_screen: float | None = None
    call_screen: float | None = None
    vol_change_15m: float | None = None
    remaining_minutes: int = 0


@dataclass(frozen=True)
class RegimeState:
    streak: int = 0
    favorable: bool = False
    duration_minutes: int = 0


@dataclass(frozen=True)
class RegimeSnapshot:
    bar_end: datetime
    metrics: RegimeMetrics = field(default_factory=RegimeMetrics)
    points: tuple[int, ...] | None = None
    score: int | None = None
    regime: Literal["WAIT / NO DATA", "UNFAVORABLE", "CAUTION", "FAVORABLE"] = "WAIT / NO DATA"
    state: RegimeState = field(default_factory=RegimeState)
    reasons: tuple[str, ...] = ()
    entry_screen: Literal["WAIT", "PASS*"] = "WAIT"
    model_version: str = MODEL_VERSION
    observation_only: bool = True
