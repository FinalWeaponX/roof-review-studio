"""Render the Roof Review Studio launch film from project.json.

    python film/render.py --out film/out            # the whole film
    python film/render.py --out /tmp/f --only 1 --preview   # one shot, quick look

Inputs: the editor captures in film/captures (tools/film/takes.py), narration WAVs in
film/vo (film/vo.py), the Inter and JetBrains Mono fonts (fontconfig), and ffmpeg with
libx264 and libass. Outputs: a 1920 x 1080 H.264/AAC master with a soft English
subtitle track, a second master with burned-in captions, the English SRT, the
mixed audio, a poster frame and SHOT_LIST.md with the final timings.

Every picture of the editor is a real screen capture. The renderer adds camera moves
(scale and drift over the captured frames), the line-to-curve match between the hall
and the tank, the reveal of the first line, the export card, the logo and credits, and
places every sound effect on the capture's own action times.
"""
import argparse
import json
import math
import re
from pathlib import Path
import shutil
import subprocess
import wave

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

import cards
import sound

HERE = Path(__file__).resolve().parent
NAME = "RoofReviewStudio-LaunchFilm-1080p"
W, H = 1920, 1080
FPS = 30


# ---- helpers -------------------------------------------------------------------------
def ff(*args):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", *map(str, args)], check=True)


clamp, ease_out, ease_io, ease_io5, spring = cards.clamp, cards.ease_out, cards.ease_io, cards.ease_io5, cards.spring


def lerp(a, b, t):
    return a + (b - a) * t


def note(name, octave):
    return sound.hz(name, octave)


class Capture:
    def __init__(self, folder, name):
        self.name = name
        self.path = folder / f"{name}.mp4"
        data = json.loads((folder / f"{name}.json").read_text(encoding="utf8"))
        self.marks = {m[0]: (m[1], m[2] if len(m) > 2 else {}) for m in data["marks"]}
        self.clicks = data.get("clicks", [])
        self.region = None

    def t(self, mark):
        return self.marks[mark][0]

    def resolve(self, value):
        """A source time: seconds, or "mark+offset" / "click2-0.3" written against the take's marks."""
        if isinstance(value, (int, float)):
            return float(value)
        m = re.fullmatch(r"([a-z0-9-]+?)(?:([+-][0-9.]+))?", value.strip())
        name, offset = m.group(1), float(m.group(2) or 0)
        if re.fullmatch(r"click[0-9]+", name):
            return self.clicks[int(name[5:])] + offset
        return self.t(name) + offset

    def data(self, mark):
        return self.marks[mark][1]


class Reader:
    """Sequential frames of a capture by source time; holding a time repeats its frame."""

    def __init__(self, path, start, size=(W, H)):
        self.path, self.start, self.size = path, max(0.0, start), size
        self.proc = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-ss", f"{self.start:.4f}", "-i", str(path),
                                      "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL)
        self.index = -1
        self.image = None

    def at(self, t):
        want = round((t - self.start) * FPS)
        n = self.size[0] * self.size[1] * 3
        while self.index < want:
            buf = self.proc.stdout.read(n)
            if len(buf) < n:
                break
            self.image = Image.frombuffer("RGB", self.size, buf, "raw", "RGB", 0, 1)
            self.index += 1
        return self.image

    def close(self):
        self.proc.kill()


def still(path, t):
    out = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", f"{t:.4f}", "-i", str(path), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return Image.frombuffer("RGB", (W, H), out, "raw", "RGB", 0, 1).copy()


def camera(img, scale=1.0, focus=(W / 2, H / 2), to=None, angle=0.0):
    """Scale (and turn) the frame about `focus`, placing that point at `to` on screen."""
    to = to or focus
    if abs(scale - 1) < 1e-4 and abs(angle) < 1e-5 and abs(to[0] - focus[0]) < .01 and abs(to[1] - focus[1]) < .01:
        return img
    c, s = math.cos(angle), math.sin(angle)
    a, b = c / scale, s / scale
    d, e = -s / scale, c / scale
    cx = focus[0] - a * to[0] - b * to[1]
    cy = focus[1] - d * to[0] - e * to[1]
    return img.transform((W, H), Image.Transform.AFFINE, (a, b, cx, d, e, cy), resample=Image.Resampling.BICUBIC)


def black(img, amount):
    return img if amount <= 0 else Image.blend(img, Image.new("RGB", (W, H)), clamp(amount))


