import copy
import datetime as dt
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import fetch
from analyze import analyze, month_pair
from render import render
from validate import validate, working_lag
from test_briefing import CFG, daily, D

TODAY = D(2027, 1, 1)
END = D(2026, 12, 31)


def fixture():
    return json.loads((ROOT / "tests/fixture.json").read_text("utf-8"))


def row(k, stamp, value):
    spec = CFG["series"][k]
    result = {"TIME": stamp, "DATA_VALUE": str(value), "STAT_CODE": spec["stat"], "UNIT_NAME": spec["unit"]}
    for i, code in enumerate(spec["items"], 1):
        result[f"ITEM_CODE{i}"] = code
        result[f"ITEM_NAME{i}"] = spec["names"][i-1]
    return result


class DataQuality(unittest.TestCase):
    def test_same_bond_title_for_mobile_print_and_archive(self):
        data = fixture()
        r = analyze(data)
        page = render(r, data, CFG, TODAY)
        title = "기준금리는 그대로, 국고채 3년 금리는 올랐어요"
        self.assertEqual(r["headline"], title)
        self.assertIn("<h1>" + title + "</h1>", page.replace("<br>", " "))
        self.assertIn("<h2>" + title + "</h2>", page.split('<article class="paper">')[1])
        self.assertNotIn("시장금리는", page)

    def test_small_change_is_not_unchanged(self):
        data = fixture()
        data["series"]["base"]["2026-12-31"] += 0.01
        self.assertIn("기준금리는 비슷하고 국고채 3년 금리는", analyze(data)["headline"])

    def test_weekly_fall_quarterly_rise(self):
        data = daily(D(2027, 1, 8), .5, .5)
        data["series"]["ktb3"]["2027-01-08"] = 3.1
        r = analyze(data)
        self.assertIn("국고채 3년 금리는 내렸어요", r["headline"])
        self.assertIn("3.500%에서 3.100%", r["lead"])
        self.assertIn("3.00%에서 3.50%", r["quarter_lead"])
        self.assertEqual(r["rows"][3]["d"][0], "−0.40%p")
        self.assertIn("지난 분기 실적 참고", render(r, data, CFG, TODAY))

    def test_missing_previous_week_not_flat(self):
        data = fixture()
        del data["series"]["fx"]["2026-12-24"]
        r = analyze(data)
        self.assertIn("비교값이 없어요", r["headline"])
        self.assertEqual(r["rows"][0]["d"][0], "미확인")
        with self.assertRaises(fetch.EcosError):
            validate(data, CFG, TODAY)

    def test_npl_precision_and_year(self):
        r = analyze(fixture())
        self.assertIn("0.45%로 전달보다 0.04%p 올랐어요", r["sections"][-1][2])
        npl = next(x for x in r["monthly"] if x["name"] == "가계대출 연체율")
        self.assertEqual((npl["m"], npl["v"], npl["d"]), ("2026년 10월", "0.45%", "+0.04%p"))
        self.assertIn("장단기 금리차", r["sections"][1][2])

    def test_mismatched_year(self):
        data = fixture()
        data["series"]["deposit"] = {"2025-10": 3.62, "2025-11": 3.73}
        data["series"]["npl_home"] = {"2025-09": .4, "2025-10": .5}
        result = analyze(data)
        self.assertNotIn("금리차는", result["sections"][0][2])
        self.assertNotIn("대손비용", [x[0] for x in result["sections"]])
        self.assertEqual(month_pair({"2025-12": 1, "2026-01": 2})["prev"], 1)

    def test_cpi_correct_month_and_rounding(self):
        self.assertEqual(fetch.cpi_yoy({"2025-10": 100, "2026-10": 102.85, "2026-11": 105}),
                         {"2026-10": 2.9})

    def test_old_or_missing_required(self):
        for k in CFG["required"]:
            for val in ({}, {"2026-12-10": 3.1}, {"2027-01-02": 3.1}):
                data = fixture()
                data["series"][k] = val
                with self.subTest(k=k, value=val), self.assertRaises(fetch.EcosError):
                    validate(data, CFG, TODAY)

    def test_publication_date_regression(self):
        status = validate(fixture(), CFG, TODAY)
        self.assertEqual(status["observations"]["fx"]["week"]["date"], "2026-12-24")
        for field in ("asof", "base"):
            prev = copy.deepcopy(status)
            if field == "asof":
                prev["asof"] = "2027-01-01"
            else:
                prev["latest"][field] = "2027-01-01"
            with self.assertRaises(fetch.EcosError):
                validate(fixture(), CFG, TODAY, previous=prev)

    def test_holiday_and_weekend(self):
        self.assertEqual(working_lag(D(2026, 12, 31), D(2027, 1, 4), ["2027-01-01"]), 1)
        self.assertEqual(working_lag(D(2027, 1, 2), D(2027, 1, 4), []), 0)
        data = fixture()
        data["series"]["base"] = {"2026-12-24": 3.25, "2026-12-29": 3.25, "2026-09-30": 3}
        status = validate(data, CFG, D(2027, 1, 4))
        self.assertEqual(status["observations"]["base"]["now"]["date"], "2026-12-29")

    def test_extreme_movements(self):
        for k, value in (("cd", 11), ("fx", 2100)):
            data = fixture()
            data["series"][k]["2026-12-31"] = value
            with self.assertRaises(fetch.EcosError):
                validate(data, CFG, TODAY)

    def test_optional_issue_only_warns(self):
        data = fixture()
        data["series"]["loan"] = {"2025-11": 4.7}
        data["series"]["cpi"] = {"2026-11": 120}
        data["series"]["cpi_yoy"] = {}
        data["news_status"] = "failed"
        report = validate(data, CFG, TODAY)
        self.assertNotIn("loan", data["series"])
        self.assertNotIn("cpi_yoy", data["series"])
        self.assertEqual(len(report["warnings"]), 3)
        self.assertIn("뉴스를 가져오지 못했어요", render(analyze(data), data, CFG, TODAY))

    def test_events_expire(self):
        cfg = dict(CFG, events=[])
        self.assertIn("경제 일정 갱신 필요", validate(fixture(), cfg, TODAY)["warnings"])


