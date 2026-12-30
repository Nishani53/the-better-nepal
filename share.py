"""Shares the newest public video of 21st Century Stats as a reel on The Better Nepal, one day after it is on YouTube.

    python share.py post       share the next one (only if POSTING is on)
    python share.py status     what would be shared?
"""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

import reel
import robot

REPO = "Nishani53/21st-century-stats"
LIST = f"https://raw.githubusercontent.com/{REPO}/main/posted.json"
FILE = f"https://github.com/{REPO}/releases/download/videos/{{}}.mp4"


def videos(done: dict, now: datetime) -> list[dict]:
    """Public videos of the last ten days that are not on the page yet, newest first."""
    r = requests.get(LIST, timeout=60)
    r.raise_for_status()
    out = []
    for v in reversed(r.json()):
        vid = v["video"].rsplit("/", 1)[-1]
        if v.get("privacy") == "public" and v.get("text") and vid not in done and now - datetime.fromisoformat(v["time"]) < timedelta(days=10) and v.get("seconds", 0) <= 88:
            out.append({**v, "vid": vid})             # a reel may be 90 seconds long at most
    return out


def download(vid: str, to: Path) -> bool:
    r = requests.get(FILE.format(vid), timeout=300)
    if r.status_code != 200 or len(r.content) < 200_000 or r.content[4:8] != b"ftyp":
        return False
    to.write_bytes(r.content)
    return True


def post(now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    done = robot.load("shared.json", {})
    page, token = os.environ.get("FB_PAGE_ID", "").strip(), os.environ.get("FB_PAGE_TOKEN", "").strip()
    if os.environ.get("POSTING", "").strip().lower() != "on" or not (page and token):
        print("Posting is off.")
        return 0
    if any(now - datetime.fromisoformat(d["time"]) < timedelta(hours=60) for d in done.values()):
        print("This one is already up. Nothing to do.")
        return 0
    for v in videos(done, now):
        with tempfile.TemporaryDirectory() as d:
            mp4 = Path(d) / "video.mp4"
            if not download(v["vid"], mp4):
                print(f"No file for {v['title']}: skipped")
                continue
            got = reel.publish(page, token, mp4, v["text"])
            done[v["vid"]] = {"time": now.isoformat(timespec="seconds"), "title": v["title"], "reel": got}
            robot.save("shared.json", done)
            print(f"Shared: {v['title']} ({got})")
            return 0
    print("No new video today.")
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["post"]:
        sys.exit(post())
    print([v["title"] for v in videos(robot.load("shared.json", {}), datetime.now(timezone.utc))])