class Timeline:
    """Map a shot's local time onto a capture's own clock: runs of footage and held frames."""

    def __init__(self, segments, cap):
        self.parts, t = [], 0.0
        for seg in segments:
            if isinstance(seg, dict):
                at = cap.resolve(seg["hold"])
                self.parts.append((t, seg["for"], at, at))
                t += seg["for"]
            else:
                a, b = map(cap.resolve, seg)
                self.parts.append((t, b - a, a, b))
                t += b - a
        self.duration = t

    def source(self, local):
        for start, length, a, b in self.parts:
            if local < start + length or (start, length, a, b) == self.parts[-1]:
                if a == b:
                    return a
                return a + min(local - start, length)
        return self.parts[-1][3]

    def local(self, source):
        """Where a source time first appears on the shot's clock (None if cut out)."""
        for start, length, a, b in self.parts:
            if a != b and a - 1e-6 <= source <= b + 1e-6:
                return start + (source - a)
        return None


# ---- shots -----------------------------------------------------------------------------
class Shot:
    duration = 0.0
    picture = ""

    def __init__(self):
        self.cues = []  # (local time, kind, params)

    def cue(self, at, kind, **params):
        if at is not None:
            self.cues.append((at, kind, params))

    def frame(self, t):
        raise NotImplementedError

    def close(self):
        pass


def pan_of(x):
    return clamp(.12 + .76 * x / W)


class Macro(Shot):
    """Extreme close-up of the stepped mask; one clean line draws across it; the controls
    arrive and the camera pulls back to the whole roof in the editor."""

    def __init__(self, cap, p):
        super().__init__()
        self.cap = cap
        self.stairs = still(cap.path, cap.t("hold-stairs") + p["stairs_still"])
        self.line = still(cap.path, cap.t("hold-line") + .6)
        self.a, self.draw, self.hold = p["stairs_hold"], p["draw"], p["line_hold"]
        self.b = self.a + self.draw + self.hold
        self.src0 = cap.t("reveal") - p["pre_reveal"]
        self.src1 = cap.t("hold-hall") + p["tail"]
        self.duration = self.b + (self.src1 - self.src0)
        self.reader = None
        info = cap.data("hold-line")
        s, e = np.array(info["start"]), np.array(info["end"])
        self.dir = (e - s) / np.linalg.norm(e - s)
        self.origin = s
        # The line is exactly the pixels that changed between the two stills.
        a = np.asarray(self.stairs, np.int16)
        b = np.asarray(self.line, np.int16)
        mask = (np.abs(a - b).sum(axis=2) > 24).astype(np.uint8) * 255
        self.mask = Image.fromarray(mask).filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.GaussianBlur(.8))
        yy, xx = np.mgrid[0:H, 0:W]
        self.proj = (xx - s[0]) * self.dir[0] + (yy - s[1]) * self.dir[1]
        on = mask > 0
        self.pmin, self.pmax = float(self.proj[on].min()), float(self.proj[on].max())
        glow = Image.fromarray(mask).filter(ImageFilter.GaussianBlur(10))
        self.glow = np.asarray(glow, np.float32) / 255
        self.focus = (1000.0, 578.75)
        self.picture = ("Extreme close-up of the stepped mask at 2356 %. One clean line draws across the steps, "
                        "the controls slide in and the camera pulls back to the whole hall roof in Mask view.")
        # Sound on the picture.
        self.cue(0.0, "whoosh", length=4.2, f0=60, f1=260, q=1.2, shape=.6, gain=-22)
        self.cue(self.a - .02, "swish", length=self.draw + .2, gain=-4, pan=.2, pan_end=.8)
        self.cue(self.a + self.draw - .05, "chime", freq=note("A", 5), length=3.4, gain=-10, pan=.78)
        self.cue(self.a + self.draw - .05, "pluck", freq=note("E", 6), gain=-16, pan=.8)
        reveal = self.b + (cap.t("reveal") - self.src0)
        for key, delay, x in (("tile", 0, 180), ("rail", .07, 40), ("views", .05, 960), ("history", .12, 1560),
                              ("output", .15, 1780), ("zoom", .18, 1800), ("readout", .21, 1600)):
            self.cue(reveal + delay + .05, "tick", freq=2900 + 160 * delay * 10, gain=-30, pan=pan_of(x))
        pull = self.b + (cap.t("pullback") - self.src0)
        self.cue(pull, "whoosh", length=2.6, f0=2600, f1=260, q=1.8, shape=.3, gain=-19)
        self.cue(pull + .1, "sub_drop", length=2.2, gain=-16)
        self.cue(self.b + (cap.t("fit") - self.src0) + .05, "thump", freq=62, gain=-21)

    def camera_scale(self, t):
        if t < self.a + self.draw:
            return 1.0 + .1 * ease_io(t / (self.a + self.draw))
        return 1.1 - .1 * ease_io5((t - self.a - self.draw) / self.hold)

    def frame(self, t):
        if t < self.b:
            if t < self.a:
                img = self.stairs
            elif t < self.a + self.draw:
                img = self._drawing((t - self.a) / self.draw)
            else:
                img = self._landed(t - self.a - self.draw)
            img = camera(img, self.camera_scale(t), self.focus)
            focus = 1 - ease_out(t / 1.8)
            if focus > 0:
                img = img.filter(ImageFilter.GaussianBlur(10 * focus))
            return black(img, 1 - ease_io(t / 1.4))
        if self.reader is None:
            self.reader = Reader(self.cap.path, self.src0)
        return self.reader.at(self.src0 + t - self.b)

    def _drawing(self, u):
        head = lerp(self.pmin - 40, self.pmax + 40, ease_io(u))
        m = np.clip((head - self.proj) / 28 + .5, 0, 1) * (np.asarray(self.mask, np.float32) / 255)
        a = np.asarray(self.stairs, np.float32)
        b = np.asarray(self.line, np.float32)
        out = a * (1 - m[..., None]) + b * m[..., None]
        # Bloom at the head and a short bright tail behind it.
        hx, hy = self.origin + self.dir * head
        yy, xx = np.ogrid[0:H, 0:W]
        dist2 = (xx - hx) ** 2 + (yy - hy) ** 2
        bloom = np.exp(-dist2 / (2 * 46 ** 2)) * .85
        tail = np.clip(1 - (head - self.proj) / 320, 0, 1) * (self.proj <= head) * self.glow * 1.6
        light = np.clip(bloom + tail, 0, 1.4)[..., None] * np.array([95, 240, 180], np.float32)
        out = out + light * .9
        return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))

    def _landed(self, dt):
        pulse = math.exp(-dt / .35) * .9
        if pulse < .02:
            return self.line
        b = np.asarray(self.line, np.float32)
        out = b + (self.glow * pulse)[..., None] * np.array([95, 240, 180], np.float32)
        return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))

    def last(self):
        return still(self.cap.path, self.src1 - .05)

    def close(self):
        if self.reader:
            self.reader.close()


