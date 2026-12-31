import io
import json
import os
import random
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from PIL import Image

import auto
import reel
import robot
import share

TOKEN_DAYS, WITH_ID = robot.token_days, robot.with_id


def setUpModule():
    robot.token_days = lambda token, now: None          # the other tests never ask Facebook or Wikimedia
    robot.with_id = lambda credit: credit


def tearDownModule():
    robot.token_days, robot.with_id = TOKEN_DAYS, WITH_ID


STORIES = json.loads((Path(__file__).parent / "stories.json").read_text(encoding="utf-8"))
NEVER = re.compile(r"\b(president|prime minister|government|election|party|parliament|war|army|terror|killed|minister|religion)\b", re.I)


class Stories(unittest.TestCase):
    def test_every_story_is_complete_and_positive(self):
        self.assertEqual(len({s["id"] for s in STORIES}), len(STORIES))
        for s in STORIES:
            with self.subTest(s["id"]):
                self.assertIn(s["topic"], robot.LOOK)
                self.assertTrue(all(robot.flag_image(c) for c in robot.flags_of(s)))
                self.assertTrue(s["topic"] == "place" or s["number_label"])
                for k in ("country", "flag", "number", "headline", "text", "question", "hello", "source"):
                    self.assertTrue(s[k].strip())
                self.assertTrue(s["source_url"].startswith("https://"))
                self.assertIsNone(NEVER.search(" ".join((s["headline"], s["text"], s["question"]))))
                self.assertNotRegex(s["id"], r"[^a-z0-9-]")

    def test_neighbours_differ(self):
        for a, b in zip(STORIES, STORIES[1:]):
            self.assertNotEqual(a["country"], b["country"])
            self.assertFalse(a["topic"] == b["topic"] == "health", (a["id"], b["id"]))


