import io
import json
import re
import shutil
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from PIL import Image

import auto
import days
import facts
import robot
import supplies

HERE, T0 = Path(__file__).resolve().parent, datetime(2027, 1, 3, 1, 23, tzinfo=timezone.utc)
SMALL = io.BytesIO()
Image.new("RGB", (8, 10)).save(SMALL, "JPEG")


def fake_bank(url, timeout=0):
    """The World Bank's answer: everybody goes from 30 to 80."""
    lands = list(json.loads((HERE / "countries.json").read_text(encoding="utf-8")))
    rows = [{"country": {"id": c}, "date": y, "value": v} for c in lands for y, v in (("2026", None), ("2024", 80.04), ("2000", 30.0))]
    return mock.Mock(json=lambda: [{"page": 1}, rows])


class Root(unittest.TestCase):
    """Works in a copy, so a test never changes the real files."""
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        for f in ("facts.json", "days.json", "countries.json", "stories.json", "photos.json"):
            shutil.copy(HERE / f, self.root / f)
        for f in ("fonts", "days", "cards", "photos"):
            (self.root / f).symlink_to(HERE / f)
        p = mock.patch.object(robot, "ROOT", self.root)
        p.start()
        self.addCleanup(p.stop)


class Facts(Root):
    def test_words_match_the_numbers(self):
        found = facts.all_facts(T0)
        self.assertGreater(len(found), 100)
        self.assertEqual(len({s["id"] for s in found}), len(found))
        for s in found:
            with self.subTest(s["id"]):
                self.assertNotIn(s["iso"], facts.SKIP)
                n = [int(x.replace(",", "")) for x in re.findall(r"\b\d[\d,]*\b(?!\.\d)", s["text"])]
                if s["kind"] == "child":
                    self.assertEqual(n[4] - n[1], s["n"])
                if s["kind"] == "life":
                    self.assertEqual(n[3] - n[1], s["n"])
                c = robot.caption({**s, "question": "Yes?"}, {})
                self.assertLess(len(c), 520)
                self.assertIn("Source: World Bank", c)

    def test_every_design_can_be_drawn(self):
        with mock.patch.object(facts.requests, "get", fake_bank):
            new = json.loads((self.root / "facts.json").read_text())
            facts.refresh(T0)
            got = facts.numbers()
        for k in ("power", "water", "internet", "cooking"):
            self.assertEqual(got[k]["np"], {"2000": 30.0, "2024": 80.04})
            new[k] = got[k]
        (self.root / "facts.json").write_text(json.dumps(new))
        seen = {}
        for s in facts.all_facts(T0):
            seen.setdefault((s["kind"], bool(s.get("mountain"))), s)
        self.assertEqual(len(seen), 8)
        for s in seen.values():
            self.assertEqual(facts.draw(s).size, (1080, 1350))

    def test_a_bad_answer_keeps_the_old_numbers(self):
        before = facts.numbers()
        with mock.patch.object(facts.requests, "get", side_effect=facts.requests.ConnectionError), mock.patch("builtins.print"):
            self.assertEqual(facts.refresh(T0), 0)
        with mock.patch.object(facts.requests, "get", return_value=mock.Mock(json=lambda: [{"message": "busy"}])), mock.patch("builtins.print"):
            self.assertEqual(facts.refresh(T0), 0)
        self.assertEqual(facts.numbers(), before)


class Days(Root):
    def test_every_day_is_complete(self):
        for x in days.robot.load("days.json", []):
            with self.subTest(x["id"]):
                with Image.open(days.card(x)) as im:
                    self.assertEqual(im.size, (1080, 1350))
                self.assertTrue(x["text"].endswith("👇"))
                for d in x.get("dates", []):
                    date.fromisoformat(d)
                if x.get("photo_of"):
                    self.assertTrue(robot.load("photos.json", {})[x["photo_of"]]["by"])

    def test_nepal_time_and_once_a_day(self):
        t = datetime(2027, 7, 28, 18, 30, tzinfo=timezone.utc)          # already the 29th in Nepal
        s, picture, credit = days.story({}, t)
        self.assertEqual(s["id"], "day-tigers-20270729")
        self.assertIn("📷 ", robot.caption(s, credit))
        self.assertIsNone(days.story({s["id"]: {"time": t.isoformat()}}, t + timedelta(hours=9)))
        self.assertIsNotNone(days.story({s["id"]: {"time": t.isoformat()}}, t + timedelta(days=366)))

    def test_a_festival_comes_first(self):
        self.assertEqual(days.today({}, datetime(2027, 3, 21, 2, tzinfo=timezone.utc))["id"], "holi")

    def test_asks_for_new_dates_in_time(self):
        self.assertEqual(days.need_dates(T0), [])
        self.assertEqual(days.need_dates(datetime(2027, 11, 20, tzinfo=timezone.utc)), ["Maghi"])
        self.assertIn("Dashain", days.need_dates(datetime(2028, 8, 20, tzinfo=timezone.utc)))


class Supplies(Root):
    def test_data_access(self):
        (self.root / "choices").mkdir()
        (self.root / "choices" / "token-check.txt").write_text("Expires: Never\nData access until: 2027-03-30\n")
        with mock.patch("builtins.print"):
            self.assertEqual(supplies.warnings(T0), [])
            self.assertIn("2027-03-30", supplies.warnings(datetime(2027, 3, 15, tzinfo=timezone.utc))[0])


class TwoYears(Root):
    def test_the_mix(self):
        """Two posts a day for two years: everything takes its turn and nothing comes back too soon."""
        posted, n, photos = {}, 0, robot.load("photos.json", {})
        hand = robot.load("stories.json", [])

        def place(now):
            nonlocal n
            n += 1
            return {"id": f"auto-{n}", "country": "Peru"}, SMALL, {}
        with mock.patch.object(auto, "new_story", place), mock.patch.object(facts, "draw", lambda s: Image.new("RGB", (8, 10))), \
                mock.patch.object(robot, "card", lambda s, p, c: Image.new("RGB", (8, 10))), mock.patch("builtins.print") as said:
            order = []
            for k in range(730):
                for h in (0, 11):
                    t = T0 + timedelta(days=k, hours=h)
                    s = robot.next_post(hand, posted, photos, t)[0]
                    if s["id"] in posted:
                        self.assertGreater(t - datetime.fromisoformat(posted[s["id"]]["time"]), robot.AGAIN)
                    posted[s["id"]] = {"time": t.isoformat()}
                    order.append(s["id"])
        self.assertFalse([c for c in said.call_args_list if "Skipped" in str(c)])
        kind = [i.split("-")[0] if i.split("-")[0] in ("auto", "fact", "day") else "hand" for i in order]
        count = {k: kind.count(k) for k in set(kind)}
        self.assertTrue(160 <= count["fact"] <= 380, count)
        self.assertTrue(40 <= count["day"] <= 50, count)               # 30 in 2027; festivals of 2028 still need dates
        self.assertGreater(count["hand"], 100)
        self.assertGreater(count["auto"], 600)
        for a, b in zip(kind, kind[1:]):
            self.assertFalse(a == b == "fact")
        f = [i.split("-") for i in order if i.startswith("fact-")]
        self.assertEqual(f[0][1], "np")
        self.assertFalse([1 for a, b in zip(f, f[1:]) if a[1] == b[1]])
        self.assertLess(sum(a[2] == b[2] for a, b in zip(f, f[1:])), 30)
        TwoYears.count = count


if __name__ == "__main__":
    unittest.main()
