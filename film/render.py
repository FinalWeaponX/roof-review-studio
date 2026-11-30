"""Render the Roof Review Studio launch film from project.json.

    python film/render.py --out film/out            # the whole film
    python film/render.py --out /tmp/f --only 1 --preview   # one shot, quick look

Inputs: the editor captures in film/captures (tools/film/takes.py), narration WAVs in
film/vo (film/vo.py), the Inter and JetBrains Mono fonts (fontconfig), and ffmpeg with
libx264 and libass. Outputs: a 1920 x 1080 H.264/AAC master with a soft English
subtitle track, a second master with burned-in captions, the English SRT, the
mixed audio, a poster frame and SHOT_LIST.md with the final timings.

Every picture of the editor is a real screen capture. The renderer adds camera moves
(scale and drift over the captured frames, and the opening push assembled from stills the
editor drew at thirteen scales), a shallow depth of field in the opening, the reveal of the
first line, the line-to-curve match between the hall and the tank, the title, the export
card, the lineup of the three tiles, the logo and credits, and places every sound effect on
the capture's own action times.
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


# The notes points and anchors land on: D major pentatonic, rising.
PENTA = [("D", 4), ("E", 4), ("F#", 4), ("A", 4), ("B", 4), ("D", 5), ("E", 5)]


def pan_of(x):
    return clamp(.12 + .76 * x / W)


class Opening(Shot):
    """The cold open. The hall from above in Image view with the controls hidden; the model's mask
    dissolves in as the Overlay; the camera pushes in to the roof's north-west wall, where the mask's
    edge shows as a fine staircase under a shallow depth of field; one clean line draws along it;
    the controls return and the view pulls back to the whole roof in the editor.

    The push is made from stills the editor drew at thirteen scales along one path (see the
    opening take): every frame uses the closest still that covers the view, so nothing is ever
    enlarged by more than a few per cent and the picture stays the editor's own pixels."""

    def __init__(self, cap, p):
        super().__init__()
        self.cap, self.p = cap, p
        self.A = np.array(cap.data("wide-image")["anchor"], float)
        self.image = still(cap.path, cap.t("wide-image") + .6)
        self.stills = []
        k = 0
        while f"still-{k}" in cap.marks:
            d = cap.data(f"still-{k}")
            self.stills.append((still(cap.path, cap.t(f"still-{k}") + .12), d["scale"], np.array(d["center"], float)))
            k += 1
        self.s0, self.s1 = self.stills[0][1], self.stills[-1][1]
        self.c0, self.c1 = self.stills[0][2], self.stills[-1][2]
        self.stairs = still(cap.path, cap.t("hold-stairs") + .5)
        self.line = still(cap.path, cap.t("hold-line") + .6)
        # Timing.
        self.t_overlay = p["overlay_at"]
        self.t_push, self.push = p["push_at"], p["push"]
        self.t_draw = self.t_push + self.push + p["settle"]
        self.draw = p["draw"]
        self.t_cut = self.t_draw + self.draw + p["line_hold"]
        self.src0 = cap.t("reveal") - p["pre_reveal"]
        self.src1 = cap.t("hold-hall") + p["tail"]
        self.duration = self.t_cut + (self.src1 - self.src0)
        self.reader = None
        # The accepted wall, in native pixels, from its screen position in the close-up.
        info = cap.data("hold-line")
        to_native = lambda q: self.c1 + (np.array(q, float) - self.A) / self.s1
        self.wall = (to_native(info["start"]), to_native(info["end"]))
        s, e = np.array(info["start"], float), np.array(info["end"], float)
        self.dir = (e - s) / np.linalg.norm(e - s)
        self.origin = s
        a = np.asarray(self.stairs, np.int16)
        b = np.asarray(self.line, np.int16)
        changed = (np.abs(a - b).sum(axis=2) > 24)
        yy, xx = np.mgrid[0:H, 0:W]
        self.proj = (xx - s[0]) * self.dir[0] + (yy - s[1]) * self.dir[1]
        across = np.abs((xx - s[0]) * -self.dir[1] + (yy - s[1]) * self.dir[0])
        main = changed & (across < 16)
        soft = lambda m, r: np.asarray(Image.fromarray(m.astype(np.uint8) * 255).filter(ImageFilter.MaxFilter(3))
                                       .filter(ImageFilter.GaussianBlur(r)), np.float32) / 255
        self.main = soft(main, .8)
        self.rest = soft(changed & ~main, .8)
        self.pmin, self.pmax = float(self.proj[main].min()), float(self.proj[main].max())
        self.glow = soft(main, 9)
        r = np.hypot((xx - W / 2) / (W / 2), (yy - H / 2) / (H / 2))
        self.vignette = (1 - .2 * np.clip(r / 1.2, 0, 1) ** 2.2)[..., None].astype(np.float32)
        self.picture = ("Cold open. The assembly hall from above in Image view, controls hidden; the model's mask dissolves in "
                        "as the Overlay; a slow push to the roof's north-west wall at 718 %, where the mask edge reads as a fine "
                        "staircase under a shallow depth of field; one clean line draws along it; the controls return and the "
                        "view pulls back to the whole roof.")
        self._cues()

    # ---- sound ------------------------------------------------------------------------
    def _cues(self):
        cap = self.cap
        self.cue(0.0, "air", length=5.0, f0=120, f1=320, width=1.4, shape=.6, gain=-24)
        self.cue(self.t_overlay - .1, "air", length=1.6, f0=300, f1=700, width=1.2, shape=.45, gain=-25, pan=.45, pan_end=.6)
        self.cue(self.t_overlay + .15, "bell", freq=note("A", 3), length=4.0, gain=-22, pan=.5)
        self.cue(self.t_push, "air", length=self.push + .4, f0=140, f1=520, width=1.5, shape=.75, gain=-23)
        self.cue(self.t_draw - .02, "draw", length=self.draw + .2, gain=-9, pan=.3, pan_end=.7)
        self.cue(self.t_draw + self.draw - .05, "bell", freq=note("A", 4), length=3.8, gain=-14, pan=.62)
        self.cue(self.t_draw + self.draw - .05, "mallet", freq=note("E", 5), length=2.0, gain=-21, pan=.64)
        reveal = self.t_cut + (cap.t("reveal") - self.src0)
        for key, delay, x in (("tile", 0, 180), ("rail", .07, 40), ("views", .05, 960), ("history", .12, 1560),
                              ("output", .15, 1780), ("zoom", .18, 1800), ("readout", .21, 1600)):
            self.cue(reveal + delay + .05, "tap", freq=560 + 30 * delay * 10, gain=-31, pan=pan_of(x))
        pull = self.t_cut + (cap.t("pullback") - self.src0)
        self.cue(pull, "air", length=2.4, f0=1400, f1=220, width=1.3, shape=.3, gain=-21)
        self.cue(pull + .1, "sub_drop", length=2.2, gain=-17)
        self.cue(self.t_cut + (cap.t("fit") - self.src0) + .05, "thump", freq=62, gain=-22)

    # ---- the camera -------------------------------------------------------------------
    def base_scale(self, t):
        """The editor scale the camera is at: still during the wide shot, then the push."""
        if t < self.t_push:
            return self.s0
        u = ease_io((t - self.t_push) / self.push)
        return self.s0 * (self.s1 / self.s0) ** u

    def crop(self, t):
        """A little extra magnification that keeps the canvas margin out of the frame and
        breathes in slowly over the wide shot; it is given back as the controls return."""
        if t < self.t_push:
            return 1.035 + .035 * ease_io(t / self.t_push)
        if t < self.t_cut:
            return 1.07 + .05 * ease_io((t - self.t_push) / self.push)
        return 1.12 - .12 * ease_io((t - self.t_cut - .1) / 1.1)

    def center(self, b):
        u = math.log(b / self.s0) / math.log(self.s1 / self.s0)
        return self.c0 + (self.c1 - self.c0) * u

    def dof(self, t):
        if t < self.t_cut:
            return .2 * ease_io(t / 6) + .8 * ease_io((t - self.t_push - 1.5) / (self.push - 1.0))
        return 1 - ease_io((t - self.t_cut) / .6)

    def _view(self, sources, sv, c):
        """Draw the virtual view (scale sv, native centre c) from the best covering still."""
        need = np.array([self.A[0] / sv, self.A[1] / sv, (W - self.A[0]) / sv, (H - self.A[1]) / sv])
        best, slack = 0, 0.0
        for j, (img, sc, cc) in enumerate(sources):
            if sc > sv * 1.0001:
                break
            have = np.array([self.A[0] / sc, self.A[1] / sc, (W - self.A[0]) / sc, (H - self.A[1]) / sc])
            shift = np.array([c[0] - cc[0], c[1] - cc[1], cc[0] - c[0], cc[1] - c[1]])
            room = float((have - need - shift).min())
            if room >= 0:
                best, slack = j, room
        def render(j):
            img, sc, cc = sources[j]
            focus = tuple(self.A + (c - cc) * sc)
            return camera(img, sv / sc, focus, tuple(self.A))
        out = render(best)
        w = clamp(slack / 3.0)
        if best > 0 and w < 1:
            out = Image.blend(render(best - 1), out, w)
        return out

    def _finish(self, img, t, sv, c, amount, vignette=1.0):
        if amount > .01:
            a = self.A + (self.wall[0] - c) * sv
            b = self.A + (self.wall[1] - c) * sv
            d = (b - a) / np.linalg.norm(b - a)
            yy, xx = np.ogrid[0:H, 0:W]
            dist = np.abs((xx - a[0]) * -d[1] + (yy - a[1]) * d[0])
            w = np.clip((dist - 70) / 330, 0, 1) ** 1.3 * amount
            sharp = np.asarray(img, np.float32)
            soft = np.asarray(img.filter(ImageFilter.GaussianBlur(6)), np.float32)
            img = sharp * (1 - w[..., None]) + soft * w[..., None]
        else:
            img = np.asarray(img, np.float32)
        if vignette > 0:
            img = img * (1 - vignette * (1 - self.vignette))
        return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))

    # ---- frames -----------------------------------------------------------------------
    def frame(self, t):
        if t >= self.t_cut:
            return self._footage(t)
        b = self.base_scale(t)
        k = self.crop(t)
        sv, c = b * k, self.center(b)
        if t < self.t_push:
            mix = ease_io((t - self.t_overlay) / self.p["overlay"])
            sources = [(self.image, self.s0, self.c0)]
            img = self._view(sources, sv, c)
            if mix > 0:
                img = Image.blend(img, self._view(self.stills[:1], sv, c), mix)
        elif t < self.t_draw:
            img = self._view(self.stills, sv, c)
        else:
            if t < self.t_draw + self.draw:
                close = self._drawing((t - self.t_draw) / self.draw)
            else:
                close = self._landed(t - self.t_draw - self.draw)
            img = camera(close, k, tuple(self.A))
        img = self._finish(img, t, sv, c, self.dof(t))
        blur = 7 * (1 - ease_out(t / 2.6))
        if blur > .3:
            img = img.filter(ImageFilter.GaussianBlur(blur))
        return black(img, 1 - ease_io(t / 2.2))

    def _footage(self, t):
        if self.reader is None:
            self.reader = Reader(self.cap.path, self.src0)
        img = self.reader.at(self.src0 + t - self.t_cut)
        k = self.crop(t)
        img = camera(img, k, tuple(self.A))
        fade = 1 - ease_io((t - self.t_cut) / 1.2)
        if fade > 0:
            img = self._finish(img, t, self.s1 * k, self.c1, self.dof(t), fade)
        return img

    def _drawing(self, u):
        head = lerp(self.pmin - 40, self.pmax + 40, ease_io(u))
        m = np.clip((head - self.proj) / 28 + .5, 0, 1) * self.main
        a = np.asarray(self.stairs, np.float32)
        b = np.asarray(self.line, np.float32)
        out = a * (1 - m[..., None]) + b * m[..., None]
        hx, hy = self.origin + self.dir * head
        yy, xx = np.ogrid[0:H, 0:W]
        bloom = np.exp(-((xx - hx) ** 2 + (yy - hy) ** 2) / (2 * 40 ** 2)) * .55
        tail = np.clip(1 - (head - self.proj) / 300, 0, 1) * (self.proj <= head) * self.glow * 1.2
        light = np.clip(bloom + tail, 0, 1.2)[..., None] * np.array(cards.JADE, np.float32)
        out = out + light * .75
        return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))

    def _landed(self, dt):
        a = np.asarray(self.stairs, np.float32)
        b = np.asarray(self.line, np.float32)
        rest = ease_io(dt / .8) * self.rest
        m = np.maximum(self.main, rest)
        out = a * (1 - m[..., None]) + b * m[..., None]
        pulse = math.exp(-dt / .4) * .7
        out = out + (self.glow * pulse)[..., None] * np.array(cards.JADE, np.float32)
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
        self.cue(0.05, "air", length=self.duration * .95, f0=320, f1=1500, width=1.2, shape=.55, gain=-17, pan=.45, pan_end=.6)
        self.cue(self.duration * .62, "mallet", freq=note("F#", 4), length=1.6, gain=-21, pan=.58)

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
                n, o = PENTA[i]
                self.cue(self.at_source(when), "mallet", freq=note(n, o), length=1.2, gain=-21, pan=pan_of(x), bright=.8)
        self.cue(self.at_source(click), "press", gain=-20, pan=pan_of(relays[3][0]))
        adopt = self.at_mark("adopt")
        self.cue(adopt, "tap", freq=560, gain=-26, pan=.5)
        self.cue(adopt + .02, "air", length=1.0, f0=400, f1=1500, width=1.1, shape=.55, gain=-21, pan=.35, pan_end=.65)
        self.cue(adopt + .62, "bell", freq=note("D", 4), length=3.4, gain=-17, pan=.5)
        self.cue(adopt + .62, "thump", freq=73, gain=-24)
        self.cue(self.at_mark("dismiss"), "tap", freq=520, gain=-30, pan=.5)


