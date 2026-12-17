"""Real browser of server-composed owner panel using synthetic intercepted API.

No production dashboard, credentials, external network or order submission.
"""
import json
import unittest
from test_regime_shadow_chart_browser import sync_playwright, CHROMIUM, ROOT, fixture
from test_regime_staging import SETTINGS, HTML, _synthetic_owner
from bxk_app.regime_staging import create_staging_runtime
from starlette.requests import Request


@unittest.skipUnless(sync_playwright and CHROMIUM,"Opt-in Chromium test")
class StagingBrowserTest(unittest.TestCase):
    def test_owner_panel_only_fetches_when_expanded_and_clears_on_close(self):
        runtime=create_staging_runtime(SETTINGS,owner_dependency=_synthetic_owner)
        req=Request({"type":"http","headers":[(b"x-test-owner",b"owner")]})
        html=runtime.dashboard_html(HTML.replace("<html>","<html><head><meta charset='utf-8'><link rel='icon' href='data:,'></head>"),req)
        report=fixture()
        requests=[]
        unexpected=[]
        closing_requests=[]
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=CHROMIUM,headless=True,args=["--no-sandbox"])
            try:
                page=browser.new_page()
                errors=[]
                page.on("pageerror",lambda e:errors.append(str(e)))
                page.add_init_script("Date.now=()=>Date.parse("+json.dumps(report["as_of"])+")")

                def respond(route):
                    url=route.request.url
                    if url=="http://bxk-shadow.test/":
                        route.fulfill(content_type="text/html; charset=utf-8",body=html)
                    elif url in ["http://bxk-shadow.test/static/"+name for name in
                                 ("regime-shadow-chart.js","regime-shadow-host.js","regime-shadow-mount.js",
                                  "closing-pressure-replay.js")]:
                        route.fulfill(content_type="application/javascript; charset=utf-8",body=(ROOT/"static"/url.rsplit("/",1)[-1]).read_text())
                    elif url=="http://bxk-shadow.test/api/regime-shadow/snapshot":
                        requests.append(route.request.method)
                        route.fulfill(content_type="application/json",headers={"X-BXK-Server-Time":report["as_of"]},body=json.dumps(report))
                    elif url=="http://bxk-shadow.test/api/regime/closing-pressure":
                        closing_requests.append(route.request.method)
                        route.fulfill(content_type="application/json",body=json.dumps({
                            "status":"observed","direction":"Upward pressure","session":"2026-12-17",
                            "contract":"/ESH27:XCME","es_move":5.0,"es_volume":50,
                            "captured_at":"2026-12-17T20:55:20Z"}))
                    else:
                        unexpected.append(url)
                        route.abort()
                page.route("**/*",respond)
                page.goto("http://bxk-shadow.test/")
                page.wait_for_function("typeof document.getElementById('regime-shadow-chart').setSnapshot === 'function'")
                panel=page.locator("#regime-shadow-panel")
                chart=page.locator("#regime-shadow-chart")
                self.assertEqual(requests,[])
                panel.locator(":scope > summary").click()
                chart.locator("#mode").filter(has_text="CURRENT SNAPSHOT").wait_for()
                self.assertEqual(requests,["GET"])
                self.assertEqual(chart.locator("#score").inner_text(),str(report["score"])+"/100")
                self.assertEqual(page.locator("#trade-control").inner_text(),"Legacy control")
                # Nested comparison details must not initiate or stop the feed.\n                chart.locator("#parity summary").click()\n                self.assertTrue(panel.evaluate("el=>el.open"))\n                self.assertTrue(chart.locator("#parity").evaluate("el=>el.open"))\n                self.assertEqual(requests,["GET"])\n                # Closing by keyboard is also supported by native details.
                panel.locator(":scope > summary").focus()
                panel.locator(":scope > summary").press("Space")
                page.wait_for_function("!document.getElementById('regime-shadow-panel').open", polling=100, timeout=5000)
                page.wait_for_function("document.getElementById('regime-shadow-chart').report === null && document.getElementById('regime-shadow-chart').shadowRoot.getElementById('score').textContent === '—'",polling=100,timeout=5000)
                self.assertEqual(requests,["GET"])
                panel.locator(":scope > summary").click(position={"x":20,"y":12})
                chart.locator("#mode").filter(has_text="CURRENT SNAPSHOT").wait_for(timeout=5000)
                panel.locator(":scope > summary").click(position={"x":20,"y":12})
                page.wait_for_function("!document.getElementById('regime-shadow-panel').open", polling=100, timeout=5000)
                page.wait_for_function("document.getElementById('regime-shadow-chart').report === null && document.getElementById('regime-shadow-chart').shadowRoot.getElementById('score').textContent === '—'",polling=100,timeout=5000)
                self.assertEqual(requests,["GET","GET"])
                self.assertEqual(closing_requests,[])
                page.locator("#closing-pressure-panel > summary").click()
                page.locator("#cp-live-headline").filter(has_text="Upward pressure").wait_for(timeout=5000)
                self.assertEqual(closing_requests,["GET"])
                self.assertIn("/ESH27:XCME",page.locator("#cp-live-result").inner_text())
                self.assertIn("50",page.locator("#cp-live-result").inner_text())
                self.assertEqual(errors,[])
                self.assertEqual(unexpected,[])
            finally:
                browser.close()


if __name__=="__main__":
    unittest.main()
