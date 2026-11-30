"""Graphic scenes for the launch film: the logo's motion, the credits and the export card.

Each scene is an object with frame(t) -> RGB image (1920 x 1080) and a list of sound
cues on its own clock, so the renderer can place it anywhere in the cut and keep the
sound on the picture. Everything is drawn from the brand geometry in
tools/make_brand.py and from the real exported JSON.
"""
import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import make_brand  # noqa: E402

W, H = 1920, 1080
BG = (8, 10, 12)
TEXT = (244, 246, 248)
TEXT_2 = (182, 191, 199)
SOFT = (124, 134, 143)
JADE = (95, 240, 180)
CREDIT_MARK_Y = H / 2 - 190
AMBER = (255, 195, 120)
ICE = (147, 221, 255)
_FONTS = {}


def font(name, size):
    """Inter, Inter Display and JetBrains Mono (SIL OFL 1.1), found with fontconfig."""
    key = (name, size)
    if key not in _FONTS:
        path = subprocess.run(["fc-match", "-f", "%{file}", name], capture_output=True, text=True, check=True).stdout
        _FONTS[key] = ImageFont.truetype(path, size)
    return _FONTS[key]


def clamp(t):
    return max(0.0, min(1.0, t))


def ease_out(t):
    return 1 - (1 - clamp(t)) ** 3


def ease_io(t):
    t = clamp(t)
    return t * t * (3 - 2 * t)


def ease_io5(t):
    t = clamp(t)
    return 16 * t ** 5 if t < .5 else 1 - (-2 * t + 2) ** 5 / 2


def spring(t, overshoot=1.4):
    """0 -> 1 with one soft overshoot (ease-out-back)."""
    t = clamp(t)
    c = overshoot
    return 1 + (c + 1) * (t - 1) ** 3 + c * (t - 1) ** 2


def hexrgb(c):
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def backdrop(glow=46, color=(30, 37, 43)):
    bg = Image.new("RGB", (W, H), BG)
    mask = Image.new("L", (W, H))
    ImageDraw.Draw(mask).ellipse((W / 2 - 560, H / 2 - 430, W / 2 + 560, H / 2 + 330), fill=glow)
    mask = mask.filter(ImageFilter.GaussianBlur(170))
    return Image.composite(Image.new("RGB", (W, H), color), bg, mask)


def text_tracked(draw, xy, text, fnt, fill, tracking=0.0, anchor="m"):
    """Draw text with extra letter spacing; anchor m centres the line on x."""
    widths = [draw.textlength(ch, font=fnt) for ch in text]
    total = sum(widths) + tracking * (len(text) - 1)
    x, y = xy
    if anchor == "m":
        x -= total / 2
    for ch, w in zip(text, widths):
        draw.text((x, y), ch, font=fnt, fill=fill)
        x += w + tracking
    return total