class TanksDraw(Footage):
    def __init__(self, cap, p):
        super().__init__(cap, p, "The Curve tool springs out of the rail as an amber flag. Seven clicks around the medium "
                                 "tank: each point lands with a ring that tightens onto the line and a numbered tag. Esc "
                                 "keeps the curve at the last click.")
        clicks = cap.clicks[1:]
        tool = clicks[0]
        self.cue(self.at_source(tool), "press", gain=-19, pan=.06)
        self.cue(self.at_source(tool) + .03, "mallet", freq=note("A", 3), length=1.0, gain=-24, pan=.08)
        for i, c in enumerate(clicks[1:8]):
            x = cap.data(f"point-{i}")["at"][0]
            self.cue(self.at_source(c), "press", gain=-21, pan=pan_of(x))
            n, o = PENTA[i]
            self.cue(self.at_source(c) + .07, "mallet", freq=note(n, o), length=1.1, gain=-22, pan=pan_of(x), bright=.7)
        fin = self.at_mark("finish")
        self.cue(fin, "tap", freq=560, gain=-27, pan=.7)
        self.cue(fin + .05, "bell", freq=note("A", 4), length=3.0, gain=-19, pan=.7)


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
                self.cue(start + c - a + .02, "slide", length=.34, up=True, gain=-21, pan=.5)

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
        self.cue(self.at_mark("pan-away"), "air", length=2.8, f0=240, f1=700, width=1.4, shape=.5, gain=-26, pan=.4, pan_end=.65)
        self.cue(self.at_mark("pan-back"), "air", length=3.0, f0=700, f1=240, width=1.4, shape=.5, gain=-26, pan=.65, pan_end=.4)
        # A soft note whenever the view control's glass changes appearance: higher as it turns light.
        flips = self.flips(cap, self.timeline.parts[0][2], self.timeline.parts[-1][3])
        for i, t in enumerate(flips):
            self.cue(self.at_source(t), "mallet", freq=note(*(("A", 4) if i % 2 == 0 else ("E", 4))), length=1.6, gain=-25,
                     pan=.5, bright=.5)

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
        self.cue(.2, "air", length=self.duration - .2, f0=360, f1=1300, width=1.2, shape=.5, gain=-21, pan=.75, pan_end=.25)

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
        self.cue(self.at_mark("trace"), "air", length=.9, f0=300, f1=900, width=1.2, shape=.45, gain=-26, pan=.5)
        self.cue(self.at_mark("trace"), "tap", freq=600, gain=-29, pan=.07)
        self.cue(self.at_source(clicks[0]), "press", gain=-20, pan=pan_of(hole[0]))
        adopt = self.at_source(clicks[1])
        self.cue(adopt, "press", gain=-19, pan=.45)
        self.cue(adopt + .02, "air", length=1.0, f0=400, f1=1500, width=1.1, shape=.55, gain=-21, pan=.35, pan_end=.65)
        self.cue(adopt + .62, "bell", freq=note("F#", 4), length=3.4, gain=-17, pan=.5)
        self.cue(adopt + .62, "thump", freq=73, gain=-24)
        self.cue(self.at_source(clicks[2]), "tap", freq=540, gain=-28, pan=.55)
        self.cue(self.at_mark("undo", .02), "rewind", gain=-20, pan=.5)
        self.cue(self.at_mark("redo", .02), "forward", gain=-20, pan=.5)
        ex = self.at_source(clicks[3])
        self.cue(ex, "press", gain=-19, pan=.85)
        self.cue(ex + .05, "bell", freq=note("A", 4), length=3.0, gain=-21, pan=.8)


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


