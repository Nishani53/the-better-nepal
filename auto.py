"""New stories without anyone's help: one amazing place after another, for years.

1. The list of places is in seeds.json: about 1,500 waterfalls, lakes, islands, parks, World Heritage sites...
   When Wikidata answers, "python auto.py list" adds more in places.json.
2. The facts come from that place's Wikipedia article. Places with war, religion, disputes or disasters in the text are skipped.
3. Gemini chooses the best photo and writes a short caption, using only that article. The program then checks it:
   every number and every "largest" or "oldest" must be in the article. If the check fails, or there is no Gemini key,
   plain sentences from the article are used instead.
4. The poster is made and posted at once. Only the words are kept here, so the repository stays small.

    python auto.py list          look for more places
    python auto.py samples [n]   make sample posters in samples/ (nothing is posted)
"""
from __future__ import annotations

import base64
import io
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote

import requests
from PIL import Image

import robot

SPARQL = "https://query.wikidata.org/sparql"
WIKI = "https://en.wikipedia.org/w/api.php"
GEMINI = "https://generativelanguage.googleapis.com/v1beta"
KINDS = {"waterfall": "Q34038", "national park": "Q46169", "lake": "Q23397", "island": "Q23442", "group of islands": "Q33837", "desert": "Q8514",
         "canyon": "Q150784", "volcano": "Q8072", "mountain": "Q8502", "beach": "Q40080", "cave": "Q35509", "bay": "Q39594", "world heritage": None}
FAITH = ("temple", "church", "mosque")          # shown only as beautiful buildings
ICON = {"waterfall": "💦", "national park": "🌿", "lake": "💙", "island": "🏝️", "group of islands": "🏝️", "desert": "🏜️", "canyon": "🏞️", "volcano": "🌋",
        "mountain": "⛰️", "beach": "🏖️", "cave": "🔦", "bay": "🌊", "world heritage": "🌍", "temple": "🛕", "church": "⛪", "mosque": "🕌"}
BAD = re.compile(r"\b(wars?|warfare|battles?|military|army|troops|soldiers?|bomb\w*|nuclear|missiles?|massacres?|genocide|slaves?|slavery|prisons?|prisoners?|"
                 r"concentration|disput\w+|claimed by|occupied|occupation|annex\w+|militants?|terror\w*|insurgen\w+|rebels?|coup|refugees?|kill\w*|murder\w*|deaths?|died|dead|deadly|"
                 r"fatal\w*|disasters?|crash\w*|drown\w*|suicide|executed|execution|temples?|mosques?|church\w*|cathedrals?|monaster\w+|shrines?|pilgrim\w*|holy|sacred|"
                 r"goddess\w*|buddh\w+|hindu\w*|islam\w*|muslims?|christian\w*|jesus|prophet|tombs?|landslides?|earthquakes?|tsunamis?|famine|evacuat\w+|displaced|cemeter\w+|burial|polluted|pollution|poaching|"
                 r"dictator|regime|sovereignty|border dispute|kashmir|crimea|spratly|paracel|tibet\w*|xinjiang|sahara occidental|jerusalem|golan)\b", re.I)