# ---- the mark, drawn at any size and any stage of its build ----------------------------
def draw_mark(size, steps=(1, 1, 1), edge=1.0, nodes=(1, 1), tile=1.0, sheen=None, glow=0.0, ss=3):
    """Render the mark as RGBA. steps: rise of each stair column 0..1 (may overshoot);
    edge: how much of the accepted edge is drawn; nodes: scale of each vertex;
    tile: opacity of the rounded tile; sheen: position 0..1 of a light band across it."""
    k = size * ss / make_brand.UNIT
    S = size * ss
    theme = make_brand.THEMES["dark"]
    img = Image.new("RGBA", (S, S))
    if tile > 0:
        top, bottom = hexrgb(theme["tile_top"]), hexrgb(theme["tile_bottom"])
        grad = np.linspace(0, 1, S)[:, None]
        rgb = (np.array(top) * (1 - grad) + np.array(bottom) * grad)
        body = Image.fromarray(np.repeat(rgb[:, None, :], S, axis=1).astype(np.uint8).reshape(S, S, 3))
        m = Image.new("L", (S, S))
        ImageDraw.Draw(m).rounded_rectangle((0, 0, S - 1, S - 1), make_brand.TILE_RADIUS * k, fill=round(255 * tile))
        img.paste(body, (0, 0), m)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((ss, ss, S - 1 - ss, S - 1 - ss), (make_brand.TILE_RADIUS - 1) * k,
                            outline=(255, 255, 255, round(46 * tile)), width=2 * ss)
        if sheen is not None and 0 < sheen < 1:
            band = Image.new("L", (S, S))
            bx = (-0.5 + 2.0 * sheen) * S
            ImageDraw.Draw(band).polygon([(bx, 0), (bx + S * .22, 0), (bx + S * .22 - S * .5, S), (bx - S * .5, S)], fill=70)
            band = band.filter(ImageFilter.GaussianBlur(S * .03))
            band = Image.fromarray((np.asarray(band, np.float32) * np.asarray(m, np.float32) / 255).astype(np.uint8))
            img = Image.composite(Image.new("RGBA", (S, S), (255, 255, 255, 255)), img, band)
    d = ImageDraw.Draw(img)
    stairs = hexrgb(theme["stairs"])
    columns = [(22, 78, 50, 106), (50, 50, 78, 106), (78, 22, 106, 106)]
    for (x0, y0, x1, y1), p in zip(columns, steps):
        if p <= 0:
            continue
        top = y1 - (y1 - y0) * p
        d.rectangle((x0 * k, top * k, x1 * k, y1 * k), fill=stairs + (255,))
    (ex0, ey0), (ex1, ey1) = make_brand.EDGE
    if edge > 0:
        x1, y1 = ex0 + (ex1 - ex0) * edge, ey0 + (ey1 - ey0) * edge
        for width, col in ((make_brand.HALO_WIDTH, hexrgb(theme["hole"])), (make_brand.EDGE_WIDTH, hexrgb(theme["edge"]))):
            d.line((ex0 * k, ey0 * k, x1 * k, y1 * k), fill=col + (255,), width=round(width * k))
            for x, y in ((ex0, ey0), (x1, y1)):
                r = width * k / 2
                d.ellipse((x * k - r, y * k - r, x * k + r, y * k + r), fill=col + (255,))
    for (x, y), s in zip(make_brand.EDGE, nodes):
        if s <= 0:
            continue
        r = make_brand.NODE_RADIUS * k * s
        d.ellipse((x * k - r, y * k - r, x * k + r, y * k + r), fill=hexrgb(theme["edge"]) + (255,))
        r = make_brand.NODE_HOLE * k * min(1, s)
        d.ellipse((x * k - r, y * k - r, x * k + r, y * k + r), fill=hexrgb(theme["hole"]) + (255,))
    img = img.resize((size, size), Image.Resampling.LANCZOS)
    if glow > 0 and 0 < edge:
        # A bloom that follows the head of the edge while it draws.
        hx, hy = ex0 + (ex1 - ex0) * edge, ey0 + (ey1 - ey0) * edge
        g = Image.new("RGBA", (size, size))
        r = size * .16
        ImageDraw.Draw(g).ellipse((hx * size / 128 - r, hy * size / 128 - r, hx * size / 128 + r, hy * size / 128 + r),
                                  fill=JADE + (round(150 * glow),))
        g = g.filter(ImageFilter.GaussianBlur(size * .06))
        img = Image.alpha_composite(img, g)
    return img


def paste_center(frame, img, cx, cy, alpha=1.0, scale=1.0):
    if scale != 1.0:
        w = max(1, round(img.width * scale))
        img = img.resize((w, w), Image.Resampling.LANCZOS)
    if alpha < 1:
        a = img.getchannel("A").point(lambda v: round(v * alpha))
        img = img.copy(); img.putalpha(a)
    frame.paste(img, (round(cx - img.width / 2), round(cy - img.height / 2)), img)