class Shapes(Footage):
    """Back on the tanks: a glide down to the flat roof, a polygon in four clicks, phase contrast,
    and the magnetic lasso round the small tank."""

    def __init__(self, cap, p):
        super().__init__(cap, p, "The view glides down to the flat roof and the small tank. The Polygon tool springs out as a "
                                 "jade flag; four clicks and Enter save the flat roof. Phase contrast turns the image into "
                                 "light edges; the Magnetic lasso, a violet flag, follows the small tank's rim from anchor to "
                                 "anchor; Enter saves it and phase contrast turns off.")
        clicks = cap.clicks
        self.cue(self.at_mark("pan"), "air", length=1.9, f0=260, f1=620, width=1.3, shape=.5, gain=-25, pan=.6, pan_end=.4)
        self.cue(self.at_mark("zoom"), "tap", freq=600, gain=-30, pan=.5)
        tool = self.at_source(clicks[0])
        self.cue(tool, "press", gain=-21, pan=.06)
        self.cue(tool + .04, "mallet", freq=note("D", 4), length=1.2, gain=-24, pan=.08)
        for i, c in enumerate(clicks[1:5]):
            x = cap.data(f"corner-{i}")["at"][0]
            n, o = PENTA[i]
            self.cue(self.at_source(c), "press", gain=-22, pan=pan_of(x))
            self.cue(self.at_source(c) + .06, "mallet", freq=note(n, o), length=1.2, gain=-23, pan=pan_of(x), bright=.7)
        close = self.at_mark("close-polygon")
        self.cue(close, "tap", freq=520, gain=-26, pan=.3)
        self.cue(close + .05, "bell", freq=note("F#", 4), length=3.0, gain=-19, pan=.3)
        ph = self.at_mark("phase")
        self.cue(ph - .05, "air", length=1.4, f0=200, f1=900, width=1.3, shape=.55, gain=-22)
        self.cue(ph + .25, "bell", freq=note("D", 3), length=4.0, gain=-20, pan=.5)
        lasso = self.at_source(clicks[5])
        self.cue(lasso, "press", gain=-21, pan=.06)
        self.cue(lasso + .04, "mallet", freq=note("A", 3), length=1.2, gain=-24, pan=.08)
        for i, c in enumerate(clicks[6:12]):
            x = cap.data(f"anchor-{i}")["at"][0]
            n, o = PENTA[(i + 2) % len(PENTA)]
            self.cue(self.at_source(c), "press", gain=-22, pan=pan_of(x))
            self.cue(self.at_source(c) + .06, "mallet", freq=note(n, o), length=1.2, gain=-23, pan=pan_of(x), bright=.7)
        done = self.at_mark("close-lasso")
        self.cue(done, "tap", freq=520, gain=-26, pan=.6)
        self.cue(done + .05, "bell", freq=note("A", 4), length=3.2, gain=-19, pan=.6)
        self.cue(self.at_mark("phase-off") - .05, "air", length=1.2, f0=900, f1=260, width=1.3, shape=.4, gain=-24)


