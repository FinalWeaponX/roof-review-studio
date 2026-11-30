"""Record the editor takes used in the launch film.

    python tools/film/make_cursors.py --out /tmp/icons/RRS-Capture
    xvfb-run -s "-screen 0 1920x1200x24" env XCURSOR_PATH=/tmp/icons XCURSOR_THEME=RRS-Capture \\
        XCURSOR_SIZE=30 ROOF_REVIEW_UI_SCALE=1.25 ROOF_REVIEW_ANIMATION_SPEED=0.5 \\
        python tools/film/takes.py --out film/captures --take tanks --take shapes --take views --take glass \\
        --take courtyard --take keys
    xvfb-run -s "-screen 0 1920x1200x24" env XCURSOR_PATH=/tmp/icons XCURSOR_THEME=RRS-Capture \\
        XCURSOR_SIZE=30 ROOF_REVIEW_UI_SCALE=1.25 ROOF_REVIEW_ANIMATION_SPEED=0.25 \\
        python tools/film/takes.py --out film/captures --take opening
    xvfb-run -s "-screen 0 3840x2400x24" env XCURSOR_PATH=/tmp/icons XCURSOR_THEME=RRS-Capture \\
        XCURSOR_SIZE=60 ROOF_REVIEW_UI_SCALE=2.5 ROOF_REVIEW_ANIMATION_SPEED=0.25 \\
        python tools/film/takes.py --out film/captures --take views_close

Each take starts from a fresh demo project, drives the real editor with X11 pointer and
key events, and records the top 1920 x 1080 of a 1920 x 1200 screen at 30 fps, so the
pointer can wait out of frame. The chrome is drawn at 125 %, the most common Windows
laptop setting. A software-rendered X server on a shared machine cannot redraw every
frame of every animation in real time, so the editor and the gestures run at half
speed (a quarter for the opening and the 4K close-up) and conform() keeps every
second (fourth) frame:
the footage plays at the editor's real animation timing with a new picture on every
frame. Action times, on the video's own clock, are written to <take>.json with the
screen positions of the features they touch.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from driver import SPEED, Stage

HALL_EDGE = (127.5, 142.5)


def zoom_to(s, scale, x, y, interval=.03):
    """Wheel towards a native point until the view reaches `scale`."""
    ws = s.ws
    while ws.scale * 1.16 <= scale + 1e-6 and ws.scale < 24:
        s.wheel(1, *s.screen(x, y), interval=interval)
        s.wait(.02)
    s.wait(.4)


def screen_of(s, p):
    x, y = s.ws.screen_point(*p)
    return [round(x, 1), round(y, 1)]


def view_of(s):
    ws = s.ws
    return dict(scale=round(ws.scale, 5), center=[round(c, 3) for c in ws.center],
                anchor=[round(c, 2) for c in ws._anchor()])


def tanks(s, out):
    """A curved roof: proposal points appear in order; then a curve drawn by hand."""
    ws = s.ws
    s.key("Right"); s.wait(.8)
    s.center_on(268, 190); s.wait(.3)
    zoom_to(s, 3.1, 268, 190)
    s.center_on(268, 190); s.wait(.4)
    s.key("a"); s.until(lambda: ws.proposals is not None); s.wait(.8)
    big = next(p for p in ws.proposals if len(p["edges"][0]["relays"]) == 7)
    edge = big["edges"][0]
    target = edge["relays"][3]
    s.move(*s.screen(target[0] + 9, target[1] + 9), .5)
    s.win.after(0, ws.canvas.focus_force); s.wait(1.0)
    s.record(out)
    vs = big["vertices"]
    s.mark("hold", start=screen_of(s, vs[0]), end=screen_of(s, vs[1]),
           relays=[screen_of(s, r) for r in edge["relays"]], **view_of(s))
    s.wait(1.6)
    s.mark("select-curve"); s.at(*target, duration=.3)
    s.mark("relays-appear"); s.wait(.4)
    s.move(*s.screen(target[0] + 60, target[1] + 70), .9); s.wait(1.3)
    s.mark("adopt"); s.key("Return"); s.wait(1.7)
    s.mark("dismiss"); s.key("Escape"); s.wait(.6)
    s.mark("curve-tool"); s.press("curve", .9); s.wait(.7)
    pts = ((305.3, 216.5), (313.2, 186.3), (334.0, 165.6), (363.5, 158.3), (393.0, 165.6), (413.8, 186.3), (421.7, 216.5))
    for i, p in enumerate(pts):
        s.mark(f"point-{i}", at=screen_of(s, p)); s.at(*p, duration=.62 if i else .9); s.wait(.3)
    s.wait(.3)
    s.mark("finish"); s.key("Escape"); s.wait(.4)
    s.move(*s.screen(330, 300), .9)
    s.mark("hold-curve"); s.wait(2.4)


def views(s, out):
    """Views switch at high zoom while the roof and every vertex stay anchored."""
    ws = s.ws
    s.key("Right"); s.wait(.5); s.key("Right"); s.wait(.6)
    s.key("a"); s.until(lambda: ws.proposals is not None); s.wait(.3)
    s.key("Return") if ws.proposal_id else None
    yard = ws.proposals[0]
    s.at(*yard["vertices"][0], duration=.3); s.wait(.3); s.key("Return"); s.wait(1.2); s.key("Escape"); s.wait(.3)
    target = (188, 197)
    s.center_on(*target); zoom_to(s, 7.0, *target); s.center_on(*target); s.wait(.4)
    s.move(*s.control("overlay"), .3); s.move(1200, 700, .2); s.wait(.6)
    s.record(out)
    s.mark("hold"); s.wait(1.0)
    s.mark("overlay"); s.press("overlay", .9); s.wait(1.3)
    s.mark("mask"); s.press("mask", .55); s.wait(1.3)
    s.mark("image"); s.press("image", .7); s.wait(1.2)
    s.mark("phase"); s.press("phase", .7); s.until(lambda: "phase" in ws.views); s.wait(1.3)
    s.mark("phase-off"); s.press("phase", .3); s.wait(.9)


def views_close(s, out):
    """The same view switches drawn at twice the size (UI scale 2.5 on a 3840 x 2160 window),
    recorded as a 1920 x 1080 window onto the views control and the roof beneath it."""
    ws = s.ws
    s.key("Right"); s.wait(.5); s.key("Right"); s.wait(.6)
    s.key("a"); s.until(lambda: ws.proposals is not None); s.wait(.3)
    yard = ws.proposals[0]
    s.at(*yard["vertices"][0], duration=.3); s.wait(.3); s.key("Return"); s.wait(1.2); s.key("Escape"); s.wait(.3)
    # Put the roof's top corner just below the view control, in the middle of the recorded window.
    top = min(yard["vertices"], key=lambda v: v[1])
    zoom_to(s, 9.0, *top)
    ax, ay = ws._anchor()
    target = (top[0] + (ax - 1920) / ws.scale, top[1] + (ay - 640) / ws.scale)
    s.center_on(*target); s.wait(.4)
    s.park(); s.wait(.6)
    region = (960, 0, 1920, 1080)
    s.record(out, region=region)
    s.mark("hold", region=list(region), **view_of(s)); s.wait(1.0)
    for key, wait in (("overlay", 1.5), ("mask", 1.4), ("image", 1.4), ("overlay", 1.6)):
        s.mark(key); s.press(key, .7); s.wait(wait)
    s.park(); s.wait(.5)


def courtyard(s, out, export):
    """The courtyard stays open; outline accepted; undo and redo; export."""
    ws = s.ws
    s.key("Right"); s.wait(.5); s.key("Right"); s.wait(.6)
    s.press("overlay", .2); s.wait(.3)
    s.center_on(240, 236); s.wheel(1, *s.screen(240, 236)); s.wait(.4); s.center_on(240, 236); s.wait(.3)
    s.park(); s.wait(.6)
    s.record(out)
    s.mark("hold"); s.wait(1.0)
    s.mark("trace"); s.key("a"); s.until(lambda: ws.proposals is not None); s.wait(.9)
    inner = ((151 + 188) / 2, (197 + 318) / 2)
    s.mark("select-hole", at=screen_of(s, inner)); s.at(*inner, duration=1.0); s.wait(1.8)
    s.mark("adopt"); s.press("adopt", .9); s.wait(1.8)
    s.mark("dismiss"); s.press("dismiss", .7); s.wait(.6)
    s.move(*s.screen(240, 460), .7); s.wait(.3)
    s.mark("undo"); s.key("ctrl+z"); s.wait(1.4)
    s.mark("redo"); s.key("ctrl+y"); s.wait(1.4)
    s.mark("export"); s.press("export", 1.0); s.until(lambda: export.exists()); s.wait(.2)
    s.move(*s.screen(300, 470), .8)
    s.mark("hold-export"); s.wait(2.2)


def glass(s, out):
    """Bright roof and dark trees slide under the glass controls; the glass answers what is beneath."""
    s.center_on(250, 250); s.wheel(3, *s.screen(250, 250)); s.wait(.4)
    s.center_on(250, 250); s.wait(.3)
    s.park(); s.wait(.6)
    s.record(out)
    s.mark("hold"); s.wait(.8)
    s.mark("pan-away")
    s.pan((1100, 400), (1350, 780), 2.6); s.wait(.6)
    s.mark("pan-back")
    s.pan((1350, 780), (780, 330), 3.0); s.wait(.3)
    s.park()
    s.mark("hold-end"); s.wait(1.4)


# ---- the three-minute cut -------------------------------------------------------------
HALL_CENTER = (250.0, 195.0)
OPEN_WIDE = 2.19 * 1.16 ** 4   # the image just fills the width of the window
OPEN_CLOSE = 2.19 * 1.16 ** 8
OPEN_STILLS = 12


def set_view(s, scale, center):
    """Frame the view exactly (for the stills of the opening push); drawn by the editor itself."""
    ws = s.ws

    def apply():
        ws._stop_zoom()
        ws.scale, ws.center, ws.fit_mode = scale, tuple(center), False
        ws.queue_base()
    s.win.after(0, apply)


def open_path(scale):
    """Where the opening push is centred at a given scale: from the middle of the hall roof to
    its north-west edge, moving evenly in log-scale so every still covers the next."""
    import math
    u = math.log(scale / OPEN_WIDE) / math.log(OPEN_CLOSE / OPEN_WIDE)
    return tuple(a + (b - a) * u for a, b in zip(HALL_CENTER, HALL_EDGE))


def opening(s, out):
    """The cold open: the hall from above in Image view with the controls hidden; the model's mask
    arrives as the Overlay; stills along a push to the roof's stepped edge; the line is accepted
    there; the controls return and the view pulls back to the whole roof."""
    ws = s.ws
    s.key("backslash"); s.wait(1.2)
    set_view(s, OPEN_WIDE, HALL_CENTER); s.wait(.8)
    s.park(); s.wait(.6)
    s.record(out)
    s.mark("wide-image", **view_of(s)); s.wait(1.5)
    s.mark("to-overlay"); s.win.after(0, lambda: ws.invoke("overlay")); s.wait(1.5)
    s.mark("wide-overlay", **view_of(s)); s.wait(.5)
    for k in range(OPEN_STILLS + 1):
        scale = OPEN_WIDE * (OPEN_CLOSE / OPEN_WIDE) ** (k / OPEN_STILLS)
        set_view(s, scale, open_path(scale)); s.wait(.45)
        s.mark(f"still-{k}", **view_of(s)); s.wait(.25)
    s.mark("hold-stairs", **view_of(s)); s.wait(1.0)
    s.mark("trace"); s.key("a"); s.until(lambda: ws.proposals is not None); s.wait(.6)
    s.mark("select-edge", at=screen_of(s, HALL_EDGE)); s.at(*HALL_EDGE, duration=.6); s.wait(.2)
    s.park(); s.wait(.3)
    roof = next(p for p in ws.proposals if p["id"] == ws.proposal_id)
    ri, i = ws.proposal_edge
    a, b = roof["vertices"][i], roof["vertices"][(i + 1) % len(roof["vertices"])]
    s.mark("adopt", start=screen_of(s, a), end=screen_of(s, b)); s.key("Return"); s.wait(1.4)
    s.mark("dismiss"); s.key("Escape"); s.wait(.3)
    s.park(); s.wait(.4)
    s.mark("hold-line", start=screen_of(s, a), end=screen_of(s, b), **view_of(s)); s.wait(2.0)
    s.mark("reveal"); s.key("backslash"); s.wait(.12)
    s.mark("pullback")
    for k in range(7):
        s.key("minus", pause=0); s.wait(.1 + .02 * k)
    s.wait(.35)
    s.mark("fit"); s.key("f"); s.wait(.8)
    s.mark("hold-hall", start=screen_of(s, a), end=screen_of(s, b), **view_of(s)); s.wait(3.5)


TANK_RECT = ((186, 333), (176, 382), (53, 357), (63, 307))
SMALL_TANK = (325.5, 369.0, 41.2)


def shapes(s, out):
    """Back on the storage tanks after the curve: a polygon round the flat roof, then phase
    contrast and the magnetic lasso round the small tank."""
    import math
    ws = s.ws
    # The state the tanks take ends in: the big tank accepted, the curve drawn on the medium tank.
    s.key("Right"); s.wait(.8)
    s.center_on(268, 190); s.wait(.3)
    zoom_to(s, 3.1, 268, 190)
    s.center_on(268, 190); s.wait(.4)
    s.key("a"); s.until(lambda: ws.proposals is not None); s.wait(.8)
    big = next(p for p in ws.proposals if len(p["edges"][0]["relays"]) == 7)
    s.at(*big["edges"][0]["relays"][3], duration=.3); s.wait(.4)
    s.key("Return"); s.wait(1.2); s.key("Escape"); s.wait(.5)
    s.press("curve", .3); s.wait(.4)
    for p in ((305.3, 216.5), (313.2, 186.3), (334.0, 165.6), (363.5, 158.3), (393.0, 165.6), (413.8, 186.3), (421.7, 216.5)):
        s.at(*p, duration=.25); s.wait(.15)
    s.key("Escape"); s.wait(.6)
    s.press("select", .3); s.wait(.3)
    s.move(*s.screen(330, 300), .4); s.wait(.6)
    s.record(out)
    s.mark("hold", **view_of(s)); s.wait(1.0)
    # Glide down to the flat roof and the small tank.
    target = (218, 356)
    a = s.screen(*target)
    ax, ay = ws._anchor()
    s.mark("pan")
    s.pan(a, (round(ax), round(ay)), 1.6); s.wait(.3)
    s.mark("zoom"); s.wheel(1, round(ax), round(ay)); s.wait(.6)
    s.mark("arrived", **view_of(s)); s.wait(.6)
    s.mark("polygon-tool"); s.press("polygon", .8); s.wait(.8)
    for i, p in enumerate(TANK_RECT):
        s.mark(f"corner-{i}", at=screen_of(s, p)); s.at(*p, duration=.75 if i else .9); s.wait(.35)
    s.wait(.3)
    s.mark("close-polygon"); s.key("Return"); s.wait(1.6)
    s.move(*s.screen(255, 300), .7); s.wait(.4)
    s.mark("phase"); s.key("h"); s.until(lambda: "phase" in ws.views); s.wait(1.6)
    s.mark("lasso-tool"); s.press("lasso", .8); s.wait(.8)
    cx, cy, r = SMALL_TANK
    anchors = [(cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))) for a in (-100, -40, 20, 80, 140, 200)]
    for i, p in enumerate(anchors):
        s.mark(f"anchor-{i}", at=screen_of(s, p)); s.at(*p, duration=.7 if i else .9); s.wait(.2)
        if i + 1 < len(anchors):
            q = anchors[i + 1]
            mid = (cx + (r - 1) * math.cos(math.radians(-100 + 60 * i + 30)), cy + (r - 1) * math.sin(math.radians(-100 + 60 * i + 30)))
            s.move(*s.screen(*mid), .45); s.wait(.35)
    s.wait(.4)
    s.mark("close-lasso"); s.key("Return"); s.wait(1.6)
    s.move(*s.screen(255, 300), .6); s.wait(.3)
    s.mark("phase-off"); s.key("h"); s.wait(1.4)
    s.mark("hold-end", **view_of(s)); s.wait(2.4)


def keys(s, out):
    """The courtyard as the courtyard take leaves it; the shortcuts sheet; Chinese; focus mode."""
    ws = s.ws
    s.key("Right"); s.wait(.5); s.key("Right"); s.wait(.6)
    s.press("overlay", .2); s.wait(.3)
    s.center_on(240, 236); s.wheel(1, *s.screen(240, 236)); s.wait(.4); s.center_on(240, 236); s.wait(.3)
    s.key("a"); s.until(lambda: ws.proposals is not None); s.wait(.6)
    inner = ((151 + 188) / 2, (197 + 318) / 2)
    s.at(*inner, duration=.4); s.wait(.6)
    s.press("adopt", .4); s.wait(1.4)
    s.press("dismiss", .4); s.wait(.6)
    s.park(); s.wait(.8)
    s.record(out)
    s.mark("hold"); s.wait(1.2)
    s.mark("keys"); s.key("question"); s.wait(3.2)
    s.mark("keys-off"); s.key("Escape"); s.wait(1.0)
    s.mark("zh"); s.key("F6"); s.wait(2.8)
    s.mark("en"); s.key("F6"); s.wait(1.2)
    s.mark("focus"); s.key("backslash"); s.wait(2.8)
    s.mark("focus-off"); s.key("backslash"); s.wait(1.8)
    s.mark("hold-end"); s.wait(1.0)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=Path("film/captures"))
    parser.add_argument("--take", choices=("opening", "tanks", "shapes", "views", "views_close", "courtyard", "glass", "keys"), action="append")
    args = parser.parse_args()
    out = args.out.resolve(); out.mkdir(parents=True, exist_ok=True)
    for name in args.take or ("opening", "tanks", "shapes", "views", "glass", "courtyard", "keys"):
        home = Path(tempfile.mkdtemp(prefix=f"rrs-{name}-"))
        os.environ["XDG_DATA_HOME"] = str(home)
        export = out / "courtyard-export.json"
        if name == "courtyard" and export.exists():
            export.unlink()
        size = (3840, 2160) if name == "views_close" else (1920, 1080)
        stage = Stage(export_to=export if name == "courtyard" else None, geometry=size)
        video = out / f"{name}.mp4"
        if name == "courtyard":
            stage.run(lambda s: courtyard(s, video, export))
        else:
            stage.run(lambda s: {"opening": opening, "tanks": tanks, "shapes": shapes, "views": views,
                                 "views_close": views_close, "glass": glass, "keys": keys}[name](s, video))
        (out / f"{name}.json").write_text(json.dumps({"take": name, "scale": stage.ws.S, "speed": SPEED, "lag": stage.lag, "marks": stage.marks,
                                                     "clicks": stage.clicks}, indent=1),
                                          encoding="utf8")
        shutil.rmtree(home, ignore_errors=True)
        conform(video, SPEED)
        print(video, stage.marks[-1])


def conform(video, speed):
    """Bring a slow-motion capture back to real time by keeping every 1/speed-th frame."""
    step = max(1, round(1 / speed))
    if step == 1:
        return
    raw = video.with_name(video.stem + "-raw.mp4")
    video.replace(raw)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(raw), "-vf",
                    f"select='not(mod(n\\,{step}))',setpts=N/(30*TB)", "-r", "30", "-c:v", "libx264", "-preset", "slow",
                    "-crf", "14", "-pix_fmt", "yuv420p", str(video)], check=True)
    raw.unlink()


if __name__ == "__main__":
    main()
