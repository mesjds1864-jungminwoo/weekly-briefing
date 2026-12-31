"""실제 HTTP와 배포 없이 수집부터 HTML 및 GitHub 분리 조건까지 검증한다."""
import contextlib
import datetime as dt
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import build
import fetch
import history
import watchdog
import official
from test_briefing import CFG, daily, D
from test_data_quality import row, TODAY, END

SCHEDULE = {"GITHUB_EVENT_NAME": "schedule", "AUTO_PUBLISH": "true",
            "FIRST_PUBLICATION": "true", "ECOS_API_KEY": "TEST_KEY_LOCAL_ONLY"}


def fake_get(url, tries=3):
    if url == official.URL:
        return ("소비자물가(총)지수의 최근월별 동향 (기준년도 2025=100)"
                "<table><tr><th>2026.10</th><th>11</th><th>12</th></tr>"
                "<tr><th>전년동월비</th><td>2.9</td><td>2.8</td><td>2.9</td></tr></table>").encode()
    if url == fetch.RSS:
        return b"<rss><channel/></rss>"
    prefix, stat, cycle, first, last, *codes = url.split("/kr/1/")[1].split("/")
    key = next(k for k, s in CFG["series"].items() if (s["stat"], s["items"]) == (stat, codes))
    if cycle == "D":
        data = daily(END, .25, .25)["series"][key]
    else:
        data = {"2025-10": 100, "2025-11": 100, "2026-10": 102.2, "2026-11": 102.85} if key == "cpi" else {
            "2026-10": 3.35, "2026-11": 3.45}
    rows = [row(key, d.replace("-", ""), v) for d, v in data.items() if first <= d.replace("-", "") <= last]
    assert len(rows) <= int(prefix)
    return json.dumps({"StatisticSearch": {"list_total_count": len(rows), "row": rows}}).encode()


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        shutil.copyfile(ROOT / "config.json", self.root / "config.json")
        shutil.copytree(ROOT / "assets", self.root / "assets")
        self.out = self.root / "out"
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(mock.patch.object(build, "ROOT", self.root))
        self.stack.enter_context(mock.patch.dict(os.environ, SCHEDULE, clear=True))
        self.get = self.stack.enter_context(mock.patch.object(fetch, "_get", side_effect=fake_get))
        self.log = self.stack.enter_context(contextlib.redirect_stdout(io.StringIO()))

    def test_verify_and_default_do_not_publish_even_on_runner(self):
        for args in ([], ["--verify"]):
            report = build.build(args, TODAY)
            self.assertEqual(report["mode"], "verify")
            self.assertEqual(len(report["series"]), 11)
            self.assertEqual(report["warnings"], [])
        self.assertEqual([p.name for p in self.out.iterdir()], ["verify"])
        html = (self.out / "verify/site/index.html").read_text("utf-8")
        self.assertIn("실자료 검증용 · 미게시", html)
        self.assertIn("2.9%", html)
        self.assertIn("조건에 맞는 기사가 없어요", html)
        self.assertNotIn("TEST_KEY_LOCAL_ONLY", self.log.getvalue())
        for path in self.out.rglob("*"):
            if path.suffix in (".json", ".html"):
                self.assertNotIn("TEST_KEY_LOCAL_ONLY", path.read_text("utf-8"))
        self.assertFalse((self.root / "data/latest.json").exists())

    def test_sample_never_connects_or_deploys(self):
        build.build(["--data", str(ROOT / "data/sample.json")], TODAY)
        self.get.assert_not_called()
        html = (self.out / "preview/site/index.html").read_text("utf-8")
        self.assertIn("시험용 자료", html)
        self.assertIn("소비자물가 상승률", html)
        self.assertIn("2.9%", html)
        self.assertIn("국가데이터처 공식 통계", html)
        self.assertNotIn("실자료 검증용", html)
        self.assertFalse((self.out / "candidate").exists())

    def test_probe_public_only_no_html(self):
        report = build.build(["--probe"], TODAY)
        self.assertEqual(len(report["series"]), 11)
        self.assertTrue((self.out / "probe/audit/status.json").is_file())
        self.assertFalse(list(self.out.rglob("*.html")))
        for call in self.get.call_args_list:
            url = call.args[0]
            if url not in (fetch.RSS, official.URL):
                self.assertIn("/sample/json/kr/1/10/", url)

    def test_local_hidden_key_used_only_for_verification(self):
        with mock.patch("build.sys.stdin.isatty", return_value=True), mock.patch(
                "build.getpass.getpass", return_value="KEY_IN_MEMORY") as prompt:
            report = build.build(["--verify", "--ask-key"], TODAY)
            self.assertEqual(report["mode"], "verify")
            prompt.assert_called_once()
            self.assertNotIn("KEY_IN_MEMORY", self.log.getvalue())
            self.assertIn("/KEY_IN_MEMORY/", self.get.call_args_list[0].args[0])
            self.assertEqual(self.get.call_args_list[-1].args[0], fetch.RSS)
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                build.build(["--candidate", "--ask-key"], TODAY)
            prompt.assert_called_once()

    def test_real_key_required(self):
        for key in ("", "sample"):
            os.environ["ECOS_API_KEY"] = key
            with self.assertRaises(fetch.EcosError):
                build.build(["--verify"], TODAY)
        self.get.assert_not_called()

    def test_candidate_needs_schedule_opt_in_and_history(self):
        for k, v in (("GITHUB_EVENT_NAME", "workflow_dispatch"), ("AUTO_PUBLISH", "false"),
                     ("FIRST_PUBLICATION", "")):
            with mock.patch.dict(os.environ, {k: v}), self.assertRaises(fetch.EcosError):
                build.build(["--candidate"], TODAY)
        self.get.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_mixed_modes_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            build.build(["--candidate", "--data", "x"], TODAY)
        self.get.assert_not_called()

    def test_candidate_contains_only_public_files(self):
        report = build.build(["--candidate"], TODAY)
        self.assertEqual(report["mode"], "candidate")
        public = self.out / "candidate/site"
        self.assertEqual({p.name for p in public.iterdir()}, {"index.html", "OFL.txt", "pretendard.woff2", "health.json"})
        self.assertNotIn("미게시", (public / "index.html").read_text("utf-8"))
        self.assertTrue((self.out / "candidate/audit/numbers.json").is_file())
        with self.assertRaises(fetch.EcosError):
            build.build(["--candidate"], TODAY)

    def test_manual_candidate_and_independent_reader(self):
        with mock.patch.dict(os.environ, {"GITHUB_EVENT_NAME": "workflow_dispatch", "AUTO_PUBLISH": "false",
                "PUBLISH_CONFIRM": "지금 게시합니다", "DEFAULT_BRANCH": "main", "GITHUB_REF": "refs/heads/main"}):
            report = build.build(["--candidate"], TODAY)
        folder = self.out / "candidate" / "site"
        self.assertEqual(len(report["editions"]), 1)
        values = [(folder / f).read_text("utf8") for f in ("health.json", "index.html")]
        self.assertNotIn("TEST_KEY_LOCAL_ONLY", "".join(values))
        self.assertEqual(set(json.loads(values[0])), {"schema", "asof", "checked_on", "warnings"})
        now = dt.datetime(2027, 1, 1, 9, 0, tzinfo=watchdog.KST)
        with mock.patch("watchdog.download", side_effect=values):
            self.assertIn("정상", watchdog.check("https://example.org/", now))

    def test_manual_confirmation_never_changes_verify(self):
        with mock.patch.dict(os.environ, {"GITHUB_EVENT_NAME": "workflow_dispatch",
                "PUBLISH_CONFIRM": "지금 게시합니다", "DEFAULT_BRANCH": "main", "GITHUB_REF": "refs/heads/main"}):
            self.assertEqual(build.build(["--verify"], TODAY)["mode"], "verify")
        self.assertFalse((self.out / "candidate").exists())
        self.assertFalse((self.out / "verify/site/health.json").exists())

    def test_failures_preserve_prior_output(self):
        old = self.root / "site/index.html"
        old.parent.mkdir()
        old.write_text("prior", "utf-8")
        self.get.side_effect = fetch.EcosError("offline")
        with self.assertRaises(fetch.EcosError):
            build.build(["--candidate"], TODAY)
        self.assertFalse((self.out / "candidate").exists())
        self.assertEqual(old.read_text("utf-8"), "prior")

    def test_previous_scope_and_regression(self):
        previous = self.root / "prior.json"
        rep = build.build(["--verify"], TODAY)
        args = ["--candidate", "--previous", str(previous)]
        for item in (rep, dict(rep, mode="candidate", asof="2027-01-02")):
            previous.write_text(json.dumps(item), "utf-8")
            with self.assertRaises(fetch.EcosError):
                build.build(args, TODAY)
        self.assertFalse((self.out / "candidate").exists())
        previous.write_text(json.dumps(dict(rep, mode="candidate")), "utf-8")
        self.assertEqual(build.build(args, TODAY)["mode"], "candidate")

    def test_optional_outages_do_not_discard_required(self):
        def outage(url, tries=3):
            if "901Y009" in url or url == fetch.RSS:
                raise fetch.EcosError("offline")
            return fake_get(url, tries)
        self.get.side_effect = outage
        rep = build.build(["--candidate"], TODAY)
        self.assertEqual(rep["news_status"], "failed")
        self.assertEqual(len(rep["warnings"]), 2)
        self.assertIn("뉴스를 가져오지 못했어요", (self.out / "candidate/site/index.html").read_text("utf-8"))

    def test_official_and_news_outage_during_verify(self):
        def outage(url, tries=3):
            if url in (official.URL, fetch.RSS):
                raise fetch.EcosError("offline")
            return fake_get(url, tries)
        self.get.side_effect = outage
        report = build.build(["--verify"], TODAY)
        self.assertEqual(report["news_status"], "failed")
        self.assertEqual(report["cpi_source"], "calculated")
        self.assertEqual(len(report["series"]), 11)
        html = (self.out / "verify/site/index.html").read_text("utf-8")
        self.assertIn("뉴스를 가져오지 못했어요", html)
        self.assertIn("소비자물가 상승률(계산값)", html)
        self.assertIn("원/달러 환율", html)
        self.assertFalse((self.out / "candidate").exists())

    def test_schedule_monitor_korean_time(self):
        monday = dt.datetime(2027, 1, 4, 9, 17, tzinfo=history.KST)
        self.assertTrue(history.this_week({"createdAt": "2027-01-03T22:17:05Z"}, monday))
        self.assertFalse(history.this_week({"createdAt": "2026-12-27T22:17:05Z"}, monday))
        self.assertFalse(history.this_week(None, monday))

    def test_history_first_and_missing_record(self):
        output = self.root / "gh-output"
        os.environ["GITHUB_OUTPUT"] = str(output)
        history.previous(None)
        self.assertEqual(output.read_text("utf-8"), "first=true\n")
        with mock.patch("history.subprocess.run"), mock.patch("history.pathlib.Path.is_file", return_value=False):
            with self.assertRaises(ValueError):
                history.previous({"databaseId": 1})

    def test_workflow_boundary(self):
        folder = ROOT / ".github/workflows"
        verify = (folder / "weekly.yml").read_text("utf-8")
        publish = (folder / "publish.yml").read_text("utf-8")
        self.assertIn("workflow_dispatch:", verify)
        self.assertIn("python build.py --verify", verify)
        for forbidden in ("schedule:", "pages", "write", "--candidate", "git push"):
            self.assertNotIn(forbidden, verify)
        self.assertIn("workflow_dispatch:", publish)
        self.assertEqual(publish.count("inputs.confirm == '지금 게시합니다'"), 2)
        self.assertIn("github.event.repository.default_branch", publish)
        self.assertNotIn("--verify", publish)
        self.assertNotIn("contents: write", publish)
        self.assertIn("vars.AUTO_PUBLISH == 'true'", publish)
        prepare, deploy = publish.split("\n  deploy:")
        self.assertNotIn("pages: write", prepare)
        self.assertIn("needs: prepare", deploy)
        self.assertIn("actions/deploy-pages@", deploy)
        self.assertNotIn("ECOS_API_KEY", deploy)
        self.assertIn("path: out/candidate/site", prepare)
        self.assertLess(prepare.index("name: run-record"), prepare.index("actions/upload-pages-artifact"))
