"""21st Century Stats: two videos a week, made from real data.

    python run.py check              which topics have good data today? (writes report.txt)
    python run.py preview [topic] [race|mystery|duel]     make video.mp4, upload nothing
    python run.py post               make the next video and upload it (only if YOUTUBE is on)
"""
from __future__ import annotations
import json, os, sys, time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import requests
import data, story
from data import Hold

HERE = Path(__file__).parent
KINDS = ["race", "mystery", "duel"]
LINK = {"wb": "https://data.worldbank.org/indicator/{}", "owid": "https://ourworldindata.org/grapher/{}", "energy": "https://github.com/owid/energy-data", "football": "https://github.com/martj42/international_results"}
TAGS = {"nature": "#nature #forest", "energy": "#energy #climate", "people": "#people #world", "tech": "#technology #internet", "money": "#economy #economics", "food": "#food #farming", "sport": "#football #worldcup"}
load = lambda n, d: json.loads((HERE / n).read_text(encoding="utf-8")) if (HERE / n).exists() else d
save = lambda n, d: (HERE / n).write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def people() -> dict:
    return data.world_bank("SP.POP.TOTL")


def build(t: dict, kind: str, pop: dict, today: date, seed: int) -> dict | None:
    return story.tell(t, data.clean(t, data.load(t, today), pop, today), kind, pop, seed)


def order(topics: list, done: list) -> list:
    """What comes next: never the same subject twice in a row, the topic shown longest ago first, and the kinds take turns."""
    cats = [d["cat"] for d in done]; last = {d["id"]: n for n, d in enumerate(done)}; pairs = {(d["id"], d["kind"]) for d in done}
    used = lambda k: max((n for n, d in enumerate(done) if d["kind"] == k), default=-1)
    seen = lambda c: max((n for n, x in enumerate(cats) if x == c), default=-1)
    out = []
    for t in sorted(topics, key=lambda t: (last.get(t["id"], -1), seen(t["cat"]))):
        if cats and t["cat"] == cats[-1]: continue
        ks = sorted(KINDS, key=used)
        fresh = [k for k in ks if (t["id"], k) not in pairs]
        out += [(t, k) for k in (fresh or ks)]
    return out


def describe(ep: dict, t: dict) -> str:
    lines = [s["say"] for s in ep["script"] if s.get("scene") != "end" and not s["say"].startswith("Did you guess")]
    if ep["kind"] != "mystery": lines = lines[:1] + lines[-2:]
    else: lines = ["One country is hidden. Can you guess it before the end?"]
    return "\n".join([" ".join(lines), "", f"{t['next']} 👇", "", f"📊 Source: {t['by']}", LINK[t["src"]].format(t["code"]), " ".join(x for x in [ep["note"] + "." if ep["note"] else "", ep["small"]] if x),
                      "Countries: members of the United Nations." if t["src"] != "football" else "Men's national teams.", "The bars glide between yearly numbers; that movement is animation.", "The numbers come straight from the source. The voice is made by a computer.", "",
                      f"#21stCenturyStats #data #statistics {TAGS[t['cat']]} #shorts"])


def for_facebook(ep: dict, t: dict, link: str) -> str:
    """The words for The Better Nepal, which shares the video one day later."""
    return "\n\n".join([f"📊 {ep['title']}", ("Watch to the end for the answer! " if ep["kind"] == "mystery" else "") + f"{t['next']} 👇", "With love from Nepal 🇳🇵",
                        f"#Data #DidYouKnow {' '.join('#' + w[1:].capitalize() for w in TAGS[t['cat']].split())} #TheBetterNepal #Nepal", f"Source: {t['by']}\nVideo: 21st Century Stats, {link}"])


# ---------- YouTube ----------
def token() -> str:
    r = requests.post("https://oauth2.googleapis.com/token", timeout=60, data={"client_id": os.environ["YT_CLIENT_ID"].strip(), "client_secret": os.environ["YT_CLIENT_SECRET"].strip(), "refresh_token": os.environ["YT_REFRESH_TOKEN"].strip(), "grant_type": "refresh_token"})
    d = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200 or "access_token" not in d:
        raise SystemExit(f"::error::Google did not accept the YouTube keys: {d.get('error', r.status_code)} {d.get('error_description', '')}")
    return d["access_token"]


def reason(r) -> str:
    try: e = r.json()["error"]; return f"{r.status_code} {e.get('message', '')} ({(e.get('errors') or [{}])[0].get('reason', '')})"
    except (ValueError, KeyError, TypeError, IndexError): return str(r.status_code)


