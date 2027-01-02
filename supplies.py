"""Once a week: get new numbers, count what is left, and warn in time. A warning makes the run red, so GitHub sends an email."""
from __future__ import annotations

import os
import re
import sys
from datetime import date, datetime, timezone

import days
import facts
import robot


def warnings(now: datetime) -> list[str]:
    out, posted = [], robot.load("posted.json", {})
    left = len(facts.waiting(posted, now))
    hand = len([s for s in robot.load("stories.json", []) if s["id"] not in posted and not s.get("skip")])
    print(f"Data stories left: {left} (about {left * 2 // 30} months). New handmade stories left: {hand}.")
    if left < 20:
        out.append(f"Only {left} data stories are left.")
    if names := days.need_dates(now):
        out.append(f"Add the new date in days.json for: {', '.join(names)}.")
    p = robot.ROOT / "choices" / "token-check.txt"
    m = re.search(r"Data access until: (\d{4}-\d\d-\d\d)", p.read_text(encoding="utf-8")) if p.exists() else None
    if m and (n := (date.fromisoformat(m[1]) - now.date()).days) <= 21:
        out.append(f"Facebook data access {'ends in ' + str(n) + ' days' if n >= 0 else 'has ended'} ({m[1]}). Make a new token and save it as FB_PAGE_TOKEN.")
    return out


if __name__ == "__main__":
    t = datetime.now(timezone.utc)
    facts.refresh(t)
    if key := os.environ.get("FB_PAGE_TOKEN", "").strip():
        robot.token_days(key, t)              # writes choices/token-check.txt
    found = warnings(t)
    for w in found:
        print(f"::error::{w}")
    sys.exit(1 if found else 0)
