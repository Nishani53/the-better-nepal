"""Shares the long video of 21st Century Stats on The Better Nepal, as a normal wide video, two days after it is on YouTube.

    python share_long.py post       share the next one, if it is two days old (only if POSTING is on)
    python share_long.py now        the same, without waiting two days
    python share_long.py status     what would be shared?
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

import robot
import share

LIST = f"https://raw.githubusercontent.com/{share.REPO}/main/long.json"
COVER = share.FILE.replace(".mp4", ".jpg")
DONE = "shared-long.json"


def words(v: dict) -> str:
    return (f"🌏 {v['title']}\n\nBeautiful places, and a true story told with real numbers: income, health and more.\n\n"
            "Which country should we visit next? Tell us 👇\n\nWith love from Nepal 🇳🇵\n#TheBetterNepal #World #Data\n\n"
            f"▶️ Sources and photo credits: {v['video']}\nThe voice is made by a computer.")


def videos(done: dict, now: datetime, wait: bool = True) -> list[dict]:
    """Long videos of the last three weeks that are not on the page yet, oldest first."""
    r = requests.get(LIST, timeout=60)
    r.raise_for_status()
    out = [{**v, "vid": v["video"].rsplit("/", 1)[-1]} for v in r.json()]
    age = lambda v: now - datetime.fromisoformat(v["time"])
    return [v for v in out if v["vid"] not in done and age(v) < timedelta(days=21) and (not wait or age(v) >= timedelta(hours=44))]


class Refused(RuntimeError):
    """Facebook said no, so nothing is on the page."""


def call(url: str, what: str, **k) -> dict:
    r = requests.post(url, **k)
    try:
        d = r.json()
    except ValueError:
        d = {}
    if r.status_code != 200 or d.get("error"):
        kind = RuntimeError if r.status_code >= 500 else Refused
        raise kind(f"Facebook said {r.status_code} at {what}: {(d.get('error') or {}).get('message', 'no reason given')}")
    return d


def send(page: str, token: str, mp4: Path) -> tuple[str, str]:
    """The file goes up in pieces, as Facebook asks for them. Nothing is on the page yet."""
    url, size = f"{robot.GRAPH}/{page}/videos", mp4.stat().st_size
    d = call(url, "start", timeout=60, data={"upload_phase": "start", "file_size": str(size), "access_token": token})
    vid, session, a, b = str(d["video_id"]), str(d["upload_session_id"]), int(d["start_offset"]), int(d["end_offset"])
    with mp4.open("rb") as f:
        while a < b:
            f.seek(a)
            piece = f.read(b - a)
            for n in range(4):
                try:
                    d = call(url, "upload", timeout=300, data={"upload_phase": "transfer", "upload_session_id": session, "start_offset": str(a), "access_token": token},
                             files={"video_file_chunk": ("piece.mp4", piece, "application/octet-stream")})
                    break
                except (requests.RequestException, RuntimeError) as e:
                    if n == 3 or isinstance(e, Refused):
                        raise
                    time.sleep(15 * (n + 1))
            a, b = int(d["start_offset"]), int(d["end_offset"])
    return vid, session


def cover(token: str, vid: str, picture: Path):
    """The cover picture is a nice extra: the video stays, even if this fails."""
    try:
        r = requests.post(f"{robot.GRAPH}/{vid}/thumbnails", timeout=120, data={"is_preferred": "true", "access_token": token}, files={"source": ("cover.jpg", picture.read_bytes(), "image/jpeg")})
        print("Cover picture:", "set" if r.status_code == 200 else f"not set ({r.status_code})")
    except requests.RequestException as e:
        print("Cover picture:", type(e).__name__)


def ready(token: str, vid: str):
    for _ in range(40):
        time.sleep(15)
        try:
            st = (requests.get(f"{robot.GRAPH}/{vid}", params={"fields": "status", "access_token": token}, timeout=60).json().get("status") or {}).get("video_status")
        except (requests.RequestException, ValueError):
            continue
        if st == "error":
            raise RuntimeError("Facebook could not process the video")
        if st == "ready":
            return


def get(url: str, to: Path, head: bytes, at: int) -> bool:
    r = requests.get(url, timeout=600)
    if r.status_code != 200 or r.content[at:at + len(head)] != head:
        return False
    to.write_bytes(r.content)
    return True


def post(wait: bool = True, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    done = robot.load(DONE, {})
    page, token = os.environ.get("FB_PAGE_ID", "").strip(), os.environ.get("FB_PAGE_TOKEN", "").strip()
    if os.environ.get("POSTING", "").strip().lower() != "on" or not (page and token):
        print("Posting is off.")
        return 0
    for v in videos(done, now, wait):
        with tempfile.TemporaryDirectory() as d:
            mp4, jpg = Path(d) / "video.mp4", Path(d) / "cover.jpg"
            if not get(share.FILE.format(v["vid"]), mp4, b"ftyp", 4):
                print(f"No file yet for {v['title']}: it must be public on YouTube first")
                continue
            vid, session = send(page, token, mp4)
            done[v["vid"]] = {"time": now.isoformat(timespec="seconds"), "title": v["title"], "facebook": vid}
            robot.save(DONE, done)                       # written down before it goes live: never the same video twice
            try:
                call(f"{robot.GRAPH}/{page}/videos", "publish", timeout=180, data={"upload_phase": "finish", "upload_session_id": session, "title": v["title"], "description": words(v), "access_token": token})
            except Refused:
                del done[v["vid"]]
                robot.save(DONE, done)
                raise
            print(f"Shared: {v['title']} https://www.facebook.com/{vid}")
            if get(COVER.format(v["vid"]), jpg, b"\xff\xd8", 0):
                cover(token, vid, jpg)
            ready(token, vid)
            return 0
    print("No long video to share today.")
    return 0


if __name__ == "__main__":
    a = (sys.argv[1:] or [""])[0]
    if a in ("post", "now"):
        sys.exit(post(wait=a == "post"))
    print([v["title"] for v in videos(robot.load(DONE, {}), datetime.now(timezone.utc))])
