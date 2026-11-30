"""Record the editor takes used in the launch film.

    python tools/film/make_cursors.py --out /tmp/icons/RRS-Capture
    xvfb-run -s "-screen 0 1920x1200x24" env XCURSOR_PATH=/tmp/icons XCURSOR_THEME=RRS-Capture \\
        XCURSOR_SIZE=30 ROOF_REVIEW_UI_SCALE=1.25 ROOF_REVIEW_ANIMATION_SPEED=0.5 \\
        python tools/film/takes.py --out film/captures --take tanks --take views --take glass --take courtyard
    xvfb-run -s "-screen 0 1920x1200x24" env XCURSOR_PATH=/tmp/icons XCURSOR_THEME=RRS-Capture \\
        XCURSOR_SIZE=30 ROOF_REVIEW_UI_SCALE=1.25 ROOF_REVIEW_ANIMATION_SPEED=0.25 \\
        python tools/film/takes.py --out film/captures --take macro
    xvfb-run -s "-screen 0 3840x2400x24" env XCURSOR_PATH=/tmp/icons XCURSOR_THEME=RRS-Capture \\
        XCURSOR_SIZE=60 ROOF_REVIEW_UI_SCALE=2.5 ROOF_REVIEW_ANIMATION_SPEED=0.25 \\
        python tools/film/takes.py --out film/captures --take views_close

Each take starts from a fresh demo project, drives the real editor with X11 pointer and
key events, and records the top 1920 x 1080 of a 1920 x 1200 screen at 30 fps, so the
pointer can wait out of frame. The chrome is drawn at 125 %, the most common Windows
laptop setting. A software-rendered X server on a shared machine cannot redraw every
frame of every animation in real time, so the editor and the gestures run at half
speed (a quarter for the zoom pull-back and the 4K close-up) and conform() keeps every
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


def macro(s, out):
    """Extreme close-up of the stepped mask; one clean line lands on it; pull back into the editor.

    The film reveals the line along its length from the frames before and after the
    adoption, then cuts into the real pull-back, so the view is logged at both ends."""
    ws = s.ws
    s.key("m"); s.wait(.4)
    s.key("backslash"); s.wait(1.2)
    s.center_on(*HALL_EDGE)
    zoom_to(s, 24, *HALL_EDGE)
    s.center_on(*HALL_EDGE); s.wait(.5)
    s.park(); s.wait(.6)
    s.record(out)
    s.mark("hold-stairs", **view_of(s)); s.wait(3.0)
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
    # Eleven zoom-out steps, quick at first and settling, like a camera pulling away.
    for k in range(11):
        s.key("minus", pause=0); s.wait(.09 + .016 * k)
    s.wait(.45)
    s.mark("fit"); s.key("f"); s.wait(.7)
    s.mark("hold-hall", start=screen_of(s, a), end=screen_of(s, b), **view_of(s)); s.wait(3.0)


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


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=Path("film/captures"))
    parser.add_argument("--take", choices=("macro", "tanks", "views", "views_close", "courtyard", "glass"), action="append")
    args = parser.parse_args()
    out = args.out.resolve(); out.mkdir(parents=True, exist_ok=True)
    for name in args.take or ("macro", "tanks", "views", "courtyard", "glass"):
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
            stage.run(lambda s: {"macro": macro, "tanks": tanks, "views": views, "views_close": views_close,
                                 "glass": glass}[name](s, video))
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
