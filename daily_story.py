"""One 24-hour Story a day: a photo or reel from about a week ago, for people who missed it.

    python daily_story.py preview [photo|reel]   make story-preview.jpg or .mp4 (nothing is posted)
    python daily_story.py post                   the daily run: needs STORIES = on
    python daily_story.py now                    post one now, as a test, even while STORIES is off

It picks the post people liked most among those 7 to 14 days old. Nothing is used twice. It tries once a day: if Facebook
says no, it waits until tomorrow. posted-stories.json remembers everything.
"""
from __future__ import annotations

import io
import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

import robot

W, H = 1080, 1920
DONE = "posted-stories.json"
OLD, TOO_OLD = timedelta(days=7), timedelta(days=14)
REEL_EVERY = timedelta(days=3)          # about two reels a week, photos on the other days
LONGEST = 60                            # seconds: Facebook's limit for a video Story
HELLO = ["Did you miss this one?", "Worth seeing again", "One more look", "From last week"]


class Refused(RuntimeError):
    """Facebook said no."""
    def __init__(self, text: str, code: int = 0):
        super().__init__(text)
        self.code = code


def answer(r: requests.Response, what: str) -> dict:
    try:
        d = r.json()
    except ValueError:
        d = {}
    e = d.get("error") or {}
    if r.status_code != 200 or e or d.get("success") is False:
        raise Refused(f"Facebook said {r.status_code} at {what}: {e.get('message', 'no reason given')}", int(e.get("code") or 0))
    return d


def ask(node: str, fields: str, token: str) -> dict:
    return answer(requests.get(f"{robot.GRAPH}/{node}", params={"fields": fields, "access_token": token}, timeout=60), "reading a post")


# ---------- choosing ----------

def when(x: dict) -> datetime:
    return datetime.fromisoformat(x["time"])


def waiting(done: dict, now: datetime, any_age: bool = False) -> list[dict]:
    """Posts of the right age that were not a Story yet, oldest first."""
    out = []
    for kind, file, key in (("photo", "posted.json", "post"), ("reel", "posted-reels.json", "video")):
        for i, x in robot.load(file, {}).items():
            age = now - when(x)
            if x.get(key) and not i.startswith("day-") and f"{kind}:{x[key]}" not in done and (any_age or OLD <= age < TOO_OLD):
                out.append({"kind": kind, "id": i, "fb": str(x[key]), "time": x["time"], "reel": x.get("reel")})
    return sorted(out, key=lambda x: x["time"])


def liked(x: dict, token: str) -> int | None:
    """Likes, comments and shares together. None: the post is gone from the page, so it must not come back as a Story."""
    edges = "comments.limit(0).summary(true)," + ("reactions.limit(0).summary(true),shares" if x["kind"] == "photo" else "likes.limit(0).summary(true)")
    try:
        d = ask(x["fb"], edges, token)
    except Refused as e:
        if e.code == 190:                       # the token stopped working: say so
            raise
        return None if e.code == 100 else 0     # 100: no such post. Anything else: we only miss the numbers
    except requests.RequestException:
        return 0
    n = sum(((d.get(k) or {}).get("summary") or {}).get("total_count", 0) for k in ("reactions", "likes", "comments"))
    return n + (d.get("shares") or {}).get("count", 0)


def line_up(todo: list[dict], done: dict, token: str, now: datetime) -> list[dict]:
    """Best first. A reel comes first if there was none for three days; otherwise a photo."""
    for x in todo:
        x["likes"] = liked(x, token) if token else 0
    todo = [x for x in todo if x["likes"] is not None]
    last = max((when(d) for k, d in done.items() if k.startswith("reel:")), default=None)
    first = "reel" if last is None or now - last >= REEL_EVERY else "photo"
    return sorted(todo, key=lambda x: (x["kind"] != first, -x["likes"], x["time"]))


# ---------- making ----------

