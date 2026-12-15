"""Synthetic provider calls; no broker session or outbound network."""
import json
import unittest
from bxk_app.regime_readonly_feed import QuoteOnlySession, build_feed_runner, BASE
from bxk_app.regime_preview_boundary import PROJECT, ENVIRONMENT, SERVICE

URL="wss://example.invalid/realtime"

class Reply:
    def __init__(self,data):self.data=data
    def raise_for_status(self):pass
    def json(self):return self.data

class Client:
    def __init__(self, token_scope="read", level="api", url=URL):
        self.scope=token_scope;self.level=level;self.url=url;self.calls=[]
    def __call__(self,**kw):
        self.kw=kw;return self
    async def __aenter__(self):return self
    async def __aexit__(self,*args):pass
    async def post(self,url,**kw):
        self.calls.append(("POST",url,kw))
        return Reply({"token_type":"Bearer","access_token":"synthetic-access","scope":self.scope})
    async def get(self,url,**kw):
        self.calls.append(("GET",url,kw))
        return Reply({"data":{"token":"synthetic-quote","level":self.level,"dxlink-url":self.url}})

class ReadOnlyFeedTest(unittest.IsolatedAsyncioTestCase):
    async def test_exact_two_endpoints_and_no_generic_methods(self):
        client=Client()
        session=QuoteOnlySession(secret="synthetic",refresh="synthetic",quote_url=URL,client_factory=client)
        for bad in ("/accounts","/orders","https://other.invalid/api-quote-tokens"):
            with self.assertRaises(PermissionError):await session._get(bad)
        self.assertEqual(client.calls,[])
        self.assertFalse(hasattr(session,"_post"))
        quote=await session._get("/api-quote-tokens")
        self.assertEqual(quote,{"dxlink-url":URL,"token":"synthetic-quote"})
        self.assertEqual([(x[0],x[1]) for x in client.calls],[("POST",BASE+"/oauth/token"),("GET",BASE+"/api-quote-tokens")])
        self.assertEqual(client.calls[0][2]["json"]["scope"],"read")
        self.assertFalse(client.kw["follow_redirects"])

    async def test_reject_broader_scope_delayed_unreviewed_endpoint(self):
        for client in (Client(token_scope="read trade"),Client(level="demo"),Client(url="wss://unexpected.invalid/realtime")):
            session=QuoteOnlySession(secret="synthetic",refresh="synthetic",quote_url=URL,client_factory=client)
            with self.assertRaises(PermissionError):await session._get("/api-quote-tokens")

    async def test_default_disabled_and_dedicated_environment_gate(self):
        self.assertIsNone(build_feed_runner({},""))
        env={"BXK_REGIME_FEED_ENABLED":"true"}
        with self.assertRaises(ValueError):build_feed_runner(env,"")
        env.update(RAILWAY_PROJECT_ID=PROJECT,RAILWAY_ENVIRONMENT_ID=ENVIRONMENT,
                   RAILWAY_SERVICE_ID=SERVICE,RAILWAY_ENVIRONMENT_NAME="staging",
                   BXK_LIVE_TRADING_ENABLED="false")
        db="postgresql://synthetic:synthetic@postgres.railway.internal/railway"
        with self.assertRaises(ValueError):build_feed_runner(env,db)
        env.update(BXK_REGIME_FEED_READ_GRANT_VERIFIED="true",BXK_REGIME_FEED_ENTITLEMENT_VERIFIED="true",
                   BXK_REGIME_SHADOW_OWNER_UUID="11111111-2222-3333-4444-555555555555",
                   BXK_REGIME_FEED_REVIEWED_AT="2026-12-14T14:00:00+00:00",
                   BXK_REGIME_FEED_PERIOD_SECONDS="45",
                   BXK_REGIME_FEED_SYMBOLS_JSON=json.dumps([{"canonical":s,"subscription":s,"event_symbol":s+"{=5m,tho=true}"} for s in ("SPX","VIX","VIX1D")]),
                   BXK_REGIME_FEED_CLIENT_SECRET="synthetic",BXK_REGIME_FEED_REFRESH_TOKEN="synthetic",
                   BXK_REGIME_FEED_QUOTE_URL=URL)
        client=Client()
        runner=build_feed_runner(env,db,client_factory=client,streamer_type=object,candle_type=object)
        self.assertTrue(callable(runner));self.assertEqual(client.calls,[])
        for key in ("RAILWAY_PROJECT_ID","BXK_LIVE_TRADING_ENABLED","BXK_REGIME_FEED_READ_GRANT_VERIFIED"):
            with self.assertRaises(ValueError):build_feed_runner({**env,key:"wrong"},db,client_factory=client,streamer_type=object,candle_type=object)
