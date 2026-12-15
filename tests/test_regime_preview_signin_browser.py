"""Native Chromium login/logout form regression, synthetic ASGI only."""
import unittest
from test_regime_shadow_chart_browser import CHROMIUM, sync_playwright
import test_regime_preview_signin as signin_fixture
ORIGIN = signin_fixture.ORIGIN


@unittest.skipUnless(sync_playwright and CHROMIUM, "Opt-in Chromium test")
class PreviewSigninBrowserTest(unittest.TestCase):
    def test_native_same_origin_forms(self):
        # Route requests into the actual ASGI app without browser network,
        # real credentials, or manual Origin headers.
        fixture = signin_fixture.PreviewSigninTest()
        with fixture.make() as client, sync_playwright() as p:
            browser = p.chromium.launch(executable_path=CHROMIUM, headless=True,
                                        args=["--no-sandbox"])
            try:
                page = browser.new_page()
                posts = []

                def respond(route):
                    req = route.request
                    if not req.url.startswith(ORIGIN + "/"):
                        route.abort()
                        return
                    headers = req.all_headers()
                    if req.method == "POST":
                        posts.append((req.url, headers.get("origin")))
                    # The browser, not TestClient, must store the session cookie.
                    client.cookies.clear()
                    reply = client.request(req.method, req.url, headers=headers,
                                           content=req.post_data_buffer,
                                           follow_redirects=False)
                    route.fulfill(status=reply.status_code,
                                  headers=dict(reply.headers), body=reply.content)

                page.route("**/*", respond)
                page.goto(ORIGIN + "/login")
                page.locator('input[name="username"]').fill("owner")
                page.locator('input[name="password"]').fill("synthetic")
                page.get_by_role("button", name="Sign in").click()
                page.wait_for_url(ORIGIN + "/")
                self.assertEqual(posts, [(ORIGIN + "/login", ORIGIN)])
                self.assertTrue(page.locator("#regime-shadow-panel").is_visible())
                cookies = page.context.cookies()
                self.assertTrue(any(c["name"] == "__Host-bxk_regime_preview"
                                    and c["secure"] and c["httpOnly"]
                                    and c["sameSite"] == "Strict" for c in cookies))
                page.get_by_role("button", name="Sign out").click()
                page.wait_for_url(ORIGIN + "/login")
                self.assertEqual(posts[-1], (ORIGIN + "/logout", ORIGIN))
                self.assertFalse(any(c["name"] == "__Host-bxk_regime_preview"
                                     for c in page.context.cookies()))
            finally:
                browser.close()