class LogoAndCredits:
    """The mark builds from the mask's own staircase, the accepted edge draws across it,
    the tile forms around them and the name settles; then the mark rises into the credits."""

    def __init__(self, duration=13.0, credits_at=6.6):
        self.duration = duration
        self.credits_at = credits_at
        self.base = backdrop()
        self.cues = [
            (0.36, "mallet", dict(freq=hz_note("D", 4), length=1.6, gain=-12, pan=.44)),
            (0.56, "mallet", dict(freq=hz_note("F#", 4), length=1.6, gain=-12, pan=.5)),
            (0.76, "mallet", dict(freq=hz_note("A", 4), length=1.6, gain=-12, pan=.56)),
            (1.10, "draw", dict(length=.8, gain=-10, pan=.42, pan_end=.58)),
            (1.80, "mallet", dict(freq=hz_note("D", 5), length=2.0, gain=-14, pan=.58)),
            (1.84, "bell", dict(freq=hz_note("A", 4), length=3.4, gain=-15, pan=.58)),
            (2.95, "bell", dict(freq=hz_note("D", 4), length=4.5, gain=-13, pan=.5)),
            (2.95, "thump", dict(freq=hz_note("D", 2) / 2, gain=-20, pan=.5)),
            (credits_at, "air", dict(length=1.3, f0=260, f1=900, gain=-22, width=1.2, shape=.5)),
        ]
        self.name_font = font("Inter Display:style=SemiBold", 72)
        self.tag_font = font("Inter:style=Regular", 30)
        self.label_font = font("Inter:style=Medium", 24)
        self.produced_font = font("Inter Display:style=SemiBold", 70)
        self.line_font = font("Inter:style=Regular", 34)
        self.small_font = font("Inter:style=Regular", 20)

    def frame(self, t):
        f = self.base.copy()
        c = self.credits_at
        # --- the mark builds -----------------------------------------------------------
        steps = [spring((t - .32 - i * .2) / .42, 1.7) for i in range(3)]
        edge = ease_io5((t - 1.12) / .7)
        nodes = (spring((t - 1.06) / .3, 2.2), spring((t - 1.78) / .3, 2.2))
        tile = ease_out((t - 1.95) / .7)
        sheen = (t - 2.2) / .9
        glow = clamp(1 - abs((t - 1.5) / .55)) if t < 2.2 else 0
        big, small = 300, 128
        move = ease_io5((t - 2.85) / .9)
        rise = ease_io5((t - c) / 1.2)
        size = big + (220 - big) * move
        size = size + (small - size) * rise
        cy = H / 2 + (-118 * move)
        cy = cy + (CREDIT_MARK_Y - cy) * rise
        mark = draw_mark(round(size), [max(0, s) for s in steps], edge, nodes, tile,
                         sheen if 0 < sheen < 1 else None, glow)
        # A shadow under the tile once it exists.
        if tile > 0:
            sh = Image.new("L", (W, H))
            r = size / 2
            ImageDraw.Draw(sh).rounded_rectangle((W / 2 - r * .9, cy - r * .8 + size * .12, W / 2 + r * .9, cy + r + size * .1),
                                                 size * .25, fill=round(120 * tile))
            sh = sh.filter(ImageFilter.GaussianBlur(size * .14))
            f = Image.composite(Image.new("RGB", (W, H), (0, 0, 0)), f, sh)
        paste_center(f, mark, W / 2, cy)
        layer = Image.new("RGBA", (W, H))
        d = ImageDraw.Draw(layer)
        # --- the name and tagline ----------------------------------------------------
        out = 1 - ease_io((t - (c - .1)) / .5)
        p = ease_out((t - 3.0) / 1.0)
        if p > 0 and out > 0:
            text_tracked(d, (W / 2, cy + 110 + 8 * (1 - p)), "Roof Review Studio", self.name_font,
                         TEXT + (round(255 * p * out),), tracking=14 * (1 - p) ** 2)
        p = ease_out((t - 3.9) / .9)
        if p > 0 and out > 0:
            text_tracked(d, (W / 2, cy + 214 + 6 * (1 - p)), "Every edge, reviewed.", self.tag_font,
                         TEXT_2 + (round(255 * p * out),), tracking=1.5)
        # --- credits ----------------------------------------------------------------------
        rows = [(.35, "Produced by", self.label_font, SOFT, 4, 0),
                (.55, "CHENYANG LI", self.produced_font, TEXT, 10, 46),
                (.85, "Taylor\u2019s University", self.line_font, TEXT_2, 1, 154),
                (1.0, "Ph.D. in Computer Science", self.line_font, TEXT_2, 1, 202)]
        for delay, text, fnt, col, track, dy in rows:
            p = ease_out((t - c - delay) / .9)
            if p > 0:
                text_tracked(d, (W / 2, CREDIT_MARK_Y + 140 + dy + 14 * (1 - p)), text, fnt, col + (round(255 * p),),
                             tracking=track + 6 * (1 - p) ** 2)
        p = ease_out((t - c - 1.7) / 1.0)
        if p > 0:
            notes = ["Demonstration tiles are original illustrations made for Roof Review Studio. They do not depict real sites.",
                     "Picture: screen captures of the Roof Review Studio desktop editor.   "
                     "Voice: synthetic (Kokoro-82M).   Music and sound: original."]
            for i, line in enumerate(notes):
                w = d.textlength(line, font=self.small_font)
                d.text((W / 2 - w / 2, H - 118 + i * 32), line, font=self.small_font, fill=SOFT + (round(210 * p),))
        f.paste(layer, (0, 0), layer)
        # Fade to black at the very end.
        end = ease_io((t - (self.duration - 1.0)) / 1.0)
        if end > 0:
            f = Image.blend(f, Image.new("RGB", (W, H), (0, 0, 0)), end)
        return f


