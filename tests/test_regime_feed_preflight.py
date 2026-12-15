"""Offline checks for the one-shot staging preflight."""
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout
from io import StringIO
from bxk_app.regime_preview_boundary import PROJECT, ENVIRONMENT, SERVICE
from tools.regime_feed_preflight import allowed, discovery, main
from test_regime_readonly_feed import Client, Reply, URL, BASE


class FeedPreflightTests(unittest.IsolatedAsyncioTestCase):
    def test_boundary(self):
        env = dict(RAILWAY_PROJECT_ID=PROJECT, RAILWAY_ENVIRONMENT_ID=ENVIRONMENT,
                   RAILWAY_ENVIRONMENT_NAME="staging", RAILWAY_SERVICE_ID=SERVICE,
                   DATABASE_URL="postgresql://u:p@postgres.railway.internal/railway",
                   BXK_PREVIEW_MODE="true", BXK_REGIME_ISOLATED_STAGING="true",
                   BXK_REGIME_SIGNIN_ENABLED="true", BXK_LIVE_TRADING_ENABLED="false")
        self.assertTrue(allowed(env))
        for key in env:
            self.assertFalse(allowed({**env, key: "wrong"}), key)
        self.assertFalse(allowed({**env, "BXK_REGIME_FEED_ENABLED": "true"}))

    async def test_only_safe_metadata_and_fixed_endpoints(self):
        c = Client()
        result = await discovery("synthetic-secret", "synthetic-refresh", client_factory=c)
        self.assertEqual(result, {"scope": "echoed_read", "level": "api", "endpoint": URL})
        self.assertEqual([(x[0], x[1]) for x in c.calls],
                         [("POST", BASE+"/oauth/token"), ("GET", BASE+"/api-quote-tokens")])
        self.assertFalse(c.kw["follow_redirects"])
        self.assertFalse(c.kw["trust_env"])

    async def test_reject_scope_and_unsafe_url(self):
        for c in (Client(token_scope="read trade"), Client(level="demo"),
                  Client(url="wss://example.invalid/realtime?token=secret"),
                  Client(url="wss://secret@example.invalid/realtime"),
                  Client(url="wss://example.invalid/realtime\n")):
            with self.assertRaises(PermissionError):
                await discovery("synthetic", "synthetic", client_factory=c)

    async def test_omitted_scope_is_not_verified(self):
        class NoEcho(Client):
            async def post(self, url, **kw):
                return Reply({"token_type": "Bearer", "access_token": "synthetic"})
        result = await discovery("synthetic", "synthetic", client_factory=NoEcho())
        self.assertEqual(result["scope"], "not_echoed")

    def test_error_output_is_sanitized(self):
        out = StringIO()
        with patch("tools.regime_feed_preflight.allowed", return_value=True), \
             patch("tools.regime_feed_preflight.sys.stdin.isatty", return_value=True), \
             patch("builtins.input", return_value="YES"), \
             patch("tools.regime_feed_preflight.getpass.getpass", return_value="private-secret"), \
             patch("tools.regime_feed_preflight.discovery", side_effect=ValueError("private-secret")), \
             redirect_stdout(out):
            with self.assertRaises(SystemExit) as cm:
                main()
        self.assertNotIn("private-secret", str(cm.exception) + out.getvalue())
