"""공식 자료, 발행본 비교, 권한, 독립 감시의 회귀 시험. 외부 접속 없음."""
import datetime as dt
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import build
import fetch
import history
import official
import watchdog
from analyze import analyze
from edition import edition, trend, weekly_view
from render import render
from test_briefing import CFG, D
from test_data_quality import row, TODAY, END, fixture
from test_pipeline import fake_get
from validate import validate


def example():
    return json.loads((ROOT / "data/sample.json").read_text(encoding="utf8"))


class Statistics(unittest.TestCase):
    def setUp(self):
        quiet = mock.patch("builtins.print")
        quiet.start()
        self.addCleanup(quiet.stop)

    def test_variable_precision_for_each_series(self):
        d = fixture()
        d["series"]["npl_corp"] = {"2025-10": .67, "2026-09": .7, "2026-10": .8}
        r = analyze(d)
        loss = r["sections"][-1]
        self.assertIn("기업대출 0.8%로 전달보다 0.1%p", loss[2])
        self.assertIn("가계대출은 0.45%로 전달보다 0.04%p", loss[2])
        self.assertIn("기업대출 0.8%, 가계대출 0.45%", loss[4])
        self.assertEqual(r["monthly"][-2]["v"], "0.8%")

    def test_original_decimal_string(self):
        rows = [row("npl_home", "202609", "0.40"), row("npl_home", "202610", "0.5")]
        meta = {}
        with mock.patch.object(fetch, "_search", return_value=rows):
            fetched = fetch.series("k", CFG["series"]["npl_home"], D(2026, 1, 1), END, meta)
        self.assertEqual(meta["precision"], {"2026-09": 2, "2026-10": 1})
        d = fixture()
        d["series"]["npl_home"] = fetched
        d["metadata"] = {"npl_home": meta}
        r = analyze(d)
        self.assertEqual(r["monthly"][-1]["v"], "0.5%")
        self.assertEqual(r["monthly"][-1]["d"], "+0.10%p")
        self.assertIn("0.5%로 전달보다 0.10%p", r["sections"][-1][2])

    def test_rebased_ecos_and_mix_rejection(self):
        rows = [row("cpi", "202510", 100), row("cpi", "202610", 102.8)]
        for item in rows:
            item["UNIT_NAME"] = "2025=100"
        with mock.patch.object(fetch, "_search", return_value=rows):
            s = fetch.series("k", CFG["series"]["cpi"], D(2025, 1, 1), END)
            self.assertEqual(fetch.cpi_yoy(s)["2026-10"], 2.8)
            for bad in ("2020=100", "다른 단위"):
                rows[1]["UNIT_NAME"] = bad
                with self.assertRaises(fetch.EcosError):
                    fetch.series("k", CFG["series"]["cpi"], D(2025, 1, 1), END)

    def test_official_header_rollover_and_negative(self):
        raw = ("소비자물가(총)지수의 최근월별 동향 기준년도 2025=100"
               "<table><tr><th>월</th><th>12</th><th>2026.1</th><th>2</th></tr>"
               "<tr><th>전월비</th><td>0</td><td>0</td><td>0</td></tr>"
               "<tr><th>전년동월비</th><td>-0.1</td><td>2.2</td><td>2.5</td></tr></table>").encode()
        values, base = official.read_cpi(raw, D(2026, 3, 1))
        self.assertEqual(base, "2025=100")
        self.assertEqual(values, {"2025-12": -.1, "2026-01": 2.2, "2026-02": 2.5})
        for bad in [raw.replace(b"2026.1", b"2026.3"), raw.replace(b"2.5<", b"nan<"), raw+raw]:
            with self.assertRaises(ValueError):
                official.read_cpi(bad, D(2026, 3, 1))
        for date in (D(2025, 12, 1), TODAY):
            with self.assertRaises(ValueError):
                official.read_cpi(raw, date)

    def test_official_over_ecos(self):
        with mock.patch.object(fetch, "_get", side_effect=fake_get):
            data = fetch.collect("key", CFG, TODAY)
        report = validate(data, CFG, TODAY)
        self.assertEqual(report["cpi_source"], "official")
        self.assertEqual(report["cpi_yoy"]["2026-11"], 2.8)
        self.assertEqual(report["cpi_yoy"]["2026-12"], 2.9)
        self.assertNotIn("계산값", analyze(data)["monthly"][0]["name"])

    def test_official_outage_uses_calculation(self):
        def offline(url, tries=3):
            if url == official.URL:
                raise fetch.EcosError("offline")
            return fake_get(url, tries)
        with mock.patch.object(fetch, "_get", side_effect=offline), mock.patch("fetch.time.sleep"):
            data = fetch.collect("key", CFG, TODAY)
        report = validate(data, CFG, TODAY)
        self.assertEqual(report["cpi_source"], "calculated")
        self.assertEqual(report["cpi_yoy"], {"2026-10": 2.2, "2026-11": 2.9})
        self.assertIn("계산값", analyze(data)["monthly"][0]["name"])
        self.assertTrue(report["warnings"])

    def test_ecos_outage_preserves_official(self):
        def offline(url, tries=3):
            if "901Y009" in url:
                raise fetch.EcosError("offline")
            return fake_get(url, tries)
        with mock.patch.object(fetch, "_get", side_effect=offline):
            data = fetch.collect("key", CFG, TODAY)
        self.assertEqual(validate(data, CFG, TODAY)["cpi_source"], "official")
        self.assertEqual(analyze(data)["monthly"][0]["v"], "2.9%")

    def test_spread_rounds_to_two(self):
        r = analyze(example())
        self.assertIn("0.17%p", r["sections"][1][2])
        self.assertNotIn("0.170%p", r["sections"][1][2])


