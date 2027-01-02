"""The Better Nepal: good stories from the world, twice a day, on Facebook.

    python robot.py prepare     find free photos on Wikimedia Commons and draw the cards (nothing is posted)
    python robot.py post        post the next ready story
    python robot.py status      say how many stories are left

A story is posted once, only when its card exists. Good news comes only from stories.json, where every story was checked by hand
and has a source. Every second post is a new place, found by auto.py.
"""
from __future__ import annotations

import html
import io
import json
import os
import random
import re
import sys
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parent
GRAPH = "https://graph.facebook.com/" + os.environ.get("FB_GRAPH_VERSION", "v26.0")
COMMONS = "https://commons.wikimedia.org/w/api.php"
UA = {"User-Agent": "TheBetterNepalBot/1.1 (https://github.com/Nishani53/the-better-nepal; nk@nareshkhanal.com.np) python-requests/2"}
GAPS = {1: timedelta(hours=19), 2: timedelta(hours=6)}      # shortest time between posts, for one or two a day
W, H = 1080, 1350
BLUE = "#14306b"
FREE = re.compile(r"^(cc0|public domain|pd\b|cc by(-sa)? [1-4]\.\d)", re.I)


def load(name: str, default):
    p = ROOT / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def save(name: str, data) -> None:
    (ROOT / name).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def font(name: str, size: int):
    return ImageFont.truetype(str(ROOT / "fonts" / f"{name}.ttf"), size)


# ---------- polite requests ----------

LAST = [0.0]
START = time.monotonic()
MINUTES = float(os.environ.get("MINUTES", "12"))      # then stop, keep what is done, and go on next time
PACE = 1.3            # seconds between two requests to Wikimedia: slow and steady is what it asks of robots


class Busy(RuntimeError):
    pass


def wiki_get(url: str, params: dict | None = None, timeout: int = 90) -> requests.Response:
    """One request at a time. When Wikimedia says "slow down", wait as long as it asks, then try again."""
    for n in range(7):
        time.sleep(max(0, LAST[0] + PACE - time.monotonic()))
        try:
            r = requests.get(url, params=params, headers=UA, timeout=timeout)
        except requests.RequestException:
            if n >= 3:
                raise
            time.sleep(10)
            continue
        finally:
            LAST[0] = time.monotonic()
        if r.status_code not in (429, 502, 503, 504):
            r.raise_for_status()
            return r
        try:
            wait = float(r.headers.get("Retry-After", ""))
        except (TypeError, ValueError):
            wait = 15 * (n + 1)
        print(f"  Wikimedia says {r.status_code}: waiting {min(max(wait, 5), 300):.0f} seconds")
        if time.monotonic() - START + wait > MINUTES * 60:
            break
        time.sleep(min(max(wait, 5), 300) + 1)
    raise Busy("Wikimedia is busy: the rest waits for the next run")


# ---------- photos ----------

