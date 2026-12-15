"""Synthetic interleaved DXLink transactions, SDK contract and cache integration."""
import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
import unittest
from zoneinfo import ZoneInfo

from bxk_app.regime_dxlink_capture import (
    CandleSymbol, CandleSnapshotAssembler, CaptureRejected, capture_shadow_snapshot,
    eligible_bar_starts, TX_PENDING, REMOVE_EVENT, SNAPSHOT_BEGIN, SNAPSHOT_END, SNAPSHOT_SNIP,
)
from bxk_app.regime_shadow_service import SessionWindow
from bxk_app.regime_shadow_http import ShadowSnapshotCache
from bxk_app.regime_shadow_worker import ShadowRefreshWorker

ET=ZoneInfo("America/New_York")
NOW=datetime(2026,12,14,11,0,15,tzinfo=ET)
SYMBOLS=tuple(CandleSymbol(x,"TEST_"+x,"TEST_"+x+"{=5m}") for x in ("SPX","VIX","VIX1D"))
WINDOWS=tuple(SessionWindow(datetime(2026,12,d,9,30,tzinfo=ET),datetime(2026,12,d,16,tzinfo=ET)) for d in (10,11,14))
STARTS=eligible_bar_starts(WINDOWS,NOW)
OWNER="00000000-0000-4000-8000-000000000042"


def event(symbol, at, flags=0, index=None, price=None):
    price=price or {"SPX":6000,"VIX":17,"VIX1D":12}[symbol.canonical]
    epoch=int(at.timestamp()*1000)
    return SimpleNamespace(event_symbol=symbol.event_symbol, event_flags=flags,
                           index=epoch if index is None else index,time=epoch,
                           open=price-.1,high=price+.2,low=price-.2,close=price,volume=None)


def history():
    # Per-symbol history in reverse chronological order, interleaved.
    rows=[]
    rev=list(reversed(STARTS))
    for i,t in enumerate(rev):
        for sym in SYMBOLS:
            flags=SNAPSHOT_BEGIN if i==0 else SNAPSHOT_END if i==len(rev)-1 else 0
            p=6000+(i%7)*.2 if sym.canonical=="SPX" else None
            rows.append(event(sym,t,flags,price=p))
    return rows


class MockStreamer:
    def __init__(self, events, *, hang=False):
        self.events=iter(events)
        self.hang=hang
        self.entered=self.closed=False
        self.subscription=None
        self.calls=[]
        self.blocked=asyncio.Event()

    async def __aenter__(self):
        self.entered=True
        return self

    async def __aexit__(self,*args):
        self.closed=True

    async def subscribe_candle(self,symbols,interval,**options):
        self.subscription=(symbols,interval,options)

    async def get_event(self,typ):
        self.calls.append(typ)
        try:
            return next(self.events)
        except StopIteration:
            self.blocked.set()
            if self.hang:
                await asyncio.Event().wait()
            raise RuntimeError("test stream ended: internal provider details")


async def allowed():
    return True


class AssemblerTest(unittest.TestCase):
    def test_interleaved_pending_boundary_and_removal(self):
        a=CandleSnapshotAssembler(SYMBOLS)
        for s in SYMBOLS:
            a.accept(event(s,NOW,SNAPSHOT_BEGIN|SNAPSHOT_END|TX_PENDING))
        self.assertFalse(a.ready)
        for s in SYMBOLS:
            a.accept(event(s,NOW,REMOVE_EVENT))
        self.assertTrue(a.ready)
        self.assertEqual(len(a.finish(NOW,eligible_starts=STARTS).candles),0)

    def test_truncated_and_unknown_flags_rejected(self):
        for flag in (SNAPSHOT_SNIP,32):
            a=CandleSnapshotAssembler(SYMBOLS)
            with self.assertRaises(CaptureRejected):
                a.accept(event(SYMBOLS[0],NOW,SNAPSHOT_BEGIN|flag))
            self.assertFalse(a.ready)

    def test_restart_discards_prior_symbol_generation(self):
        a=CandleSnapshotAssembler(SYMBOLS)
        for s in SYMBOLS:
            a.accept(event(s,STARTS[-1],SNAPSHOT_BEGIN|SNAPSHOT_END))
        self.assertTrue(a.ready)
        a.accept(event(SYMBOLS[0],STARTS[0],SNAPSHOT_BEGIN))
        self.assertFalse(a.ready)
        a.accept(event(SYMBOLS[0],STARTS[0],SNAPSHOT_END))
        self.assertTrue(a.ready)
        b=a.finish(NOW,eligible_starts=STARTS)
        self.assertEqual([c.start for c in b.candles if c.symbol=="SPX"],[STARTS[0]])

    def test_revision_by_index_and_remove_marker_with_no_prices(self):
        a=CandleSnapshotAssembler(SYMBOLS)
        t=STARTS[-1]
        s=SYMBOLS[0]
        a.accept(event(s,t,SNAPSHOT_BEGIN,price=6000))
        a.accept(event(s,t,TX_PENDING,price=6001))
        marker=event(s,STARTS[0],SNAPSHOT_END|REMOVE_EVENT)
        marker.open=marker.high=marker.low=marker.close=None
        a.accept(marker)
        for s in SYMBOLS[1:]:
            a.accept(event(s,t,SNAPSHOT_BEGIN|SNAPSHOT_END))
        self.assertEqual([c.close for c in a.finish(NOW,eligible_starts=STARTS).candles if c.symbol=="SPX"],[6001])

    def test_missing_begin_and_bound(self):
        with self.assertRaisesRegex(CaptureRejected,"BEGIN_MISSING"):
            CandleSnapshotAssembler(SYMBOLS).accept(event(SYMBOLS[0],NOW))
        a=CandleSnapshotAssembler(SYMBOLS,max_events=1)
        a.accept(event(SYMBOLS[0],NOW,SNAPSHOT_BEGIN))
        with self.assertRaisesRegex(CaptureRejected,"LIMIT_EXCEEDED"):
            a.accept(event(SYMBOLS[0],NOW,SNAPSHOT_END))


