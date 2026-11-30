"""Cut the before-and-after clip from two recordings of the same edit (tools/film/before_after.py).

    python film/compare.py --takes film/compare --out film/out

The clip plays the v0.2.0 recording, then the v0.3.0 recording, each at 1600 x 900 with
the step on screen, then both side by side in sync, then 100 % details of the top bar, the tool rail and
the curve being drawn at the same moment of the edit, for type and spacing. A quiet tick marks
every click and key so the timing of each response can be compared by ear as well.
"""
import argparse
import json
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import cards
import render
import sound

W, H, FPS = 1920, 1080, 30
STEPS = [("overlay", "Switch to Overlay"), ("trace", "Trace the mask and select a curved edge"),
         ("accept", "Accept the outline"), ("curve", "Draw a three-point curve"), ("undo", "Undo")]
LABELS = {"before": ("Before", "v0.2.0"), "after": ("After", "v0.3.0")}


class Take:
    def __init__(self, folder, label):
        self.label = label
        self.path = folder / f"{label}.mp4"
        data = json.loads((folder / f"{label}.json").read_text(encoding="utf8"))
        self.marks = {m[0]: m[1] for m in data["marks"]}
        self.clicks = data["clicks"]
        self.keys = [self.marks[k] for k in ("trace", "finish", "undo")]

    def step(self, t):
        name = None
        for i, (key, text) in enumerate(STEPS):
            if t >= self.marks[key] - .35:
                name = f"{i + 1}   {text}"
        return name


def chip(d, xy, title, version, anchor="l"):
    big, small = cards.font("Inter:style=SemiBold", 30), cards.font("Inter:style=Regular", 26)
    w = d.textlength(title, font=big) + 14 + d.textlength(version, font=small)
    x, y = xy
    if anchor == "m":
        x -= w / 2
    d.text((x, y), title, font=big, fill=cards.TEXT)
    d.text((x + d.textlength(title, font=big) + 14, y + 4), version, font=small, fill=cards.TEXT_2)


def step_line(d, x, y, text, anchor="m"):
    if not text:
        return
    f = cards.font("Inter:style=Medium", 28)
    w = d.textlength(text, font=f)
    x0 = x - w / 2 if anchor == "m" else x
    d.rounded_rectangle((x0 - 22, y - 10, x0 + w + 22, y + 44), 27, fill=(26, 31, 36))
    d.text((x0, y), text, font=f, fill=cards.TEXT)


