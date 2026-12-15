"""Browser regression using generated candles only.

Run separately with Playwright and Chromium installed:
  BXK_TEST_CHROMIUM=/path/to/actual/chromium PYTHONPATH=. python -m unittest discover -s tests -p test_regime_shadow_chart_browser.py
"""
import json
import os
from pathlib import Path
import tempfile
import unittest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from bxk_app.regime_shadow_service import Candle, CandleBatch, SessionWindow, build_shadow_snapshot

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

CHROMIUM = os.environ.get("BXK_TEST_CHROMIUM")
ROOT = Path(__file__).resolve().parents[1]


def fixture():
    et = ZoneInfo("America/New_York")
    windows = tuple(SessionWindow(datetime(2026, 12, d, 9, 30, tzinfo=et),
                                  datetime(2026, 12, d, 16, tzinfo=et))
                    for d in (10, 11, 14))
    now = datetime(2026, 12, 14, 12, 0, 15, tzinfo=et)
    rows = []
    for w in windows:
        t = w.start
        i = 0
        while t + timedelta(minutes=5) <= min(w.end, now):
            p = 6000 + ((i % 15) - 7) * .6 + .08 * i
            rows.extend((Candle("SPX", t, p-.2, p+.8, p-.7, p, 0),
                         Candle("VIX", t, 17, 17.1, 16.9, 17),
                         Candle("VIX1D", t, 12, 12.1, 11.9, 12)))
            i += 1
            t += timedelta(minutes=5)
    return build_shadow_snapshot(CandleBatch(tuple(rows), "SYNTHETIC TEST — NOT MARKET DATA", now, True, True), windows, as_of=now)