def catmull(points, n=96):
    pts = [points[0]] + list(points) + [points[-1]]
    out = []
    for i in range(1, len(pts) - 2):
        p0, p1, p2, p3 = map(np.array, pts[i - 1:i + 3])
        for u in np.linspace(0, 1, n // (len(points) - 1), endpoint=False):
            out.append(.5 * ((2 * p1) + (-p0 + p2) * u + (2 * p0 - 5 * p1 + 4 * p2 - p3) * u ** 2
                             + (-p0 + 3 * p1 - 3 * p2 + p3) * u ** 3))
    out.append(np.array(points[-1]))
    return np.array(out)


def resample(poly, n):
    seg = np.linalg.norm(np.diff(poly, axis=0), axis=1)
    s = np.concatenate([[0], np.cumsum(seg)])
    target = np.linspace(0, s[-1], n)
    return np.stack([np.interp(target, s, poly[:, 0]), np.interp(target, s, poly[:, 1])], axis=1)


class Bridge(Shot):
    """The hall's line leads the eye: the camera dives along it, the line bends into the
    tank's curve, and the tank arrives underneath it."""

    def __init__(self, hall_still, hall, tanks, p):
        super().__init__()
        self.duration = p["duration"]
        self.hall = hall_still
        self.tank = still(tanks.path, tanks.t("hold") + p["tank_still"])
        info = hall.data("hold-hall")
        self.line = resample(np.array([info["start"], info["end"]], float), 120)
        arc = tanks.data("hold")
        self.arc = resample(catmull([arc["start"], *arc["relays"], arc["end"]]), 120)
        self.hall_focus = tuple(self.line.mean(axis=0))
        self.tank_focus = tuple(self.arc.mean(axis=0))
        self.picture = "Match move: the hall's accepted edge carries the camera to the storage tanks and bends into the tank's curved edge."
        self.cue(0.05, "whoosh", length=self.duration * .95, f0=400, f1=2600, q=2.4, shape=.55, gain=-13, pan=.5, pan_end=.6)
        self.cue(self.duration * .62, "pluck", freq=note("F#", 5), gain=-21, pan=.58)

    def frame(self, t):
        u = t / self.duration
        dive = ease_io5(u / .75)
        hs = 1 + 1.6 * dive
        hall = camera(self.hall, hs, self.hall_focus, (lerp(self.hall_focus[0], W / 2, dive), lerp(self.hall_focus[1], H / 2, dive)))
        arrive = ease_io5((u - .28) / .72)
        ts = 1.45 - .45 * arrive
        tank_to = (lerp(W / 2, self.tank_focus[0], arrive), lerp(H / 2, self.tank_focus[1], arrive))
        tank = camera(self.tank, ts, self.tank_focus, tank_to)
        mix = ease_io((u - .25) / .45)
        img = Image.blend(hall, tank, mix)
        blur = 6 * math.sin(math.pi * clamp((u - .1) / .7))
        if blur > .3:
            img = img.filter(ImageFilter.GaussianBlur(blur))
        img = black(img, .35 * math.sin(math.pi * clamp((u - .1) / .65)))
        # The line: hall coordinates under the hall camera, tank coordinates under the tank camera.
        hl = (self.line - self.hall_focus) * hs + np.array([lerp(self.hall_focus[0], W / 2, dive), lerp(self.hall_focus[1], H / 2, dive)])
        tl = (self.arc - self.tank_focus) * ts + np.array(tank_to)
        bend = ease_io5((u - .18) / .62)
        pts = hl * (1 - bend) + tl * bend
        color = tuple(round(lerp(a, b, bend)) for a, b in zip(cards.JADE, cards.AMBER))
        fade = 1 - ease_io((u - .82) / .18)
        if fade > 0:
            img = self._line(img, pts, color, fade)
        return img

    def _line(self, img, pts, color, alpha):
        x0, y0 = np.floor(pts.min(axis=0)) - 60
        x1, y1 = np.ceil(pts.max(axis=0)) + 60
        x0, y0, x1, y1 = int(max(0, x0)), int(max(0, y0)), int(min(W, x1)), int(min(H, y1))
        if x1 <= x0 or y1 <= y0:
            return img
        ss = 2
        layer = Image.new("L", ((x1 - x0) * ss, (y1 - y0) * ss))
        d = ImageDraw.Draw(layer)
        q = [((x - x0) * ss, (y - y0) * ss) for x, y in pts]
        d.line(q, fill=255, width=4 * ss, joint="curve")
        core = layer.resize((x1 - x0, y1 - y0), Image.Resampling.LANCZOS)
        glow = core.filter(ImageFilter.GaussianBlur(9))
        region = np.asarray(img.crop((x0, y0, x1, y1)), np.float32)
        c = np.array(color, np.float32)
        a = np.asarray(core, np.float32)[..., None] / 255 * alpha
        g = np.asarray(glow, np.float32)[..., None] / 255 * alpha
        region = region * (1 - a) + c * a + c * g * .9
        out = img.copy()
        out.paste(Image.fromarray(np.clip(region, 0, 255).astype(np.uint8)), (x0, y0))
        return out


class Footage(Shot):
    """A run of a capture with held frames and a slow camera move."""

    def __init__(self, cap, p, picture=""):
        super().__init__()
        self.cap = cap
        self.timeline = Timeline(p["segments"], cap)
        self.duration = self.timeline.duration
        self.cam = p.get("camera")  # {"from": s0, "to": s1, "focus": [x, y]}
        self.fade_in = p.get("fade_in", 0)
        self.reader = None
        self.picture = picture

    def at_mark(self, mark, offset=0.0):
        t = self.cap.t(mark) + offset
        return self.timeline.local(t)

    def at_source(self, t):
        return self.timeline.local(t)

    def frame(self, t):
        src = self.timeline.source(t)
        if self.reader is None:
            self.reader = Reader(self.cap.path, self.timeline.parts[0][2], self.size())
        img = self.reader.at(src)
        img = self.post(img, t)
        if self.cam:
            s = lerp(self.cam["from"], self.cam["to"], ease_io(t / self.duration))
            img = camera(img, s, tuple(self.cam["focus"]))
        if self.fade_in:
            img = black(img, 1 - ease_io(t / self.fade_in))
        return img

    def size(self):
        return (W, H)

    def post(self, img, t):
        return img

    def close(self):
        if self.reader:
            self.reader.close()


def detect_marks(path, start, end, points, rise=14, radius=6):
    """When each point's marker appears: the first frame where the count of dark pixels
    around it rises `rise` above its count just after `start`. Markers that cannot be
    told apart (the pointer may sit on one) are placed on the line through the others,
    since the editor reveals them at an even pace."""
    reader = Reader(path, start)
    base, found, t = None, [None] * len(points), start + 2 / FPS
    while t <= end and any(f is None for f in found):
        img = np.asarray(reader.at(t).convert("L"), np.int16)
        counts = [int((img[int(y - radius):int(y + radius), int(x - radius):int(x + radius)] < 70).sum()) for x, y in points]
        if base is None:
            base = counts
        for i, c in enumerate(counts):
            if found[i] is None and c >= base[i] + rise:
                found[i] = t
        t += 1 / FPS
    reader.close()
    known = [(i, f) for i, f in enumerate(found) if f is not None]
    if len(known) >= 2:
        k, b = np.polyfit([i for i, _ in known], [f for _, f in known], 1)
        found = [f if f is not None else float(k * i + b) for i, f in enumerate(found)]
    return found


class TanksProposal(Footage):
    def __init__(self, cap, p):
        super().__init__(cap, p, "Storage tanks with traced proposals. The reviewer selects the big tank's curved edge; "
                                 "its start, end and seven intermediate points appear in order. Enter accepts: the solid "
                                 "line sweeps the outline, the corners lock and the roof glows once.")
        relays = cap.data("hold")["relays"]
        click = cap.clicks[0]
        seen = detect_marks(cap.path, click, click + 1.6, relays)
        self.relay_times = seen
        for i, (when, (x, y)) in enumerate(zip(seen, relays)):
            if when is not None:
                self.cue(self.at_source(when), "pluck", freq=note(["D", "E", "F#", "A", "B", "D", "E"][i], 5 + (i >= 5)),
                         length=1.0, gain=-21, pan=pan_of(x), bright=.8)
        self.cue(self.at_source(click), "press", gain=-20, pan=pan_of(relays[3][0]))
        adopt = self.at_mark("adopt")
        self.cue(adopt, "tick", freq=2000, gain=-24, pan=.5)
        self.cue(adopt + .02, "whoosh", length=1.0, f0=900, f1=3600, q=2.6, shape=.55, gain=-19, pan=.35, pan_end=.65)
        self.cue(adopt + .62, "chime", freq=note("D", 6), length=3.0, gain=-19, pan=.5)
        self.cue(adopt + .62, "thump", freq=73, gain=-24)
        self.cue(self.at_mark("dismiss"), "tick", freq=1700, gain=-28, pan=.5)


class TanksDraw(Footage):
    def __init__(self, cap, p):
        super().__init__(cap, p, "The Curve tool springs out of the rail as an amber flag. Seven clicks around the medium "
                                 "tank: each point lands with a ring that tightens onto the line and a numbered tag. Esc "
                                 "keeps the curve at the last click.")
        clicks = cap.clicks[1:]
        tool = clicks[0]
        self.cue(self.at_source(tool), "press", gain=-19, pan=.06)
        self.cue(self.at_source(tool) + .03, "pop", freq=520, gain=-24, pan=.08)
        scale = ["D", "E", "F#", "A", "B", "D", "E"]
        for i, c in enumerate(clicks[1:8]):
            x = cap.data(f"point-{i}")["at"][0]
            self.cue(self.at_source(c), "press", gain=-21, pan=pan_of(x))
            self.cue(self.at_source(c) + .07, "pluck", freq=note(scale[i], 5 + (i >= 5)), length=.9, gain=-22,
                     pan=pan_of(x), bright=.7)
        fin = self.at_mark("finish")
        self.cue(fin, "tick", freq=2200, gain=-24, pan=.7)
        self.cue(fin + .05, "chime", freq=note("A", 5), length=2.6, gain=-21, pan=.7)


class Views(Shot):
    """Wide: Image to Overlay. Close-up at twice the size: Mask, Image, Overlay. Wide: Phase."""

    def __init__(self, wide, close, p):
        super().__init__()
        self.parts = []
        t = 0.0
        for item in p["cuts"]:
            cap = wide if item["take"] == "wide" else close
            a, b = cap.resolve(item["in"]), cap.resolve(item["out"])
            self.parts.append((t, cap, a, b, item.get("camera")))
            t += b - a
        self.duration = t
        self.readers = {}
        self.picture = ("Courtyard at 700 %: the selection glides from Image to Overlay while the roof and its vertices stay "
                        "anchored. Close-up of the view control at twice the size: Mask, Image, Overlay. Phase contrast on.")
        for start, cap, a, b, _ in self.parts:
            clicks = [c for c in cap.clicks if a <= c < b]
            for c in clicks:
                self.cue(start + c - a + .05, "slide", length=.3, up=True, gain=-21, pan=.5)
                self.cue(start + c - a, "tick", freq=2600, gain=-27, pan=.5)

    def frame(self, t):
        for start, cap, a, b, cam in reversed(self.parts):
            if t >= start:
                break
        key = (cap.name, a)
        if key not in self.readers:
            for r in self.readers.values():
                r.close()
            self.readers = {key: Reader(cap.path, a)}
        img = self.readers[key].at(a + t - start)
        if cam:
            u = (t - start) / (b - a)
            img = camera(img, lerp(cam["from"], cam["to"], ease_io(u)), tuple(cam["focus"]))
        return img

    def close(self):
        for r in self.readers.values():
            r.close()


class Glass(Footage):
    def __init__(self, cap, p):
        super().__init__(cap, p, "Image view at 295 %: the bright roof, the trees and the dark margin slide under the "
                                 "controls; the glass turns light or dark with what is beneath it and keeps its labels legible.")
        self.cue(self.at_mark("pan-away"), "whoosh", length=2.8, f0=300, f1=900, q=1.4, shape=.5, gain=-26, pan=.4, pan_end=.65)
        self.cue(self.at_mark("pan-back"), "whoosh", length=3.0, f0=900, f1=300, q=1.4, shape=.5, gain=-26, pan=.65, pan_end=.4)
        # A glint whenever the view control's glass changes appearance.
        flips = self.flips(cap, self.timeline.parts[0][2], self.timeline.parts[-1][3])
        for t in flips:
            self.cue(self.at_source(t), "shimmer", length=.7, gain=-27, pan=.5)

    @staticmethod
    def flips(cap, start, end):
        reader = Reader(cap.path, start)
        out, prev, t = [], None, start
        while t < end:
            img = np.asarray(reader.at(t).crop((760, 18, 1160, 70)).convert("L"), np.float32).mean()
            # Light glass reads about 165 here, dark glass about 100; switch with hysteresis.
            state = img > 130 if prev is None else (img > 140 if not prev else img > 120)
            if prev is not None and state != prev:
                out.append(t)
            prev = state
            t += 1 / FPS
        reader.close()
        return out


class Carousel(Shot):
    """The glass shot steps back into a card and slides away; the courtyard card slides in and fills the screen."""

    def __init__(self, a, b, p):
        super().__init__()
        self.a, self.b = a, b
        self.duration = p["duration"]
        self.base = cards.backdrop(40)
        self.picture = "Transition: the editor steps back into a floating card, slides left, and the courtyard card slides in."
        self.cue(.2, "whoosh", length=self.duration - .2, f0=500, f1=1800, q=2.0, shape=.5, gain=-21, pan=.75, pan_end=.25)

    def card(self, img, scale, x):
        w, h = round(W * scale), round(H * scale)
        small = img.resize((w, h), Image.Resampling.LANCZOS)
        mask = Image.new("L", (w, h))
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), round(28 * scale / .8), fill=255)
        return small, mask

    def frame(self, t):
        u = t / self.duration
        f = self.base.copy()
        out = ease_io5(u / .4)
        slide = ease_io5((u - .22) / .56)
        come = ease_io5((u - .62) / .38)
        s_a = 1 - .22 * out
        s_b = .78 + .22 * come
        xa = W / 2 - slide * W * 1.02
        xb = W / 2 + (1 - slide) * W * 1.02
        for img, s, x in ((self.a, s_a, xa), (self.b, s_b, xb)):
            if x + W * s / 2 < 0 or x - W * s / 2 > W:
                continue
            small, mask = self.card(img, s, x)
            shadow = Image.new("L", (W, H))
            ImageDraw.Draw(shadow).rounded_rectangle((x - small.width / 2 + 20, H / 2 - small.height / 2 + 40,
                                                       x + small.width / 2 - 20, H / 2 + small.height / 2 + 50),
                                                      40, fill=150 if s < .99 else 0)
            f = Image.composite(Image.new("RGB", (W, H)), f, shadow.filter(ImageFilter.GaussianBlur(40)))
            f.paste(small, (round(x - small.width / 2), round(H / 2 - small.height / 2)), mask)
        return f


