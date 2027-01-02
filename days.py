"""Special days: a ready card from days/ takes the place of one normal post.

    python days.py        the next special days, and the festivals that need a new date

days.json: "date" comes back every year by itself. "dates" is for festivals that move: add the new date every year.
To change a card, upload another picture with the same name to days/ (1080 x 1350).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import robot

NEPAL = timedelta(hours=5, minutes=45)


def today_in_nepal(now: datetime) -> date:
    return (now.astimezone(timezone.utc) + NEPAL).date()


def on(x: dict, d: date) -> bool:
    return x.get("date") == f"{d:%m-%d}" or d.isoformat() in x.get("dates", [])


def card(x: dict):
    return robot.ROOT / "days" / f"{x['id']}.jpg"


def today(posted: dict, now: datetime) -> dict | None:
    """One special day at most. A festival comes before a world day."""
    d = today_in_nepal(now)
    if any(i.startswith("day-") and i.endswith(f"-{d:%Y%m%d}") for i in posted):
        return None
    found = [x for x in robot.load("days.json", []) if on(x, d) and not x.get("skip") and card(x).exists()]
    return min(found, key=lambda x: "dates" not in x, default=None)


def story(posted: dict, now: datetime):
    """What robot.py needs: the words, the picture and the photo credit."""
    x = today(posted, now)
    if not x:
        return None
    credit, source = {}, ""
    if x.get("photo_of"):
        credit = robot.load("photos.json", {}).get(x["photo_of"], {})
        s = next((s for s in robot.load("stories.json", []) if s["id"] == x["photo_of"]), {})
        source = s.get("source", "").split(",")[0] if x.get("show_source") else ""
    words = "\n\n".join([x["text"], f"{x['tags']} #TheBetterNepal"] + ([f"Source: {source}"] if source else []))
    return {"id": f"day-{x['id']}-{today_in_nepal(now):%Y%m%d}", "words": words, "country": x["name"], "headline": x["text"].split("\n")[0], "number": "", "number_label": ""}, card(x).read_bytes(), credit


def need_dates(now: datetime, ahead: int = 45) -> list[str]:
    """Festivals that should come within the next weeks but have no new date yet."""
    d, out = today_in_nepal(now), []
    for x in robot.load("days.json", []):
        if x.get("dates") and not x.get("skip"):
            last = date.fromisoformat(max(x["dates"]))
            if last < d and last + timedelta(days=354 - ahead) <= d:
                out.append(x["name"])
    return out


if __name__ == "__main__":
    t = datetime.now(timezone.utc)
    for n in range(120):
        for x in robot.load("days.json", []):
            if on(x, today_in_nepal(t) + timedelta(days=n)):
                print(today_in_nepal(t) + timedelta(days=n), x["name"], "" if card(x).exists() else "(no card!)")
    print("Festivals that need a date:", need_dates(t) or "none")
