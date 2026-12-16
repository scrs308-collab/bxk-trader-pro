import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from closing_pressure_live_preflight import Bar, EASTERN, MINUTE, evaluate


class ClosingPressureTest(unittest.TestCase):
    def setUp(self):
        d = datetime(2026, 12, 16, 15, 55, tzinfo=EASTERN)
        def bars(symbol):
            return [Bar(symbol, t, t + timedelta(seconds=1), 101, 99, 100, 10)
                    for t in [d - n * MINUTE for n in range(14, -1, -1)]]
        self.args = dict(now=d + timedelta(seconds=1), session_open=d.replace(hour=9, minute=30),
                         session_close=d.replace(hour=16, minute=0), es_contract="ESH27",
                         spx=bars("SPX"), es=bars("ESH27"))
        for key in ("spx", "es"):
            self.args[key][-1] = replace(self.args[key][-1], low=95, close=96)

    def result(self, **overrides):
        return evaluate(**(self.args | overrides))

    def test_down_neutral_up_and_optional_volume(self):
        self.assertEqual((self.result().direction, self.result().es_volume), ("down", 50))
        es = self.args["es"].copy()
        es[-1] = replace(es[-1], volume=None)
        self.assertEqual((self.result(es=es).direction, self.result(es=es).es_volume), ("down", None))
        es[-1] = replace(es[-1], close=100)
        self.assertEqual(self.result(es=es).direction, "neutral")
        spx = self.args["spx"].copy()
        spx[-1] = replace(spx[-1], high=105, close=104)
        es[-1] = replace(es[-1], high=105, close=104)
        self.assertEqual(self.result(spx=spx, es=es).direction, "up")

    def test_clock_timezone_and_early_close(self):
        now = self.args["now"]
        self.assertEqual(self.result(now=now.astimezone(timezone.utc)).direction, "down")
        for bad in (now.replace(tzinfo=None), now + timedelta(seconds=5), now - timedelta(seconds=2)):
            self.assertEqual(self.result(now=bad).direction, "unavailable")
        self.assertEqual(self.result(session_close=now.replace(hour=13, minute=0)).direction, "unavailable")

    def test_data_quality(self):
        bars = self.args["es"]
        for bad in (bars[:-1], bars[::-1], [*bars,bars[-1]],
                    [*bars[:-1],replace(bars[-1], ends_at=bars[-1].ends_at+MINUTE)],
                    [*bars[:-1],replace(bars[-1], received_at=self.args["now"]+timedelta(seconds=1))],
                    [replace(bars[0], received_at=bars[0].received_at+timedelta(seconds=7)),*bars[1:]],
                    [*bars[:-1],replace(bars[-1], revised=True)],
                    [*bars[:-1],replace(bars[-1], symbol="ESZ26")]):
            self.assertEqual(self.result(es=bad).direction, "unavailable")
        self.assertEqual(self.result(es_contract="ES1!").direction, "unavailable")


if __name__ == "__main__":
    unittest.main()