@unittest.skipUnless(sync_playwright and CHROMIUM, "Opt-in browser tests require BXK_TEST_CHROMIUM and Playwright")
class ChartBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(executable_path=CHROMIUM, headless=True, args=["--no-sandbox"])

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.page = self.browser.new_page(viewport={"width": 1250, "height": 1000})
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto((ROOT/"docs/prototypes/regime-shadow-preview.html").as_uri())
        self.chart = self.page.locator("bxk-regime-shadow-chart")
        self.page.wait_for_function("typeof document.getElementById('regime-preview').setSnapshot === 'function'")
        self.report = fixture()

    def tearDown(self):
        try:
            self.assertEqual(self.errors, [])
        finally:
            self.page.close()

    def load(self, report=None, mode="history"):
        return self.page.evaluate("({d,mode})=>document.getElementById('regime-preview').setSnapshot(d,{mode,clock:mode===\"shadow\"?{serverMs:window.shadowTestClock,received:performance.now(),uncertaintyMs:0}:null})",
                                  {"d": self.report if report is None else report, "mode": mode})

    def text(self, selector):
        return self.chart.locator(selector).inner_text()

    def freeze(self, extra=0):
        self.page.evaluate("({t,extra})=>{window.shadowTestClock=Date.parse(t)+extra;window.shadowMonotonic=1;Date.now=()=>window.shadowTestClock-3600000;Object.defineProperty(performance,\"now\",{configurable:true,value:()=>window.shadowMonotonic})}",
                           {"t":self.report["as_of"],"extra":extra})

    def test_actual_file_load_and_navigation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"report.json"
            path.write_text(json.dumps(self.report, allow_nan=False))
            self.page.locator("#snapshot-file").set_input_files(str(path))
            self.chart.locator("#mode").filter(has_text="HISTORICAL / OFFLINE").wait_for()
        self.assertEqual(self.chart.locator("#session").input_value(), "2026-12-14")
        self.assertEqual(self.text("#score"), str(self.report["score"])+"/100")
        self.chart.locator("#session").select_option("2026-12-10")
        self.assertIn("Dec 10", self.text("#bar"))
        self.chart.locator("#cursor").focus()
        self.page.keyboard.press("Home")
        self.assertEqual(self.text("#score"), "—")
        self.chart.locator("#latest").click()
        self.assertIn("Dec 14", self.text("#bar"))
        self.assertEqual(self.text("#score"), str(self.report["score"])+"/100")

    def test_parity_details_follow_selected_bar_and_clear(self):
        self.assertTrue(self.load())
        self.chart.locator("#parity summary").click()
        self.assertIn("BXK official",self.text("#parity-open"))
        self.assertIn("comparison only",self.text("#parity-ref"))
        self.assertIn("15m prior",self.text("#parity-vol"))
        self.assertIn("min to",self.text("#parity-remaining"))
        self.chart.locator("#cursor").focus()
        self.page.keyboard.press("Home")
        self.assertIn("Not yet settled",self.text("#parity-ref"))
        self.chart.locator("#latest").click()
        self.assertIn("comparison only",self.text("#parity-ref"))
        self.assertFalse(self.load(dict(self.report,entry_permission="APPROVED")))
        self.assertFalse(self.chart.locator("#parity").is_visible())

    def test_zoom_and_overlay_change_rendered_pixels(self):
        self.assertTrue(self.load())
        canvas = self.chart.locator("canvas")
        self.assertIn("outside this price scale",self.text("#scale-note"))
        self.assertIn("STABLE",self.text("#metrics"))
        focused=canvas.evaluate("c=>c.toDataURL()")
        self.chart.locator("#price-scale").select_option("all")
        self.assertNotEqual(focused,canvas.evaluate("c=>c.toDataURL()"))
        self.assertEqual(self.text("#scale-note"),"")
        before = canvas.evaluate("c=>c.toDataURL()")
        self.chart.locator("[data-overlay=screens]").check()
        self.assertNotEqual(before, canvas.evaluate("c=>c.toDataURL()"))
        before = canvas.evaluate("c=>c.toDataURL()")
        self.chart.locator("#zoom").select_option("12")
        self.assertNotEqual(before, canvas.evaluate("c=>c.toDataURL()"))

    def test_fail_closed_and_expiry(self):
        self.freeze()
        self.assertTrue(self.load(mode="shadow"))
        self.assertIn("CURRENT SNAPSHOT", self.text("#mode"))
        self.page.evaluate("window.shadowTestClock+=61000;window.shadowMonotonic+=61000")
        self.chart.locator("#reason").filter(has_text="Snapshot expired").wait_for(timeout=3000)
        self.assertEqual(self.text("#score"), "—")
        self.assertFalse(self.load(mode="shadow"))
        self.assertIn("Stale", self.text("#reason"))
        bad = dict(self.report, entry_permission="APPROVED")
        self.assertFalse(self.load(bad))
        self.assertEqual(self.text("#status"), "WAIT / NO DATA")

    def test_server_clock_ignores_fast_and_slow_pc_and_rejects_future(self):
        self.freeze()
        self.assertTrue(self.load(mode="shadow"))  # PC wall clock 1h behind
        self.page.evaluate("Date.now=()=>window.shadowTestClock+3600000")
        self.assertTrue(self.load(mode="shadow"))  # PC wall clock 1h ahead
        self.page.evaluate("window.shadowTestClock-=1000")
        self.assertFalse(self.load(mode="shadow"))
        self.assertIn("Future snapshot",self.text("#reason"))
        self.assertFalse(self.page.evaluate("(d)=>document.getElementById('regime-preview').setSnapshot(d,{mode:'shadow'})",self.report))
        self.assertIn("Server clock unavailable",self.text("#reason"))

    def test_old_response_dropped_and_no_data_clears(self):
        self.freeze()
        self.assertTrue(self.load(mode="shadow"))
        old = dict(self.report, as_of=(datetime.fromisoformat(self.report["as_of"])-timedelta(seconds=1)).isoformat(),
                   captured_at=(datetime.fromisoformat(self.report["captured_at"])-timedelta(seconds=1)).isoformat())
        self.assertFalse(self.load(old,mode="shadow"))
        self.assertEqual(self.text("#score"),str(self.report["score"])+"/100")
        empty = dict(schema_version="bxk-regime-shadow-1",model_version=self.report["model_version"],
                     observation_only=True,entry_permission="NOT_AUTHORIZED",status="WAIT / NO DATA",reason="MARKET_CLOSED",
                     as_of=self.report["as_of"],snapshot_id=None,score=None,rows=[])
        self.assertTrue(self.load(empty,mode="shadow"))
        self.assertEqual(self.text("#score"),"—")
        self.assertEqual(self.text("#reason"),"MARKET CLOSED")

    def test_mobile_no_horizontal_overflow(self):
        self.page.set_viewport_size({"width":375,"height":900})
        self.assertTrue(self.load())
        self.assertTrue(self.page.evaluate("document.documentElement.scrollWidth<=innerWidth"))
        self.assertGreater(self.chart.locator("canvas").bounding_box()["width"], 250)
        # Capture locally when requested, without committing screenshots.
        if os.environ.get("BXK_CHART_SCREENSHOT_DIR"):
            out=Path(os.environ["BXK_CHART_SCREENSHOT_DIR"])
            out.mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(out/"chart-mobile.png"),full_page=True)
            self.page.set_viewport_size({"width":1250,"height":1000})
            self.page.wait_for_timeout(150)
            self.page.screenshot(path=str(out/"chart-desktop.png"),full_page=True)


if __name__ == "__main__":
    unittest.main()
