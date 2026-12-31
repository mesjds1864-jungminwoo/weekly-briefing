import json, pathlib, sys, unittest
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from analyze import analyze, places


class T(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((ROOT / "data/sample.json").read_text("utf-8"))

    def test_places_follow_source(self):
        self.assertEqual(places({"a": 0.8, "b": 0.4}), 1)
        self.assertEqual(places({"a": 0.41, "b": 0.5}), 2)
        self.assertEqual(places({"a": 1.0}), 1)

    def test_delinquency_keeps_published_precision(self):
        r = analyze(self.data)
        loss = [s for s in r["sections"] if s[0] == "대손비용"][0]
        self.assertIn("기업대출 0.8%", loss[4])
        self.assertNotIn("0.80%", " ".join(loss))
        rows = {m["name"]: m for m in r["monthly"]}
        self.assertEqual(rows["기업대출 연체율"]["v"], "0.8%")

    def test_two_decimal_source_still_two(self):
        s = self.data["series"]
        s["npl_home"] = {"2026-09": 0.41, "2026-10": 0.45}
        s["npl_corp"] = {"2026-09": 0.72, "2026-10": 0.79}
        loss = [x for x in analyze(self.data)["sections"] if x[0] == "대손비용"][0]
        self.assertIn("가계대출은 0.45%로 전달보다 0.04%p 올랐어요", loss[2])

    def test_keepalive_covers_every_schedule(self):
        wf = ROOT / ".github/workflows"
        keep = (wf / "keepalive.yml").read_text("utf-8")
        for p in wf.glob("*.yml"):
            if "schedule:" in p.read_text("utf-8"):
                self.assertIn(p.name, keep)
        self.assertNotIn("pages", keep)
        self.assertNotIn("contents: write", keep)


if __name__ == "__main__":
    unittest.main()
