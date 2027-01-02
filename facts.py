"""Good news from real numbers: how life got better in a country since 2000.

    python facts.py list        what could be posted, and how much is left
    python facts.py refresh     get the newest numbers from the World Bank
    python facts.py samples     draw one card of every design (facts-samples/)

Code fills in every number, so nothing can be invented. facts.json holds the numbers; if the World Bank does not answer,
the robot goes on with the ones it has.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import random
import sys
from datetime import datetime, timedelta, timezone

import requests
from PIL import Image, ImageDraw, ImageFilter

import robot

W, H, S = robot.W, robot.H, 2                 # S: drawn twice as big, then made smaller, so edges are smooth
API = "https://api.worldbank.org/v2/country/all/indicator/{}?format=json&date=1980:{}&per_page=20000"
CODES = {"child": "SH.DYN.MORT", "life": "SP.DYN.LE00.IN", "income": "NY.GDP.PCAP.KD", "power": "EG.ELC.ACCS.ZS",
         "water": "SH.H2O.BASW.ZS", "internet": "IT.NET.USER.ZS", "cooking": "EG.CFT.ACCS.ZS"}
START = 2000
AGAIN = timedelta(days=720)                   # the same subject may come back after two years, with new numbers
REST = timedelta(hours=40)                    # at most one every second day
# no cards about places at war or in the middle of political arguments
SKIP = set("af bf by cd cf cu er ht il iq ir kp lb ly ml mm ps ru sd so ss sy tw ua ve xk ye".split())
THE = {"Bahamas", "Central African Republic", "Comoros", "Democratic Republic of the Congo", "Dominican Republic", "Gambia", "Maldives", "Marshall Islands",
       "Philippines", "Republic of the Congo", "Solomon Islands", "United Arab Emirates"}
SHARE = {      # people out of 100: headline end, sentence, colour of the card, picture
    "power": ("have electricity", "had electricity at home", "ideas", "window"),
    "water": ("have drinking water close to home", "had drinking water within a 30-minute trip", "place", "drop"),
    "internet": ("use the internet", "used the internet", "people", "phone"),
    "cooking": ("cook without smoke", "could cook with clean fuel, without smoke in the kitchen", "nature", "flame"),
}
ASK = {"child": ["What helped children most where you live?", "Who is the youngest in your family?", "Do you know a good nurse or doctor? Thank them here"],
       "life": ["Who is the oldest person in your family?", "What birthday do you want to celebrate?", "What keeps your grandparents strong?"],
       "income": ["What has changed most since you were a child?", "What was your first job?", "What can people buy now that they could not before?"],
       "power": ["Do you remember evenings without electricity?", "What would you miss first without electricity?"],
       "water": ["How far did your family once walk for water?", "Where does your water come from?"],
       "internet": ["When did you first use the internet?", "What did you first search for online?"],
       "cooking": ["Do you remember a smoky kitchen?", "What is the best thing your mother cooks?"]}


# ---------- the numbers ----------

def numbers() -> dict:
    return robot.load("facts.json", {})


def refresh(now: datetime) -> int:
    """Newest numbers for every measure. A measure that looks wrong keeps its old numbers. Returns how many were renewed."""
    data, good = numbers(), 0
    lands = {k.lower() for k in robot.load("countries.json", {})}
    for name, code in CODES.items():
        try:
            r = requests.get(API.format(code, now.year), timeout=120)
            rows = r.json()[1]
            new: dict = {}
            for x in rows:
                c, v = x["country"]["id"].lower(), x["value"]
                if v is not None and c in lands and (name == "life" or int(x["date"]) >= START):
                    new.setdefault(c, {})[x["date"]] = round(float(v), 2)
            if len(new) < 100:
                raise ValueError(f"only {len(new)} countries")
            for c in new:                     # life needs every year for the mountain; the others only the first and the last ones
                if name != "life":
                    ys = sorted(new[c])
                    new[c] = {y: new[c][y] for y in ys if y == str(START) or y in ys[-3:]}
            data[name], good = new, good + 1
            print(f"{name}: {len(new)} countries")
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as e:
            print(f"{name}: kept the old numbers ({type(e).__name__}: {e})")
    if good:
        (robot.ROOT / "facts.json").write_text(json.dumps(data, separators=(",", ":"), sort_keys=True) + "\n", encoding="utf-8")
    return good


def ends(data: dict, name: str, c: str, now: datetime):
    """First and last value. None if the last one is too old."""
    v = data.get(name, {}).get(c, {})
    last = max(v, default="0")
    return (v[str(START)], v[last], int(last)) if str(START) in v and int(last) >= now.year - 5 else None


def the(country: str) -> str:
    return ("the " if country in THE else "") + country


def all_facts(now: datetime) -> list[dict]:
    data, out = numbers(), []
    for iso, land in robot.load("countries.json", {}).items():
        c = iso.lower()
        if c in SKIP:
            continue
        rich = ends(data, "income", c, now)
        poor = not rich or rich[1] <= 15000
        for name in CODES:
            e = ends(data, name, c, now)
            if not e:
                continue
            a, b, year = e
            s = dict(id=f"fact-{c}-{name}", kind=name, iso=c, a=a, b=b, year=year, country=land["name"], flag=land["flag"], source="World Bank",
                     source_url=f"https://data.worldbank.org/indicator/{CODES[name]}", photo={}, number="", number_label="")
            where = the(land["name"])
            if name == "child":
                then, n = 1000 - round(a), round(a) - round(b)
                if a >= 30 and b <= a / 2 and n >= 20:
                    out.append({**s, "topic": "health", "n": n, "headline": f"{n} more in every 1,000 children now reach age five",
                                "text": f"In {START}, {then} of every 1,000 children born in {where} reached their fifth birthday. In {year}, {then + n} did."})
            elif name == "life":
                n = round(b) - round(a)
                v = data["life"][c]
                if 6 <= n <= 20 and a >= 40 and climbs(v) and (n > 16 or int(hashlib.md5(c.encode()).hexdigest(), 16) % 2):      # the mountain
                    y = min(y for y in v if int(y) >= 1980)
                    n = round(b) - round(v[y])
                    out.append({**s, "topic": "nature", "n": n, "mountain": True, "headline": f"{n} more years of life",
                                "text": f"A baby born in {where} in {y} could expect to live {round(v[y])} years. For a baby born in {year}, it is {round(b)}."})
                elif 6 <= n <= 20 and a >= 40:
                    out.append({**s, "topic": "people", "n": n, "headline": f"{n} more birthdays",
                                "text": f"A baby born in {where} in {START} could expect to live {round(a)} years. For a baby born in {year}, it is {round(b)}."})
            elif name == "income":
                if b >= 1.8 * a and b <= 15000:
                    out.append({**s, "topic": "ideas", "n": b / a, "headline": f"{b / a:.1f} times the income of {START}",
                                "text": f"The average income in {where} grew from ${round(a, -1):,.0f} to ${round(b, -1):,.0f} a year, after inflation (GDP per person, {START} to {year})."})
            else:
                end, had, topic, _ = SHARE[name]
                n = round(b) - round(a)
                if poor and n >= {"internet": 35, "power": 15}.get(name, 12) and round(b) <= 100 and b >= 40:
                    out.append({**s, "topic": topic, "n": n, "headline": f"{round(b)} of every 100 people now {end}",
                                "text": f"In {START}, {'almost nobody' if a < 1.5 else ('only ' if a < 50 else '') + f'{round(a)} of every 100 people'} in {where} {had}. In {year}, {round(b)} did."})
    return out


# ---------- choosing ----------

def time_of(p: dict) -> datetime:
    return datetime.fromisoformat(p["time"])


def waiting(posted: dict, now: datetime) -> list[dict]:
    return [s for s in all_facts(now) if s["id"] not in posted or now - time_of(posted[s["id"]]) > AGAIN]


def allowed(posted: dict, now: datetime) -> bool:
    last = max((time_of(p) for i, p in posted.items() if i.startswith("fact-")), default=None)
    return last is None or now - last >= REST


def pick(posted: dict, now: datetime) -> dict | None:
    """Another country and another subject than last time. Nepal opens the series."""
    before = [i.split("-") for i in sorted((i for i in posted if i.startswith("fact-")), key=lambda i: posted[i]["time"])]
    lands, kinds = [b[1] for b in before[-20:]], [b[2] for b in before[-6:]]
    ago = lambda x, xs: xs[::-1].index(x) if x in xs else 99
    luck = lambda s: hashlib.md5(s["id"].encode()).hexdigest()
    todo = waiting(posted, now)
    if not todo:
        return None
    s = min(todo, key=lambda s: (bool(before) or s["iso"] != "np", s["iso"] in lands, -ago(s["kind"], kinds), luck(s)))
    q = ASK[s["kind"]]
    return {**s, "question": q[len(before) % len(q)]}


def story(posted: dict, now: datetime):
    """What robot.py needs: the words, the picture, and no photo credit."""
    s = pick(posted, now)
    if not s:
        return None
    b = io.BytesIO()
    draw(s).save(b, "JPEG", quality=94)
    return s, b.getvalue(), {}


# ---------- drawing ----------

F = robot.font


def base(s: dict, glow):
    deep, bright = robot.LOOK[s["topic"]]
    im = Image.new("RGB", (W, H), deep)
    g = Image.new("L", (W // 4, H // 4), 0)
    x, y = int(W / 4 * glow[0]), int(H / 4 * glow[1])
    ImageDraw.Draw(g).ellipse((x - 130, y - 130, x + 130, y + 130), fill=95)
    im.paste(Image.new("RGB", (W, H), bright), (0, 0), g.filter(ImageFilter.GaussianBlur(60)).resize((W, H)).point(lambda v: int(v * .42)))
    robot.country_tag(im, s)
    return im, bright


def over(im, paint) -> None:
    layer = Image.new("RGBA", (W * S, H * S))
    paint(ImageDraw.Draw(layer))
    layer = layer.resize((W, H), Image.LANCZOS)
    im.paste(layer, (0, 0), layer)


def note(im, lines, y, size=36) -> None:
    d = ImageDraw.Draw(im)
    for i, x in enumerate(lines):
        d.text((58, y + i * size * 1.35), x, font=robot.fit(d, x, "mukta-600", size, W - 116, 24), fill="#e9eef5", anchor="ls")


def title(im, big: str, words: list[str], bright: str, y=430, size=250) -> None:
    """A giant number with two lines of words beside it."""
    d = ImageDraw.Draw(im)
    while True:
        bf = F("anton", size)
        x = 56 + d.textlength(big, font=bf) + 32
        wf = F("baloo-2-800", int(size * .36))
        if x + max(d.textlength(t, font=wf) for t in words) <= W - 50:
            break
        size -= 6
    robot.shadow_text(im, (56, y), big, bf, bright)
    for i, t in enumerate(words):
        d.text((x, y - size * .43 + i * size * .36), t, font=wf, fill="white", anchor="ls")


def flame(d, x, y, w, h, color) -> None:
    """A drop shape with its round bottom near y."""
    pts = []
    for k in range(40):
        t = 2 * math.pi * k / 40
        wide = 1 if math.cos(t) < 0 else (1 - math.cos(t)) ** .8
        pts += [(x + w * math.sin(t) * wide) * S, (y - h * .42 - h * .55 * math.cos(t)) * S]
    d.polygon(pts, fill=color)


def dots(s):
    im, bright = base(s, (.5, .42))
    then, now = 1000 - round(s["a"]), 1000 - round(s["b"])
    d, size = ImageDraw.Draw(im), 84
    while len(lines := robot.even(d, s["headline"], F("baloo-2-800", size), W - 112)) > 2:
        size -= 3
    for i, t in enumerate(lines):
        d.text((56, 300 + i * size * .98), t, font=F("baloo-2-800", size), fill="white", anchor="ls")

    def paint(d):
        for i in range(1000):
            new = then <= i < now
            x, y, r = 67 + (i % 40) * 24.2, 461 + (i // 40) * 24.2, 10.4 if new else 7.6
            d.ellipse([(x - r) * S, (y - r) * S, (x + r) * S, (y + r) * S], fill="#ffd22e" if new else "#4f78d6" if i < then else None,
                      outline="#5b6ba8" if i >= now else None, width=3)
        d.ellipse([58 * S, 1094 * S, 82 * S, 1118 * S], fill="#ffd22e")
    over(im, paint)
    d.text((98, 1118), f"{s['n']} more who reach their fifth birthday", font=F("mukta-600", 36), fill="white", anchor="ls")
    note(im, [f"Reached age five: {then} of 1,000 in {START}, {now} in {s['year']}"], 1174)
    robot.footer(im, s, {}, bright)
    return im


def cake(s):
    im, bright = base(s, (.5, .55))
    n = s["n"]
    title(im, f"+{n}", ["more", "birthdays"], bright)
    xs = [150 + (W - 300) * i / (n - 1) for i in range(n)]
    gl = Image.new("L", (W, H), 0)
    for x in xs:
        ImageDraw.Draw(gl).ellipse((x - 60, 590, x + 60, 710), fill=150)
    im.paste(Image.new("RGB", (W, H), "#ffb347"), (0, 0), gl.filter(ImageFilter.GaussianBlur(28)))

    def paint(d):
        q = lambda *v: [k * S for k in v]
        for i, x in enumerate(xs):
            d.rounded_rectangle(q(x - 13, 700, x + 13, 850), 12, fill=("#ff7aa8", "#54d6c0", "#ffd22e", "#8fb4ff")[i % 4])
            for k in range(4):
                d.polygon(q(x - 13, 728 + k * 34, x + 13, 712 + k * 34, x + 13, 722 + k * 34, x - 13, 738 + k * 34), fill="white")
            d.line(q(x, 700, x, 684), fill="#3a1020", width=5)
            flame(d, x, 690, 15, 54, "#ff9a1f")
            flame(d, x, 690, 9, 34, "#fff3b0")
        d.rounded_rectangle(q(96, 840, W - 96, 1060), 60, fill="#f7e3d0")
        d.rectangle(q(96, 960, W - 96, 1060), fill="#f7e3d0")
        d.rounded_rectangle(q(96, 840, W - 96, 916), 60, fill="#ff8fb5")
        for k in range(14):
            x = 130 + k * (W - 260) / 13
            d.ellipse(q(x - 32, 882, x + 32, 926 + 18 * (k % 3)), fill="#ff8fb5")
        d.rectangle(q(96, 988, W - 96, 1004), fill="#54d6c0")
        d.rounded_rectangle(q(60, 1056, W - 60, 1076), 10, fill="white")
    over(im, paint)
    note(im, [f"A baby born in {s['year']} can expect to live {round(s['b'])} years.", f"In {START} it was {round(s['a'])} years."], 1140, 38)
    robot.footer(im, s, {}, bright)
    return im


def coins(s):
    im, bright = base(s, (.7, .55))
    a, b = s["a"], s["b"]
    title(im, f"{b / a:.1f}×", ["the income", f"of {START}"], bright, 430, 250)
    unit = next(u for u in (50, 100, 200, 250, 500, 1000) if b / u <= 24)
    step = min(24, 420 / (b / unit))
    piles = ((270, a, START), (760, b, s["year"]))

    def paint(d):
        for cx, v, _ in piles:
            for k in range(max(1, round(v / unit))):
                y, j = 1046 - k * step, 5 * math.sin(k * 2.3)
                d.ellipse([(cx - 130 + j) * S, (y - 26) * S, (cx + 130 + j) * S, (y + 30) * S], fill="#b9761a")
                d.ellipse([(cx - 130 + j) * S, (y - 38) * S, (cx + 130 + j) * S, (y + 18) * S], fill="#ffcf3d", outline="#e09a1c", width=5)
                d.ellipse([(cx - 88 + j) * S, (y - 28) * S, (cx + 88 + j) * S, (y + 8) * S], outline="#e8a825", width=5)
    over(im, paint)
    d = ImageDraw.Draw(im)
    for cx, v, year in piles:
        d.text((cx, 1046 - (max(1, round(v / unit)) - 1) * step - 62), f"${round(v, -1):,.0f}", font=F("anton", 66), fill="white", anchor="ms")
        d.text((cx, 1122), str(year), font=F("baloo-2-800", 46), fill="white", anchor="ms")
    note(im, [f"GDP per person, after inflation. One coin is ${unit:,}."], 1180, 34)
    robot.footer(im, s, {}, bright)
    return im


def climbs(series: dict) -> bool:
    """Good for the mountain: 20 more years since 1980, and no deep valley on the way."""
    v = [series[y] for y in sorted(series) if int(y) >= 1980]
    top = 0
    for x in v:
        top = max(top, x)
        if top - x > 2:
            return False
    return "1980" in series and len(v) > 35 and v[-1] - v[0] >= 18


def ridge(s):
    series = numbers()["life"][s["iso"]]
    im, bright = base(s, (.75, .35))
    ys = [y for y in sorted(series) if int(y) >= 1980]
    first, last, span = int(ys[0]), int(ys[-1]), int(ys[-1]) - int(ys[0])
    a, b = series[ys[0]], series[ys[-1]]
    title(im, f"+{round(b) - round(a)}", ["years of life", f"since {first}"], bright, 400, 230)
    low = a - 8
    px, py = lambda y: 56 + (int(y) - first) / span * (W - 112), lambda v: 1080 - (v - low) / (b - low) * 470
    top, rnd = [(px(y), py(series[y])) for y in ys], random.Random(4)

    def paint(d):
        q = lambda pts: [(x * S, y * S) for x, y in pts]
        d.polygon(q([(0, top[0][1])] + top + [(W, top[-1][1]), (W, 1100), (0, 1100)]), fill="#1f7a5c")
        for off, c in ((110, "#176249"), (220, "#104c39")):
            pts = [(0, 1100)]
            for k in range(15):
                x = k * W / 14
                i = min(len(top) - 1, max(0, int((x - 56) / (W - 112) * span)))
                pts.append((x, min(1090, top[i][1] + off + (38 if k % 2 else -22) + rnd.randint(-8, 8))))
            d.polygon(q(pts + [(W, 1100)]), fill=c)
        d.line(q([(0, top[0][1])] + top + [(W, top[-1][1])]), fill="white", width=13 * S // 1, joint="curve")
        for x, y in (top[0], top[-1]):
            d.ellipse([(x - 17) * S, (y - 17) * S, (x + 17) * S, (y + 17) * S], fill="#ffd22e", outline="white", width=8)
    over(im, paint)
    d = ImageDraw.Draw(im)
    f = F("baloo-2-800", 44)
    d.text((56, top[0][1] + 76), f"{first}: {round(a)} years", font=f, fill="white", anchor="ls")
    d.text((W - 56, top[-1][1] - 40), f"{last}: {round(b)} years", font=f, fill="white", anchor="rs")
    note(im, ["How long a newborn can expect to live, year by year"], 1160, 38)
    robot.footer(im, s, {}, bright)
    return im


def hundred(s):
    """One hundred little pictures: who had it then, who has it now."""
    im, bright = base(s, (.5, .55))
    a, b = round(s["a"]), round(s["b"])
    words, _, _, shape = SHARE[s["kind"]]
    d = ImageDraw.Draw(im)
    n = f"{b}"
    robot.shadow_text(im, (56, 400), n, F("anton", 215), bright)
    x = 56 + d.textlength(n, font=F("anton", 215)) + 32
    size = 66
    while len(lines := robot.wrap(d, f"of every 100 people now {words}", F("baloo-2-800", size), W - 56 - x)) > 3:
        size -= 2
    for i, t in enumerate(lines):
        d.text((x, 400 - (len(lines) - 1 - i) * size * .98), t, font=F("baloo-2-800", size), fill="white", anchor="ls")
    old, new, off = "#ffffff", bright, tuple(min(255, v + 26) for v in robot.rgb(robot.LOOK[s["topic"]][0]))

    def paint(d):
        for i in range(100):
            cx, cy = 104 + (i % 10) * 96.9, 482 + (i // 10) * 61
            c = old if i < a else new if i < b else off
            box = lambda l, t, r, u: [(cx + l) * S, (cy + t) * S, (cx + r) * S, (cy + u) * S]
            if shape == "window":
                d.rounded_rectangle(box(-27, -23, 27, 23), 8, fill=c)
                line = robot.rgb(robot.LOOK[s["topic"]][0])
                d.rectangle(box(-2, -23, 2, 23), fill=line)
                d.rectangle(box(-27, -2, 27, 2), fill=line)
            elif shape == "phone":
                d.rounded_rectangle(box(-16, -27, 16, 27), 12, fill=c)
                d.rounded_rectangle(box(-5, 18, 5, 22), 4, fill=robot.rgb(robot.LOOK[s["topic"]][0]))
            else:
                flame(d, cx, cy + 21, 20, 47, c)
        for k, c in ((0, old), (1, new)):
            d.rounded_rectangle([(58 + k * 330) * S, 1094 * S, (84 + k * 330) * S, 1120 * S], 8, fill=c)
    over(im, paint)
    for k, t in ((0, f"{a} in {START}"), (1, f"{b - a} more by {s['year']}")):
        d.text((98 + k * 330, 1120), t, font=F("mukta-600", 38), fill="white", anchor="ls")
    note(im, ["Each picture is one person out of 100"], 1176, 34)
    robot.footer(im, s, {}, bright)
    return im


def draw(s: dict) -> Image.Image:
    return ridge(s) if s.get("mountain") else {"child": dots, "life": cake, "income": coins}.get(s["kind"], hundred)(s)


if __name__ == "__main__":
    t, what = datetime.now(timezone.utc), sys.argv[1] if len(sys.argv) > 1 else "list"
    if what == "refresh":
        sys.exit(0 if refresh(t) else 1)
    if what == "samples":
        (robot.ROOT / "facts-samples").mkdir(exist_ok=True)
        for k in CODES:
            for f in [x for x in all_facts(t) if x["kind"] == k][:3]:
                draw(f).save(robot.ROOT / "facts-samples" / f"{f['id']}.jpg", quality=92)
    left = waiting(robot.load("posted.json", {}), t)
    print(f"{len(left)} data stories left:", {k: sum(x["kind"] == k for x in left) for k in CODES})
