import json, os, re, tempfile, unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
import data, run, story
from data import Hold, LANDS

DAY = date(2026, 12, 30)
CS = list(LANDS["iso3"].items())[:40]
BASE = dict(id="t", cat="people", src="wb", code="X", ask="Who?", big=["a", "b"], head="Who", unit="u", fmt="pct", had="had", of="of it", next="Why?", since=2000, by="World Bank")


def raw(f, start=2000, end=2025): return {c: {y: f(n, y) for y in range(start, end + 1)} for n, (_, c) in enumerate(CS)}
def rise(n, y): return 30 + n * .5 + (y - 2000) * (1.6 if n == 3 else .4)


class Data(unittest.TestCase):
    def test_world_bank_pages(self):
        a, b = CS[0], CS[1]
        page = lambda rows, p: json.dumps([{"page": p, "pages": 2}, [{"countryiso3code": c, "country": {"value": "x"}, "date": str(y), "value": v} for c, y, v in rows]])
        with mock.patch.object(data, "get", side_effect=[page([(a[0], 2000, 1.5), ("WLD", 2000, 9), ("PRI", 2000, 7)], 1), page([(b[0], 2001, 2), (b[0], 2002, None)], 2)]):
            self.assertEqual(data.world_bank("X"), {a[1]: {2000: 1.5}, b[1]: {2001: 2.0}})
        with mock.patch.object(data, "get", return_value='[{"message":[{"id":"120"}]}]'), self.assertRaises(Hold): data.world_bank("X")

    def test_our_world_in_data_file(self):
        text = "Entity,Code,Year,Coffee - tonnes\nBrazil,BRA,2000,5\nWorld,OWID_WRL,2000,9\nAsia,,2000,3\nBrazil,BRA,2001,\n"
        self.assertEqual(data.table(text, "", "", None, "coffee"), {"br": {2000: 5.0}})
        with self.assertRaises(Hold): data.table(text, "", "", None, "tea")
        with self.assertRaises(Hold): data.table("Entity,Code,Year,a,b\nBrazil,BRA,2000,5,6\n", "", "", None)

    def test_football_counts(self):
        text = "date,home_team,away_team,home_score,away_score,tournament\n2000-01-01,Nepal,India,2,1,Friendly\n2001-01-01,India,Nepal,0,0,Friendly\n2002-01-01,Brazil,Nepal,NA,NA,Friendly\n2002-06-01,Brazil,India,3,0,FIFA World Cup\n1999-01-01,Nepal,India,9,0,Friendly\n"
        with mock.patch.object(data, "get", return_value=text):
            self.assertEqual(data.football("goals", 2000, DAY)["np"], {2000: 2, 2001: 2, 2002: 2}); self.assertEqual(data.football("wins", 2000, DAY)["br"][2002], 1); self.assertEqual(set(data.football("wcgoals", 2000, DAY)), {"br", "in"})

    def test_good_data_passes(self):
        d = data.clean(BASE, raw(rise), None, DAY); self.assertEqual((d["years"][0], d["years"][-1]), (2000, 2025)); self.assertEqual(d["top"][0], CS[3][1])

    def test_strange_numbers_are_held_back(self):
        for name, f in {"too big": lambda n, y: rise(n, y) + (60 if n == 3 else 0), "minus": lambda n, y: -5 if n == 9 and y == 2010 else rise(n, y), "jump": lambda n, y: rise(n, y) - (25 if n == 3 and y < 2012 else 0)}.items():
            with self.subTest(name), self.assertRaises(Hold): data.clean(BASE, raw(f), None, DAY)
        with self.assertRaises(Hold): data.clean(BASE, raw(rise, 2000, 2015), None, DAY)          # too old
        with self.assertRaises(Hold): data.clean(BASE, dict(list(raw(rise).items())[:8]), None, DAY)       # too few countries
        r = raw(rise); r[CS[3][1]] = {y: v for y, v in r[CS[3][1]].items() if y < 2024}
        with self.assertRaises(Hold): data.clean(BASE, r, None, DAY)                             # the leader has no new number

    def test_a_late_giant_moves_the_start(self):
        r = raw(rise); c = CS[3][1]; r[c] = {y: v + 20 for y, v in r[c].items() if y >= 2006}; self.assertEqual(data.clean(dict(BASE, wild=True), {k: {y: x * .8 for y, x in v.items()} for k, v in r.items()}, None, DAY)["years"][0], 2006)

    def test_a_strange_number_low_down_only_shortens_the_list(self):
        r = raw(rise); top = data.clean(BASE, r, None, DAY)["top"]; c = top[8]
        for y in range(2000, 2015): r[c][y] -= 12
        d = data.clean(BASE, r, None, DAY); self.assertEqual((d["show"], d["top"]), (8, top[:8]))

    def test_missing_years_are_said(self):
        r = raw(rise); c = CS[3][1]; del r[c][2010]; d = data.clean(BASE, r, None, DAY); self.assertTrue(d["gaps"]); self.assertAlmostEqual(d["data"][c][10], rise(3, 2010)); self.assertIn("straight line", story.tell(BASE, d, "race", {}, 1)["small"])