class Editions(unittest.TestCase):
    def test_fx_translation_in_both_directions(self):
        for change, verb in ((-2, "줄"), (2, "늘")):
            data = fixture()
            fx = data["series"]["fx"]
            fx["2026-12-31"] = fx["2026-12-24"] + change
            notes = " ".join(weekly_view(analyze(data), data, CFG)["notes"])
            self.assertIn(f"달러 자산의 원화 환산액이 {verb} 수 있어요", notes)
            self.assertIn("환헤지", notes)

    def test_interest_income_review_when_market_is_quiet(self):
        data = fixture()
        for k in ("fx", "ktb3", "cd"):
            s = data["series"][k]
            s["2026-12-31"] = s["2026-12-24"]
        self.assertIn("순이자이익", weekly_view(analyze(data), data, CFG)["notes"][0])
        data["series"]["cd"]["2026-12-31"] += 0.1
        self.assertIn("예금 조달금리", weekly_view(analyze(data), data, CFG)["notes"][0])

    def test_52_mondays_and_first_week_of_next_year(self):
        from test_briefing import daily
        # 휴장으로 금요일 대신 전 거래일이 쓰이는 상황도 포함한다.
        history_data = daily(D(2027, 12, 31), 0, 0)["series"]
        closures = {"2027-01-01", "2027-02-05", "2027-02-08", "2027-09-14", "2027-09-15", "2027-09-16"}
        previous = None
        for week in range(53):
            date = D(2027, 1, 4) + dt.timedelta(weeks=week)
            since = (date - dt.timedelta(days=830)).isoformat()
            series = {k: {stamp: v for stamp, v in values.items()
                          if since <= stamp < date.isoformat() and stamp not in closures}
                      for k, values in history_data.items()}
            data = {"series": series}
            status = validate(data, CFG, date, previous)
            result = edition(analyze(data), data, CFG, status, previous)
            self.assertEqual(len(result["archive"]), week)
            self.assertEqual(len(status["editions"]), min(week + 1, 52))
            if week == 0:
                self.assertEqual(status["asof"], "2026-12-31")
            previous = status
        self.assertEqual(status["editions"][-1]["date"], "2027-01-11")

    def issue(self, date=TODAY, previous=None, data=None):
        data = data or example()
        report = {"checked_on": date.isoformat()}
        r = edition(analyze(data), data, CFG, report, previous)
        return r, report

    def test_first_and_repeated_week(self):
        r, report = self.issue()
        self.assertFalse(r["archive"])
        self.assertTrue(all(not m["badge"] for m in r["monthly"]))
        second, two = self.issue(D(2027, 1, 2), report)
        self.assertFalse(second["archive"])
        self.assertEqual(len(two["editions"]), 1)
        self.assertTrue(all(not m["badge"] for m in second["monthly"]))

    def test_new_revision_missing_and_source(self):
        r, first = self.issue()
        d = example()
        d["series"]["loan"]["2026-12"] = 4.88
        d["series"]["deposit"]["2026-11"] = 3.78
        del d["series"]["npl_corp"]
        d["cpi_basis"] = "2020=100"
        second, report = self.issue(D(2027, 1, 8), first, d)
        flags = {m["key"]:m["badge"] for m in second["monthly"]}
        self.assertEqual(flags["loan"], "새 발표")
        self.assertEqual(flags["deposit"], "값 수정")
        self.assertEqual(flags["cpi_yoy"], "기준 변경")
        self.assertIn("npl_corp", report["monthly_state"])
        self.assertEqual(len(second["archive"]), 1)
        self.assertNotIn("news", report["editions"][0])

    def test_history_cap_and_html_escaping(self):
        _, prev = self.issue()
        snap = prev["editions"][0]
        prev["editions"] = [dict(snap, date=(TODAY-dt.timedelta(weeks=i)).isoformat(),
                                  headline="<script>alert(1)</script>") for i in range(1, 60)]
        r, report = self.issue(previous=prev)
        self.assertEqual(len(r["archive"]), 52)
        self.assertEqual(len(report["editions"]), 52)
        h = render(r, example(), CFG, TODAY)
        self.assertIn("&lt;script&gt;alert(1)", h)
        self.assertNotIn("<script>alert(1)", h)

    def test_trend_gap_not_filled(self):
        pts = trend({"2026-12-17": 1, "2026-12-30": 2}, END)
        self.assertEqual(len(pts), 13)
        self.assertEqual([x[2] for x in pts[-3:]], [1, None, 2])
        self.assertEqual(pts[-1][1], "2026-12-30")

    def test_importance_threshold(self):
        data = fixture()
        data["series"]["fx"].update({"2026-12-24": 1000, "2026-12-31": 1010})
        data["series"]["cd"].update({"2026-12-24": 3.2, "2026-12-31": 3.3})
        view = weekly_view(analyze(data), data, CFG)
        self.assertEqual([x["key"] for x in view["rows"] if x["important"]], ["fx", "cd"])

    def test_quarter_ends_versus_weekly(self):
        from test_briefing import daily
        d = daily(D(2027, 1, 8), .5, .5)
        d["series"]["ktb3"]["2027-01-08"] = 3.1
        r = analyze(d)
        self.assertEqual(r["quarter_rows"][3]["d"][0], "+0.50%p")
        self.assertEqual(r["rows"][3]["d"][0], "−0.40%p")
        self.assertIn("분기 결산", render(r, d, CFG, TODAY))
        d = daily(D(2027, 3, 5), .5, .5)
        self.assertIn("분기 중간 점검", render(analyze(d), d, CFG, TODAY))


