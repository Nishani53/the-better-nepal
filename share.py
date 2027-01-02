"""Shares the newest public video of 21st Century Stats as a reel on The Better Nepal, one day after it is on YouTube.

    python share.py post       share the next one (only if POSTING is on)
    python share.py status     what would be shared?
    python share.py check      does the key for the private repository work? (shares nothing)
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
API = f"https://api.github.com/repos/{REPO}"


def ask(url: str, kind: str, timeout: int = 60):
    """A question to GitHub with the read-only key STATS_KEY, so the repository can be private."""
    key = os.environ.get("STATS_KEY", "").strip()
    r = requests.get(url, timeout=timeout, headers={"Authorization": f"Bearer {key}", "Accept": kind})
    if r.status_code in (401, 403, 404):
        raise SystemExit(f"::error::GitHub did not accept the key STATS_KEY ({r.status_code}). Make a new one.")
    r.raise_for_status()
    return r


def table(url: str) -> list:
    """posted.json or long.json."""
    if os.environ.get("STATS_KEY", "").strip():
        return ask(f"{API}/contents/{url.rsplit('/', 1)[-1]}?ref=main", "application/vnd.github.raw+json").json()
    r = requests.get(url, timeout=60)
    r.raise_for_status()
    return r.json()


def file(url: str) -> bytes:
    """A video or a cover picture. Empty if it is not there."""
    if not os.environ.get("STATS_KEY", "").strip():
        r = requests.get(url, timeout=600)
        return r.content if r.status_code == 200 else b""
    box = ask(f"{API}/releases/tags/videos", "application/vnd.github+json").json()["id"]
    for page in range(1, 11):
        got = ask(f"{API}/releases/{box}/assets?per_page=100&page={page}", "application/vnd.github+json").json()
        for a in got:
            if a["name"] == url.rsplit("/", 1)[-1]:
                return ask(a["url"], "application/octet-stream", 600).content
        if len(got) < 100:
            break
    return b""


def check() -> int:
    if not os.environ.get("STATS_KEY", "").strip():
        raise SystemExit("::error::The secret STATS_KEY is missing.")
    short, long = table(LIST), table(LIST.replace("posted.json", "long.json"))
    names = [v["video"].rsplit("/", 1)[-1] for v in short + long]
    size = next((len(b) for b in (file(FILE.format(n)) for n in reversed(names)) if b), 0)
    if not size:
        raise SystemExit("::error::The lists work, but no video could be downloaded.")
    print(f"THE KEY WORKS: {len(short)} short and {len(long)} long videos in the lists, and a video of {size // 1_000_000} MB came down. Nothing was shared.")
    return 0


def videos(done: dict, now: datetime) -> list[dict]:
    """Public videos of the last ten days that are not on the page yet, newest first."""
    out = []
    for v in reversed(table(LIST)):
        vid = v["video"].rsplit("/", 1)[-1]
        if v.get("privacy") == "public" and v.get("text") and vid not in done and now - datetime.fromisoformat(v["time"]) < timedelta(days=10) and v.get("seconds", 0) <= 88:
            out.append({**v, "vid": vid})             # a reel may be 90 seconds long at most
    return out


def download(vid: str, to: Path) -> bool:
    got = file(FILE.format(vid))
    if len(got) < 200_000 or got[4:8] != b"ftyp":
        return False
    to.write_bytes(got)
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
            got = reel.publish(page, token, mp4, v["text"].replace("With love from Nepal 🇳🇵\n", ""))
            done[v["vid"]] = {"time": now.isoformat(timespec="seconds"), "title": v["title"], "reel": got}
            robot.save("shared.json", done)
            print(f"Shared: {v['title']} ({got})")
            return 0
    print("No new video today.")
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["post"]:
        sys.exit(post())
    if sys.argv[1:2] == ["check"]:
        sys.exit(check())
    print([v["title"] for v in videos(robot.load("shared.json", {}), datetime.now(timezone.utc))])