class Courtyard(Footage):
    def __init__(self, cap, p):
        super().__init__(cap, p, "Courtyard in Overlay at 219 %. Trace; the reviewer picks an edge of the inner ring and "
                                 "accepts: outline and hole saved together. Undo and redo with their own motion; Export.")
        clicks = cap.clicks
        hole = cap.data("select-hole")["at"]
        self.cue(self.at_mark("trace"), "shimmer", length=.8, gain=-27, pan=.5)
        self.cue(self.at_mark("trace"), "tick", freq=2400, gain=-27, pan=.07)
        self.cue(self.at_source(clicks[0]), "press", gain=-20, pan=pan_of(hole[0]))
        adopt = self.at_source(clicks[1])
        self.cue(adopt, "press", gain=-19, pan=.45)
        self.cue(adopt + .02, "whoosh", length=1.0, f0=900, f1=3600, q=2.6, shape=.55, gain=-19, pan=.35, pan_end=.65)
        self.cue(adopt + .62, "chime", freq=note("F#", 5), length=3.0, gain=-19, pan=.5)
        self.cue(adopt + .62, "thump", freq=73, gain=-24)
        self.cue(self.at_source(clicks[2]), "tick", freq=1700, gain=-26, pan=.55)
        self.cue(self.at_mark("undo", .02), "rewind", gain=-20, pan=.5)
        self.cue(self.at_mark("redo", .02), "forward", gain=-20, pan=.5)
        ex = self.at_source(clicks[3])
        self.cue(ex, "press", gain=-19, pan=.85)
        self.cue(ex + .05, "chime", freq=note("A", 5), length=2.4, gain=-22, pan=.8)


