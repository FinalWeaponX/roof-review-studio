"""Title cards for the launch film, drawn from the brand geometry and the real export.

Both cards are rendered as numbered PNG frames so they stay editable: change the
text, timing or colours here and run render.py again.
"""
import json
import math
from pathlib import Path
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import make_brand  # noqa: E402

W, H = 1920, 1080
BG = (9, 11, 13)
TEXT = (243, 246, 248)
SOFT = (167, 177, 185)
JADE = (95, 240, 180)


def font(name, size):
    """Find a font with fontconfig (Inter and JetBrains Mono, both SIL OFL 1.1)."""
    path = subprocess.run(["fc-match", "-f", "%{file}", name], capture_output=True, text=True, check=True).stdout
    return ImageFont.truetype(path, size)


def ease(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def ease_io(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def _background():
    bg = Image.new("RGB", (W, H), BG)
    glow = Image.new("L", (W, H))
    ImageDraw.Draw(glow).ellipse((W / 2 - 520, H / 2 - 420, W / 2 + 520, H / 2 + 300), fill=46)
    glow = glow.filter(ImageFilter.GaussianBlur(160))
    return Image.composite(Image.new("RGB", (W, H), (34, 42, 48)), bg, glow)


def logo_frames(out, duration, fps=30):
    """Mask stairs rise one step at a time, the accepted edge draws across them, the name settles."""
    out.mkdir(parents=True, exist_ok=True)
    base = _background()
    name_font = font("Inter Display:style=SemiBold", 66)
    small = font("Inter:style=Regular", 22)
    size = 216
    cx, cy = W / 2, H / 2 - 92
    k = size / make_brand.UNIT
    ox, oy = cx - size / 2, cy - size / 2
    t_dark = make_brand.THEMES["dark"]
    hexrgb = lambda c: tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))
    credit = ["Demonstration tiles are original illustrations made for Roof Review Studio. They do not depict real sites.",
              "Picture: screen captures of the Roof Review Studio desktop editor.  Voice: synthetic (Kokoro-82M).  Music: original."]
    for f in range(round(duration * fps)):
        t = f / fps
        frame = base.copy()
        # Tile: rises and sharpens.
        a = ease(t / .7)
        if a > 0:
            ss = 3
            tile = Image.new("RGBA", (size * ss, size * ss))
            d = ImageDraw.Draw(tile)
            top, bottom = hexrgb(t_dark["tile_top"]), hexrgb(t_dark["tile_bottom"])
            for j in range(size * ss):
                u = j / (size * ss)
                d.line((0, j, size * ss, j), fill=tuple(round(p + (q - p) * u) for p, q in zip(top, bottom)) + (255,))
            m = Image.new("L", tile.size)
            ImageDraw.Draw(m).rounded_rectangle((0, 0, size * ss - 1, size * ss - 1), make_brand.TILE_RADIUS * k * ss, fill=255)
            tile.putalpha(m)
            d = ImageDraw.Draw(tile)
            d.rounded_rectangle((ss, ss, size * ss - 1 - ss, size * ss - 1 - ss), (make_brand.TILE_RADIUS - 1) * k * ss,
                                outline=(255, 255, 255, 46), width=2 * ss)
            # Stairs: each step rises in turn.
            kk = k * ss
            steps = [((22, 78), (50, 106)), ((50, 50), (78, 106)), ((78, 22), (106, 106))]
            for i, ((x0, y0), (x1, y1)) in enumerate(steps):
                p = ease((t - .35 - i * .16) / .42)
                if p > 0:
                    top_y = y1 - (y1 - y0) * p
                    d.rectangle((x0 * kk, top_y * kk, x1 * kk, y1 * kk), fill=hexrgb(t_dark["stairs"]) + (255,))
            # Edge draws from the lower node to the upper node.
            (ex0, ey0), (ex1, ey1) = make_brand.EDGE
            p = ease_io((t - 1.15) / .6)
            if p > 0:
                x1, y1 = ex0 + (ex1 - ex0) * p, ey0 + (ey1 - ey0) * p
                for width, col in ((make_brand.HALO_WIDTH, hexrgb(t_dark["hole"])), (make_brand.EDGE_WIDTH, hexrgb(t_dark["edge"]))):
                    d.line((ex0 * kk, ey0 * kk, x1 * kk, y1 * kk), fill=col + (255,), width=round(width * kk))
                    for x, y in ((ex0, ey0), (x1, y1)):
                        r = width * kk / 2
                        d.ellipse((x * kk - r, y * kk - r, x * kk + r, y * kk + r), fill=col + (255,))
            for i, (x, y) in enumerate(make_brand.EDGE):
                p = ease((t - (1.1 if i == 0 else 1.72)) / .28)
                if p > 0:
                    r = make_brand.NODE_RADIUS * kk * (0.6 + .4 * p)
                    d.ellipse((x * kk - r, y * kk - r, x * kk + r, y * kk + r), fill=hexrgb(t_dark["edge"]) + (round(255 * p),))
                    r = make_brand.NODE_HOLE * kk
                    d.ellipse((x * kk - r, y * kk - r, x * kk + r, y * kk + r), fill=hexrgb(t_dark["hole"]) + (round(255 * p),))
            tile = tile.resize((size, size), Image.Resampling.LANCZOS)
            scale = .94 + .06 * a
            ts = round(size * scale)
            tile = tile.resize((ts, ts), Image.Resampling.LANCZOS)
            alpha = tile.getchannel("A").point(lambda v: round(v * a))
            tile.putalpha(alpha)
            frame.paste(tile, (round(cx - ts / 2), round(cy - ts / 2 + 14 * (1 - a))), tile)
        # Name and credit.
        layer = Image.new("RGBA", (W, H))
        d = ImageDraw.Draw(layer)
        p = ease((t - 1.0) / .7)
        if p > 0:
            text = "Roof Review Studio"
            w = d.textlength(text, font=name_font)
            d.text((W / 2 - w / 2, cy + size / 2 + 58 + 10 * (1 - p)), text, font=name_font, fill=TEXT + (round(255 * p),))
        p = ease((t - 2.2) / .8)
        if p > 0:
            for i, line in enumerate(credit):
                w = d.textlength(line, font=small)
                d.text((W / 2 - w / 2, H - 112 + i * 34), line, font=small, fill=SOFT + (round(200 * p),))
        frame.paste(layer, (0, 0), layer)
        frame.save(out / f"{f:04d}.png")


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


