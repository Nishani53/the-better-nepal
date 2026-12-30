"""Reels for The Better Nepal, three a week. Two kinds, both made from the stories and photos already here:

    guess   "Can you guess this country?" three clues, a hidden photo that gets clearer, 3-2-1, the answer
    three   three amazing places; which one would you visit?

    python reel.py preview [id]     make reel-preview.mp4, post nothing
    python reel.py post             post the next one

The music is made by this program (hand drum and bamboo flute sounds), so there is nothing to license.
"""
from __future__ import annotations

import json
import math
import os
import random
import subprocess
import sys
import time
import wave
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageOps

import robot
from robot import LOOK, even, fit, flags_of, font

W, H, FPS, SR = 1080, 1920, 30, 44100
SAFE = 330                       # Facebook covers the bottom with its own text and buttons
GAP = timedelta(hours=40)
BPM = 104
BEAT = 60 / BPM
HOOK, CLUE, COUNT, SHOW, END = 4 * BEAT, 7 * BEAT, 6 * BEAT, 13 * BEAT, 5 * BEAT      # guess
PLACE = 9 * BEAT                                                                     # three


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def out(x):
    return 1 - (1 - clamp(x)) ** 3


def pop(x):
    """Grow, go a little too far, settle."""
    x = clamp(x)
    return 1 + 2.2 * (x - 1) ** 3 + 1.2 * (x - 1) ** 2 if x < 1 else 1.0


# ---------- drawing ----------

def cover(photo: Image.Image, focus) -> Image.Image:
    """Photo cut to the phone's shape, a bit larger so that it can move."""
    return robot.lively(ImageOps.fit(photo, (int(W * 1.16), int(H * 1.16)), Image.LANCZOS, centering=focus))


def moving(big: Image.Image, k: float, way: int = 1) -> Image.Image:
    """Slow zoom and drift."""
    z = 1.155 - .125 * k if way > 0 else 1.03 + .125 * k
    w, h = W * z, H * z
    x = (big.width - w) * (.5 + .4 * way * (k - .5))
    y = (big.height - h) / 2
    return big.resize((W, H), Image.BILINEAR, box=(x, y, x + w, y + h))


