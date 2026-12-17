"""Synthetic automatic session safety regression: no network or real secrets."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from bxk_app.regime_cash_calendar import scheduled_history, capture_windows, CalendarUnavailable
from bxk_app.regime_readonly_feed import ProviderCalendar, _run_automatic, BASE
from test_regime_readonly_feed import Client, Reply


class CalendarClient(Client):
    def __init__(self, now, **kwargs):
        super().__init__(**kwargs)
        self.now = now
        self.state = "Open"
        self.mismatch = False
        self.history_variant = None

    async def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        windows = scheduled_history(self.now[0])
        def row(w):
            return {"instrument-collection":"Equity","open-at":w.start.isoformat(),
                    "close-at":w.end.isoformat()}
        if url == BASE + "/market-time/sessions":
            items = [row(w) for w in windows]
            if self.mismatch:
                items.pop()
            if self.history_variant:
                extended = scheduled_history(self.now[0], session_count=4)
                items = [row(w) for w in extended]
                if self.history_variant == "duplicate":
                    items.append(items[0])
                elif self.history_variant == "wrong_prior":
                    items[0]["close-at"] = (extended[0].end - timedelta(hours=1)).isoformat()
                elif self.history_variant == "wrong_current":
                    items[-1]["close-at"] = (extended[-1].end - timedelta(hours=1)).isoformat()
                elif self.history_variant == "missing":
                    items.pop(2)
                elif self.history_variant == "unexpected":
                    items[0]["instrument-collection"] = "CME"
            return Reply({"data":{"items":items}})
        if url == BASE + "/market-time/equities/sessions/current":
            return Reply({"data":{**row(windows[-1]),"state":self.state,
                                  "previous-session":row(windows[-2])}})
        raise AssertionError("Unexpected provider route")


class ProviderReviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_read_only_exact_windows_and_token_renewal(self):
        now = [datetime(2026,12,17,15,tzinfo=timezone.utc)]
        client = CalendarClient(now)
        calendar = ProviderCalendar(secret="synthetic",refresh="synthetic",
                                    clock=lambda:now[0],client_factory=client)
        proof = await calendar.review()
        self.assertEqual(capture_windows(now[0],review=proof),scheduled_history(now[0]))
        self.assertEqual([x[:2] for x in client.calls],[
            ("POST",BASE+"/oauth/token"),("GET",BASE+"/market-time/sessions"),
            ("GET",BASE+"/market-time/equities/sessions/current")])
        self.assertEqual(client.calls[0][2]["json"]["scope"],"read")
        self.assertFalse(client.kw["follow_redirects"])
        now[0] += timedelta(minutes=2)
        with self.assertRaises(CalendarUnavailable):
            capture_windows(now[0],review=proof)
        await calendar.review()
        self.assertEqual(len(client.calls),4)
        now[0] += timedelta(minutes=9)
        await calendar.review()
        self.assertEqual(len([x for x in client.calls if x[0]=="POST"]),2)

    async def test_mismatch_nonopen_holiday_and_broader_grant_rejected(self):
        now = [datetime(2026,12,17,15,tzinfo=timezone.utc)]
        for state, mismatch, scope in [("Closed",False,"read"),("Extended",False,"read"),
                                      ("Open",True,"read"),("Open",False,"read trade")]:
            client = CalendarClient(now,token_scope=scope)
            client.state,client.mismatch=state,mismatch
            gate = ProviderCalendar(secret="synthetic",refresh="synthetic",clock=lambda:now[0],client_factory=client)
            with self.assertRaises((CalendarUnavailable,PermissionError)):
                await gate.review()
        now[0]=datetime(2026,12,25,15,tzinfo=timezone.utc)
        client=CalendarClient(now)
        gate=ProviderCalendar(secret="synthetic",refresh="synthetic",clock=lambda:now[0],client_factory=client)
        with self.assertRaises(CalendarUnavailable):
            await gate.review()
        self.assertEqual(client.calls,[])

    async def test_live_provider_extra_prior_session_is_strictly_validated(self):
        now = [datetime(2026,12,17,15,tzinfo=timezone.utc)]
        for variant in ("prior", "duplicate", "wrong_prior", "wrong_current",
                        "missing", "unexpected"):
            client=CalendarClient(now)
            client.history_variant=variant
            gate=ProviderCalendar(secret="synthetic",refresh="synthetic",
                                  clock=lambda:now[0],client_factory=client)
            if variant == "prior":
                proof = await gate.review()
                self.assertEqual(proof.windows, scheduled_history(now[0]))
            else:
                with self.assertRaises(CalendarUnavailable):
                    await gate.review()

    async def test_failure_logs_stage_and_status_not_exception_text(self):
        now = datetime(2026,12,17,15,tzinfo=timezone.utc)
        class Rejected(CalendarClient):
            async def post(self, *args, **kwargs):
                error = RuntimeError("SYNTHETIC_SECRET_NEVER_LOG")
                error.response = SimpleNamespace(status_code=401)
                raise error
        calendar = ProviderCalendar(secret="synthetic", refresh="synthetic",
            clock=lambda:now, client_factory=Rejected([now]))
        session = SimpleNamespace(_token="old")
        capture = AsyncMock()
        runtime = SimpleNamespace(cache=SimpleNamespace(publish=lambda *a: None),
                                  refresh_once=capture)
        async def stop(_):
            raise asyncio.CancelledError
        with self.assertLogs("uvicorn.error", "WARNING") as logs:
            with self.assertRaises(asyncio.CancelledError):
                await _run_automatic(runtime,owner="synthetic",session=session,
                    calendar=calendar,symbols=(),streamer_type=object,
                    candle_type=object,clock=lambda:now,period=60,postclose=False,sleep=stop)
        self.assertIn("stage=OAUTH_READ http_status=401", logs.output[0])
        self.assertNotIn("SYNTHETIC_SECRET_NEVER_LOG", logs.output[0])
        capture.assert_not_awaited()
        self.assertIsNone(session._token)

    async def test_automatic_next_day_without_restart_and_failure_stops_day(self):
        # Thursday close -> Friday first candle -> fail, skip same day,
        # weekend and holiday-free Monday -> automatically start again.
        now=[datetime(2026,12,17,20,59,45,tzinfo=timezone.utc)]
        stamps=iter([datetime(2026,12,17,21,tzinfo=timezone.utc),
            datetime(2026,12,18,14,35,10,tzinfo=timezone.utc),
            datetime(2026,12,18,14,36,10,tzinfo=timezone.utc),
            datetime(2026,12,19,15,tzinfo=timezone.utc),
            datetime(2026,12,21,14,35,10,tzinfo=timezone.utc)])
        async def sleep(_):
            try: now[0]=next(stamps)
            except StopIteration: raise asyncio.CancelledError
        client=CalendarClient(now)
        gate=ProviderCalendar(secret="synthetic",refresh="synthetic",clock=lambda:now[0],client_factory=client)
        session=SimpleNamespace(_token="old")
        captures=[]
        async def capture(**kw):
            self.assertTrue(await kw["permission_check"]())
            captures.append(now[0])
            return {"rows": [] if len(captures)==1 else [{}]}
        cache=SimpleNamespace(publish=lambda *a: True)
        runtime=SimpleNamespace(cache=cache,refresh_once=capture)
        with self.assertRaises(asyncio.CancelledError):
            await _run_automatic(runtime,owner="synthetic",session=session,calendar=gate,
                symbols=(),streamer_type=object,candle_type=object,clock=lambda:now[0],
                period=60,postclose=False,sleep=sleep)
        self.assertEqual([d.day for d in captures],[18,21])
        self.assertEqual(len([x for x in client.calls if x[0]=="POST"]),2)
        self.assertIsNone(session._token)