class CaptureTest(unittest.IsolatedAsyncioTestCase):
    async def run_capture(self,stream,**kwargs):
        options=dict(streamer_factory=lambda:stream,candle_event_type=SimpleNamespace,
                     symbols=SYMBOLS,sessions=WINDOWS,permission_check=allowed,
                     calendar_verified=True,clock=lambda:NOW)
        options.update(kwargs)
        return await capture_shadow_snapshot(**options)

    async def test_full_history_is_read_only_and_closes(self):
        stream=MockStreamer(history())
        result=await self.run_capture(stream)
        self.assertEqual(len(result["rows"]),len(STARTS))
        self.assertIsNotNone(result["score"])
        self.assertTrue(result["observation_only"])
        self.assertEqual(result["entry_permission"],"NOT_AUTHORIZED")
        self.assertEqual(stream.subscription,([s.subscription for s in SYMBOLS],"5m",{"start_time":WINDOWS[0].start,"extended_trading_hours":False}))
        self.assertTrue(stream.entered and stream.closed)

    async def test_postclose_spx_uses_same_connection_and_only_settled_pair(self):
        rth=tuple(CandleSymbol(s.canonical,s.subscription,s.subscription+"{=5m,tho=true}") for s in SYMBOLS)
        tech=SYMBOLS[0]
        data=[]
        for i,t in enumerate(reversed(STARTS)):
            for s in rth:
                data.append(event(s,t,SNAPSHOT_BEGIN if i==0 else SNAPSHOT_END if i==len(STARTS)-1 else 0))
        extra_times=[w.end+timedelta(minutes=5*i) for w in WINDOWS[:-1] for i in range(2)]
        # An unrelated technical candle with a deliberately extreme price must
        # not replace the original RTH series or appear in chart rows.
        data.append(event(tech,STARTS[-1],SNAPSHOT_BEGIN,price=6500))
        for i,t in enumerate(reversed(extra_times)):
            data.append(event(tech,t,SNAPSHOT_END if i==len(extra_times)-1 else 0,price=6030+i))
        stream=MockStreamer(data)
        subscriptions=[]
        original=stream.subscribe_candle
        async def record(*args,**kwargs):
            subscriptions.append((args,kwargs));await original(*args,**kwargs)
        stream.subscribe_candle=record
        r=await self.run_capture(stream,symbols=rth,postclose=True)
        self.assertTrue(stream.entered and stream.closed)
        self.assertEqual(len(subscriptions),2)
        self.assertFalse(subscriptions[0][1]["extended_trading_hours"])
        self.assertTrue(subscriptions[1][1]["extended_trading_hours"])
        self.assertEqual(subscriptions[1][0][0],[tech.subscription])
        self.assertEqual(r["technical_history"],"POSTCLOSE_SPX")
        self.assertEqual(len(r["rows"]),len(STARTS))
        self.assertEqual(r["rows"][-1]["ohlc"]["close"],6000)
        self.assertEqual(r["entry_permission"],"NOT_AUTHORIZED")
        missing=MockStreamer(data[:-2]+[data[-1]])
        failed=await self.run_capture(missing,symbols=rth,postclose=True)
        self.assertEqual(failed["reason"],"MISSING_POSTCLOSE_TECHNICAL_CANDLES")
        rejected=MockStreamer([])
        result=await self.run_capture(rejected,postclose=True)
        self.assertEqual(result["reason"],"POSTCLOSE_SYMBOL_MAPPING_UNVERIFIED")
        self.assertFalse(rejected.entered)

    async def test_entitlement_and_calendar_gates_before_network(self):
        async def denied(): return False
        for args,reason in (({"permission_check":denied},"DATA_ENTITLEMENT_UNVERIFIED"),
                            ({"calendar_verified":False},"NO_VERIFIED_SESSION_CALENDAR"),
                            ({"sessions":WINDOWS[:1]},"INSUFFICIENT_OR_INVALID_SESSION_HISTORY"),
                            ({"clock":lambda:NOW.replace(hour=17)},"MARKET_CLOSED")):
            stream=MockStreamer([])
            r=await self.run_capture(stream,**args)
            self.assertEqual(r["reason"],reason)
            self.assertFalse(stream.entered)

    async def test_revoked_permission_after_capture(self):
        checks=iter((True,False))
        async def revocation(): return next(checks)
        stream=MockStreamer(history())
        result=await self.run_capture(stream,permission_check=revocation)
        self.assertEqual(result["reason"],"DATA_ENTITLEMENT_UNVERIFIED")
        self.assertTrue(stream.closed)

    async def test_timeout_no_partial_publish_cleanup(self):
        stream=MockStreamer(history()[:-1],hang=True)
        result=await self.run_capture(stream,timeout_seconds=.03)
        self.assertEqual(result["reason"],"CANDLE_CAPTURE_TIMEOUT")
        self.assertEqual(result["rows"],[])
        self.assertTrue(stream.closed)

    async def test_disconnect_no_leak(self):
        stream=MockStreamer([])
        result=await self.run_capture(stream)
        self.assertEqual(result["reason"],"CANDLE_CAPTURE_FAILED")
        self.assertTrue(stream.closed)

    async def test_complete_flags_do_not_substitute_for_missing_bar(self):
        rows=history()
        rows.pop(12)
        result=await self.run_capture(MockStreamer(rows))
        self.assertEqual(result["reason"],"MISSING_SYNCHRONIZED_CANDLES")

    async def test_boundary_crossing_excludes_provisional_candles(self):
        capture_start=NOW.replace(minute=4,second=55)
        clock=iter((capture_start,NOW.replace(minute=5,second=20)))
        rows=history()
        forming=NOW.replace(second=0)
        # Add forming candle first per symbol; old first bar now unflagged.
        for e in rows[:3]: e.event_flags=0
        rows=[event(s,forming,SNAPSHOT_BEGIN) for s in SYMBOLS]+rows
        result=await self.run_capture(MockStreamer(rows),clock=lambda:next(clock))
        self.assertEqual(len(result["rows"]),len(STARTS))
        self.assertEqual(result["captured_at"],capture_start.astimezone(STARTS[-1].tzinfo).isoformat())

    async def test_worker_single_flight_and_failure_revokes(self):
        cache=ShadowSnapshotCache(OWNER,clock=lambda:NOW)
        worker=ShadowRefreshWorker(cache=cache,owner_user_id=OWNER,enabled=True)
        stream=MockStreamer(history())
        opts=dict(streamer_factory=lambda:stream,candle_event_type=SimpleNamespace,
                  symbols=SYMBOLS,sessions=WINDOWS,permission_check=allowed,calendar_verified=True)
        result=await worker.refresh(**opts)
        self.assertEqual(cache.read(OWNER)["score"],result["score"])
        stream=MockStreamer([],hang=True)
        opts["streamer_factory"]=lambda:stream
        task=asyncio.create_task(worker.refresh(**opts))
        await stream.blocked.wait()
        self.assertEqual((await worker.refresh(**opts))["reason"],"SHADOW_CAPTURE_IN_PROGRESS")
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(cache.read(OWNER)["reason"],"SHADOW_CAPTURE_CANCELLED")

    async def test_disabled_and_wrong_owner(self):
        cache=ShadowSnapshotCache(OWNER,clock=lambda:NOW)
        with self.assertRaises(ValueError):
            ShadowRefreshWorker(cache=cache,owner_user_id="00000000-0000-4000-8000-000000000043")
        self.assertEqual((await ShadowRefreshWorker(cache=cache,owner_user_id=OWNER).refresh())["reason"],"SHADOW_WORKER_DISABLED")


if __name__=="__main__":
    unittest.main()