def picture(card: Image.Image, hello: str) -> Image.Image:
    """The whole card on a tall, soft background of its own colours. Words stay clear of Facebook's buttons."""
    card = card.convert("RGB")
    back = ImageOps.fit(card.crop((0, int(card.height * .1), card.width, int(card.height * .6))), (W // 8, H // 8), Image.LANCZOS)
    back = back.filter(ImageFilter.GaussianBlur(12)).resize((W, H), Image.BICUBIC)
    im = ImageEnhance.Brightness(ImageEnhance.Color(back).enhance(1.25)).enhance(.5).convert("RGBA")
    w, h = 896, round(896 * card.height / card.width)
    x, y = (W - w) // 2, 372
    dark = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(dark).rounded_rectangle((x, y + 16, x + w, y + h + 16), 36, fill=(0, 0, 0, 150))
    im.alpha_composite(dark.filter(ImageFilter.GaussianBlur(26)))
    mask = Image.new("L", (w * 2, h * 2), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * 2 - 1, h * 2 - 1), 68, fill=255)
    im.paste(card.resize((w, h), Image.LANCZOS), (x, y), mask.resize((w, h), Image.LANCZOS))
    im = im.convert("RGB")
    d = ImageDraw.Draw(im)
    robot.shadow_text(im, (W // 2, 326), hello, robot.fit(d, hello, "baloo-2-700", 84, w), "white", "ms")
    robot.shadow_text(im, (W // 2, y + h + 74), "Full story on our Page", robot.font("baloo-2-700", 50), "white", "ms")
    return im


def photo_file(x: dict, token: str, now: datetime) -> bytes:
    own = robot.ROOT / "cards" / f"{x['id']}.jpg"
    if own.exists():
        card = Image.open(own)
    else:                                       # cards of automatic places live only on Facebook
        media = ask(x["fb"], "attachments{target{id}},full_picture", token)
        src, target = media.get("full_picture"), next((((a.get("target") or {}).get("id")) for a in (media.get("attachments") or {}).get("data", [])), None)
        if target:
            try:
                src = max(ask(target, "images", token)["images"], key=lambda i: i["width"])["source"]
            except (Refused, KeyError, ValueError):
                pass
        if not src:
            raise ValueError("no picture found")
        r = requests.get(src, timeout=120)
        r.raise_for_status()
        card = Image.open(io.BytesIO(r.content))
    b = io.BytesIO()
    picture(card, HELLO[now.toordinal() % len(HELLO)]).save(b, "JPEG", quality=93)
    return b.getvalue()


def reel_file(x: dict, token: str) -> bytes:
    """The film from Facebook. If Facebook does not hand it over, the robot makes the same one again."""
    if token:
        try:
            d = ask(x["fb"], "source,length", token)
            if float(d.get("length") or 0) > LONGEST:
                raise ValueError("longer than a Story may be")
            r = requests.get(d["source"], timeout=300) if d.get("source") else None
            if r is not None and r.status_code == 200 and r.content[4:8] == b"ftyp":
                return r.content
        except (Refused, requests.RequestException):
            pass
    import reel
    plan = x.get("reel") or next((r for r in robot.load("reels.json", []) if r["id"] == x["id"]), None)
    if not plan:
        raise ValueError("no film found")
    with tempfile.TemporaryDirectory() as t:
        mp4 = Path(t) / "story.mp4"
        if reel.make(plan, mp4) > LONGEST:
            raise ValueError("longer than a Story may be")
        return mp4.read_bytes()


def make(x: dict, token: str, now: datetime) -> bytes:
    return photo_file(x, token, now) if x["kind"] == "photo" else reel_file(x, token)


# ---------- posting ----------

def publish(kind: str, data: bytes, page: str, token: str) -> str:
    key = {"access_token": token}
    if kind == "photo":
        up = answer(requests.post(f"{robot.GRAPH}/{page}/photos", data={"published": "false", **key}, files={"source": ("story.jpg", data, "image/jpeg")}, timeout=120), "upload")
        d = answer(requests.post(f"{robot.GRAPH}/{page}/photo_stories", data={"photo_id": up["id"], **key}, timeout=120), "the Story")
        return str(d.get("post_id") or up["id"])
    d = answer(requests.post(f"{robot.GRAPH}/{page}/video_stories", data={"upload_phase": "start", **key}, timeout=60), "start")
    vid = str(d["video_id"])
    url = d.get("upload_url") or f"https://rupload.facebook.com/video-upload/{robot.GRAPH.rsplit('/', 1)[1]}/{vid}"
    answer(requests.post(url, headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(len(data)), "Content-Type": "application/octet-stream"}, data=data, timeout=300), "upload")
    d = answer(requests.post(f"{robot.GRAPH}/{page}/video_stories", data={"upload_phase": "finish", "video_id": vid, **key}, timeout=120), "the Story")
    return str(d.get("post_id") or vid)


def prepared(queue: list[dict], token: str, now: datetime):
    """The first one that can be made. A missing picture is no reason to lose the day."""
    for x in queue:
        try:
            return x, make(x, token, now)
        except Exception as e:  # noqa: BLE001
            print(f"Skipped {x['id']}: {str(e).replace(token, '***') if token else e}")
    return None


def post(now: datetime | None = None, test: bool = False) -> int:
    now = now or datetime.now(timezone.utc)
    on = lambda name: os.environ.get(name, "").strip().lower() == "on"      # noqa: E731
    page, token = os.environ.get("FB_PAGE_ID", "").strip(), os.environ.get("FB_PAGE_TOKEN", "").strip()
    if not on("POSTING") or not (page and token) or not (test or on("STORIES")):
        print("Stories are off.")
        return 0
    done = robot.load(DONE, {})
    last = max(map(when, done.values()), default=None)
    if last and not test and (last.date() == now.date() or now - last < timedelta(hours=16)):
        print("Today's Story was already tried. Nothing to do.")
        return 0
    try:
        queue = line_up(waiting(done, now, any_age=test), done, token, now)
    except Refused as e:
        print(f"::error::{e}")
        return 1
    got = prepared(queue, token, now)
    if not got:
        print("Nothing suitable today.")
        return 0
    x, data = got
    note = done[f"{x['kind']}:{x['fb']}"] = {"time": now.isoformat(timespec="seconds"), "id": x["id"], "story": "trying"}
    robot.save(DONE, done)                      # written first: never the same Story twice, and one try a day
    try:
        note["story"] = publish(x["kind"], data, page, token)
    except Exception as e:  # noqa: BLE001
        note["story"] = "refused"
        print("::error::" + str(e).replace(token, "***"))
        return 1
    finally:
        robot.save(DONE, done)
    print(f"Story is up: {x['id']} ({x['kind']}, {x['likes']} likes, comments and shares).")
    return 0


def preview(kind: str = "", now: datetime | None = None) -> int:
    now, token, done = now or datetime.now(timezone.utc), os.environ.get("FB_PAGE_TOKEN", "").strip(), robot.load(DONE, {})
    todo = [x for x in waiting(done, now) or waiting(done, now, any_age=True) if kind in ("", x["kind"])]
    got = prepared(line_up(todo or [x for x in waiting(done, now, any_age=True) if x["kind"] == kind], done, token, now), token, now)
    if not got:
        print("::error::Nothing to show yet.")
        return 1
    name = "story-preview." + ("jpg" if got[0]["kind"] == "photo" else "mp4")
    (robot.ROOT / name).write_bytes(got[1])
    print(f"{name}: {got[0]['id']}")
    return 0


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what in ("post", "now"):
        sys.exit(post(test=what == "now"))
    if what == "preview":
        sys.exit(preview(sys.argv[2] if len(sys.argv) > 2 else ""))
    print([f"{x['kind']} {x['id']}" for x in waiting(robot.load(DONE, {}), datetime.now(timezone.utc))])
