"""Record the three editor takes used in the launch film.

    python tools/film/make_cursors.py --out /tmp/icons/RRS-Capture
    xvfb-run -s "-screen 0 1920x1080x24" env XCURSOR_PATH=/tmp/icons XCURSOR_THEME=RRS-Capture XCURSOR_SIZE=24 \\
        python tools/film/takes.py --out film/captures

Each take starts from a fresh demo project, drives the real editor with X11 input and
records the screen at 1920 x 1080, 30 fps. Action times are written to <take>.json.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import tempfile

from driver import Stage


def hall(s, out):
    ws = s.ws
    s.press("mask", .2)
    s.center_on(127.5, 142.5)
    s.wheel(13, *s.screen(127.5, 142.5), interval=.02)
    s.wait(.6)
    s.move(*s.screen(150, 150), .2)
    s.wait(.8)
    s.record(out)
    s.mark("hold-staircase"); s.wait(4.4)
    s.mark("auto"); s.key("a"); s.until(lambda: ws.proposals is not None); s.wait(1.6)
    s.mark("select-edge"); s.at(127.5, 142.5, duration=1.0); s.move(*s.screen(150, 150), .7); s.wait(1.6)
    s.mark("zoom-out")
    for _ in range(9):
        s.wheel(-1, *s.screen(127.5, 142.5), interval=0); s.wait(.12)
    s.wait(1.2)
    s.mark("overlay"); s.press("overlay", .9); s.wait(.2)
    s.move(*s.screen(150, 175), .7); s.wait(1.4)
    s.mark("image"); s.press("image", .9); s.wait(.2)
    s.move(*s.screen(150, 175), .7)
    s.mark("hold-endpoints"); s.wait(3.2)


def tanks(s, out):
    ws = s.ws
    s.key("Right"); s.wait(.8)
    s.move(1500, 700, .2); s.wait(.5)
    s.record(out)
    s.mark("start"); s.wait(1.0)
    s.mark("auto"); s.key("a"); s.until(lambda: ws.proposals is not None); s.wait(.9)
    big = next(p for p in ws.proposals if len(p["edges"][0]["relays"]) == 7)
    s.mark("select-curve"); s.at(*big["edges"][0]["relays"][3], duration=1.0); s.wait(1.4)
    s.mark("zoom-curve")
    for _ in range(4):
        s.wheel(1, *s.screen(240, 125), interval=0); s.wait(.14)
    s.wait(2.2)
    s.mark("dismiss"); s.press("dismiss", .9); s.wait(.5)
    s.mark("curve-tool"); s.press("curve", .9); s.wait(.6)
    pts = ((191.5, 87.3), (226.8, 94.3), (256.7, 114.3), (276.7, 144.2), (283.7, 179.5))
    for i, p in enumerate(pts):
        s.mark(f"curve-point-{i}"); s.at(*p, duration=.75); s.wait(.35)
    s.wait(.4)
    s.mark("finish-esc"); s.key("Escape"); s.wait(.3)
    s.move(*s.screen(230, 160), .8)
    s.mark("hold-curve"); s.wait(2.6)


def courtyard(s, out, export):
    ws = s.ws
    s.key("Right"); s.wait(.6); s.key("Right"); s.wait(.6)
    s.press("overlay", .2); s.move(1500, 760, .2); s.wait(.8)
    s.record(out)
    s.mark("start"); s.wait(1.0)
    s.mark("auto"); s.key("a"); s.until(lambda: ws.proposals is not None); s.wait(.8)
    s.mark("select-hole"); s.at((151 + 188) / 2, (197 + 318) / 2, duration=1.0); s.wait(2.2)
    s.mark("phase"); s.press("phase", .9); s.until(lambda: "phase" in ws.views); s.wait(1.4)
    s.mark("dismiss"); s.press("dismiss", .8); s.wait(.3)
    s.mark("lasso"); s.press("lasso", .8); s.wait(.4)
    for i, p in enumerate(((36, 154), (200, 104), (364, 54))):
        s.mark(f"anchor-{i}"); s.at(*p, duration=1.0); s.wait(.45)
    s.move(*s.screen(444, 314), 1.2); s.wait(.9)
    s.mark("discard"); s.press("cancel", .9); s.wait(.6)
    s.mark("phase-off"); s.key("h"); s.wait(.3)
    s.mark("auto-2"); s.key("a"); s.until(lambda: ws.proposals is not None); s.wait(.3)
    s.at(250, 90, duration=.9); s.wait(.6)
    s.mark("adopt"); s.press("adopt", .9); s.wait(1.2)
    s.mark("dismiss-2"); s.press("dismiss", .7); s.wait(.3)
    s.mark("select-adopted"); s.at((151 + 300) / 2, (197 + 152) / 2, duration=.9); s.wait(.9)
    s.mark("export"); s.press("export", .9); s.until(lambda: export.exists()); s.wait(.2)
    s.move(*s.screen(300, 380), .8)
    s.mark("hold-export"); s.wait(2.0)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=Path("film/captures"))
    parser.add_argument("--take", choices=("hall", "tanks", "courtyard"), action="append")
    args = parser.parse_args()
    out = args.out.resolve(); out.mkdir(parents=True, exist_ok=True)
    for name in args.take or ("hall", "tanks", "courtyard"):
        home = Path(tempfile.mkdtemp(prefix=f"rrs-{name}-"))
        os.environ["XDG_DATA_HOME"] = str(home)
        export = out / "courtyard-export.json"
        if name == "courtyard" and export.exists():
            export.unlink()
        stage = Stage(export_to=export if name == "courtyard" else None)
        video = out / f"{name}.mp4"
        if name == "courtyard":
            stage.run(lambda s: courtyard(s, video, export))
        else:
            stage.run(lambda s: {"hall": hall, "tanks": tanks}[name](s, video))
        (out / f"{name}.json").write_text(json.dumps({"take": name, "marks": stage.marks}, indent=1), encoding="utf8")
        shutil.rmtree(home, ignore_errors=True)
        print(video, stage.marks[-1])


if __name__ == "__main__":
    main()
