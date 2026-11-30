"""Build an original X cursor theme for screen captures (no third-party cursor art).

    python tools/film/make_cursors.py --out ~/.icons/RRS-Capture
    export XCURSOR_PATH=~/.icons XCURSOR_THEME=RRS-Capture XCURSOR_SIZE=24

Draws a pointer, crosshair, hand and move cursor at 24, 32 and 48 px and packs them
with xcursorgen under the X cursor names Tk asks for.
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

from PIL import Image, ImageDraw

INK, PAPER = (12, 14, 16, 255), (250, 251, 252, 255)


def _canvas(size, ss=8):
    return Image.new("RGBA", (size * ss, size * ss)), ss


def _finish(img, size):
    return img.resize((size, size), Image.Resampling.LANCZOS)


def pointer(size):
    img, ss = _canvas(size)
    k = size * ss / 24
    shape = [(3, 2), (3, 19.5), (7.4, 15.6), (10.2, 21.6), (13.1, 20.3), (10.4, 14.5), (16.2, 14.2)]
    pts = [(x * k, y * k) for x, y in shape]
    d = ImageDraw.Draw(img)
    d.polygon(pts, fill=PAPER)
    d.line(pts + [pts[0]], fill=INK, width=round(1.35 * k), joint="curve")
    inner = [(x * k, y * k) for x, y in [(4.3, 4.9), (4.3, 16.6), (7.7, 13.6), (10.6, 19.8), (11.6, 19.3), (8.9, 13.3), (13.3, 13.0)]]
    d.polygon(inner, fill=INK)
    return _finish(img, size), (round(3 * size / 24), round(2 * size / 24))


def crosshair(size):
    img, ss = _canvas(size)
    k = size * ss / 24
    d = ImageDraw.Draw(img)
    c = 12 * k
    for w, col in ((3.2, PAPER), (1.3, INK)):
        for a, b in (((12, 2.5), (12, 9.5)), ((12, 14.5), (12, 21.5)), ((2.5, 12), (9.5, 12)), ((14.5, 12), (21.5, 12))):
            d.line((a[0] * k, a[1] * k, b[0] * k, b[1] * k), fill=col, width=round(w * k))
    r = 1.3 * k
    d.ellipse((c - r, c - r, c + r, c + r), fill=INK, outline=PAPER, width=round(.6 * k))
    return _finish(img, size), (size // 2, size // 2)


def hand(size):
    img, hot = pointer(size)
    d = ImageDraw.Draw(img)
    r = size * .13
    x, y = size * .74, size * .78
    d.ellipse((x - r, y - r, x + r, y + r), fill=PAPER, outline=INK, width=max(1, size // 20))
    return img, hot


def move(size):
    img, ss = _canvas(size)
    k = size * ss / 24
    d = ImageDraw.Draw(img)
    for w, col in ((3.4, PAPER), (1.4, INK)):
        d.line((12 * k, 3 * k, 12 * k, 21 * k), fill=col, width=round(w * k))
        d.line((3 * k, 12 * k, 21 * k, 12 * k), fill=col, width=round(w * k))
    for tri in (((12, 1.5), (9, 5.5), (15, 5.5)), ((12, 22.5), (9, 18.5), (15, 18.5)),
                ((1.5, 12), (5.5, 9), (5.5, 15)), ((22.5, 12), (18.5, 9), (18.5, 15))):
        d.polygon([(x * k, y * k) for x, y in tri], fill=INK, outline=PAPER)
    return _finish(img, size), (size // 2, size // 2)


NAMES = {
    pointer: ["left_ptr", "arrow", "default", "top_left_arrow", "xterm", "watch", "X_cursor"],
    crosshair: ["crosshair", "cross", "tcross"],
    hand: ["hand2", "hand1", "pointer"],
    move: ["fleur", "move", "all-scroll"],
}


def build(out):
    cursors = out / "cursors"
    cursors.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for draw, names in NAMES.items():
            config = []
            for size in (24, 32, 48):
                img, (hx, hy) = draw(size)
                png = tmp / f"{draw.__name__}-{size}.png"
                img.save(png)
                config.append(f"{size} {hx} {hy} {png}")
            cfg = tmp / f"{draw.__name__}.cfg"
            cfg.write_text("\n".join(config) + "\n")
            target = cursors / names[0]
            subprocess.run(["xcursorgen", str(cfg), str(target)], check=True)
            for alias in names[1:]:
                link = cursors / alias
                if link.exists() or link.is_symlink():
                    link.unlink()
                link.symlink_to(names[0])
            img, _ = draw(48)
            img.save(out / f"preview-{draw.__name__}.png")
    (out / "index.theme").write_text("[Icon Theme]\nName=RRS-Capture\nComment=Original capture cursors for Roof Review Studio\n")
    print(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=Path.home() / ".icons" / "RRS-Capture")
    build(parser.parse_args().out)