def plain(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


PRIZED = " incategory:Featured_pictures_on_Wikimedia_Commons|Quality_images|Valued_images"


def candidates(query: str, want: int = 6, must: str = "", articles=()) -> list[dict]:
    """Free photos for a search. Those that Wikimedia's photographers voted for come first.
    If too few are found, the search is made wider, one word at a time.
    `must`: words of which one has to be in the file name (a search for markhor also finds farm goats)."""
    out, words = from_articles(articles, must) if articles else [], query.split()
    while True:
        for extra in (PRIZED, ""):
            if len(out) < want and not NO_SEARCH:
                have = {c["title"] for c in out}
                try:
                    out += [c for c in search(" ".join(words) + extra, 24 if must else want) if c["title"] not in have and re.search(must, c["title"], re.I)][:want - len(out)]
                except Busy:
                    if not NO_SEARCH:
                        raise
        if len(out) >= 4 or len(words) <= 2 or NO_SEARCH:
            return out
        words.pop()


INFO = {"action": "query", "format": "json", "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 500}


def person(s: str) -> str:
    s = re.sub(r"\(.*|https?://\S+|www\.\S+|\bat (German|English) Wikipedia.*|\bfrom [A-Z].*", "", s).strip(" ,;/")
    return s[:48] or "see the link"


def accept(p: dict) -> dict | None:
    """Only licences that allow reuse on a page like this one, and only big, normal photos."""
    i = (p.get("imageinfo") or [{}])[0]
    m = {k: plain(str(v.get("value", ""))) for k, v in (i.get("extmetadata") or {}).items()}
    lic = m.get("LicenseShortName", "")
    w, h = i.get("width", 0), i.get("height", 0)
    if i.get("mime") != "image/jpeg" or w < 1500 or h < 1000 or not .62 < w / h < 2.4 or not FREE.match(lic):
        return None
    if re.search(r"\b(map|logo|flag|diagram|stamp|satellite|landsat|sentinel|locator|banknote|iss0\d+)\b", p["title"], re.I):
        return None
    return {"title": p["title"], "image": i.get("thumburl") or i["url"], "page": i.get("descriptionurl", ""), "id": p.get("pageid"),
            "by": person(m.get("Artist") or m.get("Credit") or ""), "license": lic}


NO_SEARCH: list = []


def commons(params: dict) -> dict:
    """Ask Commons. An answer that is only an error message counts as "try again"."""
    for n in range(4):
        d = wiki_get(COMMONS, params).json()
        if "error" not in d:
            return d
        print(f"  Commons: {d['error'].get('code')}")
        if "search" in str(d["error"].get("code")) and n >= 2:
            NO_SEARCH.append(1)            # the search is overloaded: work without it for the rest of this run
            break
        time.sleep(10 * (n + 1))
    raise Busy("Wikimedia Commons does not answer: the rest waits for the next run")


def details(titles: list[str]) -> list[dict]:
    """Usable photos among these, in the same order."""
    found = {}
    for k in range(0, len(titles), 8):
        d = commons({**INFO, "titles": "|".join(titles[k:k + 8])})
        for p in (d.get("query") or {}).get("pages", {}).values():
            if c := accept(p):
                found[p["title"]] = c
    return [found[x] for x in titles if x in found]


def from_articles(titles, must: str = "", want: int = 4) -> list[dict]:
    """Photos that Wikipedia's editors chose for these articles. This needs no search, and the photos show the right thing."""
    names = []
    for t in [titles] if isinstance(titles, str) else titles:
        d = wiki_get("https://en.wikipedia.org/w/api.php", {"action": "query", "format": "json", "prop": "images", "imlimit": 200, "redirects": 1, "titles": t}).json()
        for p in (d.get("query") or {}).get("pages", {}).values():
            names += [i["title"] for i in p.get("images", []) if re.search(r"\.jpe?g$", i["title"], re.I) and re.search(must, i["title"], re.I) and i["title"] not in names]
    return details(names[:24])[:want]


def search(query: str, want: int) -> list[dict]:
    if NO_SEARCH:
        raise Busy("the photo search is overloaded")
    d = commons({"action": "query", "format": "json", "list": "search", "srnamespace": 6, "srlimit": 24, "srprop": "", "srsearch": f"{query} filetype:bitmap"})
    return details([h["title"] for h in (d.get("query") or {}).get("search", [])])[:want]


def one(title: str) -> dict | None:
    return next(iter(details([title])), None)


def large(title: str) -> str:
    """The address of a big version of one photo (posters and reels need sharp ones)."""
    r = wiki_get(COMMONS, {"action": "query", "format": "json", "titles": title, "prop": "imageinfo",
                                                              "iiprop": "url", "iiurlwidth": 3840})
    i = next(iter(r.json()["query"]["pages"].values()))["imageinfo"][0]
    return i.get("thumburl") or i["url"]


def fetch(url: str) -> Image.Image:
    return ImageOps.exif_transpose(Image.open(io.BytesIO(wiki_get(url).content))).convert("RGB")


def choice_sheet(pics: list[Image.Image], path: Path) -> None:
    """All the photos found, numbered, so a better one can be picked."""
    sheet = Image.new("RGB", (3 * 400, 2 * 300), "white")
    d = ImageDraw.Draw(sheet)
    for n, im in enumerate(pics[:6]):
        x, y = n % 3 * 400, n // 3 * 300
        sheet.paste(ImageOps.fit(im, (392, 292)), (x + 4, y + 4))
        d.rectangle((x + 4, y + 4, x + 64, y + 60), fill=BLUE)
        d.text((x + 34, y + 34), str(n + 1), font=font("baloo-2-800", 40), fill="white", anchor="mm")
    sheet.save(path, quality=80)


def photo_key(s: dict) -> str:
    return s["photo"].get("file") or f"{s['photo']['search']}#{s.get('pick', 'auto')}"


def right_photo(s: dict, have: dict) -> bool:
    """Was this photo found with today's search, and does its name fit the story?"""
    return bool(have.get("own")) or have.get("key") == photo_key(s) and bool(re.search(s["photo"].get("must", ""), have.get("title", ""), re.I))


def prepare(limit: int = 999) -> int:
    stories, photos, bad = load("stories.json", []), load("photos.json", {}), 0
    for folder in ("photos", "cards", "choices"):
        (ROOT / folder).mkdir(exist_ok=True)
    posted, made = load("posted.json", {}), 0
    todo = list(enumerate(stories))
    if limit < len(todo):
        random.shuffle(todo)               # so one photo that cannot be found never blocks the others
    for n, s in todo:
        sid, own = s["id"], next((p for e in ("jpg", "jpeg", "png") if (p := ROOT / "photos" / f"my-{s['id']}.{e}").exists()), None)
        if sid in posted:
            continue
        have, key = photos.get(sid, {}), photo_key(s)
        target = ROOT / "photos" / f"{sid}.jpg"
        try:
            if own:
                photo, credit = ImageOps.exif_transpose(Image.open(own)).convert("RGB"), {"by": s["photo"].get("credit", ""), "own": True}
            elif right_photo(s, have) and target.exists():
                photo, credit = Image.open(target).convert("RGB"), have
            else:
                if made >= limit:
                    continue
                made += 1
                found = [c for c in [one(s["photo"]["file"])] if c] if s["photo"].get("file") else []
                if not found:
                    found = candidates(s["photo"].get("search") or s["headline"], must=s["photo"].get("must", ""), articles=s["photo"].get("article", ()))
                pick = s.get("pick", 1)
                if len(found) < pick:
                    raise RuntimeError(f"only {len(found)} free photos found for '{s['photo']['search']}'")
                pics = []
                for c in found:
                    pics.append(fetch(c["image"]))
                choice_sheet(pics, ROOT / "choices" / f"{sid}.jpg")
                focus = None
                if "pick" not in s:
                    import auto
                    pick, focus = auto.choose(f"{s['photo'].get('search') or s['headline']}. The poster says: {s['headline']}", s["country"], pics, [c["title"] for c in found])
                    if not pick:
                        raise RuntimeError("none of the photos shows the subject well")
                photo, credit = fetch(large(found[pick - 1]["title"])), {**found[pick - 1], "key": key, **({"focus": focus} if focus else {})}
                photo.thumbnail((2700, 2700), Image.LANCZOS)
                photo.save(target, quality=88)
            photos[sid] = credit
            card(s, photo, credit, n).save(ROOT / "cards" / f"{sid}.jpg", quality=92)
            print(f"ready: {sid}  ({credit.get('title', 'own photo')}, {credit.get('license', '')})")
        except Busy as e:
            print(f"::warning::{sid}: {e}")
            bad += 1
            limit = 0                      # finished ones are still redrawn below, nothing new is downloaded
        except Exception as e:  # noqa: BLE001  (one missing photo must not stop the others)
            bad += 1
            print(f"::warning::{sid}: no card yet. {e}")
        save("photos.json", photos)
    print(f"{len(stories) - bad} stories checked, {bad} without a card.")
    return 0


# ---------- the poster ----------

# deep colour, bright colour
LOOK = {"nature": ("#06382c", "#ffd22e"), "health": ("#0b2069", "#54f0cf"), "people": ("#6b0b2c", "#ffc233"),
        "ideas": ("#3a1273", "#ff9ed2"), "place": ("#04243f", "#ffe14d")}


def rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def wrap(d, text, f, width):
    lines, line = [], ""
    for w in text.split():
        if line and d.textlength(f"{line} {w}", font=f) > width:
            lines.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    return lines + [line]


def even(d, text, f, width):
    """Wrap into lines of about the same length, so no word is left alone."""
    best = wrap(d, text, f, width)
    if len(best) < 2:
        return best
    while width > 200:
        width -= 10
        lines = wrap(d, text, f, width)
        if len(lines) > len(best) or max(d.textlength(x, font=f) for x in lines) > width:
            break
        best = lines
    return best


def fit(d, text, name, biggest, width, smallest=40):
    size = biggest
    while size > smallest and d.textlength(text, font=font(name, size)) > width:
        size -= 3
    return font(name, size)


def shade(im, color, top, solid, strength=1.0):
    """Let the photo melt into a colour: clear at `top`, full at `solid` (works upwards too)."""
    mask = Image.new("L", (1, H))
    for y in range(H):
        k = min(1, max(0, (y - top) / (solid - top)))
        mask.putpixel((0, y), int(255 * strength * k * k * (3 - 2 * k)))
    im.paste(Image.new("RGB", im.size, color), (0, 0), mask.resize(im.size))


def lively(photo):
    """A little more light, colour and sharpness, like a print."""
    photo = ImageOps.autocontrast(photo, cutoff=(.5, .5), preserve_tone=True)
    photo = ImageEnhance.Color(photo).enhance(1.18)
    photo = ImageEnhance.Contrast(photo).enhance(1.05)
    return photo.filter(ImageFilter.UnsharpMask(2, 60, 3))


def dhaka(width, height):
    """A woven band in the colours of Nepali dhaka cloth."""
    cell, rows = 6, height // 6
    cols = width // cell
    im = Image.new("RGB", (cols, rows), "#15151a")
    px, mid, step = im.load(), (rows - 1) / 2, rows * 2 - 2
    ring = ("#ffffff", "#e8192c", "#ff9a1f", "#15151a", "#19a974", "#ffd22e", "#e8192c")
    for x in range(cols):
        n, cx = divmod(x, step)
        for y in range(rows):
            r = int(abs(cx - (step - 1) / 2) / 1.0 + abs(y - mid))
            if r < rows - 1:
                px[x, y] = rgb(ring[(r + n % 2 * 2) % len(ring)])
            elif y in (0, rows - 1):
                px[x, y] = rgb("#e8192c")
    return im.resize((width, height), Image.NEAREST)


def shadow_text(im, xy, text, f, fill, anchor="ls", blur=14, dark=170):
    layer = Image.new("L", im.size, 0)
    ImageDraw.Draw(layer).text((xy[0], xy[1] + 4), text, font=f, fill=dark, anchor=anchor)
    im.paste(Image.new("RGB", im.size, "black"), (0, 0), layer.filter(ImageFilter.GaussianBlur(blur)))
    ImageDraw.Draw(im).text(xy, text, font=f, fill=fill, anchor=anchor)


def flag_image(code: str) -> Image.Image:
    """All flags live in one file, because GitHub's website takes at most 100 files at a time."""
    with zipfile.ZipFile(Path(__file__).resolve().parent / "flags.zip") as z:
        return Image.open(io.BytesIO(z.read(f"{code}.png"))).convert("RGBA")


def flags_of(s):
    letters = [chr(ord(c) - 0x1F1E6 + 97) for c in s["flag"]]
    return ["".join(letters[i:i + 2]) for i in range(0, len(letters), 2)]


def country_tag(im, s, y=62):
    size, x, big = 104, 56, 312
    disc = Image.new("L", (big, big), 0)
    ImageDraw.Draw(disc).ellipse((0, 0, big - 1, big - 1), fill=255)
    for code in flags_of(s):
        flag = flag_image(code)
        ground = Image.new("RGBA", (big, big), "white")
        side = 212 if code == "np" else big          # Nepal's flag is not a rectangle: show all of it
        flag = flag.resize((side, side), Image.LANCZOS)
        ground.alpha_composite(flag, ((big - side) // 2 + (28 if code == "np" else 0), (big - side) // 2))
        ring = disc.resize((size + 14,) * 2, Image.LANCZOS)
        im.paste("white", (x - 7, y - 7), ring)
        im.paste(ground.convert("RGB").resize((size, size), Image.LANCZOS), (x, y), disc.resize((size, size), Image.LANCZOS))
        x += size - 18
    x += 18
    d = ImageDraw.Draw(im)
    f = fit(d, s["country"], "baloo-2-800", 64, W - 56 - x - 26)
    shadow_text(im, (x + 26, y + size / 2 + 4), s["country"], f, "white", "lm", 12, 200)


def arrow(d, x, y, size, fill):
    w, t = size, max(8, size // 6)
    d.line((x, y, x + w - t, y), fill=fill, width=t)
    d.polygon([(x + w * .5, y - w * .36), (x + w, y), (x + w * .5, y + w * .36), (x + w * .5 - t * .2, y + w * .16), (x + w * .5 - t * .2, y - w * .16)], fill=fill)


def footer(im, s, credit, bright):
    """Who we are, where the fact comes from, who took the photo."""
    band = dhaka(W, 54)
    im.paste(band, (0, H - 54))
    d, y = ImageDraw.Draw(im), H - 82
    d.text((56, y), "The Better Nepal", font=font("baloo-2-800", 40), fill="white", anchor="ls")
    f, small = font("mukta-600", 27), font("mukta-400", 23)
    note = f"Photo: {credit['by']}" if credit.get("by") else ""
    while note and d.textlength(note, font=small) > 560:
        note = note[:-2].rstrip(" …") + "…"
    d.text((W - 56, y - (28 if note else 0)), f"Source: {s.get('source_short') or s['source'].split(',')[0]}", font=f, fill=bright, anchor="rs")
    d.text((W - 56, y), note, font=small, fill="#dfe6ee", anchor="rs")


def frame(photo: Image.Image, box) -> Image.Image:
    """Cut the photo so that the whole subject is seen above the words. box: left, top, right, bottom (0 to 1)."""
    l, t, r, b = box
    w, h = photo.size
    tall = H
    if w > h:                                   # a wide photo may be shown less tall: more of it is seen, and it sits higher
        tall = int(max(860, min(H, 800 / max(b, .1), W * h / w / max(min(1, (r - l) * 1.12), .1))))
    k = max(W / w, tall / h)
    big = photo.resize((max(W, round(w * k)), max(tall, round(h * k))), Image.LANCZOS)
    x = min(big.width - W, max(0, (l + r) / 2 * big.width - W / 2))
    y = t * big.height - 170                    # the top of the subject stays under the flag
    if (b - t) * big.height < 700:
        y = min(y, (t + b) / 2 * big.height - 520)
    tall = min(tall, max(860, int(big.height - y)))
    y = min(big.height - tall, max(0, y))
    return big.crop((int(x), int(y), int(x) + W, int(y) + tall))


def card(s: dict, photo: Image.Image, credit: dict, n: int = 0) -> Image.Image:
    deep, bright = LOOK[s["topic"]]
    focus = tuple(s["photo"].get("focus") or credit.get("focus") or (.5, .5))
    place = s["topic"] == "place"
    im = Image.new("RGB", (W, H), deep)
    tall = H if place else 960
    box = s["photo"].get("box") if place else None
    pic = frame(photo, box) if box else ImageOps.fit(photo, (W, tall), Image.LANCZOS, centering=focus)
    im.paste(lively(pic), (0, 0))
    shade(im, "#000000", 330, 0, .62)
    d = ImageDraw.Draw(im)

    if place:                                   # a travel poster: the photo is the hero
        shade(im, deep, min(760, pic.height - 300), min(1190, pic.height - 8))
        f = fit(d, s["number"].upper(), "anton", 330, W - 112)
        hf = font("baloo-2-700", 60)
        lines = even(d, s["headline"], hf, W - 112)
        y = H - 178 - (len(lines) - 1) * 66
        for k, ln in enumerate(lines):
            d.text((56, y + k * 66), ln, font=hf, fill="white", anchor="ls")
        tail = max(0, f.getbbox(s["number"].upper(), anchor="ls")[3] - 8)        # letters such as Ç hang below the line
        shadow_text(im, (56, y - 82 - tail), s["number"].upper(), f, bright, "ls", 26, 190)
    else:                                       # good news: one giant number or a few giant words
        shade(im, deep, 560, 930)
        size = 70
        while len(lines := even(d, s["headline"], font("baloo-2-700", size), W - 112)) > 2:
            size -= 3
        hf, gap = font("baloo-2-700", size), int(size * 1.08)
        y = H - 178 - (len(lines) - 1) * gap
        for k, ln in enumerate(lines):
            d.text((56, y + k * gap), ln, font=hf, fill="white", anchor="ls")
        y -= size + 30
        lf = fit(d, s["number_label"], "mukta-600", 42, W - 112)
        d.text((58, y), s["number_label"], font=lf, fill="white", anchor="ls")
        y -= 84 if "," in s["number"].split(" → ")[-1] else 62
        a, *b = s["number"].split(" → ")
        if b:                                   # before is small, after is huge
            sf = font("anton", 118)
            aw = d.textlength(a, font=sf)
            f = fit(d, b[0].upper(), "anton", 300, W - 112 - aw - 168)
            d.text((56, y), a, font=sf, fill="white", anchor="ls")
            arrow(d, 56 + aw + 34, y - 46, 92, "white")
            shadow_text(im, (56 + aw + 160, y), b[0].upper(), f, bright, "ls", 24, 150)
        else:
            f = fit(d, a.upper(), "anton", 300, W - 112)
            shadow_text(im, (56, y), a.upper(), f, bright, "ls", 24, 150)
    country_tag(im, s)
    footer(im, s, credit, bright)
    return im


# ---------- posting ----------

TAGS = {"nature": "#Wildlife #Nature #GoodNews", "health": "#GoodNews #Health #Hope", "people": "#GoodNews #Inspiration #Kindness",
        "ideas": "#GoodNews #GoodIdeas #Inspiration", "place": "#Travel #BeautifulPlaces #Nature"}


def photo_line(credit: dict) -> str:
    """The licences ask for a name, the licence and a link. This is the shortest honest way: one line."""
    if not credit.get("by"):
        return ""
    if not credit.get("license"):
        return f"📷 {credit['by']}"
    link = f"https://commons.wikimedia.org/?curid={credit['id']}" if credit.get("id") else credit["page"]
    return f"📷 {credit['by']}, {credit['license']} (edited) {link}"


def with_id(credit: dict) -> dict:
    """Older photos were saved without the number that makes the short link."""
    if credit.get("license") and not credit.get("id"):
        try:
            d = commons({"action": "query", "format": "json", "titles": credit["title"]})
            n = next(iter((d.get("query") or {}).get("pages", {}).values()), {}).get("pageid")
            return {**credit, "id": n} if n else credit
        except (Busy, requests.RequestException, ValueError, KeyError):
            pass
    return credit


def caption(s: dict, credit: dict) -> str:
    """Short and sweet. The poster itself shows the source too."""
    if s.get("words"):                          # special days bring their own words
        return "\n\n".join(x for x in (s["words"], photo_line(credit)) if x)
    first, *more = s["text"].split("\n\n")
    if more and len(first) + len(more[0]) <= 190:
        first += " " + more[0]
    lands = re.split(r" and ", s["country"]) if len(flags_of(s)) > 1 else [s["country"]]
    tags = " ".join("#" + "".join(w[:1].upper() + w[1:] for w in re.split(r"[^\w]+", c)) for c in lands)
    head = f"{s.get('icon') or s['flag']} {s['headline']}"
    if s.get("icon"):
        head = f"{s['icon']} {s.get('full') or s['number']}, {s['country']} {s['flag']}\n{s['headline']}"
    source = f"Source: {s.get('source_short') or s['source'].split(',')[0]}"
    return "\n\n".join([head, first, f"{s['question']} 👇", f"{tags} {' '.join(TAGS[s['topic']].split()[:2])} #TheBetterNepal", "\n".join(x for x in (source, photo_line(credit)) if x)])


AGAIN = timedelta(days=180)     # a good-news story may come back after this long


def ready(stories, posted, now=None):
    """New stories first; then the oldest ones that most people have forgotten."""
    photos = load("photos.json", {})
    can = [s for s in stories if (ROOT / "cards" / f"{s['id']}.jpg").exists() and not s.get("skip") and right_photo(s, photos.get(s["id"], {}))]
    old = [s for s in can if now and s["id"] in posted and now - datetime.fromisoformat(posted[s["id"]]["time"]) > AGAIN]
    return [s for s in can if s["id"] not in posted] + sorted(old, key=lambda s: posted[s["id"]]["time"])


def next_post(stories, posted, photos, now):
    """A special day comes first. Otherwise good news and new places take turns; if one side has nothing, the other steps in.
    Good news is a handmade story one time and a data story (facts.py) the next."""
    import auto
    import days
    import facts
    if special := extra(days.story, posted, now):
        return special
    line = sorted((i for i in posted if not i.startswith("day-")), key=lambda i: posted[i]["time"])
    last, good = line[-1] if line else "", [i for i in line if not i.startswith("auto-")]
    hand = ready(stories, posted, now)
    def chosen():
        s = hand[0]
        return s, (ROOT / "cards" / f"{s['id']}.jpg").read_bytes(), photos.get(s["id"], {})
    def fresh():
        got = auto.new_story(now)
        if not got:
            return None
        s, photo, credit = got
        b = io.BytesIO()
        card(s, photo, credit).save(b, "JPEG", quality=93)
        return s, b.getvalue(), credit
    if (not last or last.startswith("auto-")) and facts.allowed(posted, now) and (not hand or good and not good[-1].startswith("fact-")):
        if data := extra(facts.story, posted, now):
            return data
    if hand and last.startswith("auto-") or hand and not last:
        return chosen()
    new = fresh()
    if hand and (not new or new[0].get("source_short")):       # Gemini was busy, so the words are plain: a ready story is better
        return chosen()
    return new or extra(facts.story, posted, now)


def extra(make, posted, now):
    """Special days and data stories must never stop the normal post."""
    try:
        return make(posted, now)
    except Exception as e:  # noqa: BLE001
        print(f"Skipped {make.__module__}: {type(e).__name__}: {e}")
        return None


def token_days(token: str, now: datetime) -> int | None:
    """Asks Facebook when the token ends. Writes only the date, never the token. Returns the days left, or None if it never ends."""
    try:
        d = requests.get(f"{GRAPH}/debug_token", params={"input_token": token, "access_token": token}, timeout=30).json().get("data") or {}
    except (requests.RequestException, ValueError, AttributeError) as e:
        print(f"Token check: no answer ({type(e).__name__})")      # only the kind of error: its text would hold the token
        return None
    if "expires_at" not in d:
        print("Token check: Facebook did not say")
        return None
    day = lambda t: f"{datetime.fromtimestamp(t, timezone.utc):%Y-%m-%d}" if t else "Never"
    note = f"Type: {str(d.get('type', '?')).title()}\nWorks: {'Yes' if d.get('is_valid') else 'No'}\nExpires: {day(d['expires_at'])}\nData access until: {day(d.get('data_access_expires_at'))}\n"
    print("Token check. " + note.strip().replace("\n", ", "))
    (ROOT / "choices").mkdir(exist_ok=True)
    (ROOT / "choices" / "token-check.txt").write_text(note, encoding="utf-8")
    return (datetime.fromtimestamp(d["expires_at"], timezone.utc) - now).days if d["expires_at"] else None


def post(now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    key = os.environ.get("FB_PAGE_TOKEN", "").strip()
    left = token_days(key, now) if key else None
    done = publish(now)
    if left is not None and left <= 14:         # a red run makes GitHub send an email
        print(f"::error::The Facebook token ends in {left} days. Make a new one and save it as FB_PAGE_TOKEN.")
        return 1
    return done


def slot(now: datetime, a_day: int) -> datetime:
    """When did the present half of the day begin? There is one post in each half, however late GitHub starts the robot."""
    hours = (1, 12) if a_day == 2 else (12,)           # UTC: morning and evening in Nepal
    day = now.replace(minute=0, second=0, microsecond=0)
    return max(t for d in (0, 1) for h in hours if (t := day.replace(hour=h) - timedelta(days=d)) <= now)


def publish(now: datetime) -> int:
    stories, posted, photos = load("stories.json", []), load("posted.json", {}), load("photos.json", {})
    last = max((datetime.fromisoformat(p["time"]) for p in posted.values()), default=None)
    a_day = 1 if os.environ.get("POSTS_A_DAY", "").strip() == "1" else 2
    if last and (now - last < GAPS[a_day] or last >= slot(now, a_day)):
        print(f"Already posted at {last:%Y-%m-%d %H:%M} UTC. Nothing to do.")
        return 0
    page, token = os.environ.get("FB_PAGE_ID", "").strip(), os.environ.get("FB_PAGE_TOKEN", "").strip()
    if os.environ.get("POSTING", "").strip().lower() != "on" or not (page and token):
        print("Posting is off.")
        return 0
    got = next_post(stories, posted, photos, now)
    if not got:
        print("::error::Nothing could be prepared this time. The next run tries again.")
        return 1
    s, picture, credit = got
    credit = with_id(credit)
    r = requests.post(f"{GRAPH}/{page}/photos", timeout=120, files={"source": ("card.jpg", picture, "image/jpeg")},
                      data={"message": caption(s, credit), "alt_text_custom": f"{s['country']}: {s['headline']}. {s['number'].replace(' → ', ' to ')} {s['number_label']}".strip(), "access_token": token})
    try:
        d = r.json()
    except ValueError:
        d = {}
    pid = d.get("post_id") or d.get("id")
    if r.status_code != 200 or not pid:
        print(f"::error::Facebook said {r.status_code}: {(d.get('error') or {}).get('message', 'no reason given')}")
        return 1
    posted[s["id"]] = {"time": now.isoformat(timespec="seconds"), "post": pid}
    save("posted.json", posted)
    if s["id"].startswith("auto-"):                     # words and photo credit only; reels use them later
        save("auto.json", [x for x in load("auto.json", []) if x["id"] != s["id"]] + [{**s, "credit": credit}])
    print(f"Posted {s['number']}, {s['country']} ({pid}).")
    return 0


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "status"
    if what == "prepare":
        sys.exit(prepare(int(sys.argv[2]) if len(sys.argv) > 2 else 999))
    if what == "post":
        sys.exit(post())
    print(len(ready(load("stories.json", []), load("posted.json", {}))), "good-news and place stories not posted yet")