class Posting(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.root = Path(self.t.name)
        (self.root / "cards").mkdir()
        self.hand = [s["id"] for s in STORIES[:3]]
        for i in self.hand:
            Image.new("RGB", (10, 10)).save(self.root / "cards" / f"{i}.jpg")
        (self.root / "stories.json").write_text(json.dumps(STORIES), encoding="utf-8")
        (self.root / "photos.json").write_text(json.dumps({i: {"own": True} for i in self.hand}), encoding="utf-8")
        self.n, self.works = 0, True
        for target, name, new in ((robot, "ROOT", self.root), (auto, "new_story", self.fresh), (robot, "card", lambda *a: Image.new("RGB", (10, 10)))):
            p = mock.patch.object(target, name, new)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.t.cleanup)
        self.now = datetime(2027, 1, 5, 12, 23, tzinfo=timezone.utc)

    def fresh(self, now=None):
        self.n += 1
        return ({**STORIES[1], "id": f"auto-Q{self.n}", "country": ["Peru", "Kenya", "Laos", "Chile", "Togo"][self.n % 5]}, Image.new("RGB", (10, 10)), {"title": "File:a.jpg", "by": "A", "license": "CC0", "page": "u"}) if self.works else None

    def go(self, now, on="on", status=200, body=None):
        r = mock.Mock(status_code=status)
        r.json.return_value = body or {"post_id": "1_2"}
        with mock.patch.dict(os.environ, {"FB_PAGE_ID": "1", "FB_PAGE_TOKEN": "t", "POSTING": on}), mock.patch.object(robot.requests, "post", return_value=r) as m:
            return robot.post(now), m.call_count

    def posted(self):
        return sorted(robot.load("posted.json", {}).items(), key=lambda p: p[1]["time"])

    def test_two_years_without_help(self):
        t = self.now
        for _ in range(730):
            self.assertEqual(self.go(t), (0, 1))
            self.assertEqual(self.go(t + timedelta(hours=2)), (0, 0))      # the backup run does nothing
            self.assertEqual(self.go(t + timedelta(hours=13)), (0, 1))
            t += timedelta(days=1)
        self.assertGreater(self.n, 1400)
        self.assertEqual(len(robot.load("auto.json", [])), self.n)
        self.assertLess((self.root / "auto.json").stat().st_size, 2_500_000)

    def test_they_take_turns(self):
        for k in range(5):
            self.go(self.now + timedelta(hours=24 * (k // 2) + 13 * (k % 2)))
        self.assertEqual([i.startswith("auto-") for i, _ in self.posted()], [False, True, False, True, False])

    def test_if_no_new_place_is_found_a_story_steps_in(self):
        self.works = False
        for k in range(3):
            self.assertEqual(self.go(self.now + timedelta(hours=24 * (k // 2) + 13 * (k % 2))), (0, 1))
        self.assertEqual([i for i, _ in self.posted()], self.hand)
        self.assertEqual(self.go(self.now + timedelta(hours=37)), (1, 0))       # red X: GitHub sends an email
        self.assertEqual(self.go(self.now + timedelta(days=190)), (0, 1))       # after six months old stories return

    def test_one_a_day_if_chosen(self):
        with mock.patch.dict(os.environ, {"POSTS_A_DAY": "1"}):
            self.assertEqual([self.go(self.now + timedelta(hours=h))[1] for h in (0, 13, 24)], [1, 0, 1])

    def test_off_means_off_and_errors_are_not_recorded(self):
        self.assertEqual(self.go(self.now, on=""), (0, 0))
        self.assertEqual(self.go(self.now, status=400, body={"error": {"message": "no"}}), (1, 1))
        self.assertFalse((self.root / "posted.json").exists())


FACTS = ("Blue Lake is a lake in Peru. It is 1,200 metres long and lies at 4,100 metres above sea level. It is the largest lake in its region. "
         "Many birds, including flamingos, live on its shores, and visitors come to see its bright blue water in the dry season.")


class Automatic(unittest.TestCase):
    def test_the_check_catches_made_up_things(self):
        for good in ("A lake at 4,100 metres", "The largest lake in its region", "Would you swim here?", "Flamingos live near this forest"):
            self.assertTrue(auto.honest(good, FACTS), good)
        for bad in ("A lake 5,000 metres high", "The oldest lake of all", "The deepest water", "A battle was fought here", "The world's only blue lake", "See http://x.y", "A holy lake"):
            self.assertFalse(auto.honest(bad, FACTS), bad)

    def world(self, answer, facts=FACTS, key="k"):
        """Pretend internet."""
        def get(url, params=None, **k):
            r = mock.Mock(status_code=200)
            if url == auto.WIKI:
                r.json.return_value = {"query": {"pages": {"1": {"title": "Blue Lake (Peru)", "extract": facts, "description": "lake", "fullurl": "https://en.wikipedia.org/wiki/Blue_Lake", "pageimage": "Blue_Lake_Peru.jpg"}}}}
            elif "wikidata" in url:
                r.json.return_value = {"entities": {"Q1": {"sitelinks": {"enwiki": {"title": "Blue Lake (Peru)"}}}}}
            elif url == robot.COMMONS:
                info = {"mime": "image/jpeg", "width": 3000, "height": 2000, "url": "http://i", "thumburl": "http://i", "descriptionurl": "https://c/x", "extmetadata": {"Artist": {"value": "Ana"}, "LicenseShortName": {"value": "CC BY 4.0"}}}
                r.json.return_value = {"query": {"search": [{"title": "File:Blue Lake Peru.jpg"}], "pages": {"1": {"title": "File:Blue Lake Peru.jpg", "imageinfo": [info]}}}}
            elif "models?" in url:
                r.json.return_value = {"models": [{"name": f"models/{n}", "supportedGenerationMethods": ["generateContent"]} for n in ("gemini-3-flash", "gemini-3.5-flash-lite", "gemini-3.5-flash", "gemini-9-flash-image")]}
            else:
                b = io.BytesIO()
                Image.new("RGB", (1500, 1000), (20, 90, 200)).save(b, "JPEG")
                r.content = b.getvalue()
            return r
        g = mock.Mock(status_code=200)
        g.json.return_value = {"candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}}]}
        with mock.patch.object(robot.requests, "get", get), mock.patch.object(robot.requests, "post", return_value=g), mock.patch.object(auto.time, "sleep"), mock.patch.object(robot, "PACE", 0), \
                mock.patch.dict(os.environ, {"GEMINI_API_KEY": key}):
            return auto.build({"id": "Q1", "wd": "Q1", "name": "Blue L.", "kind": "lake", "iso": "PE", "links": 20, "article": ""}, random.Random(1))

    GOOD = {"fit": True, "photo": 1, "left": 20, "top": 40, "right": 60, "bottom": 80, "hook": "Flamingos love this blue water", "text": "This lake lies 4,100 metres above the sea.", "question": "Would you swim here?"}

    def test_a_good_answer_becomes_a_poster(self):
        s, photo, credit = self.world(self.GOOD)
        self.assertEqual((s["number"], s["headline"], s["country"], s["photo"]["focus"]), ("Blue Lake", "Flamingos love this blue water", "Peru", [.4, .6]))
        self.assertEqual(robot.card(s, photo, credit).size, (1080, 1350))
        c = robot.caption(s, credit)
        for part in ("#Peru", "#Travel", "Source: Wikipedia", "📷 Ana, CC BY 4.0"):
            self.assertIn(part, c)
        self.assertLess(len(c), 420)

    def test_a_lie_or_a_missing_key_falls_back_to_the_article(self):
        for got in (self.world({**self.GOOD, "text": "It is 9,999 metres deep."}), self.world(self.GOOD, key="")):
            self.assertTrue(got[0]["text"].startswith("Blue Lake is a lake in Peru."))
            self.assertEqual(got[0]["headline"], auto.PLAIN["lake"])

    def test_dull_captions_are_refused(self):
        for bad in ("Home to 69,439 people", "A breathtaking island", "An airport opened here"):
            self.assertTrue(auto.DULL.search(bad))
        self.assertEqual(self.world({**self.GOOD, "hook": "A stunning region of lakes"})[0]["headline"], auto.PLAIN["lake"])
        self.assertEqual(auto.MODELS, ["gemini-3.5-flash", "gemini-3.5-flash-lite"])

    def test_an_error_from_commons_is_not_an_empty_answer(self):
        bad, good = mock.Mock(), mock.Mock()
        bad.json.return_value, good.json.return_value = {"error": {"code": "ratelimited"}}, {"query": {"search": []}}
        with mock.patch.object(robot, "wiki_get", side_effect=[bad, good]), mock.patch.object(robot.time, "sleep"):
            self.assertEqual(robot.search("x", 3), [])

    def test_photographer_names(self):
        self.assertEqual(robot.person("Franz Winter at German Wikipedia ( Original text: Franz"), "Franz Winter")
        self.assertEqual(robot.person("Rute Martins of Leoa's Photography ( www.leoa.co.za )"), "Rute Martins of Leoa's Photography")

    def test_unsuitable_places_are_left_out(self):
        self.assertIsInstance(self.world(self.GOOD, facts=FACTS + " A battle took place here in 1880."), str)
        self.assertIsInstance(self.world({**self.GOOD, "fit": False}), str)
        self.assertIsInstance(self.world({**self.GOOD, "photo": 0}), str)

    def test_the_shipped_list(self):
        found = auto.places(datetime(2027, 1, 1, tzinfo=timezone.utc))
        self.assertGreater(len(found), 1400)
        self.assertEqual(len({x["id"] for x in found}), len(found))
        lands = robot.load("countries.json", {})
        self.assertTrue(all(x["iso"] in lands and x["kind"] in auto.PLAIN for x in found))
        first = auto.order(datetime(2027, 1, 1, tzinfo=timezone.utc), random.Random(1))[:20]
        self.assertGreater(min(x["links"] for x in first), 50)                # the loveliest ones come first

    def test_it_waits_when_wikimedia_is_busy(self):
        busy, fine = mock.Mock(status_code=429, headers={"Retry-After": "7"}), mock.Mock(status_code=200, headers={})
        with mock.patch.object(robot.requests, "get", side_effect=[busy, busy, fine]), mock.patch.object(robot.time, "sleep") as z:
            self.assertIs(robot.wiki_get("http://x"), fine)
        self.assertEqual([c.args[0] for c in z.call_args_list if c.args[0] == 8], [8, 8])
        busy.headers = {"Retry-After": "900"}
        with mock.patch.object(robot.requests, "get", return_value=busy), mock.patch.object(robot.time, "sleep"), self.assertRaises(robot.Busy):
            robot.wiki_get("http://x")

    def test_it_never_runs_out(self):
        """Ten years, two posts a day: when all places are used up, the oldest ones come back."""
        few = [{"id": f"p{n}", "wd": "", "name": f"Place {n}", "article": f"Place {n}", "kind": "lake", "iso": iso, "links": 50} for n, iso in enumerate(list(robot.load("countries.json", {})) * 3)]
        real, mem = robot.load, {"auto.json": [], "posted.json": {}, "rejected.json": {}}
        t, gap = datetime(2027, 1, 1, tzinfo=timezone.utc), []
        with mock.patch.object(robot, "load", lambda n, d: mem[n] if n in mem else real(n, d)), mock.patch.object(auto, "places", lambda now: few):
            for k in range(1500):
                x = auto.order(t, random.Random(k))[0]
                i = f"auto-{x['id']}"
                if i in mem["posted.json"]:
                    gap.append((t - datetime.fromisoformat(mem["posted.json"][i]["time"])).days)
                mem["auto.json"] = [s for s in mem["auto.json"] if s["id"] != i] + [{"id": i, "country": x["iso"], "kind": "lake", "number": x["name"]}]
                mem["posted.json"][i] = {"time": t.isoformat()}
                t += timedelta(hours=12)
        self.assertGreater(len(gap), 900)
        self.assertGreater(min(gap), len(few) / 2 * .95)          # never the same place again before all others had their turn

    def test_every_country_has_a_flag_and_three_clues(self):
        for iso, c in robot.load("countries.json", {}).items():
            with self.subTest(c["name"]):
                self.assertTrue(robot.flag_image(iso.lower()))
                k = reel.clues(c)
                self.assertEqual(len(k), 3)
                self.assertNotIn(c["name"].lower(), " ".join(k).lower())

    def test_reels_make_themselves(self):
        lands = [c["name"] for c in robot.load("countries.json", {}).values()]
        olds = [{**STORIES[1], "id": f"auto-Q{n}", "country": lands[n % 60], "credit": {"title": "File:a.jpg"}} for n in range(400)]
        real, kinds, done = robot.load, [], {}
        with mock.patch.object(robot, "load", lambda n, d: olds if n == "auto.json" else real(n, d)):
            t = datetime(2027, 6, 1, tzinfo=timezone.utc)
            for _ in range(75):
                r = reel.automatic(done, t)
                self.assertNotIn(r["id"], done)
                done[r["id"]] = {"time": t.isoformat(), "reel": r}
                kinds.append(r["kind"])
                t += timedelta(days=2, hours=8)
        self.assertEqual(kinds[:6], ["guess", "guess", "three"] * 2)
        self.assertGreater(kinds.count("guess"), 40)


class Photos(unittest.TestCase):
    def test_only_free_licences(self):
        for ok in ("CC BY-SA 4.0", "CC BY 2.0", "CC0", "Public domain"):
            self.assertTrue(robot.FREE.match(ok))
        for no in ("CC BY-NC 2.0", "CC BY-ND 3.0", "CC BY-NC-SA 4.0", "Fair use", "", "GFDL"):
            self.assertFalse(robot.FREE.match(no))


class Reels(unittest.TestCase):
    REELS = json.loads((Path(__file__).parent / "reels.json").read_text(encoding="utf-8"))

    def test_every_reel_is_complete(self):
        S = {s["id"]: s for s in STORIES}
        self.assertEqual(len({r["id"] for r in self.REELS}), len(self.REELS))
        for r in self.REELS:
            with self.subTest(r["id"]):
                self.assertTrue(all(i in S for i in reel.ids(r)))
                if r["kind"] == "guess":
                    self.assertEqual(len(r["clues"]), 3)
                    said = (" ".join(r["clues"]) + reel.caption(r)).replace("With love from Nepal", "").replace("#TheBetterNepal", "").lower()
                    self.assertNotIn(S[r["story"]]["country"].lower(), said)       # the answer must not slip out
                    self.assertIsNone(NEVER.search(said))
                else:
                    self.assertEqual(len(r["stories"]), 3)

    def test_off_and_gap(self):
        with mock.patch.dict(os.environ, {"POSTING": "", "FB_PAGE_ID": "1", "FB_PAGE_TOKEN": "t"}), mock.patch.object(reel, "make") as m:
            self.assertEqual(reel.post(), 0)
            m.assert_not_called()
        now = datetime(2027, 1, 6, 15, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as t, mock.patch.object(robot, "ROOT", Path(t)), mock.patch.object(reel, "make") as m, \
                mock.patch.dict(os.environ, {"POSTING": "on", "FB_PAGE_ID": "1", "FB_PAGE_TOKEN": "t"}):
            (Path(t) / "posted-reels.json").write_text(json.dumps({"a": {"time": "2027-01-05T15:00:00+00:00", "video": "1"}}))
            self.assertEqual(reel.post(now), 0)
            m.assert_not_called()


class RightPhoto(unittest.TestCase):
    def test_wrong_animal_is_never_used(self):
        found = [{"title": f"File:{x}.jpg"} for x in ("Boer goat", "Capra pyrenaica juvenile", "Markhor male")]
        with mock.patch.object(robot, "search", return_value=found):
            self.assertEqual([c["title"] for c in robot.candidates("Capra falconeri", must="markhor|falconeri")], ["File:Markhor male.jpg"])

    def test_old_or_wrong_photo_is_not_ready(self):
        s = {"id": "x", "photo": {"search": "Capra falconeri", "must": "markhor"}}
        self.assertTrue(robot.right_photo(s, {"key": "Capra falconeri#auto", "title": "File:Markhor.jpg"}))
        self.assertFalse(robot.right_photo(s, {"key": "Capra falconeri#auto", "title": "File:Ibex.jpg"}))
        self.assertFalse(robot.right_photo(s, {"key": "older search#auto", "title": "File:Markhor.jpg"}))
        self.assertFalse(robot.right_photo(s, {}))

    def test_gemini_may_say_none(self):
        import auto
        im = [robot.Image.new("RGB", (10, 10))]
        with mock.patch.object(auto, "call", return_value={"photo": 0, "x": 1, "y": 1}):
            self.assertEqual(auto.choose("markhor", "Pakistan", im, ["File:Goat.jpg"]), (0, None))

    def test_every_story_names_its_photo(self):
        for s in robot.load("stories.json", []):
            self.assertTrue(s["photo"].get("file") or s["photo"].get("must"), s["id"])


class NoSearch(unittest.TestCase):
    """Wikimedia's search is overloaded, everything else answers."""
    def setUp(self):
        self.addCleanup(robot.NO_SEARCH.clear)
        info = {"mime": "image/jpeg", "width": 3000, "height": 2000, "url": "http://i", "thumburl": "http://i", "descriptionurl": "https://c/x",
                "extmetadata": {"Artist": {"value": "Ana"}, "LicenseShortName": {"value": "CC BY 4.0"}}}
        self.searches = 0
        def get(url, params=None, timeout=90):
            r = mock.Mock(status_code=200)
            if params.get("list") == "search":
                self.searches += 1
                r.json.return_value = {"error": {"code": "cirrussearch-too-busy-error"}}
            elif params["prop"] == "images":
                r.json.return_value = {"query": {"pages": {"1": {"images": [{"title": f"File:{n}"} for n in ("Markhor male.jpg", "Boer goat.jpg", "Markhor map.svg", "Blue Lake dawn.jpg")]}}}}
            else:
                r.json.return_value = {"query": {"pages": {str(n): {"title": x, "imageinfo": [info]} for n, x in enumerate(params["titles"].split("|"))}}}
            return r
        for name, new in (("wiki_get", get), ("time", mock.Mock(sleep=lambda s: None, monotonic=lambda: 0))):
            p = mock.patch.object(robot, name, new)
            p.start()
            self.addCleanup(p.stop)

    def test_article_photos_step_in(self):
        self.assertEqual([c["title"] for c in robot.candidates("Capra falconeri goat", must="markhor", articles="Markhor")], ["File:Markhor male.jpg"])
        self.assertEqual(self.searches, 3)
        self.assertEqual(robot.candidates("Something else"), [])          # no error, and no more searching in this run
        self.assertEqual(self.searches, 3)

    def test_automatic_places_go_on(self):
        self.assertEqual([c["title"] for c in auto.photos_for("Blue Lake", "File:Main.jpg", "Peru", "Blue Lake (Peru)")], ["File:Main.jpg", "File:Blue Lake dawn.jpg"])


class Framing(unittest.TestCase):
    def test_the_whole_subject_is_above_the_words(self):
        for size, box in (((3000, 2000), (.4, .7, .6, .92)), ((3000, 2000), (.05, .3, .6, .7)), ((3000, 2000), (.8, .1, 1, .5)), ((1800, 2700), (.1, .05, .9, .3)), ((2000, 3000), (.3, .5, .7, .75)), ((2400, 2400), (.3, .3, .7, .7))):
            im = Image.new("RGB", size, "white")
            l, t, r, b = (int(v * size[i % 2]) for i, v in enumerate(box))
            im.paste("red", (l, t, r, b))
            out = robot.frame(im, box)
            self.assertEqual(out.width, 1080)
            seen = out.convert("RGB").split()[1].point(lambda v: 255 if v < 128 else 0).getbbox()
            full = (r - l) / (b - t)
            self.assertAlmostEqual((seen[2] - seen[0]) / (seen[3] - seen[1]), full, delta=full * .05, msg=str((size, box)))      # nothing is cut off
            self.assertLess(seen[3], 860, (size, box))

    def test_no_claims_about_where_humans_came_from(self):
        self.assertFalse(auto.honest("Where humans first began to evolve", "humans first began to evolve here"))


class Token(unittest.TestCase):
    NOW = datetime(2027, 1, 1, tzinfo=timezone.utc)

    def check(self, data, published=0):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(robot, "ROOT", Path(d)), mock.patch.dict(os.environ, {"FB_PAGE_TOKEN": "SECRET"}), \
                mock.patch.object(robot, "token_days", TOKEN_DAYS), mock.patch.object(robot, "publish", return_value=published), mock.patch.object(robot.requests, "get") as get, mock.patch("builtins.print") as said:
            get.return_value.json.return_value = data
            if isinstance(data, Exception):
                get.side_effect = data
            code = robot.post(self.NOW)
            f = Path(d) / "choices" / "token-check.txt"
            text = f.read_text() if f.exists() else ""
            self.assertNotIn("SECRET", text + str(said.call_args_list))
            return code, text

    def test_never(self):
        code, text = self.check({"data": {"type": "PAGE", "is_valid": True, "expires_at": 0, "data_access_expires_at": 0}})
        self.assertEqual(code, 0)
        self.assertIn("Type: Page\nWorks: Yes\nExpires: Never", text)

    def test_warning_comes_two_weeks_before(self):
        end = int(self.NOW.timestamp())
        self.assertEqual(self.check({"data": {"type": "PAGE", "is_valid": True, "expires_at": end + 40 * 86400}})[0], 0)
        self.assertEqual(self.check({"data": {"type": "PAGE", "is_valid": True, "expires_at": end + 10 * 86400}})[0], 1)

    def test_no_answer_never_stops_the_post(self):
        self.assertEqual(self.check(robot.requests.ConnectionError("https://x?access_token=SECRET")), (0, ""))
        self.assertEqual(self.check({"error": {"message": "no"}}), (0, ""))
        self.assertEqual(self.check({"error": {"message": "no"}}, published=1)[0], 1)


class Share(unittest.TestCase):
    NOW = datetime(2027, 1, 3, 15, tzinfo=timezone.utc)
    ENV = {"FB_PAGE_ID": "1", "FB_PAGE_TOKEN": "t", "POSTING": "on"}

    def run_once(self, listed, files, now=None, env=None):
        def get(url, timeout=0):
            r = mock.Mock(status_code=200)
            r.json.return_value = listed
            if url.endswith(".mp4"):
                ok = url.rsplit("/", 1)[1][:-4] in files
                r.status_code, r.content = (200, b"0000ftyp" + b"x" * 300_000) if ok else (404, b"Not Found")
            return r
        with mock.patch.dict(os.environ, env or self.ENV), mock.patch.object(share.requests, "get", get), mock.patch.object(share.reel, "publish", return_value="R1") as p:
            self.assertEqual(share.post(now or self.NOW), 0)
        return p

    def test_share(self):
        v = lambda n, day, **k: {"time": f"2027-01-{day:02}T14:30:00+00:00", "title": n, "video": f"https://youtu.be/{n}", "privacy": "public", "text": f"Text {n}", "seconds": 50, **k}
        listed = [v("old", 1), v("mine", 2, privacy="private"), v("long", 2, seconds=95), v("nofile", 2), v("new", 2)]
        with tempfile.TemporaryDirectory() as d, mock.patch.object(robot, "ROOT", Path(d)):
            self.run_once(listed, {"old", "new"}, env={**self.ENV, "POSTING": ""}).assert_not_called()
            self.assertEqual(self.run_once(listed, {"old", "new"}).call_args.args[3], "Text new")
            self.run_once(listed, {"old", "new"}, self.NOW + timedelta(hours=3)).assert_not_called()          # never twice
            self.assertEqual(self.run_once(listed, {"old", "new"}, self.NOW + timedelta(days=4)).call_args.args[3], "Text old")
            self.run_once(listed, {"old", "new"}, self.NOW + timedelta(days=7)).assert_not_called()           # nothing new: silence


class TwoADay(unittest.TestCase):
    def test_hourly_looks_give_exactly_two_posts_a_day(self):
        for late in (0, 2, 5):                         # GitHub starts the robot this many hours late
            times, now = [], datetime(2027, 1, 1, 0, 23, tzinfo=timezone.utc)
            for h in range(24 * 10):
                if late and h % 24 < late:
                    continue
                t = now + timedelta(hours=h)
                if not times or not (t - times[-1] < robot.GAPS[2] or times[-1] >= robot.slot(t, 2)):
                    times.append(t)
            self.assertIn(len(times), (19, 20, 21), late)
            self.assertLessEqual(max(b - a for a, b in zip(times, times[1:])), timedelta(hours=18))

    def test_one_a_day(self):
        n = datetime(2027, 1, 2, 11, 0, tzinfo=timezone.utc)
        self.assertEqual(robot.slot(n, 1), datetime(2027, 1, 1, 12, tzinfo=timezone.utc))
        self.assertEqual(robot.slot(n, 2), datetime(2027, 1, 2, 1, tzinfo=timezone.utc))


class ShortCaptions(unittest.TestCase):
    def test_every_story_is_short_and_credits_the_photo(self):
        credit = {"title": "File:A.jpg", "by": "Ana Maria Lopez", "license": "CC BY-SA 4.0", "page": "https://commons.wikimedia.org/wiki/File:A.jpg", "id": 123456789}
        for s in robot.load("stories.json", []):
            c = robot.caption(s, credit)
            self.assertLess(len(c), 520, s["id"])
            self.assertIn("📷 Ana Maria Lopez, CC BY-SA 4.0 (edited) https://commons.wikimedia.org/?curid=123456789", c)
            self.assertIn("Source: ", c)
            self.assertEqual(c.count("http"), 1)

    def test_short_link_or_the_long_one(self):
        old = {"title": "File:A.jpg", "by": "Ana", "license": "CC0", "page": "https://long"}
        with mock.patch.object(robot, "commons", return_value={"query": {"pages": {"7": {"pageid": 7}}}}):
            self.assertIn("curid=7", robot.photo_line(WITH_ID(old)))
        with mock.patch.object(robot, "commons", side_effect=robot.Busy("x")):
            self.assertIn("https://long", robot.photo_line(WITH_ID(old)))


class Buildings(unittest.TestCase):
    FACTS = "The temple was built in the 12th century from sandstone. Hindu pilgrims pray to Vishnu. Its five towers rise 65 metres. The mosque has 82 domes. It is holy."

    def test_only_the_building(self):
        for good in ("Five towers rise above this temple", "Its towers rise 65 metres", "This mosque wears 82 domes"):
            self.assertTrue(auto.honest(good, self.FACTS, True), good)
        for bad in ("Hindu pilgrims come here", "People pray in this temple", "A holy place", "Built for Vishnu", "The mosque was a church, then converted", "Monks live here", "Five gods look down"):
            self.assertFalse(auto.honest(bad, self.FACTS + " " + bad, True), bad)
        self.assertFalse(auto.honest("This temple has five towers", self.FACTS), "for other places these words stay out")

    def test_the_mix_over_two_years(self):
        lands = robot.load("countries.json", {})
        name = {c["name"]: c for c in lands.values()}
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for f in ("seeds.json", "countries.json"):
                (root / f).write_text((robot.ROOT / f).read_text(encoding="utf-8"), encoding="utf-8")
            (root / "rejected.json").write_text(json.dumps({"auto-angkor-wat": "not for this page (temple)", "auto-uluru": "no free photo"}))
            done, where = [], {}
            with mock.patch.object(robot, "ROOT", root):
                first = {x["id"] for x in auto.order(datetime(2027, 1, 1, tzinfo=timezone.utc), random.Random(1))}
                self.assertTrue("angkor-wat" in first and "uluru" not in first)       # refused under the old rule: welcome now
                for n in range(700):
                    x = auto.order(datetime(2027, 1, 1, tzinfo=timezone.utc), random.Random(n))[0]
                    done.append({"id": f"auto-{x['id']}", "country": lands[x["iso"]]["name"], "kind": x["kind"], "number": x["name"]})
                    where[x["id"]] = x
                    (root / "auto.json").write_text(json.dumps(done))
        faith = [n for n, s in enumerate(done) if s["kind"] in auto.FAITH]
        self.assertTrue(all(b - a >= 12 for a, b in zip(faith, faith[1:])))
        self.assertTrue(all(done[a]["kind"] != done[b]["kind"] for a, b in zip(faith, faith[1:])))
        rich = sum(bool(name[s["country"]].get("rich")) for s in done)

        self.assertLess(rich, 700 * .21)
        self.assertEqual(len({s["id"] for s in done}), 700)
        self.assertGreater(rich, 700 * .12)
        self.assertTrue("uluru" not in where)

if __name__ == "__main__":
    unittest.main()