class Story(unittest.TestCase):
    def test_numbers_come_from_the_data(self):
        d = data.clean(BASE, raw(rise), None, DAY); pop = {c: {2025: 5e7} for _, c in CS}
        for k in run.KINDS:
            for seed in range(4):
                e = story.tell(BASE, d, k, pop, seed)
                if not e: continue
                ok = {story.words(v, "pct").rstrip("%") for row in d["base"].values() for v in row} | {str(y) for y in d["years"]} | {str(n) for n in range(1, 41)}
                for s in e["script"]:
                    for n in re.findall(r"\d[\d,.]*\d|\d", s["say"]): self.assertIn(n, ok, s["say"])
                    if s.get("scene") == "hook" and k == "mystery": self.assertNotIn(LANDS["names"][d["top"][0]], s["say"])
                if k == "mystery":
                    before = " ".join(s["say"] for s in e["script"][:next(i for i, s in enumerate(e["script"]) if s.get("scene") == "reveal")]); self.assertNotIn(LANDS["names"][d["top"][0]] + " ", before)

    def test_equal_numbers_share_a_place(self): self.assertEqual(story.ranks({"data": {"a": [5], "b": [7], "c": [5], "d": [1]}}, 0), {"b": 1, "a": 2, "c": 2, "d": 4})

    def test_a_tie_is_no_race(self): self.assertIsNone(story.tell(BASE, data.clean(BASE, raw(lambda n, y: 50 + (y - 2000) * .1), None, DAY), "race", {}, 1))

    def test_spoken_numbers(self):
        self.assertEqual(story.speech("In 1990, 29% of it. In 2024, $1.2 million."), "In nineteen ninety, 29 percent of it. In twenty twenty four, 1.2 million dollars.")
        self.assertEqual(story.speech("It had $839."), "It had 839 dollars."); self.assertEqual(story.speech("From 1,990 to 2,005 in 2005"), "From 1990 to 2005 in two thousand five"); self.assertEqual(story.year(1905), "nineteen oh five"); self.assertEqual(story.year(1900), "nineteen hundred")
        self.assertEqual(story.words(999.96e3, "big"), "1 million"); self.assertEqual(story.words(1354.2, "num1"), "1,354"); self.assertEqual(story.short(-.8, "pts"), "−0.8%"); self.assertEqual(story.words(24e12, "busd"), "$24 trillion")