# ---- the title after the cold open ------------------------------------------------------
class TitleCard:
    """The editor frame softens and darkens; the mark and the name arrive; the frame clears again."""

    def __init__(self, still, duration=4.8):
        self.duration = duration
        self.still = still.convert("RGB").resize((W, H))
        self.soft = Image.blend(self.still.filter(ImageFilter.GaussianBlur(22)), Image.new("RGB", (W, H), BG), .62)
        self.name_font = font("Inter Display:style=SemiBold", 86)
        self.cues = [
            (0.0, "swell", dict(length=1.05, gain=-17, pan=.5)),
            (1.02, "bell", dict(freq=hz_note("D", 4), length=4.0, gain=-14, pan=.5)),
            (1.02, "thump", dict(freq=hz_note("D", 2) / 2, gain=-19, pan=.5)),
            (1.10, "mallet", dict(freq=hz_note("A", 4), length=2.4, gain=-19, pan=.42)),
            (1.32, "mallet", dict(freq=hz_note("D", 5), length=2.4, gain=-20, pan=.58)),
        ]

    def frame(self, t):
        d = self.duration
        soft = ease_io(t / .9) * (1 - ease_io((t - (d - .9)) / .9))
        f = Image.blend(self.still, self.soft, soft) if soft > 0 else self.still.copy()
        show = ease_out((t - .95) / .9) * (1 - ease_io((t - (d - 1.35)) / .55))
        if show <= 0:
            return f
        mark = draw_mark(150, (1, 1, 1), 1.0, (1, 1), 1.0, ((t - 1.2) / 1.0) if 0 < (t - 1.2) / 1.0 < 1 else None, 0)
        rise = 1 - ease_out((t - .95) / 1.1)
        paste_center(f, mark, W / 2, H / 2 - 70 + 18 * rise, alpha=show, scale=.92 + .08 * (1 - rise))
        layer = Image.new("RGBA", (W, H))
        dr = ImageDraw.Draw(layer)
        p = ease_out((t - 1.25) / 1.1)
        if p > 0:
            text_tracked(dr, (W / 2, H / 2 + 76 + 10 * (1 - p)), "Roof Review Studio", self.name_font,
                         TEXT + (round(255 * p * show),), tracking=16 * (1 - p) ** 2)
        f.paste(layer, (0, 0), layer)
        return f


def hz_note(name, octave):
    names = "C C# D D# E F F# G G# A A# B".split()
    return 440.0 * 2 ** ((names.index(name) + 12 * (octave + 1) - 69) / 12)


