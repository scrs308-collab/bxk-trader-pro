"""Synthetic provider calls; no broker session or outbound network."""
import json
import unittest
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from bxk_app.regime_readonly_feed import QuoteOnlySession, TemporaryQuoteSession, RenewableQuoteSession, build_feed_runner, BASE, REVIEWED_QUOTE_URL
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
                   BXK_REGIME_FEED_QUOTE_TOKEN="synthetic",
                   BXK_REGIME_FEED_QUOTE_ISSUED_AT="2026-12-14T13:00:00+00:00",
                   BXK_REGIME_FEED_QUOTE_EXPIRES_AT="2026-12-15T13:00:00+00:00",
                   BXK_REGIME_FEED_TRIAL_ONLY="true", BXK_REGIME_FEED_TRIAL_CAPTURES="2",
                   BXK_REGIME_FEED_QUOTE_URL=REVIEWED_QUOTE_URL)
        clock=lambda: datetime(2026,12,14,15,tzinfo=timezone.utc)
        client=Client()
        runner=build_feed_runner(env,db,clock=clock,client_factory=client,streamer_type=object,candle_type=object)
        self.assertTrue(callable(runner));self.assertEqual(client.calls,[])
        for key in ("RAILWAY_PROJECT_ID","BXK_LIVE_TRADING_ENABLED","BXK_REGIME_FEED_READ_GRANT_VERIFIED"):
            with self.assertRaises(ValueError):build_feed_runner({**env,key:"wrong"},db,clock=clock,client_factory=client,streamer_type=object,candle_type=object)

        for key,value in (("BXK_REGIME_FEED_CLIENT_SECRET","synthetic"),
                          ("BXK_REGIME_FEED_REFRESH_TOKEN","synthetic"),
                          ("BXK_REGIME_FEED_TRIAL_CAPTURES","4"),
                          ("BXK_REGIME_FEED_QUOTE_URL",URL),
                          ("BXK_REGIME_FEED_QUOTE_EXPIRES_AT","2026-12-14T15:00:00+00:00"),
                          ("BXK_REGIME_FEED_POSTCLOSE_TECHNICAL","true")):
            with self.assertRaises(ValueError):
                build_feed_runner({**env,key:value},db,clock=clock,streamer_type=object,candle_type=object)
        from uuid import UUID
        runtime=SimpleNamespace(cache=SimpleNamespace(owner_user_id=UUID(env["BXK_REGIME_SHADOW_OWNER_UUID"])),
                                refresh_once=AsyncMock(return_value={"rows":[]}))
        await runner(runtime)
        self.assertEqual(runtime.refresh_once.await_count,1)
        self.assertTrue(await runtime.refresh_once.call_args.kwargs["permission_check"]())
        self.assertFalse(runtime.refresh_once.call_args.kwargs["postclose"])
        runtime.refresh_once=AsyncMock(return_value={"rows":[{}]})
        with patch("bxk_app.regime_readonly_feed.asyncio.sleep", new_callable=AsyncMock):
            await runner(runtime)
        self.assertEqual(runtime.refresh_once.await_count,2)
        self.assertEqual(client.calls,[])


    async def test_temporary_quote_token_only_and_expires(self):
        issued=datetime(2026,12,14,13,tzinfo=timezone.utc)
        now=[issued+timedelta(hours=1)]
        s=TemporaryQuoteSession(token="synthetic", quote_url=REVIEWED_QUOTE_URL,
            issued_at=issued, expires_at=issued+timedelta(hours=24),clock=lambda:now[0])
        self.assertEqual(await s._get("/api-quote-tokens"),
                         {"token":"synthetic","dxlink-url":REVIEWED_QUOTE_URL})
        self.assertFalse(hasattr(s,"_post"))
        with self.assertRaises(PermissionError): await s._get("/accounts")
        now[0]=issued+timedelta(hours=24)-timedelta(seconds=30)
        with self.assertRaises(PermissionError): await s._get("/api-quote-tokens")


class RenewableClient(Client):
    def __init__(self, now, **kwargs):
        super().__init__(url=REVIEWED_QUOTE_URL, **kwargs)
        self.now=now

    async def get(self,url,**kw):
        self.calls.append(("GET",url,kw))
        return Reply({"data":{"token":"synthetic-quote","level":self.level,
            "dxlink-url":self.url,"issued-at":self.now[0].isoformat(),
            "expires-at":(self.now[0]+timedelta(hours=24)).isoformat()}})


