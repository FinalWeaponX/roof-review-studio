"""Render the Roof Review Studio mark: editable SVG masters, transparent PNGs and a Windows ICO.

The mark shows the product's central moment: a stair of binary mask pixels and the
single straight edge the reviewer accepts across it. Everything is drawn from the
geometry below, so the SVG, PNG and ICO stay identical.

    python tools/make_brand.py            # writes assets/brand/
"""
import argparse
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
UNIT = 128
TILE_RADIUS = 30
# Mask pixels: a four-step stair rising to the upper right (128-unit grid).
STAIRS = [(22, 106), (22, 78), (50, 78), (50, 50), (78, 50), (78, 22), (106, 22), (106, 106)]
# The accepted straight edge runs through the middle of every riser.
EDGE = ((16, 84), (84, 16))
NODE_RADIUS = 9
NODE_HOLE = 3.5
EDGE_WIDTH = 7
HALO_WIDTH = 15

THEMES = {
    "dark": dict(tile_top="#20262c", tile_bottom="#0c0f12", rim="#ffffff", rim_alpha=46,
                 stairs="#e9eef1", stairs_alpha=255, edge="#5ff0b4", hole="#0c0f12"),
    "light": dict(tile_top="#ffffff", tile_bottom="#e5eaee", rim="#0c0f12", rim_alpha=30,
                  stairs="#1b2126", stairs_alpha=255, edge="#0fa36b", hole="#ffffff"),
}


def svg(theme, tile=True):
    t = THEMES[theme]
    stairs = " ".join(f"{x},{y}" for x, y in STAIRS)
    (x1, y1), (x2, y2) = EDGE
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{UNIT}" height="{UNIT}" viewBox="0 0 {UNIT} {UNIT}">',
             "  <title>Roof Review Studio</title>"]
    if tile:
        parts += ["  <defs>",
                  f'    <linearGradient id="tile" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{t["tile_top"]}"/>'
                  f'<stop offset="1" stop-color="{t["tile_bottom"]}"/></linearGradient>',
                  "  </defs>",
                  f'  <rect id="tile" width="{UNIT}" height="{UNIT}" rx="{TILE_RADIUS}" fill="url(#tile)"/>',
                  f'  <rect id="rim" x="1" y="1" width="{UNIT-2}" height="{UNIT-2}" rx="{TILE_RADIUS-1}" fill="none" '
                  f'stroke="{t["rim"]}" stroke-opacity="{t["rim_alpha"]/255:.2f}" stroke-width="2"/>']
    parts += [f'  <polygon id="mask-pixels" points="{stairs}" fill="{t["stairs"]}"/>',
              f'  <line id="accepted-edge-halo" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{t["hole"]}" '
              f'stroke-width="{HALO_WIDTH}" stroke-linecap="round"/>',
              f'  <line id="accepted-edge" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{t["edge"]}" '
              f'stroke-width="{EDGE_WIDTH}" stroke-linecap="round"/>']
    for i, (x, y) in enumerate(EDGE):
        parts += [f'  <circle id="vertex-{i+1}" cx="{x}" cy="{y}" r="{NODE_RADIUS}" fill="{t["edge"]}"/>',
                  f'  <circle cx="{x}" cy="{y}" r="{NODE_HOLE}" fill="{t["hole"]}"/>']
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def _rgba(color, alpha=255):
    color = color.lstrip("#")
    return tuple(int(color[i:i+2], 16) for i in (0, 2, 4)) + (alpha,)


def render(size, theme="dark", tile=True):
    """Rasterize at 8x and downsample, so even 16 px icons get clean coverage."""
    t = THEMES[theme]
    ss = 8 if size <= 64 else 4
    big = size * ss
    k = big / UNIT
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    if tile:
        gradient = Image.new("RGBA", (1, 2))
        gradient.putdata([_rgba(t["tile_top"]), _rgba(t["tile_bottom"])])
        gradient = gradient.resize((big, big), Image.Resampling.BILINEAR)
        shape = Image.new("L", (big, big))
        ImageDraw.Draw(shape).rounded_rectangle((0, 0, big - 1, big - 1), TILE_RADIUS * k, fill=255)
        image.paste(gradient, (0, 0), shape)
        rim = ImageDraw.Draw(image, "RGBA")
        rim.rounded_rectangle((k, k, big - 1 - k, big - 1 - k), (TILE_RADIUS - 1) * k,
                              outline=_rgba(t["rim"], t["rim_alpha"]), width=max(1, round(2 * k)))
    draw = ImageDraw.Draw(image, "RGBA")
    draw.polygon([(x * k, y * k) for x, y in STAIRS], fill=_rgba(t["stairs"], t["stairs_alpha"]))
    (x1, y1), (x2, y2) = [(x * k, y * k) for x, y in EDGE]
    hole = _rgba(t["hole"]) if tile else (0, 0, 0, 0)
    for width, color in ((HALO_WIDTH, hole), (EDGE_WIDTH, _rgba(t["edge"]))):
        if color[3] == 0:
            continue
        draw.line((x1, y1, x2, y2), fill=color, width=round(width * k))
        for x, y in ((x1, y1), (x2, y2)):
            r = width * k / 2
            draw.ellipse((x - r, y - r, x + r, y + r), fill=color)
    for x, y in ((x1, y1), (x2, y2)):
        r = NODE_RADIUS * k
        draw.ellipse((x - r, y - r, x + r, y + r), fill=_rgba(t["edge"]))
        r = NODE_HOLE * k
        if tile:
            draw.ellipse((x - r, y - r, x + r, y + r), fill=hole)
        else:
            draw.ellipse((x - r, y - r, x + r, y + r), fill=(0, 0, 0, 0))
    return image.resize((size, size), Image.Resampling.LANCZOS)


def main(out):
    out.mkdir(parents=True, exist_ok=True)
    for theme in THEMES:
        (out / f"mark-{theme}.svg").write_text(svg(theme), encoding="utf8")
        (out / f"glyph-{theme}.svg").write_text(svg(theme, tile=False), encoding="utf8")
        for size in (16, 32, 64, 128, 256, 512, 1024):
            render(size, theme).save(out / f"mark-{theme}-{size}.png")
        render(1024, theme, tile=False).save(out / f"glyph-{theme}-1024.png")
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    frames = [render(s) for s in sizes]
    frames[-1].save(out / "studio.ico", format="ICO", sizes=[(s, s) for s in sizes],
                    append_images=frames[:-1])
    (out / "studio-mark.svg").write_text(svg("dark"), encoding="utf8")
    print(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=ROOT / "assets" / "brand")
    main(parser.parse_args().out)