def framed(img, scale):
    w, h = round(W * scale), round(H * scale)
    small = img.resize((w, h), Image.Resampling.LANCZOS)
    mask = Image.new("L", (w, h))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), 18, fill=255)
    return small, mask


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--takes", type=Path, default=Path(__file__).resolve().parent / "compare")
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "out")
    args = parser.parse_args()
    out = args.out.resolve(); out.mkdir(parents=True, exist_ok=True)
    takes = {k: Take(args.takes.resolve(), k) for k in ("before", "after")}
    t0 = min(t.marks["overlay"] for t in takes.values()) - .7
    t1 = max(t.marks["undo"] for t in takes.values()) + 1.3
    run = t1 - t0
    base = cards.backdrop(34)
    picture = out / "compare-picture.mp4"
    proc = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                             "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "slow", "-crf", "15", "-pix_fmt",
                             "yuv420p", str(picture)], stdin=subprocess.PIPE)
    events, clock = [], 0.0

    def emit(img):
        nonlocal clock
        proc.stdin.write(img.convert("RGB").tobytes())
        clock += 1 / FPS

    def ticks(take, start):
        for c in take.clicks:
            if t0 <= c <= t1:
                events.append(dict(at=start + c - t0, kind="press", gain=-22, pan=.5))
        for k in take.keys:
            events.append(dict(at=start + k - t0, kind="tick", freq=2300, gain=-26, pan=.5))

    # Title.
    title_f, sub_f = cards.font("Inter Display:style=SemiBold", 64), cards.font("Inter:style=Regular", 30)
    for i in range(round(2.4 * FPS)):
        t = i / FPS
        f = base.copy(); d = ImageDraw.Draw(f, "RGBA")
        a = round(255 * cards.ease_out(t / .6) * (1 - cards.ease_io((t - 1.9) / .5)))
        cards.text_tracked(d, (W / 2, H / 2 - 70), "The same edit, before and after", title_f, cards.TEXT + (a,))
        cards.text_tracked(d, (W / 2, H / 2 + 20), "Roof Review Studio v0.2.0 and v0.3.0  ·  100 % scale  ·  identical input",
                           sub_f, cards.TEXT_2 + (a,))
        emit(f)
    # One after the other.
    for key in ("before", "after"):
        take = takes[key]
        reader = render.Reader(take.path, t0)
        start = clock
        ticks(take, start)
        for i in range(round(run * FPS)):
            t = t0 + i / FPS
            f = base.copy()
            small, mask = framed(reader.at(t), 1600 / 1920)
            f.paste(small, (160, 96), mask)
            d = ImageDraw.Draw(f, "RGBA")
            chip(d, (160, 34), *LABELS[key])
            step_line(d, W / 2, 1014, take.step(t))
            fade = min(cards.ease_out(i / 8), 1 - cards.ease_io((i - (run * FPS - 8)) / 8))
            emit(render.black(f, 1 - fade))
        reader.close()
    # Side by side, in sync.
    readers = {k: render.Reader(takes[k].path, t0) for k in takes}
    start = clock
    for k in takes:
        ticks(takes[k], start)
    for i in range(round(run * FPS)):
        t = t0 + i / FPS
        f = base.copy(); d = ImageDraw.Draw(f, "RGBA")
        for j, key in enumerate(("before", "after")):
            small, mask = framed(readers[key].at(t), 940 / 1920)
            x = 16 + j * (940 + 8)
            f.paste(small, (x, 290), mask)
            chip(d, (x + 470, 224), *LABELS[key], anchor="m")
        step_line(d, W / 2, 870, takes["after"].step(t))
        fade = min(cards.ease_out(i / 8), 1 - cards.ease_io((i - (run * FPS - 8)) / 8))
        emit(render.black(f, 1 - fade))
    for r in readers.values():
        r.close()
    # Detail at 100 %: the top bars, then the tool rail and the curve being drawn.
    moment = {k: takes[k].marks["finish"] - .25 for k in takes}
    frames = {k: render.still(takes[k].path, moment[k]) for k in takes}
    note_f = cards.font("Inter:style=Regular", 26)

    def detail(seconds, caption, layout):
        for i in range(round(seconds * FPS)):
            t = i / FPS
            f = base.copy(); d = ImageDraw.Draw(f, "RGBA")
            a = cards.ease_out(t / .45)
            for key, box, xy, label_xy in layout:
                crop = frames[key].crop(box)
                m = Image.new("L", crop.size)
                ImageDraw.Draw(m).rounded_rectangle((0, 0, crop.width - 1, crop.height - 1), 14, fill=round(255 * a))
                f.paste(crop, xy, m)
                if label_xy:
                    chip(d, label_xy, *LABELS[key])
            w = d.textlength(caption, font=note_f)
            d.text((W / 2 - w / 2, 990), caption, font=note_f, fill=cards.TEXT_2 + (round(255 * a),))
            emit(render.black(f, max(1 - cards.ease_out(t / .3), cards.ease_io((t - seconds + .45) / .45))))

    detail(4.0, "Detail at 100 %: the top bar", [
        ("before", (0, 0, 1920, 84), (0, 330), (24, 272)),
        ("after", (0, 0, 1920, 84), (0, 610), (24, 552))])
    detail(4.5, "Detail at 100 %: the tool rail and a curve being drawn", [
        ("before", (0, 330, 470, 650), (475, 230), (475, 172)),
        ("before", (1000, 300, 1470, 620), (975, 230), None),
        ("after", (0, 330, 470, 650), (475, 640), (475, 582)),
        ("after", (1000, 300, 1470, 620), (975, 640), None)])
    proc.stdin.close(); proc.wait()
    # Quiet ticks on every click and key, same for both builds.
    audio = sound.effects(clock + .5, events)
    audio = audio / (np.abs(audio).max() + 1e-9) * .35
    wav = out / "compare-audio.wav"
    render.write_wav(wav, audio, sound.SR)
    final = out / "RoofReviewStudio-BeforeAfter-1080p.mp4"
    render.ff("-i", picture, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
              "-shortest", "-movflags", "+faststart", final)
    picture.unlink(); wav.unlink()
    print(final, f"{clock:.1f}s")


if __name__ == "__main__":
    main()