class RenewableFeedTest(unittest.IsolatedAsyncioTestCase):
    async def test_renewal_cache_and_expiry(self):
        now=[datetime(2026,12,15,15,tzinfo=timezone.utc)]
        client=RenewableClient(now)
        session=RenewableQuoteSession(secret="synthetic",refresh="synthetic",
            quote_url=REVIEWED_QUOTE_URL,clock=lambda:now[0],client_factory=client)
        with self.assertRaises(PermissionError): await session._get("/accounts")
        self.assertEqual(client.calls,[])
        for _ in range(2):
            self.assertEqual((await session._get("/api-quote-tokens"))["token"],"synthetic-quote")
        self.assertEqual(len(client.calls),2)
        now[0]+=timedelta(hours=23,minutes=56)
        await session._get("/api-quote-tokens")
        self.assertEqual(len(client.calls),4)
        self.assertFalse(hasattr(session,"_post"))

    async def test_invalid_scope_and_expired_return_fail_closed(self):
        now=[datetime(2026,12,15,15,tzinfo=timezone.utc)]
        for bad in (RenewableClient(now,token_scope="read trade"),RenewableClient(now,level="demo")):
            s=RenewableQuoteSession(secret="synthetic",refresh="synthetic",
                quote_url=REVIEWED_QUOTE_URL,clock=lambda:now[0],client_factory=bad)
            with self.assertRaises(PermissionError): await s._get("/api-quote-tokens")
            self.assertIsNone(s._token)
        old=RenewableClient([now[0]-timedelta(days=2)])
        s=RenewableQuoteSession(secret="synthetic",refresh="synthetic",
            quote_url=REVIEWED_QUOTE_URL,clock=lambda:now[0],client_factory=old)
        with self.assertRaises(PermissionError): await s._get("/api-quote-tokens")

    async def test_dedicated_mode_requires_isolation_and_revokes_at_close(self):
        from uuid import UUID
        env=dict(RAILWAY_PROJECT_ID=PROJECT,RAILWAY_ENVIRONMENT_ID=ENVIRONMENT,
            RAILWAY_SERVICE_ID=SERVICE,RAILWAY_ENVIRONMENT_NAME="staging",
            BXK_LIVE_TRADING_ENABLED="false",BXK_REGIME_FEED_ENABLED="true",
            BXK_REGIME_FEED_READ_GRANT_VERIFIED="true",BXK_REGIME_FEED_ENTITLEMENT_VERIFIED="true",
            BXK_REGIME_FEED_DEDICATED_CLIENT_VERIFIED="true",
            BXK_REGIME_SHADOW_OWNER_UUID="11111111-2222-3333-4444-555555555555",
            BXK_REGIME_FEED_REVIEWED_AT="2026-12-15T14:00:00+00:00",
            BXK_REGIME_FEED_PERIOD_SECONDS="60",BXK_REGIME_FEED_TRIAL_ONLY="false",
            BXK_REGIME_FEED_CLIENT_SECRET="synthetic",BXK_REGIME_FEED_REFRESH_TOKEN="synthetic",
            BXK_REGIME_FEED_QUOTE_URL=REVIEWED_QUOTE_URL,
            BXK_REGIME_FEED_SYMBOLS_JSON=json.dumps([{"canonical":s,"subscription":s,
                "event_symbol":s+"{=5m,tho=true}"} for s in ("SPX","VIX","VIX1D")]))
        now=[datetime(2026,12,15,15,tzinfo=timezone.utc)]
        client=RenewableClient(now)
        db="postgresql://synthetic:synthetic@postgres.railway.internal/railway"
        def build(e):return build_feed_runner(e,db,clock=lambda:now[0],client_factory=client,
                                                  streamer_type=object,candle_type=object)
        for k,v in (("BXK_REGIME_FEED_DEDICATED_CLIENT_VERIFIED","false"),
                    ("BXK_REGIME_FEED_CLIENT_SECRET",""),("BXK_REGIME_FEED_PERIOD_SECONDS","30"),
                    ("BXK_REGIME_FEED_QUOTE_TOKEN","old"),("BXK_LIVE_TRADING_ENABLED","true")):
            with self.assertRaises(ValueError):build({**env,k:v})
        runner=build(env)
        cache=SimpleNamespace(owner_user_id=UUID(env["BXK_REGIME_SHADOW_OWNER_UUID"]),publish=AsyncMock())
        runtime=SimpleNamespace(cache=cache,refresh_once=AsyncMock(return_value={"rows":[]}))
        await runner(runtime)
        self.assertEqual(runtime.refresh_once.await_count,1)
        self.assertTrue(await runtime.refresh_once.call_args.kwargs["permission_check"]())
        self.assertFalse(runtime.refresh_once.call_args.kwargs["postclose"])
        corrected=build({**env,"BXK_REGIME_FEED_POSTCLOSE_TECHNICAL":"true"})
        await corrected(runtime)
        self.assertTrue(runtime.refresh_once.call_args.kwargs["postclose"])
        with self.assertRaises(ValueError):build({**env,"BXK_REGIME_FEED_POSTCLOSE_TECHNICAL":"invalid"})
        runtime.refresh_once.reset_mock()
        await runner(runtime)
        self.assertEqual(client.calls,[])
        now[0]=datetime(2026,12,15,21,tzinfo=timezone.utc)
        self.assertFalse(await runtime.refresh_once.call_args.kwargs["permission_check"]())
        cache.publish=lambda *args:True
        await runner(runtime)
        self.assertEqual(runtime.refresh_once.await_count,1)