HOLY = re.compile(r"^(temples?|mosques?|church\w*|cathedrals?|monaster\w+|shrines?|pilgrim\w*|holy|sacred|goddess\w*|buddh\w+|hindu\w*|islam\w*|muslims?|christian\w*|jesus|prophet|tombs?|burial|cemeter\w+)$", re.I)
BUILDING = re.compile(r"\b(temples?|mosques?|church(es)?|cathedrals?|shrines?|pagodas?)\b", re.I)          # these words may be used for such a building, and no others
BELIEF = re.compile(r"\b(pray\w*|worship\w*|faiths?|faithful|religio\w*|relics?|deit\w+|divine|bless\w*|ritual\w*|priests?|monks?|imams?|bishops?|popes?|allah|quran\w*|bible|biblical|shiva|vishnu|krishna|virgin|baptis\w+|sect|enlighten\w*|nirvana|heaven\w*|spiritual\w*|soul|mecca|destroyed|demolish\w*|convert\w*)\b", re.I)
OUT = re.compile(r"\b(president|government|communis\w+|coloni\w+|gods?|saints?|politic\w*|protest\w*|poverty|poor|danger\w*|threat\w*|endangered|flood\w*|armenian highlands?|humans?( \w+){0,3} (evolv\w+|evolution|originat\w+))\b", re.I)
DULL = re.compile(r"\b(breathtaking|stunning|paradise|hidden gem|must-see|nestled|picturesque|airport|population|inhabitants|people live|home to [\d,]+ people|tentative|municipality|administrative|census|hectares|located|situated|region)\b", re.I)
SUPER = re.compile(r"\b(\w+est|only|first|most|unique|never|always|every|best|top)\b", re.I)
FINE = {"best", "forest", "west", "rest", "guest", "honest", "interest", "harvest", "nest", "test", "request", "rainforest", "southwest", "northwest", "midwest", "quest", "chest"}


# ---------- the list ----------

def refresh(now: datetime) -> list[dict]:
    """A few thousand places in developing countries that have an article and a photo."""
    known, places, fails = robot.load("countries.json", {}), {}, 0
    for kind, q in KINDS.items():
        what = f"wdt:P31 wd:{q}" if q else "wdt:P1435 wd:Q9259"
        query = f"""SELECT ?item ?iso ?image ?links ?article WHERE {{
          ?item {what}; wdt:P17 ?c; wdt:P18 ?image; wikibase:sitelinks ?links. FILTER(?links >= {14 if kind in ('mountain', 'island', 'lake') else 8})
          ?c wdt:P297 ?iso. ?article schema:about ?item; schema:isPartOf <https://en.wikipedia.org/>. }}"""
        rows = []
        try:
            r = requests.get(SPARQL, params={"query": query, "format": "json"}, headers=robot.UA, timeout=70)
            r.raise_for_status()
            rows, fails = r.json()["results"]["bindings"], 0
        except (requests.RequestException, ValueError) as e:
            fails += 1
            print(f"  Wikidata, {kind}: {type(e).__name__} {getattr(e.response, 'status_code', '') if isinstance(e, requests.RequestException) else ''}")
            if fails == 2:                     # it is having a bad day: the shipped list is enough
                break
        for b in rows:
            i = b["item"]["value"].rsplit("/", 1)[1]
            x = places.setdefault(i, {"id": i, "kind": kind, "iso": set(), "links": int(b["links"]["value"]),
                                      "article": unquote(b["article"]["value"].rsplit("/wiki/", 1)[1]).replace("_", " "),
                                      "image": "File:" + unquote(b["image"]["value"].rsplit("/", 1)[1]).replace("_", " ")})
            x["iso"].add(b["iso"]["value"])
        print(f"{kind}: {len(rows)} found")
        time.sleep(3)
    good = []
    for x in places.values():
        if len(x["iso"]) == 1 and (iso := next(iter(x["iso"]))) in known and not BAD.search(x["article"]):      # one country only: no border arguments
            good.append({**x, "iso": iso})
    if len(good) > 50:
        good.sort(key=lambda x: -x["links"])
        robot.save("places.json", {"made": now.isoformat(timespec="seconds"), "places": good})
    return good