def upload(mp4: Path, title: str, text: str, tags: list, privacy: str, thumb: Path | None) -> str:
    head = {"Authorization": f"Bearer {token()}"}; size = mp4.stat().st_size
    body = {"snippet": {"title": title[:100], "description": text[:4900], "tags": tags, "categoryId": "27", "defaultLanguage": "en", "defaultAudioLanguage": "en"}, "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False, "license": "youtube", "embeddable": True}}
    r = requests.post("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status", timeout=60, json=body, headers={**head, "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)})
    if r.status_code != 200 or "Location" not in r.headers:
        raise SystemExit(f"::error::YouTube did not start the upload: {reason(r)}")
    where, sent = r.headers["Location"], 0
    for n in range(6):                                     # if the line drops, go on from where it stopped: never a second video
        try:
            r = requests.put(where, timeout=600, data=mp4.read_bytes()[sent:], headers={**head, "Content-Type": "video/mp4", "Content-Range": f"bytes {sent}-{size - 1}/{size}"})
            if r.status_code in (200, 201): break
            if r.status_code < 500 and r.status_code != 308: raise SystemExit(f"::error::YouTube refused the video: {reason(r)}")
        except requests.RequestException as e: print(f"  upload: {type(e).__name__}")
        time.sleep(10 * (n + 1))
        try: q = requests.put(where, timeout=60, headers={**head, "Content-Range": f"bytes */{size}"})
        except requests.RequestException: continue
        if q.status_code in (200, 201): r = q; break
        sent = int(q.headers["Range"].split("-")[1]) + 1 if q.status_code == 308 and "Range" in q.headers else 0
    else: raise SystemExit("::error::The upload did not finish.")
    vid = r.json()["id"]
    if thumb:
        try: q = requests.post(f"https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId={vid}", timeout=120, data=thumb.read_bytes(), headers={**head, "Content-Type": "image/jpeg"}); print("cover picture:", "set" if q.status_code == 200 else f"not set, {reason(q)}")
        except requests.RequestException as e: print(f"cover picture: {type(e).__name__}")
    return vid


# ---------- what to do ----------
def check(today: date) -> int:
    pop, out = people(), []
    for t in load("topics.json", []):
        try:
            d = data.clean(t, data.load(t, today), pop, today); kinds = [k for k in KINDS if story.tell(t, d, k, pop, 1)]
            out.append(f"OK    {t['id']}: {d['years'][0]}-{d['years'][-1]}, {len(d['data'])} countries, {', '.join(kinds)}. Top: " + ", ".join(f"{data.LANDS['names'][c]} {story.short(d['data'][c][-1], t['fmt'])}" for c in d["top"][:5]))
            for k in kinds:
                e = story.tell(t, d, k, pop, 1); out.append(f"      [{k}] {e['title']} || " + " | ".join(s["say"] for s in e["script"][1:-1]))
        except Hold as e: out.append(f"HOLD  {t['id']}: {e}")
        print(out[-1][:200] if out[-1].startswith("HOLD") else f"OK    {t['id']}")
    (HERE / "report.txt").write_text(f"{today}\n" + "\n".join(out) + "\n", encoding="utf-8")
    return 0


def make(want: str, kind: str, today: date, done: list):
    import video
    topics, pop = load("topics.json", []), people(); held = []
    line = [(t, k) for t in topics if t["id"] == want for k in ([kind] if kind else KINDS)] if want else [(t, k) for t, k in order(topics, done) if not kind or k == kind]
    bad = set()
    for t, k in line:
        if t["id"] in bad: continue
        try:
            ep = build(t, k, pop, today, len(done) + 1)
            if not ep: continue
        except Hold as e:
            bad.add(t["id"]); held.append(f"{t['id']}: {e}"); print("held back,", held[-1]); continue
        if k == "mystery" and not want and ep["hidden"] in [d.get("winner") for d in done if d["kind"] == "mystery"][-6:]:
            continue                                       # the same answer again would be too easy
        print(f"making: {ep['title']} [{k}]")
        n = video.make(ep, str(HERE / "video.mp4"), len(done) + 1)
        if not 20 <= n <= 175: print(f"  {n:.0f} seconds is not right for a Short"); continue
        video.frame(*video.JOB, 45).resize((1080, 1920)).save(HERE / "cover.jpg", quality=92)
        (HERE / "video.txt").write_text(ep["title"] + "\n\n" + describe(ep, t) + "\n\n" + "\n".join(s["say"] for s in ep["script"]) + "\n", encoding="utf-8")
        return ep, t, n
    raise SystemExit("::error::No topic has good data today.\n" + "\n".join(held))


def post(now: datetime, privacy: str = "") -> int:
    done = load("posted.json", []); mode = privacy or os.environ.get("YOUTUBE", "").strip().lower(); mode = "public" if mode == "on" else mode
    if mode not in ("public", "private", "unlisted"):
        print("YOUTUBE is off. Nothing to do."); return 0
    if not privacy and done and now - datetime.fromisoformat(done[-1]["time"]) < timedelta(hours=60):
        print("This week's video is already up. Nothing to do."); return 0
    token()                                                # do the keys work? ask before the long work
    ep, t, n = make("", "", now.date(), [d for d in done if d["privacy"] == "public"])
    vid = upload(HERE / "video.mp4", ep["title"], describe(ep, t), ["statistics", "data", "countries", "world", t["cat"], "nepal"], mode, HERE / "cover.jpg")
    save("posted.json", done + [{"time": now.isoformat(timespec="seconds"), "id": ep["id"], "kind": ep["kind"], "cat": ep["cat"], "winner": ep["top"][0], "title": ep["title"], "video": f"https://youtu.be/{vid}", "privacy": mode, "seconds": round(n), "text": for_facebook(ep, t, f"https://youtu.be/{vid}")}])
    print(f"Uploaded ({mode}): {ep['title']} https://youtu.be/{vid}")
    return 0


if __name__ == "__main__":
    a = sys.argv[1:] + ["", "", ""]; now = datetime.now(timezone.utc)
    if a[0] == "check": sys.exit(check(now.date()))
    if a[0] == "preview": e, _, n = make(a[1], a[2], now.date(), load("posted.json", [])); print(f"video.mp4, {n:.0f} seconds"); sys.exit(0)
    if a[0] == "post": sys.exit(post(now, a[1]))
    print(__doc__)