class Card(Shot):
    def __init__(self, scene, picture):
        super().__init__()
        self.scene = scene
        self.duration = scene.duration
        self.picture = picture
        for at, kind, params in scene.cues:
            self.cue(at, kind, **params)

    def frame(self, t):
        return self.scene.frame(t)


# ---- the film ----------------------------------------------------------------------------
def build(project, captures):
    cap = {n: Capture(captures, n) for n in ("macro", "tanks", "views", "views_close", "glass", "courtyard")}
    P = {s["id"]: s for s in project["shots"]}
    shots = []
    macro = Macro(cap["macro"], P["1"]["params"])
    shots.append(("1", macro))
    shots.append(("2", Bridge(macro.last(), cap["macro"], cap["tanks"], P["2"]["params"])))
    shots.append(("3", TanksProposal(cap["tanks"], P["3"]["params"])))
    shots.append(("4", TanksDraw(cap["tanks"], P["4"]["params"])))
    shots.append(("5", Views(cap["views"], cap["views_close"], P["5"]["params"])))
    glass = Glass(cap["glass"], P["6"]["params"])
    shots.append(("6", glass))
    court = Courtyard(cap["courtyard"], P["8"]["params"])
    g_end = glass.timeline.source(glass.duration - 1 / FPS)
    c_start = court.timeline.source(0)
    shots.append(("7", Carousel(still(cap["glass"].path, g_end), still(cap["courtyard"].path, c_start), P["7"]["params"])))
    shots.append(("8", court))
    c_end = court.timeline.source(court.duration - 1 / FPS)
    export = cards.ExportCard(still(cap["courtyard"].path, c_end), captures / "courtyard-export.json", P["9"]["params"]["duration"])
    shots.append(("9", Card(export, "Export: the frame softens and a glass card rises with lines from the real exported JSON.")))
    logo = cards.LogoAndCredits(P["10"]["params"]["duration"], P["10"]["params"]["credits_at"])
    shots.append(("10", Card(logo, "The mark builds: three mask steps rise, the accepted edge draws across them, its two "
                                   "vertices land, the tile forms with a glass sheen and the name settles. Credits.")))
    return shots