def places(now: datetime) -> list[dict]:
    """The shipped list, plus whatever Wikidata added."""
    out = [{"id": s.get("wd") or re.sub(r"\W+", "-", s["name"].lower()).strip("-"), "kind": s["kind"], "iso": s["iso"], "links": s["rank"],
            "article": "" if s.get("wd") else s["name"], "name": s["name"], "wd": s.get("wd", ""), "ok": s.get("ok", False)} for s in robot.load("seeds.json", [])]
    out = list({x["id"]: x for x in reversed(out)}.values())[::-1]
    have = {re.sub(r"\W", "", x["name"].lower()) for x in out} | {x["wd"] for x in out}
    for x in robot.load("places.json", {}).get("places", []):
        if x["id"] not in have and re.sub(r"\W", "", short_name(x["article"]).lower()) not in have:
            out.append({**x, "name": short_name(x["article"]), "wd": x["id"], "links": min(70, x["links"])})
    return out


# ---------- the facts ----------

def title_of(wd: str) -> str:
    """The name of the English Wikipedia article for a Wikidata number."""
    d = robot.wiki_get("https://www.wikidata.org/w/api.php", {"action": "wbgetentities", "format": "json", "ids": wd, "props": "sitelinks", "sitefilter": "enwiki"}).json()
    return ((d.get("entities") or {}).get(wd, {}).get("sitelinks") or {}).get("enwiki", {}).get("title", "")


def article(title: str) -> dict | None:
    ask = {"action": "query", "format": "json", "prop": "extracts|description|info|pageimages|pageprops", "explaintext": 1, "inprop": "url",
           "piprop": "name", "ppprop": "disambiguation|wikibase_item", "redirects": 1}
    p = next(iter(robot.wiki_get(WIKI, {**ask, "titles": title}).json()["query"]["pages"].values()))
    if "missing" in p or not p.get("extract"):                 # another spelling: take the best search result
        hit = (robot.wiki_get(WIKI, {"action": "query", "format": "json", "list": "search", "srsearch": title, "srlimit": 1}).json().get("query") or {}).get("search") or []
        if not hit:
            return None
        p = next(iter(robot.wiki_get(WIKI, {**ask, "titles": hit[0]["title"]}).json()["query"]["pages"].values()))
    if "disambiguation" in p.get("pageprops", {}) or not p.get("extract"):
        return None
    def tidy(x):
        x = re.sub(r"\s*\([^()]*\)", "", re.sub(r"\([^()]*\)", "", x))
        return re.sub(r"\s+", " ", re.sub(r"\s+([,.;])", r"\1", x)).strip()
    whole = re.split(r"\n=+ *(?:See also|References|Notes|Gallery|External links|Further reading) *=+", p["extract"])[0]
    return {"title": p["title"], "text": tidy(whole.split("\n=")[0]), "more": tidy(re.sub(r"\n=+[^=\n]+=+", " ", whole))[:9000], "about": p.get("description", ""), "url": p.get("fullurl", ""),
            "image": "File:" + p["pageimage"].replace("_", " ") if p.get("pageimage") else "", "wd": p.get("pageprops", {}).get("wikibase_item", "")}


def short_name(title: str) -> str:
    return re.sub(r"\s*\(.*?\)", "", title).split(",")[0].strip()