class SourceChecks(unittest.TestCase):
    def result(self, k, rows):
        with mock.patch.object(fetch, "_search", return_value=rows):
            return fetch.series("dummy", CFG["series"][k], D(2026, 1, 1), END)

    def test_validate_all_rows_not_only_first(self):
        first = row("cd", "20261230", 3.3)
        for key, value in (("ITEM_NAME1", "CD(180일)"), ("ITEM_CODE1", "wrong"), ("ITEM_CODE3", "Z"),
                           ("STAT_CODE", "other"), ("UNIT_NAME", "원"), ("CYCLE", "M"),
                           ("TIME", "202612"), ("DATA_VALUE", "nan"), ("DATA_VALUE", "99")):
            bad = row("cd", "20261231", 3.2)
            bad[key] = value
            with self.subTest(key=key), self.assertRaises(fetch.EcosError):
                self.result("cd", [first, bad])

    def test_secondary_item_and_footnote(self):
        a = row("npl_home", "202610", .41)
        a["ITEM_NAME2"] += " 1)"
        self.assertEqual(self.result("npl_home", [a]), {"2026-10": .41})
        a["ITEM_CODE2"] = "XX"
        with self.assertRaises(fetch.EcosError):
            self.result("npl_home", [a])

    def test_duplicate_conflict_and_empty(self):
        a = row("ktb3", "20261229", 3.02)
        self.assertEqual(self.result("ktb3", [a, a]), {"2026-12-29": 3.02})
        for rows in ([a, dict(a, DATA_VALUE="3.03")], [], [dict(a, DATA_VALUE="-")]):
            with self.assertRaises(fetch.EcosError):
                self.result("ktb3", rows)

    def test_incomplete_or_secret_error(self):
        for response in ({"StatisticSearch": {"row": [], "list_total_count": 20}},
                         {"RESULT": {"MESSAGE": "SECRET", "CODE": "SECRET"}}):
            with mock.patch.object(fetch, "_get", return_value=json.dumps(response).encode()):
                with self.assertRaises(fetch.EcosError) as exc:
                    fetch._call("StatisticSearch", "SECRET", "x")
                self.assertNotIn("SECRET", str(exc.exception))

    def test_http_redirects_and_wrong_hosts(self):
        self.assertIsNone(fetch.NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.org"))
        with self.assertRaises(fetch.EcosError):
            fetch._get("https://example.org")
        for url in ("http://www.yna.co.kr/view/A", "https://www.yna.co.kr.evil.test/view/A",
                    "https://other@www.yna.co.kr/view/A", "javascript:alert(1)"):
            self.assertFalse(fetch.valid_link(url, CFG["news"]))

    def rss(self, body):
        with mock.patch.object(fetch, "_get", return_value=("<rss><channel>" + body + "</channel></rss>").encode()):
            return fetch.news(CFG["news"], TODAY, dt.datetime(2027, 1, 1, 10, tzinfo=fetch.KST))

    def test_news_age_host_duplicate_order(self):
        def article(name, pub, host="www.yna.co.kr"):
            return (f"<item><title>환율 {name}</title><link>https://{host}/view/{name}</link>"
                    f"<pubDate>{pub}</pubDate></item>")
        current = "Fri, 01 Jan 2027 00:00:00 +0900"
        body = (article("X", "Sat, 01 Jan 2000 00:00:00 GMT") + article("Y", current, "example.org")
                + article("A", current) * 2 + article("B", "Fri, 01 Jan 2027 00:30:00 +0900")
                + article("Z", "Fri, 01 Jan 2027 23:59:59 +0900"))
        news, status = self.rss(body)
        self.assertEqual([n["title"] for n in news], ["환율 B", "환율 A"])
        self.assertEqual(status, "partial")

    def test_empty_differs_from_failure(self):
        self.assertEqual(self.rss(""), ([], "empty"))
        self.assertEqual(self.rss("<broken>"), ([], "failed"))
        with mock.patch.object(fetch, "_get", side_effect=fetch.EcosError("offline")):
            self.assertEqual(fetch.news(CFG["news"], TODAY), ([], "failed"))

    def test_exclude_personnel_obituaries_and_bank_names_alone(self):
        titles = ["[인사] 부산은행", "한국은행 관련 영상 유포한 유튜버 내사",
                  " [부고] 환율 담당 부장", " [ 인사 ] 한국은행 금통위",
                  "한은 신임 부총재", "은행 지점 이전", "환율 하락", "한국은행 기준금리 결정",
                  "은행 대출 금리 하락", "국고채 금리 보합"]
        body = "".join(f"<item><title>{t}</title><link>https://www.yna.co.kr/view/{i}</link>"
                       "<pubDate>Fri, 01 Jan 2027 00:00:00 +0900</pubDate></item>"
                       for i, t in enumerate(titles))
        news, state = self.rss(body)
        self.assertEqual(state, "ok")
        self.assertEqual([n["title"] for n in news], titles[-4:])
        self.assertFalse(fetch.relevant_news("한국은행 행사", ["한국은행", "은행", "한은"]))