class Operations(unittest.TestCase):
    def test_manual_requires_exact_phrase_and_branch(self):
        env = {"GITHUB_EVENT_NAME": "workflow_dispatch", "AUTO_PUBLISH": "false",
               "GITHUB_REF": "refs/heads/main", "DEFAULT_BRANCH": "main", "PUBLISH_CONFIRM": "지금 게시합니다"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertTrue(build.authorized_publish())
            for k, v in [("PUBLISH_CONFIRM","지금 게시합니다 "), ("PUBLISH_CONFIRM",""), ("GITHUB_REF","refs/heads/other"),
                         ("DEFAULT_BRANCH",""), ("GITHUB_EVENT_NAME", "pull_request"), ("GITHUB_RUN_ATTEMPT", "2")]:
                with mock.patch.dict(os.environ, {k:v}):
                    self.assertFalse(build.authorized_publish())

    def test_preserve_manually_disabled(self):
        keep = (ROOT / ".github/workflows/keepalive.yml").read_text("utf8")
        self.assertIn("vars.AUTO_PUBLISH == 'true'", keep)
        self.assertIn("active|disabled_inactivity)", keep)
        self.assertNotIn('PUT', keep.split("disabled_manually)")[1])

    def test_history_includes_manual(self):
        results = [mock.Mock(stdout='[{"databaseId":14},{"databaseId":12}]'),
                   mock.Mock(stdout='{"jobs":[{"name":"deploy","conclusion":"skipped"}]}'),
                   mock.Mock(stdout='{"jobs":[{"name":"deploy","conclusion":"success"}]}')]
        with mock.patch("history.subprocess.run", side_effect=results) as command:
            self.assertEqual(history.last_success()["databaseId"], 12)
            self.assertNotIn("--event", command.call_args_list[0].args[0])

    def test_external_check_before_and_after_deadline(self):
        monday = dt.datetime(2027, 1, 4, 9, 16, tzinfo=watchdog.KST)
        url = "https://example.org/briefing/"
        state = {"schema": 1, "checked_on": "2026-12-28", "asof": "2026-12-24", "warnings": 0}
        html = '<meta name="briefing-checked" content="2026-12-28"><meta name="briefing-asof" content="2026-12-24">'
        with mock.patch("watchdog.download", side_effect=[json.dumps(state),html,json.dumps(state)]):
            self.assertIn("정상", watchdog.check(url,monday))
            with self.assertRaises(ValueError):
                watchdog.check(url, monday+dt.timedelta(minutes=1))

    def test_page_and_state_must_agree(self):
        now = dt.datetime(2027, 1, 4, 10, 0, tzinfo=watchdog.KST)
        state = json.dumps({"schema":1, "checked_on":"2027-01-04", "asof":"2026-12-31", "warnings":0})
        with mock.patch("watchdog.download", side_effect=[state,"old html"]):
            with self.assertRaises(ValueError):
                watchdog.check("https://example.org", now)
        with self.assertRaises(ValueError):
            watchdog.check("http://example.org",now)