def numbers(s: str) -> set:
    return {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", s)}


def honest(words: str, facts: str, building: bool = False) -> bool:
    """Nothing that the article does not say: no new numbers, no new 'largest', nothing forbidden."""
    if BELIEF.search(words):
        return False
    if building:                                           # "this temple" is fine; what people believe is not our subject
        words = BUILDING.sub("building", words)
    if BAD.search(words) or OUT.search(words) or "http" in words or "#" in words:
        return False
    if not numbers(words) <= numbers(facts):
        return False
    have = facts.lower()
    return all(w.lower() in FINE or w.lower() in have for w in SUPER.findall(words))


def sentences(facts: str, room: int = 230) -> str:
    """The start of the article, in whole sentences."""
    out = ""
    for s in re.split(r"(?<=[a-z0-9)][.!?]) (?=[A-Z])", facts):
        if out and len(out) + len(s) > room:
            break
        out = f"{out} {s}".strip()
        if len(out) > room * .6:
            break
    return out if len(out) <= room + 60 else ""


ASK = ["Would you go there?", "Is it on your list now?", "Who would you take with you?", "Have you ever seen a place like this?", "Who is here from {c}? {f}"]
PLAIN = {"waterfall": "A waterfall worth a long trip", "national park": "Wild, green and beautiful", "lake": "Water, sky and silence", "island": "An island to dream about",
         "group of islands": "Islands to dream about", "desert": "Sand as far as you can see", "canyon": "Carved by time", "volcano": "A mountain made by fire", "mountain": "High, quiet and beautiful",
         "beach": "Sand, sun and sea", "cave": "Another world under the ground", "bay": "Where the land hugs the sea", "world heritage": "A treasure for the whole world", "temple": "Built by hand, long ago", "church": "Look up and be amazed", "mosque": "Color, light and patterns"}


# ---------- Gemini ----------

PROMPT = """You write short, happy Facebook posts for a page called The Better Nepal, which shows the beauty of the world with love from Nepal.
Readers are ordinary people in many countries, and many are still learning English.

PLACE: {name}, {country} ({kind})
ARTICLE (the only facts you may use):
{facts}

{n} photos follow, numbered from 1.

Answer in JSON:
{special}- fit: false if this place is mainly about religion, politics, war, a disputed area, a disaster or sadness, or is dull (a plain town, a company, a building nobody would travel for). Otherwise true.
- photo: the number of the most beautiful, eye-catching photo that really shows this place. It must be sharp and colorful, and must work when cut to a tall poster. Never a map, drawing, satellite picture, sign, black-and-white picture, picture with text on it, or picture where a person's face is easy to recognize. 0 if none is good.
  The words cover the lower third of the poster, so prefer photos whose subject is in the upper or middle part.
- left, top, right, bottom: a box around the whole main subject in that photo (an animal with its head, a boat, a peak, a waterfall), from 0 to 100, measured from the left and top edges.
- hook: the most surprising true thing about it, 3 to 9 words, at most 55 characters, no full stop. It must make a stranger think "Really?". Do not repeat the name, and do not just say what kind of place it is.
  Good hooks: "A desert that drinks fog", "Its name means cotton castle", "Pink water you can float on", "The sand here sings", "Penguins live on this beach", "You can see two oceans from here".
  Bad hooks: "One of the largest islands", "A cold desert and grassland region", "A beautiful lake in Pakistan", "Famous for its nature".
- text: one or two short sentences, at most 200 characters in total. One more fact that people would tell a friend: animals, colors, size compared with everyday things, how nature made it, what the name means, what you can do there.
  Never write about how many people live there, airports, hectares, official lists, districts, or where it is on the map. No advertising words such as "stunning", "breathtaking", "paradise" or "must-see".
- question: a short, easy, playful question about this place that everyone can answer, at most 60 characters. Not "Would you like to visit?".
Use a number, or a word such as "largest", "oldest", "only" or "first", only if the article says so. If the article is not sure (may, perhaps, legend, one study), show that doubt or choose another fact. Never write about where humans came from. No hashtags, no emoji, no dashes. Never mention politics, war, religion or anything sad."""
SPECIAL = """THIS PLACE IS SHOWN ONLY AS A BEAUTIFUL BUILDING. "fit" is true if the photos are beautiful, even though the building belongs to a religion.
Write only about how it looks, how and when it was built, its size, materials, colors, light, or a surprising detail of the architecture.
Never write about gods, prayer, worship, beliefs, holy people, ceremonies, rulers' wars, or whose place it was before. Do not name any religion.
Choose a photo of the building from outside or of its architecture, never people praying, statues being worshipped or a ceremony.

"""
SCHEMA = {"type": "OBJECT", "properties": {"fit": {"type": "BOOLEAN"}, "photo": {"type": "INTEGER"}, **{k: {"type": "INTEGER"} for k in ("left", "top", "right", "bottom")},
                                           "hook": {"type": "STRING"}, "text": {"type": "STRING"}, "question": {"type": "STRING"}},
          "required": ["fit", "photo", "hook", "text", "question"]}
MODELS: list[str] = []


def models(key: str) -> list[str]:
    """The newest Flash model, then the newest small one in reserve. Found each time, so nothing breaks when old ones retire."""
    if not MODELS:
        r = requests.get(f"{GEMINI}/models?pageSize=200", headers={"x-goog-api-key": key}, timeout=30)
        r.raise_for_status()
        names = [m["name"].split("/", 1)[1] for m in r.json().get("models", []) if "generateContent" in m.get("supportedGenerationMethods", [])]
        pool = [n for n in names if "gemini" in n and "flash" in n and not re.search(r"image|tts|live|audio|preview|exp|latest|thinking", n)] or [n for n in names if "flash" in n]
        rank = lambda n: [int(v) for v in re.findall(r"\d+", n.split("-flash")[0])] or [0]
        for group in ([n for n in pool if "lite" not in n], [n for n in pool if "lite" in n]):
            if group:
                MODELS.append(max(group, key=rank))
        print(f"Gemini models: {', '.join(MODELS)}")
    return MODELS


def ask(name: str, country: str, kind: str, facts: str, pics: list[Image.Image], note: str = "") -> dict | None:
    return call(PROMPT.format(name=name, country=country, kind=kind, facts=facts[:9000], n=len(pics), special=SPECIAL if kind in FAITH else "") + ("\n\n" + note if note else ""), pics, SCHEMA, .8)


def call(prompt: str, pics: list[Image.Image], schema: dict, warmth: float) -> dict | None:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return None
    parts = [{"text": prompt}]
    for n, im in enumerate(pics, 1):
        b = io.BytesIO()
        im.save(b, "JPEG", quality=80)
        parts += [{"text": f"Photo {n}:"}, {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(b.getvalue()).decode()}}]
    body = {"contents": [{"role": "user", "parts": parts}], "generationConfig": {"temperature": warmth, "responseMimeType": "application/json", "responseSchema": schema}}
    try:
        order = list(models(key))
    except (requests.RequestException, ValueError) as e:
        print(f"  Gemini: {type(e).__name__}")
        return None
    for name in order:
        for attempt in range(4 if name == order[-1] else 2):
            try:
                r = requests.post(f"{GEMINI}/models/{name}:generateContent", headers={"x-goog-api-key": key}, timeout=120, json=body)
                if r.status_code == 200:
                    return json.loads("".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"]))
                print(f"  {name} says {r.status_code}" + ("" if r.status_code in (429, 503) else f": {r.text[:160]}"))
                if r.status_code == 429 and name in MODELS and len(MODELS) > 1:
                    MODELS.remove(name)             # its free share for now is used up: go on with the other one
                    break
                if r.status_code < 500:
                    break
                time.sleep(20 * (attempt + 1))
            except (requests.RequestException, KeyError, IndexError, ValueError, TypeError) as e:
                print(f"  {name}: {type(e).__name__}")          # never print the address: be careful with keys
                time.sleep(5)
    return None


def choose(subject: str, country: str, pics: list[Image.Image], names: list[str] = ()) -> tuple[int, list | None]:
    """Which photo makes the best poster? (number, where the subject is). Number 0: none of them."""
    if pics:
        got = call(f"""These {len(pics)} photos are numbered from 1. Choose the best one for a tall Facebook poster about {country}.
Subject: {subject}
{"File names: " + "; ".join(f"{n}. {x[5:125]}" for n, x in enumerate(names, 1)) if names else ""}
It must clearly show the subject (the right animal species, the right place), have no other main subject, be sharp, bright and colorful, and make people stop scrolling. An animal should be wild-looking, with its whole head visible, and no cage or fence.
Avoid maps, signs, text, black-and-white or very dark photos, and close, recognizable faces of people.
If no photo truly shows the subject, answer photo 0. Never choose another animal or another place.
Answer in JSON: photo (its number, or 0), x and y (where the main subject is, for an animal its head, 0 to 100, left to right and top to bottom).""", pics,
                   {"type": "OBJECT", "properties": {k: {"type": "INTEGER"} for k in ("photo", "x", "y")}, "required": ["photo", "x", "y"]}, .2)
        if got and got.get("photo") == 0:
            return 0, None
        if got and 1 <= int(got.get("photo") or 0) <= len(pics):
            return int(got["photo"]), [min(1, max(0, int(got[k]) / 100)) for k in ("x", "y")]
    return 1, None


# ---------- photos ----------

def colorful(im: Image.Image) -> float:
    """How lively a photo is; used when Gemini cannot choose."""
    import numpy as np
    a = np.asarray(im.resize((120, 90)).convert("RGB"), dtype=float)
    rg, yb = a[..., 0] - a[..., 1], (a[..., 0] + a[..., 1]) / 2 - a[..., 2]
    return float((rg.std() ** 2 + yb.std() ** 2) ** .5 + .3 * (rg.mean() ** 2 + yb.mean() ** 2) ** .5 + .15 * a.std())


def photos_for(name: str, image: str, country: str, title: str = "") -> list[dict]:
    """Photos from the place's own article, and photos that photographers voted for. Works without the search too."""
    key = max(re.findall(r"\w+", name), key=len).lower()
    main = robot.one(image) if image else None
    out = [main] if main else []
    def add(found):
        out.extend(c for c in found if key in c["title"].lower() and c["title"] not in {o["title"] for o in out})
    for query in (f"{name} {country}{robot.PRIZED}", f'"{name}"'):
        try:
            if len(out) < 5:
                add(robot.search(query, 5))
        except robot.Busy:
            if not robot.NO_SEARCH:
                raise
    if len(out) < 6 and title:
        add(robot.from_articles(title, re.escape(key), 6))
    return out[:6]


# ---------- one new story ----------

ALSO = {"TR": ["Turkey", "Turkish"], "CV": ["Cape Verde"], "CD": ["Congo"], "CG": ["Congo"], "CI": ["Côte d'Ivoire"], "KR": ["Korea"], "TL": ["East Timor"], "SZ": ["Swaziland"], "GM": ["Gambia"], "CN": ["Chinese"], "MM": ["Burma"]}


def build(x: dict, rnd: random.Random):
    """(story, photo, credit), or a reason why this place is not used."""
    land = robot.load("countries.json", {})[x["iso"]]
    title = title_of(x["wd"]) if x["wd"] and not x["article"] else x["article"]
    a = article(title) if title else None
    if not a:
        return "no article"
    name = short_name(a["title"])
    if not any(w.lower() in f"{a['text']} {a['about']}".lower() for w in [land["name"], *ALSO.get(x["iso"], [])]):
        return f"the article does not name {land['name']}"
    if any(re.sub(r"\W", "", name.lower()) == re.sub(r"\W", "", s["number"].lower()) for s in robot.load("auto.json", []) + robot.load("stories.json", []) if s["id"] != f"auto-{x['id']}"):
        return "already shown under another name"
    if len(a["text"]) < 150 or not a["url"]:
        return "article too short"
    bad = [] if x.get("ok") else [m for m in BAD.finditer(f"{a['about']} {a['text']}") if not HOLY.match(m.group(0))]       # an old town may have a church
    if m := next(iter(bad), None):
        return f"not for this page ({m.group(0)})"
    full, name = name, re.sub(r" (National Park|National Reserve|Biosphere Reserve|Conservation Area)$", "", name) if len(name) > 18 and not re.match(r"(Volcanoes|Lakes?|Mountains?|Glaciers?|Islands?|Coastal|Central|Northern|Southern|Eastern|Western) National", name) else name
    if len(name) > 30 or not re.search(r"[A-Za-z]", name):
        return "name too long"
    found = photos_for(full, a["image"], land["name"], a["title"])
    if not found:
        return "no free photo"
    small = []
    for c in found:
        small.append(robot.fetch(c["image"]))
    facts = a["more"] or a["text"]
    got = ask(name, land["name"], x["kind"], facts, small)
    focus, box, by_ai = [.5, .5], None, False
    if got:
        if not got.get("fit"):
            return "Gemini: not a good fit"
        n = int(got.get("photo") or 0)
        if not 1 <= n <= len(found):
            return "Gemini: no good photo"
        try:
            l, t, r, b = (min(1, max(0, int(got[k]) / 100)) for k in ("left", "top", "right", "bottom"))
            if r - l > .03 and b - t > .03:
                box, focus = [l, t, r, b], [round((l + r) / 2, 3), round((t + b) / 2, 3)]
        except (KeyError, TypeError, ValueError):
            pass
        def clean(g):
            return [re.sub(r"\s*[—–]\s*", ", ", re.sub(r"\s+", " ", str(g.get(k, "")))).strip() for k in ("hook", "text", "question")]
        def wrong(hook, text, q):
            if not (8 <= len(hook) <= 62 and 20 <= len(text) <= 240 and 5 <= len(q) <= 75):
                return "too long or too short"
            if m := DULL.search(f"{hook} {text} {q}"):
                return f"dull word: {m.group(0)}"
            return "" if honest(f"{hook} {text} {q}", f"{name} {land['name']} {facts}", x["kind"] in FAITH) else "it says something that is not in the article, or something sad"
        hook, text, q = clean(got)
        hook, why = hook.rstrip("."), wrong(hook.rstrip("."), text, q)
        if why:                                  # one more chance, with the reason
            again = ask(name, land["name"], x["kind"], facts, small[n - 1:n], f'Your last answer was refused ({why}): "{hook}" / "{text}" / "{q}". Write a better one.')
            if again:
                h2, t2, q2 = clean(again)
                if not wrong(h2.rstrip("."), t2, q2):
                    hook, text, q, why = h2.rstrip("."), t2, q2, ""
        by_ai = not why
        if not by_ai:
            print(f"  {name}: caption failed the check, using the article's own words ({hook} | {text})"[:300])
    else:
        n = max(range(len(small)), key=lambda i: colorful(small[i])) + 1
    if not by_ai and x.get("ok"):
        raise RuntimeError("no good words today")          # never the article's own words for these: it stays in the list
    if not by_ai:
        hook, text = PLAIN[x["kind"]], sentences(a["text"])
        q = rnd.choice(ASK).format(c=land["name"], f=land["flag"])
        if not text:
            return "no short text"
    credit = {k: found[n - 1][k] for k in ("title", "page", "by", "license")}
    story = {"id": f"auto-{x['id']}", "country": land["name"], "flag": land["flag"], "number": name, "full": full, "number_label": "", "headline": hook, "text": text, "question": q,
             "hello": "", "icon": ICON[x["kind"]], "source": "Wikipedia", "source_url": a["url"], "photo": {"focus": focus, **({"box": box} if box else {})}, "topic": "place", "kind": x["kind"]}
    if not by_ai:
        story.update(source="Wikipedia (text CC BY-SA 4.0)", source_short="Wikipedia")
    photo = robot.fetch(robot.large(credit["title"]))
    photo.thumbnail((2700, 2700), Image.LANCZOS)
    if min(photo.size) < 900:
        return "photo too small"
    return story, photo, credit


def order(now: datetime, rnd: random.Random) -> list[dict]:
    """Famous places a little earlier, a new country each time, not the same kind twice in a row."""
    done = robot.load("auto.json", [])
    old = re.compile(r"\((temples?|mosques?|church\w*|cathedrals?|monaster\w+|shrines?|buddh\w+|hindu\w*)\)", re.I)
    bad = {i for i, why in robot.load("rejected.json", {}).items() if not old.search(why)}            # refused under the old rule: try again
    seen = {s["id"] for s in done}
    latest = [s["country"] for s in done[-14:]]
    kinds = [s.get("kind") for s in done[-2:]]
    lands = robot.load("countries.json", {})
    hand = [re.sub(r"\W", "", s["number"].lower()) for s in robot.load("stories.json", []) if s["topic"] == "place"]
    faith = [s.get("kind") for s in done if s.get("kind") in FAITH]
    rest = any(k in FAITH for k in [s.get("kind") for s in done[-11:]])          # at most one such building in twelve places
    rich = any(c.get("rich") for c in lands.values() if c["name"] in latest[-4:])   # at most one rich country in five
    pool = []
    for x in places(now):
        if x["kind"] in FAITH and (rest or x["kind"] == (faith or [""])[-1]) or rich and lands[x["iso"]].get("rich"):
            continue
        if f"auto-{x['id']}" in bad or any(h in re.sub(r"\W", "", x["name"].lower()) for h in hand):
            continue
        c = lands[x["iso"]]["name"]
        pool.append((x["links"] * rnd.uniform(.35, 1) * (.02 if c in latest else 1) * (.3 if x["kind"] in kinds else 1), x["id"], x))
    new = [x for _, _, x in sorted((p for p in pool if f"auto-{p[1]}" not in seen), key=lambda p: (-p[0], p[1]))]
    # every place has been shown: start again with the ones shown longest ago (new photo choice, new words)
    when = {i: p["time"] for i, p in robot.load("posted.json", {}).items()}
    again = sorted((x for _, i, x in pool if f"auto-{i}" in seen), key=lambda x: when.get(f"auto-{x['id']}", ""))
    return new + again


def new_story(now: datetime | None = None, tries: int = 14):
    """The next automatic story, or None. Places that do not work are remembered and not tried again."""
    now = now or datetime.now(timezone.utc)
    rnd, bad = random.Random(now.isoformat()), robot.load("rejected.json", {})
    result, trouble = None, 0
    for x in order(now, rnd)[:tries]:
        try:
            got = build(x, rnd)
        except robot.Busy as e:
            print(f"  {e}")
            break
        except Exception as e:  # noqa: BLE001  (network trouble: not the place's fault, so it stays in the list)
            print(f"  {x['name']}: {type(e).__name__}" + (f" ({e})" if isinstance(e, RuntimeError) else ""))
            trouble += 1
            if trouble > 4:
                break
            continue
        if isinstance(got, str):
            print(f"  skipped {x['name']}: {got}")
            bad[f"auto-{x['id']}"] = got[:60]
            continue
        result = got
        break
    robot.save("rejected.json", bad)
    return result


def samples(count: int) -> None:
    """Posters to look at. They count as nothing: the places can still be posted later."""
    folder = robot.ROOT / "samples"
    folder.mkdir(exist_ok=True)
    for old in folder.glob("*.jpg"):
        old.unlink()
    keep, lines = robot.load("auto.json", []), []
    for n in range(count):
        got = new_story(datetime.now(timezone.utc))
        if not got:
            break
        s, photo, credit = got
        robot.save("auto.json", robot.load("auto.json", []) + [s])
        robot.card(s, photo, credit).save(folder / f"{n + 1:02}-{s['id']}.jpg", quality=90)
        lines.append(robot.caption(s, credit))
        print(f"sample {n + 1}: {s['number']}, {s['country']}")
    robot.save("auto.json", keep)
    (folder / "captions.txt").write_text("\n\n==========\n\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1:2] == ["samples"]:
        samples(int(sys.argv[2]) if len(sys.argv) > 2 else 12)
    else:
        print(len(refresh(datetime.now(timezone.utc))), "places from Wikidata;", len(places(datetime.now(timezone.utc))), "in all")