class Keys(Footage):
    """The courtyard, accepted; the shortcuts sheet; the studio in Chinese; the controls step aside."""

    def __init__(self, cap, p):
        super().__init__(cap, p, "The courtyard with its outline and hole saved. ? opens the shortcuts sheet in glass; F6 turns "
                                 "every label to Chinese and back; \\ hides every control, leaving the roof alone, and brings "
                                 "them back.")
        self.cams = p.get("cameras", [])
        k = self.at_mark("keys")
        self.cue(k - .02, "tap", freq=600, gain=-29, pan=.5)
        self.cue(k, "air", length=.8, f0=300, f1=900, width=1.1, shape=.4, gain=-25)
        self.cue(self.at_mark("keys-off"), "air", length=.6, f0=900, f1=300, width=1.1, shape=.3, gain=-27)
        for name, freq in (("zh", note("F#", 4)), ("en", note("D", 4))):
            at = self.at_mark(name)
            self.cue(at, "tap", freq=580, gain=-29, pan=.9)
            self.cue(at + .05, "mallet", freq=freq, length=1.4, gain=-23, pan=.85)
        self.cue(self.at_mark("focus"), "air", length=1.0, f0=800, f1=220, width=1.2, shape=.35, gain=-24)
        self.cue(self.at_mark("focus-off"), "air", length=1.0, f0=220, f1=800, width=1.2, shape=.6, gain=-25)

    def frame(self, t):
        img = super().frame(t)
        src = self.timeline.source(t)
        for cam in self.cams:
            a, b = self.cap.resolve(cam["in"]), self.cap.resolve(cam["out"])
            if a <= src <= b:
                ramp = min(ease_io((src - a) / cam.get("ease", .8)), ease_io((b - src) / cam.get("ease", .8)))
                img = camera(img, 1 + (cam["scale"] - 1) * ramp, tuple(cam["focus"]))
        return img


