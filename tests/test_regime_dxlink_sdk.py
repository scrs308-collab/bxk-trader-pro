"""Opt-in actual pinned tastytrade Candle / method surface compatibility.

No Session created, no network. Required in isolated CI when BXK_TEST_SDK=1.
"""
import inspect
import os
import unittest
from datetime import datetime, timezone, timedelta
from importlib.metadata import version

from bxk_app.regime_dxlink_capture import CandleSnapshotAssembler, SNAPSHOT_BEGIN, SNAPSHOT_END
from test_regime_dxlink_capture import SYMBOLS, STARTS, NOW


@unittest.skipUnless(os.environ.get("BXK_TEST_SDK") == "1", "Opt-in installed SDK compatibility test")
class ActualSDKTest(unittest.TestCase):
    def test_real_candle_event_model_and_streamer_signature(self):
        from tastytrade import DXLinkStreamer
        from tastytrade.dxfeed import Candle
        self.assertEqual(version("tastytrade"),os.environ.get("BXK_TEST_SDK_VERSION","13.0.0"))
        params=inspect.signature(DXLinkStreamer.subscribe_candle).parameters
        self.assertTrue({"symbols","interval","start_time","extended_trading_hours"} <= set(params))
        self.assertIn("event_class",inspect.signature(DXLinkStreamer.get_event).parameters)
        from bxk_app.regime_readonly_feed import QuoteOnlySession, TemporaryQuoteSession, REVIEWED_QUOTE_URL
        quote_only = QuoteOnlySession(secret="synthetic", refresh="synthetic",
                                      quote_url="wss://example.invalid/realtime", client_factory=object)
        streamer = DXLinkStreamer(quote_only)
        self.assertIs(streamer.session, quote_only)
        self.assertFalse(hasattr(quote_only, "_post"))
        now=datetime(2026,12,14,15,tzinfo=timezone.utc)
        temporary=TemporaryQuoteSession(token="synthetic",quote_url=REVIEWED_QUOTE_URL,
            issued_at=now-timedelta(hours=1),expires_at=now+timedelta(hours=1),clock=lambda:now)
        self.assertIs(DXLinkStreamer(temporary).session,temporary)
        self.assertFalse(hasattr(temporary,"_post"))
        a=CandleSnapshotAssembler(SYMBOLS)
        for s,price in zip(SYMBOLS,(6000,17,12),strict=True):
            stamp=int(STARTS[-1].timestamp()*1000)
            c=Candle(eventSymbol=s.event_symbol,eventTime=0,eventFlags=SNAPSHOT_BEGIN|SNAPSHOT_END,
                     index=stamp,time=stamp,sequence=0,count=1,open=price,high=price,
                     low=price,close=price,volume=None)
            a.accept(c)
        self.assertTrue(a.ready)
        batch=a.finish(NOW,eligible_starts=STARTS)
        self.assertEqual([c.symbol for c in batch.candles],["SPX","VIX","VIX1D"])
        self.assertEqual([c.close for c in batch.candles],[6000,17,12])


if __name__=="__main__":
    unittest.main()
