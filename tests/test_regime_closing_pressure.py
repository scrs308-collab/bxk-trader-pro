import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from bxk_app.regime_closing_pressure import ClosingAssembler, decide, select_es, decision_time
from bxk_app.regime_dxlink_capture import SNAPSHOT_BEGIN, SNAPSHOT_END, TX_PENDING

START = datetime(2026,12,17,20,40,tzinfo=timezone.utc)
END = START+timedelta(minutes=20)

class ClosingTest(unittest.TestCase):
    def make(self, direction=1, missing=False, pending=False):
        a=ClosingAssembler("SPX{=1m,tho=true}","/ESH27:XCME{=1m}")
        spx,es=a.series
        for symbol in (spx,es):
            for i in range(15):
                if missing and symbol==es and i==7:
                    continue
                price=100 if i<10 else 100+direction*5
                flags=SNAPSHOT_BEGIN if i==0 else (SNAPSHOT_END | (TX_PENDING if pending else 0)) if i==14 else 0
                a.accept(SimpleNamespace(event_symbol=symbol,event_flags=flags,index=i,
                    time=int((START+timedelta(minutes=i)).timestamp()*1000),
                    open=price,high=price+1,low=price-1,close=price,volume=10))
        return a,spx,es

    def test_same_replay_rule_and_volume(self):
        for direction,label in ((1,"Upward pressure"),(-1,"Downward pressure"),(0,"No signal")):
            a,s,e=self.make(direction)
            self.assertTrue(a.ready)
            result=decide(a.series,s,e,START)
            self.assertEqual(result["direction"],label)
            self.assertEqual(result["es_volume"],50)

    def test_missing_or_pending(self):
        a,s,e=self.make(missing=True)
        with self.assertRaises(ValueError):
            decide(a.series,s,e,START)
        a,_,_=self.make(pending=True)
        self.assertFalse(a.ready)

    def test_active_exact_contract(self):
        row={"product-code":"ES","active":True,"active-month":True,"exchange":"CME",
             "streamer-symbol":"/ESH27:XCME","streamer-exchange-code":"XCME",
             "stops-trading-at":"2027-03-19T13:30:00Z"}
        self.assertEqual(select_es([row],START,END),"/ESH27:XCME")
        for rows in ([],[row,row],[dict(row,**{"streamer-symbol":"ES1!"})],
                     [dict(row,**{"stops-trading-at":"2026-12-17T13:30:00Z"})]):
            with self.assertRaises(ValueError):
                select_es(rows,START,END)

    def test_full_session_only(self):
        self.assertEqual(decision_time(SimpleNamespace(end=END)),END-timedelta(minutes=5))
        self.assertIsNone(decision_time(SimpleNamespace(end=END-timedelta(hours=3))))

class CaptureTest(unittest.IsolatedAsyncioTestCase):
    async def test_only_after_close_of_decision_bar_and_exact_subscriptions(self):
        from bxk_app.regime_closing_pressure import capture_closing
        from bxk_app.regime_dxlink_capture import CandleSymbol
        class Fake:
            def __init__(self):
                self.calls=[]
                self.events=[]
            async def __aenter__(self): return self
            async def __aexit__(self,*args): pass
            async def subscribe_candle(self,symbols,interval,*,start_time,extended_trading_hours):
                self.calls.append((symbols,interval,start_time,extended_trading_hours))
                symbol=symbols[0]+("{=m}" if extended_trading_hours else "{=m,tho=true}")
                for i in reversed(range(15)):
                    price=100 if i<10 else 105
                    self.events.append(SimpleNamespace(event_symbol=symbol,
                        event_flags=SNAPSHOT_BEGIN if i==14 else SNAPSHOT_END if i==0 else 0,
                        index=i,time=int((start_time+timedelta(minutes=i)).timestamp()*1000),
                        open=price,high=price+1,low=price-1,close=price,volume=10))
            async def get_event(self,kind): return self.events.pop(0)
        f=Fake()
        async def allowed(): return True
        async def resolve(now,end): return "/ESH27:XCME"
        now=END-timedelta(minutes=5)+timedelta(seconds=10)
        args=dict(window=SimpleNamespace(start=START-timedelta(hours=6),end=END),spx_mapping=CandleSymbol("SPX","SPX","SPX{=5m,tho=true}"),
                  resolve_es=resolve,permitted=allowed,streamer_factory=lambda:f,candle_type=object)
        self.assertIsNone(await capture_closing(clock=lambda:now-timedelta(seconds=11),**args))
        self.assertEqual(f.calls,[])
        r=await capture_closing(clock=lambda:now,**args)
        self.assertEqual(r["status"],"observed")
        self.assertEqual(r["direction"],"Upward pressure")
        self.assertEqual(f.calls,[ (["SPX"],"1m",START,False),
                                 (["/ESH27:XCME"],"1m",START,True)])
        self.assertEqual(r["es_volume"],50)
        self.assertIsNone(await capture_closing(clock=lambda:now+timedelta(minutes=2),**args))

        check = await capture_closing(clock=lambda:now-timedelta(minutes=30),preflight=True,**args)
        self.assertEqual(check,{"status":"verified","volume_available":True})