def export_frames(out, still, export_path, duration, fps=30):
    """Hold the last export frame, soften it, and slide in a glass card with the real JSON."""
    out.mkdir(parents=True, exist_ok=True)
    background = Image.open(still).convert("RGB").resize((W, H))
    blurred = background.filter(ImageFilter.GaussianBlur(14))
    blurred = Image.blend(blurred, Image.new("RGB", (W, H), BG), .45)
    mono = font("JetBrains Mono:style=Regular", 25)
    title = font("Inter:style=SemiBold", 26)
    caption = font("Inter:style=Regular", 20)
    rows = export_excerpt(export_path)
    colors = {"key": SOFT, "head": TEXT, "val": TEXT, "hole": (147, 221, 255), "dim": (130, 140, 148)}
    cw, ch = 1180, 112 + len(rows) * 38
    for f in range(round(duration * fps)):
        t = f / fps
        b = ease(t / .45)
        frame = Image.blend(background, blurred, b)
        p = ease((t - .1) / .5)
        if p > 0:
            x = round(W / 2 - cw / 2)
            y = round(H / 2 - ch / 2 + 30 * (1 - p))
            region = frame.crop((x, y, x + cw, y + ch)).filter(ImageFilter.GaussianBlur(18))
            region = Image.blend(region, Image.new("RGB", region.size, (16, 19, 22)), .55)
            card = region.copy()
            d = ImageDraw.Draw(card, "RGBA")
            d.rounded_rectangle((0, 0, cw - 1, ch - 1), 26, outline=(255, 255, 255, 52), width=2)
            d.line((26, 2, cw - 26, 2), fill=(255, 255, 255, 110), width=2)
            d.text((44, 34), "roof-review-labels.json", font=title, fill=TEXT)
            d.text((cw - 44 - d.textlength("Exported from the editor · native pixels", font=caption), 40),
                   "Exported from the editor · native pixels", font=caption, fill=SOFT)
            for i, (kind, text) in enumerate(rows):
                d.text((44, 96 + i * 38), text, font=mono, fill=colors[kind])
            mask = Image.new("L", (cw, ch))
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, cw - 1, ch - 1), 26, fill=round(255 * p))
            frame.paste(card, (x, y), mask)
        frame.save(out / f"{f:04d}.png")