class Robot(unittest.TestCase):
    NOW = datetime(2027, 1, 6, 14, 30, tzinfo=timezone.utc)
    ENV = {"YT_CLIENT_ID": "i", "YT_CLIENT_SECRET": "SECRET", "YT_REFRESH_TOKEN": "TOKEN", "YOUTUBE": "on"}

    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup); self.dir = Path(d.name)
        for n in ("topics.json", "countries.json"): (self.dir / n).write_text((run.HERE / n).read_text(encoding="utf-8"), encoding="utf-8")
        p = mock.patch.object(run, "HERE", self.dir); p.start(); self.addCleanup(p.stop); (self.dir / "video.mp4").write_bytes(b"x" * 1000); (self.dir / "cover.jpg").write_bytes(b"y")

    def answer(self, code=200, js=None, **h): r = mock.Mock(status_code=code, headers={"content-type": "application/json", **h}); r.json.return_value = js or {}; return r

    def test_topics_are_complete(self):
        T = json.loads((self.dir / "topics.json").read_text(encoding="utf-8")); self.assertEqual(len({t["id"] for t in T}), len(T))
        for t in T: self.assertTrue(all(t.get(k) not in (None, "") for k in ("cat", "src", "code", "ask", "head", "unit", "fmt", "next", "by")), t["id"]); self.assertLessEqual(len("Guess the country! " + t["ask"]), 100)

    def test_a_year_without_boredom(self):
        T, done = run.load("topics.json", []), []
        for _ in range(90): t, k = run.order(T, done)[0]; done.append({"id": t["id"], "kind": k, "cat": t["cat"]})
        self.assertTrue(all(a["cat"] != b["cat"] for a, b in zip(done, done[1:]))); self.assertEqual(len({(d["id"], d["kind"]) for d in done}), 90); self.assertGreaterEqual(len({d["id"] for d in done[:33]}), 30)

    def test_upload_and_no_second_one(self):
        ep = {"id": "tea", "kind": "race", "cat": "food", "title": "T", "top": ["cn"], "note": "", "small": "s", "script": [{"say": "a"}] * 4}; t = next(x for x in run.load("topics.json", []) if x["id"] == "tea")
        post = [self.answer(js={"access_token": "A"}), self.answer(js={"access_token": "A"}), self.answer(Location="http://up"), self.answer(403, {"error": {"message": "no", "errors": [{"reason": "forbidden"}]}})]
        with mock.patch.dict(os.environ, self.ENV), mock.patch.object(run, "make", return_value=(ep, t, 50)), mock.patch.object(run.time, "sleep"), mock.patch.object(run.requests, "post", side_effect=post) as p, mock.patch.object(run.requests, "put", side_effect=[run.requests.ConnectionError("x"), self.answer(308, Range="bytes=0-499"), self.answer(201, {"id": "V1"})]) as u, mock.patch("builtins.print") as said:
            self.assertEqual(run.post(self.NOW), 0); self.assertEqual(len(u.call_args.kwargs["data"]), 500); self.assertEqual(p.call_args_list[2].kwargs["json"]["status"]["privacyStatus"], "public")
            self.assertEqual(run.post(self.NOW + timedelta(hours=3)), 0); self.assertEqual(u.call_count, 3); self.assertNotIn("SECRET", str(said.call_args_list)); self.assertNotIn("TOKEN", str(said.call_args_list))
        self.assertEqual(run.load("posted.json", [])[0]["video"], "https://youtu.be/V1"); self.assertIn("Our World in Data", run.describe(ep, t)); print(run.load("posted.json", [])[0]["text"]); self.assertIn("https://youtu.be/V1", run.load("posted.json", [])[0]["text"])

    def test_off_means_off(self):
        with mock.patch.dict(os.environ, {**self.ENV, "YOUTUBE": ""}), mock.patch.object(run, "make") as m: self.assertEqual(run.post(self.NOW), 0); m.assert_not_called()

    def test_bad_keys_stop_before_the_work(self):
        with mock.patch.dict(os.environ, self.ENV), mock.patch.object(run.requests, "post", return_value=self.answer(400, {"error": "invalid_grant"})), mock.patch.object(run, "make") as m, self.assertRaises(SystemExit) as e: run.post(self.NOW)
        self.assertIn("invalid_grant", str(e.exception)); m.assert_not_called()


if __name__ == "__main__": unittest.main()
