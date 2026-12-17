"""Bounded scheduled cash-market calendar for observation-only SPX.

Cross-checked published NYSE and Cboe equities schedules for 2026–2027.
This is NOT an option expiration calendar or trade-hours gate. Scheduled
dates are not evidence that a market is actually open: a fresh operator
review of unscheduled closures and provider availability is still required, or
a fresh independently verified provider calendar review in automatic mode.
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from bxk_app.regime_engine import ET
from bxk_app.regime_shadow_service import SessionWindow, utc

CALENDAR_VERSION = "NYSE_CBOE_CASH_SCHEDULE_2026_2027_REVIEWED_2026_12_14"
FIRST = date(2026, 1, 1)
LAST = date(2027, 12, 31)
HOLIDAYS = frozenset(date.fromisoformat(s) for s in (
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25",
    "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31",
    "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"))
EARLY = frozenset(date.fromisoformat(s) for s in ("2026-11-27", "2026-12-24", "2027-11-26"))


class CalendarUnavailable(ValueError):
    pass


def scheduled_window(day):
    if not isinstance(day, date) or isinstance(day, datetime) or not FIRST <= day <= LAST:
        raise CalendarUnavailable("CALENDAR_DATE_OUT_OF_RANGE")
    if day.weekday() >= 5 or day in HOLIDAYS:
        return None
    return SessionWindow(datetime.combine(day,time(9,30),ET),
                         datetime.combine(day,time(13 if day in EARLY else 16),ET))


@dataclass(frozen=True)
class CalendarReview:
    """Operator attestation for scheduled window history and current day.

    Caller must independently review unscheduled closures, shortened or
    halted sessions, and provider calendar compatibility. The record is
    ephemeral and only valid on the reviewed ET day; it cannot override
    published times. A detected exception must block until resolved.
    """
    version: str
    reviewed_at: datetime
    clear: bool

    def valid(self, now):
        t=utc(self.reviewed_at)
        n=utc(now)
        return (self.clear is True and self.version == CALENDAR_VERSION
                and t <= n and t.astimezone(ET).date() == n.astimezone(ET).date()
                and n-t <= timedelta(hours=12))


@dataclass(frozen=True)
class ProviderCalendarReview:
    """A short-lived, exact provider check, not an operator attestation."""
    version: str
    reviewed_at: datetime
    windows: tuple

    def valid(self, now):
        n, t = utc(now), utc(self.reviewed_at)
        return (self.version == CALENDAR_VERSION and t <= n
                and n-t <= timedelta(seconds=60)
                and t.astimezone(ET).date() == n.astimezone(ET).date())


def scheduled_history(now, session_count=3):
    now=utc(now)
    today=now.astimezone(ET).date()
    current=scheduled_window(today)
    if current is None or not utc(current.start)<=now<utc(current.end):
        raise CalendarUnavailable("MARKET_CLOSED")
    if type(session_count) is not int or not 3 <= session_count <= 10:
        raise CalendarUnavailable("INVALID_WARMUP_WINDOW_COUNT")
    windows=[current]
    day=today
    while len(windows)<session_count:
        day-=timedelta(days=1)
        w=scheduled_window(day)
        if w is not None:
            windows.append(w)
    return tuple(reversed(windows))


def final_window(now):
    """Only the short settled capture window immediately after today's close."""
    now=utc(now)
    window=scheduled_window(now.astimezone(ET).date())
    if window is None or not utc(window.end)+timedelta(seconds=10) <= now < utc(window.end)+timedelta(minutes=2):
        raise CalendarUnavailable("FINAL_CAPTURE_WINDOW_CLOSED")
    return window


def capture_windows(now, *, review, session_count=3, final_capture=False):
    if final_capture:
        window=final_window(now)
        if not isinstance(review, ProviderCalendarReview):
            raise CalendarUnavailable("PROVIDER_CALENDAR_REVIEW_REQUIRED")
        windows=scheduled_history(utc(window.end)-timedelta(seconds=1),session_count)
    else:
        windows = scheduled_history(now, session_count)
    if isinstance(review, ProviderCalendarReview):
        if not review.valid(now) or review.windows != windows:
            raise CalendarUnavailable("PROVIDER_CALENDAR_REVIEW_REQUIRED")
    elif not isinstance(review, CalendarReview) or not review.valid(now):
        raise CalendarUnavailable("CALENDAR_REVIEW_REQUIRED")
    return windows