def place(shots):
    starts, t = {}, 0.0
    for sid, shot in shots:
        starts[sid] = t
        t += shot.duration
    return starts, t


def read_wav(path):
    with wave.open(str(path)) as w:
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float64) / 32768
        return data.reshape(-1, w.getnchannels()), w.getframerate()


def write_wav(path, data, rate):
    data = np.clip(data, -1, 1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(data.shape[1]); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes((data * 32767).astype(np.int16).tobytes())


def stamp(t):
    ms = round(t * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def render_picture(shots, path, only=None, preview=False):
    enc = ["-c:v", "libx264", "-preset", "veryfast" if preview else "slow", "-crf", "22" if preview else "15",
           "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.1", "-r", str(FPS)]
    proc = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                             "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", *enc, str(path)], stdin=subprocess.PIPE)
    count = 0
    for sid, shot in shots:
        if only and sid not in only:
            continue
        n = round(shot.duration * FPS)
        for i in range(n):
            img = shot.frame(i / FPS)
            proc.stdin.write(img.convert("RGB").tobytes())
            count += 1
        shot.close()
        print(f"shot {sid}: {n} frames", flush=True)
    proc.stdin.close()
    proc.wait()
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=HERE / "out")
    parser.add_argument("--project", type=Path, default=HERE / "project.json")
    parser.add_argument("--only", action="append", help="render only these shot ids (picture only)")
    parser.add_argument("--preview", action="store_true", help="fast, lower-quality encode")
    parser.add_argument("--reuse-picture", type=Path, help="mix sound onto an already rendered picture.mp4")
    args = parser.parse_args()
    project = json.loads(args.project.read_text(encoding="utf8"))
    out = args.out.resolve(); out.mkdir(parents=True, exist_ok=True)
    work = out / "work"
    if args.reuse_picture:
        keep = out / "picture-reused.mp4"
        shutil.copy(args.reuse_picture, keep)
    shutil.rmtree(work, ignore_errors=True); work.mkdir()
    captures = (args.project.parent / project["captures"]).resolve()
    shots = build(project, captures)
    starts, duration = place(shots)
    picture = work / "picture.mp4"
    if args.reuse_picture:
        keep.replace(picture)
    else:
        render_picture(shots, picture, args.only, args.preview)
    if args.only:
        shutil.copy(picture, out / "preview.mp4")
        print(out / "preview.mp4")
        return

    # Sound: effects on the picture, narration, score ducked under the voice.
    SR = sound.SR
    total = int(duration * SR)
    events = []
    for sid, shot in shots:
        for at, kind, params in shot.cues:
            events.append(dict(at=starts[sid] + at, kind=kind, **params))
    fx = sound.effects(duration, events)
    voice = np.zeros((total, 2)); active = np.zeros(total); cues = []
    for line in project["narration"]:
        at = starts[line["shot"]] + line["offset"]
        resampled = work / (Path(line["file"]).stem + "-48k.wav")
        ff("-i", HERE / line["file"], "-ar", SR, "-ac", "1", "-af", "highpass=f=70,lowpass=f=15000", resampled)
        data, _ = read_wav(resampled)
        data = data[:, 0]
        s0 = int(at * SR); n = min(len(data), total - s0)
        voice[s0:s0 + n] += data[:n, None] * 10 ** (project["mix"]["voice_db"] / 20)
        active[s0:s0 + n] = 1
        cues.append((line, at, at + len(data) / SR))
    sc = project["score"]
    chords = [(starts[c[0]] + c[1], c[2]) for c in sc["chords"]]
    pulse = [(starts[a] + ao, starts[b] + bo, lvl) for a, ao, b, bo, lvl in sc["pulse"]]
    music = sound.score(duration, chords, pulse, sc["bpm"], sc["seed"])
    k = int(.3 * SR)
    smooth = np.convolve(active, np.hanning(2 * k) / np.hanning(2 * k).sum(), mode="same")
    mix_cfg = project["mix"]
    duck = 10 ** (mix_cfg["duck_db"] * np.clip(smooth * 1.4, 0, 1) / 20)
    mix = music * 10 ** (mix_cfg["score_db"] / 20) * duck[:, None] + fx * 10 ** (mix_cfg["effects_db"] / 20) + voice * .9
    raw = work / "mix-raw.wav"; write_wav(raw, mix / max(1.0, np.abs(mix).max()), SR)
    audio = out / f"{NAME}-mix.wav"
    target = f"I={mix_cfg['lufs']}:TP=-1.5:LRA=11"
    probe = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(raw), "-af", f"loudnorm={target}:print_format=json",
                            "-f", "null", "-"], capture_output=True, text=True, check=True).stderr
    m = json.loads(probe[probe.rindex("{"):probe.rindex("}") + 1])
    ff("-i", raw, "-af", f"loudnorm={target}:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
       f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true",
       "-ar", SR, audio)

    # Subtitles timed to the narration as placed.
    srt = out / f"{NAME}.en.srt"
    blocks = [f"{n}\n{stamp(a)} --> {stamp(b + .25)}\n" + "\n".join(line["caption"]) + "\n" for n, (line, a, b) in enumerate(cues, 1)]
    srt.write_text("\n".join(blocks), encoding="utf8")

    master = out / f"{NAME}.mp4"
    ff("-i", picture, "-i", audio, "-i", srt, "-map", "0:v", "-map", "1:a", "-map", "2:s",
       "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-c:s", "mov_text",
       "-metadata:s:s:0", "language=eng", "-metadata:s:a:0", "language=eng",
       "-metadata", "title=Roof Review Studio", "-movflags", "+faststart", master)
    style = ("FontName=Inter,FontSize=13,PrimaryColour=&H00F8F6F4,OutlineColour=&H00000000,BackColour=&H33101010,"
             "BorderStyle=4,Outline=0,Shadow=0,MarginV=40")
    captioned = out / f"{NAME}-captioned.mp4"
    ff("-i", picture, "-i", audio, "-vf", f"subtitles={srt}:force_style='{style}'",
       "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "slow", "-crf", "16", "-pix_fmt", "yuv420p",
       "-profile:v", "high", "-level", "4.1", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", captioned)
    poster = out / f"{NAME}-poster.jpg"
    ff("-ss", starts[project["poster"]["shot"]] + project["poster"]["offset"], "-i", picture, "-frames:v", "1",
       "-q:v", "2", "-update", "1", poster)

    rows = ["| Shot | Time | Source | Picture |", "| --- | --- | --- | --- |"]
    for sid, shot in shots:
        src = getattr(getattr(shot, "cap", None), "name", None)
        src = f"captures/{src}.mp4" if src else ("captures/views.mp4 + views_close.mp4" if sid == "5" else "cards.py / render.py")
        rows.append(f"| {sid} | {starts[sid]:05.2f}–{starts[sid] + shot.duration:05.2f} | {src} | {shot.picture} |")
    rows += ["", "| Line | Time | Narration |", "| --- | --- | --- |"]
    rows += [f"| {n} | {a:05.2f}–{b:05.2f} | {line['text']} |" for n, (line, a, b) in enumerate(cues, 1)]
    rows += ["", f"{len(events)} sound effects placed on capture action times (see the cues in render.py)."]
    (out / "SHOT_LIST.md").write_text("# Final shot list\n\nDuration " + f"{duration:.2f} s at {FPS} fps, 1920 × 1080.\n\n"
                                      + "\n".join(rows) + "\n", encoding="utf8")
    print(master, f"{duration:.2f}s")


if __name__ == "__main__":
    main()