class Lineup(Shot):
    """The three tiles as they were left, side by side: the last frame shrinks into its place
    while the other two arrive; a slow drift; the row fades into the logo's backdrop."""

    def __init__(self, tiles, p):
        super().__init__()
        self.tiles = [t.convert("RGB") for t in tiles]
        self.duration = p["duration"]
        self.base = cards.backdrop(40)
        self.scale = p.get("scale", .3)
        self.gap = p.get("gap", 44)
        self.picture = ("The three tiles side by side as the film left them: the hall with its outline, the tanks with every "
                        "roof accepted, the courtyard with its hole. A slow drift, then the row fades.")
        self.cue(.1, "air", length=1.6, f0=700, f1=240, width=1.3, shape=.35, gain=-24)
        for i, at in enumerate((.75, .95, 1.15)):
            self.cue(at, "mallet", freq=note(*[("D", 4), ("F#", 4), ("A", 4)][i]), length=2.4, gain=-22, pan=.25 + .25 * i)
        self.cards = []
        for img in self.tiles:
            w, h = round(W * self.scale), round(H * self.scale)
            small = img.resize((w, h), Image.Resampling.LANCZOS)
            mask = Image.new("L", (w, h))
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), 18, fill=255)
            self.cards.append((small, mask))

    def slots(self):
        w = W * self.scale
        x0 = W / 2 - (3 * w + 2 * self.gap) / 2 + w / 2
        return [x0 + i * (w + self.gap) for i in range(3)]

    def frame(self, t):
        d = self.duration
        f = self.base.copy()
        drift = 1 + .05 * ease_io(t / d)
        shrink = ease_io5(t / 1.3)
        slots = self.slots()
        fade = ease_io((t - (d - 1.1)) / 1.1)
        layer = f.copy()
        for i, (small, mask) in enumerate(self.cards):
            if i == 2:
                # The courtyard is the frame we just left: it shrinks from full screen into its slot.
                s = lerp(1.0, self.scale, shrink) * drift
                cx = lerp(W / 2, W / 2 + (slots[i] - W / 2) * drift, shrink)
                cy = H / 2
                arrive = 1.0
            else:
                arrive = ease_io5((t - .35 - .2 * i) / .9)
                if arrive <= 0:
                    continue
                s = self.scale * drift
                cx = W / 2 + (slots[i] - W / 2) * drift - (1 - arrive) * 160
                cy = H / 2 + (1 - arrive) * 40
            w, h = round(W * s), round(H * s)
            img = self.tiles[i] if s > .6 else small
            card = img.resize((w, h), Image.Resampling.BILINEAR if s > .6 else Image.Resampling.LANCZOS)
            m = Image.new("L", (w, h))
            ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), round(18 * s / self.scale), fill=round(255 * arrive))
            if s < .9:
                sh = Image.new("L", (W, H))
                ImageDraw.Draw(sh).rounded_rectangle((cx - w / 2 + 14, cy - h / 2 + 30, cx + w / 2 - 14, cy + h / 2 + 34),
                                                     30, fill=round(140 * arrive))
                layer = Image.composite(Image.new("RGB", (W, H)), layer, sh.filter(ImageFilter.GaussianBlur(26)))
            layer.paste(card, (round(cx - w / 2), round(cy - h / 2)), m)
        if fade > 0:
            layer = Image.blend(layer, f, fade)
        return layer


