"""Native Chromium HTTPS form regression, synthetic ASGI only.

A loopback TLS server forwards requests to the actual ASGI app. Unlike
Playwright route interception, real redirects and cookies reach Chromium.
"""
import http.server
import ssl
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from test_regime_shadow_chart_browser import CHROMIUM, sync_playwright
import test_regime_preview_signin as signin_fixture

ORIGIN = signin_fixture.ORIGIN


@unittest.skipUnless(sync_playwright and CHROMIUM, "Opt-in Chromium test")
class PreviewSigninBrowserTest(unittest.TestCase):
    def test_native_same_origin_forms(self):
        fixture = signin_fixture.PreviewSigninTest()
        posts = []
        with fixture.make() as client, tempfile.TemporaryDirectory() as tmp:
            cert, key = Path(tmp)/"cert.pem", Path(tmp)/"key.pem"
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048",
                            "-nodes", "-days", "1", "-subj", "/CN=preview.example.invalid",
                            "-keyout", str(key), "-out", str(cert)],
                           check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

            class Handler(http.server.BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass

                def forward(self):
                    length = int(self.headers.get("Content-Length", "0"))
                    data = self.rfile.read(length) if length else None
                    if self.command == "POST":
                        posts.append((self.path, self.headers.get("Origin")))
                    # Browser owns cookie state; TestClient's jar is not trusted.
                    client.cookies.clear()
                    reply = client.request(self.command, ORIGIN + self.path,
                                           headers=dict(self.headers), content=data,
                                           follow_redirects=False)
                    self.send_response(reply.status_code)
                    for name, value in reply.headers.multi_items():
                        if name.lower() not in {"connection", "transfer-encoding"}:
                            self.send_header(name, value)
                    self.end_headers()
                    self.wfile.write(reply.content)

                do_GET = forward
                do_POST = forward

            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(cert, key)
            server.socket = tls.wrap_socket(server.socket, server_side=True)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch(
                        executable_path=CHROMIUM, headless=True,
                        args=["--no-sandbox", "--no-proxy-server",
                              f"--host-resolver-rules=MAP preview.example.invalid 127.0.0.1:{server.server_port}"])
                    try:
                        page = browser.new_page(ignore_https_errors=True)
                        page.goto(ORIGIN + "/login")
                        page.locator('input[name="username"]').fill("owner")
                        page.locator('input[name="password"]').fill("synthetic")
                        with page.expect_response(lambda r: r.url == ORIGIN + "/login"
                                                  and r.request.method == "POST") as response:
                            page.get_by_role("button", name="Sign in").click()
                        self.assertEqual(response.value.status, 303, f"Native POST origins: {posts}")
                        page.wait_for_url(ORIGIN + "/", timeout=5000)
                        self.assertEqual(posts, [("/login", ORIGIN)])
                        self.assertTrue(page.locator("#regime-shadow-panel").is_visible())
                        self.assertTrue(any(c["name"] == "__Host-bxk_regime_preview"
                                            and c["secure"] and c["httpOnly"]
                                            and c["sameSite"] == "Strict"
                                            for c in page.context.cookies()))
                        with page.expect_response(lambda r: r.url == ORIGIN + "/logout"
                                                  and r.request.method == "POST") as response:
                            page.get_by_role("button", name="Sign out").click()
                        self.assertEqual(response.value.status, 303, f"Native POST origins: {posts}")
                        page.wait_for_url(ORIGIN + "/login", timeout=5000)
                        self.assertEqual(posts[-1], ("/logout", ORIGIN))
                        self.assertFalse(any(c["name"] == "__Host-bxk_regime_preview"
                                             for c in page.context.cookies()))
                    finally:
                        browser.close()
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)