# ---- the export card --------------------------------------------------------------------
def export_excerpt(export_path):
    """Pick the lines worth reading from the real exported file."""
    data = json.loads(Path(export_path).read_text(encoding="utf8"))
    image = data["images"][0]
    roof = image["polygons"][0]
    hole = roof["holes"][0]
    lines = image["lines"]
    outer = next(l for l in lines if l["ring_role"] == "exterior")
    inner = next(l for l in lines if l["ring_role"] == "hole")
    xy = lambda pts: ", ".join(f"[{round(p[0])},{round(p[1])}]" for p in pts)
    pt = lambda l: ", ".join(f"{p['role']} [{round(p['xy'][0])},{round(p['xy'][1])}]" for p in l["points"])
    return [
        ("key", f'"item_id": "{image["item_id"]}",'),
        ("key", f'"width": {image["width"]}, "height": {image["height"]},'),
        ("head", '"polygons": [{'),
        ("val", f'  "vertices": [{xy(roof["vertices"])}],'),
        ("hole", f'  "holes": [{{ "vertices": [{xy(hole["vertices"])}] }}]'),
        ("head", '}],'),
        ("head", '"lines": ['),
        ("val", f'  {{ "ring_role": "exterior", "line_type": "{outer["line_type"]}",'),
        ("dim", f'    "points": {pt(outer)} }},'),
        ("hole", f'  {{ "ring_role": "hole", "line_type": "{inner["line_type"]}",'),
        ("dim", f'    "points": {pt(inner)} }},'),
        ("dim", f'  … {len(lines)} edges in total'),
        ("head", ']'),
    ]


class ExportCard:
    """The last frame of the export softens; a glass card rises with the real JSON, line by line."""

    def __init__(self, still, export_path, duration=3.6):
        self.duration = duration
        self.background = still.convert("RGB").resize((W, H))
        blurred = self.background.filter(ImageFilter.GaussianBlur(16))
        self.blurred = Image.blend(blurred, Image.new("RGB", (W, H), BG), .5)
        self.rows = export_excerpt(export_path)
        self.mono = font("JetBrains Mono:style=Regular", 25)
        self.title = font("Inter:style=SemiBold", 26)
        self.caption = font("Inter:style=Regular", 20)
        self.cw, self.ch = 1180, 112 + len(self.rows) * 38
        self.cues = [(0.05, "air", dict(length=.7, f0=400, f1=1400, gain=-24, width=1.1, shape=.4))]
        self.cues += [(.38 + i * .055, "tap", dict(freq=560 + 20 * i, gain=-32, pan=.5)) for i in range(0, len(self.rows), 2)]

    def frame(self, t):
        colors = {"key": TEXT_2, "head": TEXT, "val": TEXT, "hole": ICE, "dim": SOFT}
        leave = ease_io((t - (self.duration - .8)) / .8)
        b = ease_out(t / .5) * (1 - leave)
        frame = Image.blend(self.background, self.blurred, b)
        p = spring((t - .08) / .6, 1.0) * (1 - leave)
        if p > 0:
            cw, ch = self.cw, self.ch
            x = round(W / 2 - cw / 2)
            y = round(H / 2 - ch / 2 + 60 * (1 - p) + 50 * leave)
            y0 = max(0, y)
            region = frame.crop((x, y0, x + cw, y0 + ch)).filter(ImageFilter.GaussianBlur(20))
            region = Image.blend(region, Image.new("RGB", region.size, (16, 19, 22)), .55)
            card = region.copy()
            d = ImageDraw.Draw(card, "RGBA")
            d.rounded_rectangle((0, 0, cw - 1, ch - 1), 26, outline=(255, 255, 255, 52), width=2)
            d.line((26, 2, cw - 26, 2), fill=(255, 255, 255, 110), width=2)
            d.text((44, 34), "roof-review-labels.json", font=self.title, fill=TEXT)
            label = "Exported from the editor · native pixels"
            d.text((cw - 44 - d.textlength(label, font=self.caption), 40), label, font=self.caption, fill=TEXT_2)
            for i, (kind, text) in enumerate(self.rows):
                q = ease_out((t - .36 - i * .055) / .35)
                if q <= 0:
                    continue
                col = colors[kind] + (round(255 * q),)
                d.text((44 + 14 * (1 - q), 96 + i * 38), text, font=self.mono, fill=col)
            mask = Image.new("L", (cw, ch))
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, cw - 1, ch - 1), 26, fill=round(255 * clamp(p)))
            frame.paste(card, (x, y0), mask)
        return frame