# ---- the film ----------------------------------------------------------------------------
def build(project, captures):
    names = ("opening", "tanks", "shapes", "views", "views_close", "glass", "courtyard", "keys")
    cap = {n: Capture(captures, n) for n in names}
    P = {s["id"]: s["params"] for s in project["shots"]}
    shots = []
    opening = Opening(cap["opening"], P["1"])
    shots.append(("1", opening))
    hall = opening.last()
    shots.append(("2", Card(cards.TitleCard(hall, P["2"]["duration"]),
                            "Title: the editor softens and darkens; the mark and the name arrive, then clear.")))
    shots.append(("3", Bridge(hall, cap["opening"], cap["tanks"], P["3"])))
    shots.append(("4", TanksProposal(cap["tanks"], P["4"])))
    shots.append(("5", TanksDraw(cap["tanks"], P["5"])))
    shapes = Shapes(cap["shapes"], P["6"])
    shots.append(("6", shapes))
    shots.append(("7", Views(cap["views"], cap["views_close"], P["7"])))
    glass = Glass(cap["glass"], P["8"])
    shots.append(("8", glass))
    court = Courtyard(cap["courtyard"], P["10"])
    g_end = glass.timeline.source(glass.duration - 1 / FPS)
    c_start = court.timeline.source(0)
    shots.append(("9", Carousel(still(cap["glass"].path, g_end), still(cap["courtyard"].path, c_start), P["9"])))
    shots.append(("10", court))
    c_end = court.timeline.source(court.duration - 1 / FPS)
    export = cards.ExportCard(still(cap["courtyard"].path, c_end), captures / "courtyard-export.json", P["11"]["duration"])
    shots.append(("11", Card(export, "Export: the frame softens and a glass card rises with lines from the real exported JSON, "
                                     "then settles away.")))
    keys = Keys(cap["keys"], P["12"])
    shots.append(("12", keys))
    tiles = [still(cap["opening"].path, cap["opening"].resolve(P["13"]["hall"])),
             still(cap["shapes"].path, cap["shapes"].resolve(P["13"]["tanks"])),
             still(cap["keys"].path, keys.timeline.source(keys.duration - 1 / FPS))]
    shots.append(("13", Lineup(tiles, P["13"])))
    logo = cards.LogoAndCredits(P["14"]["duration"], P["14"]["credits_at"])
    shots.append(("14", Card(logo, "The mark builds: three mask steps rise, the accepted edge draws across them, its two "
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
    layers = {name: [(starts[a] + ao, starts[b] + bo, lvl) for a, ao, b, bo, lvl in spans]
              for name, spans in sc["layers"].items()}
    music = sound.score(duration, chords, layers, sc["bpm"], sc["seed"])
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
        src = f"captures/{src}.mp4" if src else {"7": "captures/views.mp4 + views_close.mp4",
                                                  "13": "stills from opening, shapes and keys"}.get(sid, "cards.py / render.py")
        rows.append(f"| {sid} | {starts[sid]:05.2f}–{starts[sid] + shot.duration:05.2f} | {src} | {shot.picture} |")
    rows += ["", "| Line | Time | Narration |", "| --- | --- | --- |"]
    rows += [f"| {n} | {a:05.2f}–{b:05.2f} | {line['text']} |" for n, (line, a, b) in enumerate(cues, 1)]
    rows += ["", f"{len(events)} sound effects placed on capture action times (see the cues in render.py)."]
    (out / "SHOT_LIST.md").write_text("# Final shot list\n\nDuration " + f"{duration:.2f} s at {FPS} fps, 1920 × 1080.\n\n"
                                      + "\n".join(rows) + "\n", encoding="utf8")
    print(master, f"{duration:.2f}s")


if __name__ == "__main__":
    main()
