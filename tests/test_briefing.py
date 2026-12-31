import datetime as dt, itertools, json, pathlib, sys, unittest
from unittest import mock
ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
import fetch
from analyze import analyze, headline, period, qend_before
from render import render
CFG = json.loads((ROOT / "config.json").read_text("utf-8"))
D = dt.date


def daily(end, q, y, start=D(2025, 1, 1)):
    """매일 값이 있는 가상 자료. q: 분기 변화, y: 1년 변화 (금리 %p, 환율은 원)"""
    s = {k: {} for k in ("fx", "base", "cd", "ktb3", "ktb10")}
    P = period(end)
    d = start
    while d <= end:
        if d.weekday() < 5:
            m = 0 if d <= P["base"] else 1
            old = 1 if d <= P["t"].replace(year=P["t"].year - 1) else 0
            for k in s:
                c = 1350.0 if k == "fx" else 3.5
                s[k][d.isoformat()] = round(c + (0 if m else -q) * (100 if k == "fx" else 1) + (-(y - q) if old else 0) * (100 if k == "fx" else 1), 3)
        d += dt.timedelta(days=1)
    return {"series": s}


class T(unittest.TestCase):
    def test_period(self):
        self.assertEqual(qend_before(D(2027, 1, 1)), D(2026, 12, 31))
        for a, closed, t, b in [(D(2026, 12, 31), True, D(2026, 12, 31), D(2026, 9, 30)), (D(2027, 1, 8), True, D(2026, 12, 31), D(2026, 9, 30)),
                                (D(2027, 2, 26), False, D(2027, 2, 26), D(2026, 12, 31)), (D(2026, 12, 30), False, D(2026, 12, 30), D(2026, 9, 30)),
                                (D(2028, 3, 31), True, D(2028, 3, 31), D(2027, 12, 31))]:
            p = period(a)
            self.assertEqual((p["closed"], p["t"], p["base"]), (closed, t, b), a)

    def test_sample_numbers(self):
        r = analyze(json.loads((ROOT / "tests/fixture.json").read_text("utf-8")))
        self.assertEqual(r["headline"], "기준금리는 그대로, 국고채 3년 금리는 올랐어요")
        self.assertEqual([x["d"] for x in r["rows"]], [["−9.5원", "−26.9원", "−113.1원"], ["같음", "+0.25%p", "+0.75%p"],
                         ["−0.01%p", "+0.19%p", "미확인"], ["+0.06%p", "−0.50%p", "+0.56%p"], ["+0.04%p", "−0.73%p", "+0.30%p"]])
        self.assertIn("1.10%p로 전달보다 0.08%p 커졌어요", r["sections"][0][2])
        self.assertIn("26.9원(2.0%) 하락", r["sections"][2][4])

    def test_all_directions_render(self):
        for q, y, end in itertools.product((-.5, 0, .5), (-.8, 0, .8), (D(2026, 12, 31), D(2027, 1, 8), D(2027, 2, 26), D(2027, 3, 31))):
            data = daily(end, q, y)
            r = analyze(data)
            h = render(r, data, CFG, end)
            self.assertNotIn("None", h)
            self.assertEqual(len(r["avgs"]), 3 if period(end)["closed"] or end.month != 1 else 0, end)
            s = r["sections"][1]
            if q and y and (q > 0) != (y > 0):
                self.assertIn("반대", s[2])
            else:
                self.assertNotIn("반대", s[2])
            if q:
                self.assertIn("상승" if q > 0 else "하락", s[4])

    def test_headlines_distinct(self):
        w = ("up", "down", "flat")
        self.assertEqual(len({headline(a, b, "flat") for a in w for b in w}), 9)

    def test_optional_missing_and_escape(self):
        data = daily(D(2026, 12, 31), .5, .5)
        data["news"] = [{"title": "<b>금리</b>", "link": "https://www.yna.co.kr/view/test?a=1&b=2"}]
        h = render(analyze(data), data, CFG, D(2027, 1, 1))
        self.assertIn("&lt;b&gt;금리", h)
        self.assertNotIn("대손비용", h)

    def test_fetch_rejects_renamed_code(self):
        def call(service, key, path):
            if service == "StatisticItemList":
                return [{"ITEM_CODE": "NEW", "ITEM_NAME": "국고채(3년)", "CYCLE": "D"}]
            if path.endswith("NEW"):
                return [{"TIME": "20261231", "DATA_VALUE": "3.511", "ITEM_NAME1": "국고채(3년)"}]
            return [{"TIME": "20261231", "DATA_VALUE": "9", "ITEM_NAME1": "다른 항목"}]
        with mock.patch.object(fetch, "_call", call), self.assertRaises(fetch.EcosError):
            fetch.series("k", CFG["series"]["ktb3"], D(2026, 1, 1), D(2026, 12, 31))

    def test_key_not_in_errors(self):
        with mock.patch("urllib.request.OpenerDirector.open", side_effect=OSError("SECRET")), mock.patch("time.sleep"):
            with self.assertRaises(fetch.EcosError) as c:
                fetch._call("StatisticSearch", "SECRET", "x")
        self.assertNotIn("SECRET", str(c.exception))

    def test_required_missing_stops(self):
        with mock.patch.object(fetch, "series", side_effect=fetch.EcosError("x")), self.assertRaises(fetch.EcosError):
            fetch.collect("k", CFG, D(2027, 1, 1))


if __name__ == "__main__":
    unittest.main()
