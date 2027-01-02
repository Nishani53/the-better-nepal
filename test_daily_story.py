import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from PIL import Image

import daily_story as ds
import robot

NOW = datetime(2027, 1, 20, 6, 15, tzinfo=timezone.utc)
ON = {"POSTING": "on", "STORIES": "on", "FB_PAGE_ID": "1", "FB_PAGE_TOKEN": "secret-token"}


def ago(**k):
    return (NOW - timedelta(**k)).isoformat(timespec="seconds")


class Reply:
    def __init__(self, d, code=200, content=b""):
        self.d, self.status_code, self.content = d, code, content

    def json(self):
        return self.d

    def raise_for_status(self):
        pass


class Facebook:
    """A pretend Facebook: remembers what was sent."""
    def __init__(self, likes=None, no=""):
        self.likes, self.no, self.sent = likes or {}, no, []

    def get(self, url, params=None, **k):
        node = url.rsplit("/", 1)[-1]
        if self.likes.get(node) == "gone":
            return Reply({"error": {"code": 100, "message": "no such post"}}, 400)
        if node == "film":
            return Reply({}, content=b"\0\0\0\x18ftypmp42")
        if "source" in (params or {}).get("fields", ""):
            return Reply({"source": "https://x/film", "length": 28})
        return Reply({"comments": {"summary": {"total_count": self.likes.get(node, 0)}}})

    def post(self, url, data=None, **k):
        end = url.rsplit("/", 1)[-1]
        self.sent.append((end, data if isinstance(data, dict) else {}))
        if self.no == end:
            return Reply({"error": {"code": 200, "message": "no permission for secret-token"}}, 403)
        return Reply({"id": "77", "post_id": "99", "video_id": "55", "success": True})


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        (self.root / "cards").mkdir()
        (self.root / "fonts").symlink_to(robot.ROOT / "fonts")
        for p in (mock.patch.object(robot, "ROOT", self.root), mock.patch.dict(os.environ, ON)):
            p.start()
            self.addCleanup(p.stop)
        posts = {f"p{n}": {"time": ago(days=n, hours=1), "post": f"1_{n}"} for n in range(1, 20)}
        self.write("posted.json", posts)
        self.write("posted-reels.json", {"r3": {"time": ago(days=3), "video": "v3"}, "r8": {"time": ago(days=8), "video": "v8"}, "r10": {"time": ago(days=10), "video": "v10"}})
        for i in posts:
            Image.new("RGB", (1080, 1350), "#2a7").save(self.root / "cards" / f"{i}.jpg")

    def write(self, name, d):
        (self.root / name).write_text(json.dumps(d))

    def done(self):
        return robot.load(ds.DONE, {})

    def run_it(self, fb, now=NOW, **k):
        with mock.patch.object(ds.requests, "get", fb.get), mock.patch.object(ds.requests, "post", fb.post), mock.patch("builtins.print") as p:
            code = ds.post(now, **k)
        self.said = " ".join(str(c.args[0]) for c in p.call_args_list)
        return code


class Choosing(Base):
    def test_only_posts_one_to_two_weeks_old(self):
        self.assertEqual({x["id"] for x in ds.waiting({}, NOW)}, {f"p{n}" for n in range(7, 14)} | {"r8", "r10"})

    def test_the_most_liked_photo_wins(self):
        self.write(ds.DONE, {"reel:v8": {"time": ago(days=1), "id": "r8", "story": "1"}})
        self.assertEqual(self.run_it(Facebook({"1_9": 50, "1_12": 3, "1_3": 900})), 0)
        self.assertIn("photo:1_9", self.done())

    def test_a_deleted_post_never_comes_back(self):
        self.write(ds.DONE, {"reel:v8": {"time": ago(days=1), "id": "r8", "story": "1"}})
        self.run_it(Facebook({"1_9": "gone", "1_8": 1}))
        self.assertIn("photo:1_8", self.done())


class Posting(Base):
    def test_photo_steps(self):
        self.write("posted-reels.json", {})
        fb = Facebook()
        self.assertEqual(self.run_it(fb), 0)
        self.assertEqual([s[0] for s in fb.sent], ["photos", "photo_stories"])
        self.assertEqual(fb.sent[0][1]["published"], "false")
        self.assertEqual(fb.sent[1][1]["photo_id"], "77")

    def test_reel_steps(self):
        fb = Facebook({"v10": 9})
        self.assertEqual(self.run_it(fb), 0)
        self.assertEqual([s[1].get("upload_phase") for s in fb.sent if s[0] == "video_stories"], ["start", "finish"])
        self.assertIn("reel:v10", self.done())

    def test_off_means_off(self):
        for name in ("STORIES", "POSTING"):
            with mock.patch.dict(os.environ, {name: ""}):
                fb = Facebook()
                self.assertEqual(self.run_it(fb), 0)
                self.assertEqual(fb.sent, [])

    def test_a_test_works_while_stories_are_off(self):
        with mock.patch.dict(os.environ, {"STORIES": ""}):
            self.assertEqual(self.run_it(Facebook(), test=True), 0)
        self.assertEqual(len(self.done()), 1)

    def test_one_try_a_day_even_after_a_no(self):
        self.write("posted-reels.json", {})
        fb = Facebook(no="photo_stories")
        self.assertEqual(self.run_it(fb), 1)
        self.assertNotIn("secret-token", self.said)
        sent = len(fb.sent)
        self.assertEqual(self.run_it(fb, NOW + timedelta(hours=3)), 0)
        self.assertEqual(len(fb.sent), sent)
        self.assertEqual(self.run_it(Facebook(), NOW + timedelta(days=1)), 0)
        self.assertEqual([d["story"] for d in self.done().values()], ["refused", "99"])

    def test_a_month_of_runs(self):
        posts = {f"p{n}": {"time": (NOW - timedelta(days=14) + timedelta(hours=12 * n)).isoformat(), "post": f"1_{n}"} for n in range(90)}
        reels = {f"r{n}": {"time": (NOW - timedelta(days=14) + timedelta(hours=56 * n)).isoformat(), "video": f"v{n}"} for n in range(20)}
        self.write("posted.json", posts)
        self.write("posted-reels.json", reels)
        for i in posts:
            Image.new("RGB", (108, 135)).save(self.root / "cards" / f"{i}.jpg")
        with mock.patch.object(ds, "picture", lambda card, hello: card):
            for day in range(28):
                for late in (0, 3, 5):
                    self.assertEqual(self.run_it(Facebook(), NOW + timedelta(days=day, hours=late)), 0)
        kinds = [k.split(":")[0] for k in self.done()]
        self.assertEqual(len(kinds), 28)
        self.assertTrue(8 <= kinds.count("reel") <= 10, kinds.count("reel"))


class Picture(unittest.TestCase):
    def test_tall_and_whole(self):
        for hello in ds.HELLO:
            im = ds.picture(Image.new("RGB", (1080, 1350), "red"), hello)
            self.assertEqual(im.size, (1080, 1920))
        b = io.BytesIO()
        im.save(b, "JPEG", quality=93)
        self.assertLess(len(b.getvalue()), 10_000_000)
        self.assertEqual(im.getpixel((110, 900))[0] > 240, True)      # the card's edge is there: nothing cut off
        self.assertEqual(im.getpixel((969, 900))[0] > 240, True)


if __name__ == "__main__":
    unittest.main()