def mosaic(big: Image.Image, block: int) -> Image.Image:
    small = big.resize((max(2, big.width // block), max(2, big.height // block)), Image.BOX)
    return small.resize(big.size, Image.NEAREST)


def veil(color: str, top: int, solid: int, strength=1.0) -> Image.Image:
    col = Image.new("L", (1, H))
    for y in range(H):
        k = clamp((y - top) / (solid - top))
        col.putpixel((0, y), int(255 * strength * k * k * (3 - 2 * k)))
    im = Image.new("RGBA", (W, H), color)
    im.putalpha(col.resize((W, H)))
    return im


def sprite(w: int, h: int, draw) -> Image.Image:
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw(ImageDraw.Draw(im), im)
    return im


def text_sprite(lines, f, fill, gap=1.05, align="l", shadow=True) -> Image.Image:
    d = ImageDraw.Draw(Image.new("L", (1, 1)))
    w = int(max(d.textlength(x, font=f) for x in lines)) + 80
    step = int(f.size * gap)
    h = step * len(lines) + int(f.size * .55) + 60
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    def put(dr, col, dy=0):
        for k, x in enumerate(lines):
            dr.text((40 if align == "l" else w / 2, 30 + f.size + k * step + dy), x, font=f, fill=col, anchor="ls" if align == "l" else "ms")
    if shadow:
        put(ImageDraw.Draw(im), (0, 0, 0, 190), 5)
        im = im.filter(ImageFilter.GaussianBlur(13))
    put(ImageDraw.Draw(im), fill)
    return im


def put(im: Image.Image, sp: Image.Image, cx: float, cy: float, scale=1.0, alpha=1.0, angle=0.0):
    if alpha <= 0 or scale <= .02:
        return
    if abs(scale - 1) > .003:
        sp = sp.resize((max(1, int(sp.width * scale)), max(1, int(sp.height * scale))), Image.BILINEAR)
    if angle:
        sp = sp.rotate(angle, Image.BICUBIC, expand=True)
    mask = sp.getchannel("A")
    if alpha < .997:
        mask = mask.point(lambda v: int(v * alpha))
    im.paste(sp, (int(cx - sp.width / 2), int(cy - sp.height / 2)), mask)


def flag_sprite(code: str, size: int) -> Image.Image:
    holder = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    flag = robot.flag_image(code)
    big = 512
    ground = Image.new("RGBA", (big, big), "white")
    side = 348 if code == "np" else big
    ground.alpha_composite(flag.resize((side, side), Image.LANCZOS), ((big - side) // 2 + (46 if code == "np" else 0), (big - side) // 2))
    disc = Image.new("L", (big, big), 0)
    ImageDraw.Draw(disc).ellipse((0, 0, big - 1, big - 1), fill=255)
    holder.paste("white", (0, 0), disc.resize((size, size), Image.LANCZOS))
    inner = int(size * .9)
    holder.paste(ground.resize((inner, inner), Image.LANCZOS), ((size - inner) // 2,) * 2, disc.resize((inner, inner), Image.LANCZOS))
    return holder


def flag_colors(code: str) -> list:
    im = robot.flag_image(code)
    bg = Image.new("RGBA", im.size, "white")
    bg.alpha_composite(im)
    q = bg.convert("RGB").quantize(5).convert("RGB").getcolors(70000)
    return [c for _, c in sorted(q, reverse=True)[:4]] + [robot.rgb("#ffd22e")]


def confetti(im, t: float, colors, seed=3):
    """Paper in the colours of the flag."""
    if not 0 <= t < 4.5:
        return
    rnd, d = random.Random(seed), ImageDraw.Draw(im)
    for _ in range(130):
        x0, vx, vy = W / 2 + rnd.uniform(-200, 200), rnd.uniform(-560, 560), rnd.uniform(-1750, -500)
        spin, s, c = rnd.uniform(3, 11), rnd.uniform(12, 27), rnd.choice(colors)
        x, y = x0 + vx * t * (1 - .1 * t), 820 + vy * t + 950 * t * t
        if y > H + 40:
            continue
        a = spin * t + x0
        wx, hy = s * abs(math.cos(a)) + 3, s * .62
        dx, dy = math.cos(a * .5), math.sin(a * .5)
        d.polygon([(x - wx * dx - hy * dy, y - wx * dy + hy * dx), (x + wx * dx - hy * dy, y + wx * dy + hy * dx),
                   (x + wx * dx + hy * dy, y + wx * dy - hy * dx), (x - wx * dx + hy * dy, y - wx * dy - hy * dx)], fill=c)


BAND = None


def dress(im, k: float):
    """The woven band and the page's name, always there."""
    global BAND
    if BAND is None:
        BAND = (robot.dhaka(W, 54), text_sprite(["The Better Nepal"], font("baloo-2-800", 46), "white", align="m"))
    im.paste(BAND[0], (0, 0))
    put(im, BAND[1], W / 2, 118)
    ImageDraw.Draw(im).rectangle((0, 54, int(W * k), 62), fill="#ffd22e")


def frames_guess(reel, S, P):
    s = S[reel["story"]]
    deep, bright = LOOK[s["topic"]]
    big = cover(P[s["id"]], tuple(s["photo"].get("focus") or credit_of(s).get("focus") or (.5, .5)))
    hidden = [mosaic(robot.ImageEnhance.Color(big).enhance(1.5), b) for b in (118, 82, 54, 34)]
    mark = text_sprite(["?"], font("anton", 330), "#ffd22e", align="m")
    dark, low, night = veil("#05070d", -900, 1700, .45), veil(deep, 760, 1420), veil(deep, -500, 900, .8)
    total = HOOK + 3 * CLUE + COUNT + SHOW + END
    d = ImageDraw.Draw(Image.new("L", (1, 1)))
    hook = [text_sprite([w], fit(d, w, "anton", 330, W - 130), c, align="m") for w, c in (("GUESS", "#ffd22e"), ("THE COUNTRY", "white"))]
    sub = text_sprite(["3 clues. No searching!"], font("baloo-2-700", 66), "white", align="m")
    cards = []
    for n, c in enumerate(reel["clues"]):
        f = font("baloo-2-700", 70)
        lines = even(d, c, f, 730)
        h = max(196, 80 + 76 * len(lines))
        def draw(dr, im, n=n, lines=lines, h=h, f=f):
            dr.rounded_rectangle((0, 0, 979, h - 1), 48, fill="#ffffff")
            dr.ellipse((34, h / 2 - 58, 150, h / 2 + 58), fill=("#e8192c", "#ff8a00", "#0f9d58")[n])
            dr.text((92, h / 2 + 4), str(n + 1), font=font("anton", 74), fill="white", anchor="mm")
            for k, ln in enumerate(lines):
                dr.text((186, h / 2 + (k - (len(lines) - 1) / 2) * 76 + 5), ln, font=f, fill="#12151f", anchor="lm")
        cards.append(sprite(980, h, draw))
    title = text_sprite(["Can you guess it?"], font("baloo-2-800", 84), "white", align="m")
    digits = [text_sprite([str(n)], font("anton", 620), "#ffd22e", align="m") for n in (3, 2, 1)]
    write = text_sprite(["Write your answer now!"], font("baloo-2-800", 78), "white", align="m")
    codes = flags_of(s)
    flags = [flag_sprite(c, 270) for c in codes]
    colors = [c for code in codes for c in flag_colors(code)]
    name = s["country"].upper()
    nm = text_sprite([name], fit(d, name, "anton", 330, W - 110), bright, align="m")
    a, *b = s["number"].split(" → ")
    big_line = (f"{a} to {b[0]}" if b else a) if s["topic"] != "place" else s["number"]
    fact = text_sprite([big_line], fit(d, big_line, "baloo-2-800", 118, W - 150), "white", align="m")
    lab = s["number_label"] if s["topic"] != "place" else s["headline"]
    label = text_sprite(even(d, lab, font("mukta-600", 54), W - 170), font("mukta-600", 54), "white", align="m", gap=1.15)
    c = credit_of(s)
    small = [f"Source: {s.get('source_short') or s['source']}"] + ([f"Photo: {c['by'][:44]}"] if c.get("by") else []) + ([f"{c['license']}, Wikimedia Commons"] if c.get("license") else [])
    credit = text_sprite(small, font("mukta-600", 33), "white", align="m", gap=1.25)
    love = text_sprite(["With love from Nepal"], font("baloo-2-800", 92), "white", align="m")
    ask = text_sprite(["Did you get it right?"], font("baloo-2-800", 92), bright, align="m")
    np_flag = flag_sprite("np", 230)
    ys, y = [], 450
    for c in cards:
        ys.append(y + c.height / 2)
        y += c.height + 40
    t_count = HOOK + 3 * CLUE
    t_show = t_count + COUNT
    t_end = t_show + SHOW
    for i in range(int(total * FPS)):
        t = i / FPS
        if t < t_show:
            stage = 0 if t < HOOK else min(3, int((t - HOOK) / CLUE) + (1 if t >= t_count else 0))
            im = moving(hidden[stage], t / t_show)
            im.paste(dark, (0, 0), dark)
        else:
            im = moving(big, clamp((t - t_show) / (SHOW + END)), -1)
            im.paste(low, (0, 0), low)
        if t < HOOK:
            leave = 1 - clamp((t - HOOK + .25) / .25)
            put(im, hook[0], W / 2, 690, .55 + .45 * pop(.45 + t / .3), leave)      # readable from the first frame
            put(im, hook[1], W / 2, 990, .6 + .4 * pop(.3 + t / .35), leave)
            put(im, sub, W / 2, 1200, 1, clamp((t - .5) / .25) * leave)
        elif t < t_show:
            k = t - HOOK
            shrink = clamp((t - t_count) / .3)
            if shrink < 1:
                put(im, title, W / 2, 330, 1, out(k / .3) * (1 - shrink))
            for n, c in enumerate(cards):
                q = (k - n * CLUE) / .45
                if q > 0 and shrink < 1:
                    put(im, c, W / 2 + (1 - pop(q)) * (900 if n % 2 else -900), ys[n], 1, 1 - shrink, (1 - out(q)) * (6 if n % 2 else -6))
            if shrink < 1:
                put(im, mark, W / 2, max(1500, y + 150), .92 + .08 * math.sin(k * 2 * math.pi / BEAT / 2), out(k / .4) * (1 - shrink), 7 * math.sin(k * 2.2))
            if t >= t_count:
                q = (t - t_count) / (2 * BEAT)
                n, r = min(2, int(q)), q - min(2, int(q))
                put(im, digits[n], W / 2, 860, .6 + .5 * pop(r * 4) - .1 * r, 1 - clamp((r - .82) / .18))
                put(im, write, W / 2, 1390, 1, out((t - t_count) / .3))
        else:
            k = t - t_show
            e = clamp((t - t_end) / .3)
            for n, fl in enumerate(flags):
                put(im, fl, W / 2 + (n - (len(flags) - 1) / 2) * 250, 872, pop(k / .4), 1 - e)
            put(im, nm, W / 2, 1185, .4 + .6 * pop((k - .1) / .4), clamp((k - .1) / .1) * (1 - e))
            put(im, fact, W / 2, 1400, 1, out((k - 4 * BEAT) / .35) * (1 - e))
            put(im, label, W / 2, 1500 + label.height * .12, 1, out((k - 5 * BEAT) / .35) * (1 - e))
            put(im, credit, W / 2, 1690, 1, .92 * out((k - 6 * BEAT) / .35) * (1 - e))
            if e > 0:
                q = t - t_end
                put(im, night, W / 2, H / 2, 1, e)
                put(im, ask, W / 2, 760, .7 + .3 * pop(q / .35), e)
                put(im, np_flag, W / 2, 1010, pop((q - .3) / .4))
                put(im, love, W / 2, 1240, 1, out((q - .5) / .3))
            confetti(im, k, colors)
            if k < .22:
                im = Image.blend(im, Image.new("RGB", im.size, "white"), .9 * (1 - k / .22))
        dress(im, t / total)
        yield im


def frames_three(reel, S, P):
    items = [S[i] for i in reel["stories"]]
    d = ImageDraw.Draw(Image.new("L", (1, 1)))
    total = HOOK + 3 * PLACE + END + 2 * BEAT
    sets = []
    for s in items:
        deep, bright = LOOK["place"]
        name = s["number"].upper()
        hf, nf = font("baloo-2-700", 72), fit(d, name, "anton", 330, W - 110)
        box = nf.getbbox(name, anchor="ls")
        sets.append(dict(up=-box[1], down=box[3], big=cover(P[s["id"]], tuple(s["photo"].get("focus") or credit_of(s).get("focus") or (.5, .5))), veil=veil(deep, 820, 1560),
                         name=text_sprite([name], nf, bright, align="m"), base=30 + nf.size,
                         fact=text_sprite(even(d, s["headline"], hf, W - 170), hf, "white", align="m"),
                         flags=[flag_sprite(c, 130) for c in flags_of(s)],
                         country=text_sprite([s["country"]], fit(d, s["country"], "baloo-2-800", 78, 760), "white")))
    dark = veil("#05070d", -900, 1500, .6)
    hf = font("anton", 190)
    lines = even(d, reel["title"].upper(), hf, W - 130)
    hook = text_sprite(lines, hf, "white", gap=1.22, align="m")
    q1 = text_sprite(["WHERE WOULD", "YOU GO?"], font("anton", 152), "#ffd22e", gap=1.2, align="m")
    q2 = text_sprite(["Write 1, 2 or 3"], font("baloo-2-800", 92), "white", align="m")
    nums = [text_sprite([str(n)], font("anton", 250), "white", align="m") for n in (1, 2, 3)]
    t_end = HOOK + 3 * PLACE
    for i in range(int(total * FPS)):
        t = i / FPS
        if t < HOOK:                                     # quick look at all three
            n = min(2, int(t / HOOK * 3))
            im = moving(sets[n]["big"], (t / HOOK * 3) % 1 * .5, 1)
            im.paste(dark, (0, 0), dark)
            put(im, hook, W / 2, 860, .8 + .2 * pop(.4 + t / .35))
        elif t < t_end:
            k = t - HOOK
            n = min(2, int(k / PLACE))
            r = k - n * PLACE
            x = sets[n]
            im = moving(x["big"], clamp(r / PLACE), -1 if n % 2 else 1)
            if r < .28 and n:                            # slide in over the last one
                prev, w = moving(sets[n - 1]["big"], 1, 1 if n % 2 else -1), int(W * (1 - out(r / .28)))
                if w > 0:
                    prev.paste(im.crop((0, 0, W - w, H)), (w, 0))
                    im = prev
            im.paste(x["veil"], (0, 0), x["veil"])
            put(im, nums[n], 140, 330, pop(r / .4))
            wide = sum(110 for _ in x["flags"]) + x["country"].width
            left = (W - wide) / 2
            for j, fl in enumerate(x["flags"]):
                put(im, fl, left + 65 + j * 100, 1330 - x["up"] - 105, pop((r - .25) / .35))
            put(im, x["country"], left + 45 + 110 * len(x["flags"]) + x["country"].width / 2, 1330 - x["up"] - 112, 1, out((r - .3) / .3))
            put(im, x["name"], W / 2, 1330 - x["base"] + x["name"].height / 2, .6 + .4 * pop((r - .1) / .4), clamp((r - .1) / .12))
            put(im, x["fact"], W / 2, 1330 + x["down"] + x["fact"].height / 2 - 18, 1, out((r - 2.5 * BEAT) / .35))
        else:
            r = t - t_end
            im = Image.new("RGB", (W, H))
            for n, x in enumerate(sets):                 # the three together
                part = x["big"].resize((W, int(x["big"].height * W / x["big"].width)), Image.BILINEAR)
                top = (part.height - 640) // 2
                im.paste(part.crop((0, top, W, top + 640)), (int((1 - out((r - n * .1) / .35)) * (W if n % 2 else -W)), n * 640))
            im.paste(dark, (0, 0), dark)
            for n in range(3):
                put(im, nums[n], 130, 330 + n * 580, .8 * pop((r - n * .1) / .35))
            put(im, q1, W / 2 + 90, 850, .6 + .4 * pop((r - .3) / .4), clamp((r - .3) / .1))
            put(im, q2, W / 2 + 90, 1180, 1, out((r - .8) / .3))
        dress(im, t / total)
        yield im


# ---------- sound ----------

def madal(kind: str) -> np.ndarray:
    """The two sides of a hand drum."""
    t = np.arange(int(SR * .42)) / SR
    if kind == "low":
        f = 92 + 70 * np.exp(-t * 28)
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 8.5) * .95
    f = 330 if kind == "high" else 410
    x = np.sin(2 * np.pi * f * t) + .5 * np.sin(2 * np.pi * f * 1.52 * t) + .3 * np.sin(2 * np.pi * f * 2.1 * t)
    click = np.random.default_rng(1).normal(0, 1, t.size) * np.exp(-t * 240) * .5
    return (x * np.exp(-t * (15 if kind == "high" else 26)) * .33 + click * .5)


def flute(f: float, seconds: float) -> np.ndarray:
    t = np.arange(int(SR * seconds)) / SR
    vib = 1 + .006 * np.sin(2 * np.pi * 5.3 * t) * np.clip(t * 3, 0, 1)
    bend = 1 - .03 * np.exp(-t * 30)
    ph = 2 * np.pi * np.cumsum(f * vib * bend) / SR
    air = np.random.default_rng(5).normal(0, 1, t.size)
    air = np.convolve(air, np.ones(9) / 9, "same") * .05
    env = np.clip(t / .05, 0, 1) * np.clip((seconds - t) / .12, 0, 1)
    return (np.sin(ph) + .28 * np.sin(2 * ph) + .1 * np.sin(3 * ph) + air) * env * .3


def music(path: Path, total: float, hits: list[tuple[float, str]], quiet: tuple[float, float] | None, seed: int) -> None:
    n = int(total * SR) + SR
    mix, echo = np.zeros(n), np.zeros(n)
    def add(buf, x, at, g=1.0):
        i = int(at * SR)
        if 0 <= i < n:
            x = x[: n - i]
            buf[i:i + x.size] += x * g
    rnd = random.Random(seed)
    low, high, tick = madal("low"), madal("high"), madal("tick")
    scale = [293.66, 329.63, 369.99, 440.0, 493.88, 587.33, 659.26, 739.99]       # D major pentatonic: bright, folk
    tune = [rnd.choice([0, 2, 3]) for _ in range(1)]
    while len(tune) < 16:                                                          # small steps, home at the end
        tune.append(max(0, min(7, tune[-1] + rnd.choice([-2, -1, -1, 1, 1, 2]))))
    tune[7], tune[15] = 3, 5
    lengths = [1, .5, .5, 1, 1, .5, .5, 2, 1, .5, .5, 1, 1, .5, .5, 3]
    calm = lambda x: quiet and quiet[0] <= x < quiet[1]
    b = 0
    while b * BEAT < total - .3:
        for off, x, g in ((0, low, .8), (.5, high, .5), (1, high, .75), (1.5, low, .5), (1.75, tick, .35), (2, high, .7), (2.5, tick, .5), (3, low, .7), (3.5, high, .55)):
            at = (b + off) * BEAT
            if at < total - .3 and not calm(at):
                add(mix, x, at, g)
        b += 4
    b, k = 2, 0
    while b * BEAT < total - 1.2:
        x = lengths[k % 16]
        if not calm(b * BEAT):
            add(echo, flute(scale[tune[k % 16]], x * BEAT * .95), b * BEAT, .85)
        b += x
        k += 1
    for at in np.arange(0, total, 4 * BEAT):                                       # a soft drone underneath
        t = np.arange(int(4 * BEAT * SR)) / SR
        env = np.clip(t / .4, 0, 1) * np.clip((4 * BEAT - t) / .5, 0, 1)
        add(mix, (np.sin(2 * np.pi * 146.83 * t) + .6 * np.sin(2 * np.pi * 220 * t) + .3 * np.sin(2 * np.pi * 293.66 * t)) * env, at, .09)
    for at, what in hits:
        if what == "tick":
            add(mix, low, at, 1.0); add(mix, tick, at, .9)
        elif what == "whoosh":
            t = np.arange(int(SR * .35)) / SR
            w = np.convolve(np.random.default_rng(2).normal(0, 1, t.size), np.ones(14) / 14, "same")
            add(mix, w * np.sin(np.pi * t / .35) ** 2, at, .5)
        elif what == "win":
            for j, f in enumerate((587.33, 739.99, 880.0, 1174.66)):
                t = np.arange(int(SR * 1.4)) / SR
                add(echo, (np.sin(2 * np.pi * f * t) + .4 * np.sin(2 * np.pi * f * 2.76 * t)) * np.exp(-t * 3.4), at + j * .07, .3)
            add(mix, low, at, 1.3)
            t = np.arange(int(SR * 1.2)) / SR
            add(mix, np.random.default_rng(3).normal(0, 1, t.size) * np.exp(-t * 5), at, .13)
    left, right = mix + echo, mix + echo
    for d, g in ((.21, .32), (.42, .15)):
        i = int(d * SR)
        left[i:] += echo[:-i] * g
        right[i + 700:] += echo[:-(i + 700)] * g
    st = np.stack([left, right], 1)[: int(total * SR)]
    fade = np.clip((total - np.arange(st.shape[0]) / SR) / .7, 0, 1)[:, None]
    st = np.tanh(st * fade * 1.15)
    st = st / max(1e-6, np.abs(st).max()) * .86
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((st * 32767).astype("<i2").tobytes())


# ---------- the film ----------

def make(reel: dict, out_path: Path) -> float:
    S = stories()
    P = {i: photo_of(S[i]) for i in ids(reel)}
    seed = sum(map(ord, reel["id"]))
    if reel["kind"] == "guess":
        total, frames = HOOK + 3 * CLUE + COUNT + SHOW + END, frames_guess(reel, S, P)
        c = HOOK + 3 * CLUE
        hits = [(HOOK + n * CLUE, "whoosh") for n in range(3)] + [(c + 2 * n * BEAT, "tick") for n in range(3)] + [(c + COUNT, "win")]
        quiet = (c, c + COUNT)
    else:
        total, frames = HOOK + 3 * PLACE + END + 2 * BEAT, frames_three(reel, S, P)
        hits, quiet = [(HOOK + n * PLACE - .1, "whoosh") for n in range(3)] + [(HOOK + 3 * PLACE + .3, "win")], None
    wav = out_path.with_suffix(".wav")
    music(wav, total, hits, quiet, seed)
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                          "-i", str(wav), "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
                          "-shortest", "-movflags", "+faststart", str(out_path)], stdin=subprocess.PIPE)
    for im in frames:
        p.stdin.write(im.tobytes())
    p.stdin.close()
    if p.wait():
        raise RuntimeError("ffmpeg could not write the video")
    wav.unlink()
    return total


def stories() -> dict:
    return {s["id"]: s for s in robot.load("stories.json", []) + robot.load("auto.json", [])}


def credit_of(s) -> dict:
    return s.get("credit") or robot.load("photos.json", {}).get(s["id"], {})


def photo_of(s) -> Image.Image:
    own = robot.ROOT / "photos" / f"{s['id']}.jpg"
    if own.exists():
        return Image.open(own).convert("RGB")
    im = robot.fetch(robot.large(s["credit"]["title"]))
    im.thumbnail((2700, 2700), Image.LANCZOS)
    return im


TITLES = ["These places do not look real", "Nature made these. Really.", "Save these for one day", "Places that make you feel small", "Three reasons to love this planet",
          "Which one is your favorite?", "The world is beautiful", "You will want to see these", "Three places, three countries", "Close your eyes. Now pick one."]


def clues(c: dict) -> list[str] | None:
    """Three clues from plain country facts, the easiest one last."""
    near, words = [n for n in c["neighbors"] if c["name"].lower() not in n.lower()], []
    first = f"It is in {c['region']}" if not c["region"].startswith("the ") else f"It is in {c['region']}"
    if c["landlocked"]:
        words.append("It does not touch any ocean")
    elif len(near) >= 2:
        words.append(f"Two of its neighbors are {near[0]} and {near[1]}")
    elif len(near) == 1:
        words.append(f"It has a land border with only one country")
    else:
        words.append("It has no land border with any country")
    capital, name = c["capital"].lower(), c["name"].lower()
    if not capital or any(w in capital for w in name.split() if len(w) > 3) or capital in name:
        last = f"Its name starts with {c['name'][0]} and has {sum(ch.isalpha() for ch in c['name'])} letters"
    else:
        last = f"Its capital is {c['capital']}"
    return [first, words[0], last]


def automatic(done: dict, now: datetime) -> dict | None:
    """A new reel from the places already posted. Two quizzes, then one 'three places'."""
    old = robot.load("auto.json", [])
    lands = {c["name"]: c for c in robot.load("countries.json", {}).values()}
    made = [x["reel"] for x in done.values() if x.get("reel")]
    quizzed = {x["reel"].get("country"): x["time"] for x in done.values() if x.get("reel") and x["reel"]["kind"] == "guess"}
    in_three = {i for r in made if r["kind"] == "three" for i in r["stories"]}

    def quiz():
        for s in reversed(old[:-4]):                   # not the ones people saw this week
            c, t = lands.get(s["country"]), quizzed.get(s["country"])
            if c and (not t or now - datetime.fromisoformat(t) > timedelta(days=300)):
                return {"id": f"guess-{s['id']}-{now:%y%m%d}", "kind": "guess", "story": s["id"], "country": s["country"], "clues": clues(c)}

    def three():
        pick = []
        for s in reversed(old[:-4]):
            if s["id"] not in in_three and s["country"] not in {p["country"] for p in pick}:
                pick.append(s)
            if len(pick) == 3:
                n = sum(1 for r in made if r["kind"] == "three")
                return {"id": f"three-{now:%y%m%d}", "kind": "three", "stories": [p["id"] for p in pick], "title": TITLES[n % len(TITLES)]}
    return (three() or quiz()) if len(made) % 3 == 2 else (quiz() or three())


def ids(reel):
    return [reel["story"]] if reel["kind"] == "guess" else reel["stories"]


def caption(reel: dict) -> str:
    S = stories()
    if reel["kind"] == "guess":                 # the answer stays out of the text
        head = "🤔 Can you guess the country from 3 clues?\n\nWrite your answer before the countdown ends. Be honest! 😄\n\nWhich country should we do next? 👇"
        tags = "#GuessTheCountry #Quiz #Travel #Geography #TheBetterNepal"
    else:
        head = f"🌍 {reel['title']}\n\n" + "\n".join(f"{n}. {S[i]['number']}, {S[i]['country']} {S[i]['flag']}" for n, i in enumerate(reel["stories"], 1)) + "\n\nWhich one would you visit first? 1, 2 or 3?"
        tags = "#Travel #BeautifulPlaces #Nature #BucketList #TheBetterNepal #Nepal"
    if reel["kind"] == "guess":                 # source and photo credit are in the film: links here would give the answer away
        return "\n\n".join([head, "With love from Nepal 🇳🇵", tags])
    srcs = "\n".join(dict.fromkeys(S[i]["source_url"] for i in ids(reel)))
    ph = [f"{c['by']}, {c['license']}, {c['page']}" for i in ids(reel) if (c := credit_of(S[i])).get("license")]
    return "\n\n".join([head, "With love from Nepal 🇳🇵", "Source:\n" + srcs] + (["Photos via Wikimedia Commons (cropped, text added):\n" + "\n".join(ph)] if ph else []) + [tags])


def usable(reel):
    photos = robot.load("photos.json", {})     # no reel with an old or wrong photo either
    skip = {s["id"] for s in robot.load("stories.json", []) if s.get("skip") or not robot.right_photo(s, photos.get(s["id"], {}))}
    return not reel.get("skip") and all((robot.ROOT / "photos" / f"{i}.jpg").exists() and i not in skip for i in ids(reel))


def publish(page: str, token: str, mp4: Path, text: str) -> str:
    def ok(r, what):
        try:
            d = r.json()
        except ValueError:
            d = {}
        if r.status_code != 200 or d.get("error"):
            raise RuntimeError(f"Facebook said {r.status_code} at {what}: {(d.get('error') or {}).get('message', 'no reason given')}")
        return d
    d = ok(requests.post(f"{robot.GRAPH}/{page}/video_reels", data={"upload_phase": "start", "access_token": token}, timeout=60), "start")
    vid, data = str(d["video_id"]), mp4.read_bytes()
    url = d.get("upload_url") or f"https://rupload.facebook.com/video-upload/{robot.GRAPH.rsplit('/', 1)[1]}/{vid}"
    ok(requests.post(url, headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(len(data)), "Content-Type": "application/octet-stream"}, data=data, timeout=300), "upload")
    ok(requests.post(f"{robot.GRAPH}/{page}/video_reels", timeout=120, data={"upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED", "description": text, "access_token": token}), "publish")
    for _ in range(24):                          # Facebook needs a minute or two; say so if it refuses the video
        time.sleep(10)
        try:
            st = (requests.get(f"{robot.GRAPH}/{vid}", params={"fields": "status", "access_token": token}, timeout=60).json().get("status") or {}).get("video_status")
        except (requests.RequestException, ValueError):
            continue
        if st == "error":
            raise RuntimeError("Facebook could not process the reel")
        if st == "ready":
            break
    return vid


def post(now=None) -> int:
    now = now or datetime.now(timezone.utc)
    done = robot.load("posted-reels.json", {})
    last = max((datetime.fromisoformat(x["time"]) for x in done.values()), default=None)
    if last and now - last < GAP:
        print("A reel went out less than two days ago. Nothing to do.")
        return 0
    page, token = os.environ.get("FB_PAGE_ID", "").strip(), os.environ.get("FB_PAGE_TOKEN", "").strip()
    if os.environ.get("POSTING", "").strip().lower() != "on" or not (page and token):
        print("Posting is off.")
        return 0
    queue = [r for r in robot.load("reels.json", []) if r["id"] not in done and usable(r)] or [r for r in [automatic(done, now)] if r]
    if not queue:
        print("No reel this time: more places must be posted first.")
        return 0
    mp4 = robot.ROOT / "reel.mp4"
    try:
        make(queue[0], mp4)
        vid = publish(page, token, mp4, caption(queue[0]))
    except Exception as e:  # noqa: BLE001
        print(f"::error::{e}")
        return 1
    finally:
        mp4.unlink(missing_ok=True)
    done[queue[0]["id"]] = {"time": now.isoformat(timespec="seconds"), "video": vid, **({"reel": queue[0]} if "auto-" in json.dumps(queue[0]) else {})}
    robot.save("posted-reels.json", done)
    print(f"Posted reel {queue[0]['id']} ({vid}).")
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["preview"]:
        R = robot.load("reels.json", [])
        done = robot.load("posted-reels.json", {})
        want = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else None
        r = next((x for x in R if (x["id"] == want if want else x["id"] not in done) and usable(x)), None)
        if not r:
            sys.exit("No such reel, or its photos are missing. Run Prepare first.")
        make(r, robot.ROOT / "reel-preview.mp4")
        print(caption(r))
    else:
        sys.exit(post())
