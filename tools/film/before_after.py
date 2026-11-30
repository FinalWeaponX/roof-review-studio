"""Record the same short edit in two builds of the editor, for a before-and-after clip.

    # v0.2.0 checked out next to this repository, e.g. git worktree add ../v020 v0.2.0
    xvfb-run -s "-screen 0 1920x1200x24" env ROOF_REVIEW_APP=../v020 ROOF_REVIEW_ANIMATION_SPEED=0.5 \\
        python tools/film/before_after.py --out film/compare --label before
    xvfb-run -s "-screen 0 1920x1200x24" env ROOF_REVIEW_UI_SCALE=1 ROOF_REVIEW_ANIMATION_SPEED=0.5 \\
        python tools/film/before_after.py --out film/compare --label after
    python film/compare.py

Both builds run at 100 % chrome scale in a 1920 x 1080 window on the storage-tank tile
and receive identical X11 input: switch to Overlay, trace, select the big tank's curved
edge, accept it, draw a three-point curve on the medium tank, finish, undo. Both run
under the same slowed clock and are conformed the same way (see takes.py), so their
motion is compared like for like.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import tempfile

from driver import SPEED, Stage
from takes import conform, screen_of

CURVE = ((313.2, 186.3), (363.5, 158.3), (413.8, 186.3))


def edit(s, out):
    ws = s.ws
    s.key("Right"); s.wait(.8)
    s.key("f"); s.wait(.5)
    s.move(1500, 800, .3); s.wait(.6)
    s.record(out)
    s.mark("start"); s.wait(.8)
    s.mark("overlay"); s.press("overlay", .7); s.wait(1.0)
    s.mark("trace"); s.key("a"); s.until(lambda: ws.proposals is not None); s.wait(.9)
    big = next(p for p in ws.proposals if len(p["edges"][0]["relays"]) == 7)
    target = big["edges"][0]["relays"][3]
    s.mark("select"); s.at(*target, duration=.7); s.wait(1.4)
    s.mark("accept"); s.press("adopt", .7); s.wait(1.6)
    s.key("Escape"); s.wait(.4)
    s.mark("curve"); s.press("curve", .8); s.wait(.6)
    for i, p in enumerate(CURVE):
        s.at(*p, duration=.6 if i else .8); s.wait(.35)
    s.mark("finish"); s.key("Escape"); s.wait(1.2)
    s.mark("undo"); s.key("ctrl+z"); s.wait(1.4)
    s.mark("end")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=Path("film/compare"))
    parser.add_argument("--label", required=True)
    args = parser.parse_args()
    out = args.out.resolve(); out.mkdir(parents=True, exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix="rrs-compare-"))
    os.environ["XDG_DATA_HOME"] = str(home)
    stage = Stage()
    video = out / f"{args.label}.mp4"
    stage.run(lambda s: edit(s, video))
    (out / f"{args.label}.json").write_text(json.dumps({"label": args.label, "speed": SPEED, "lag": stage.lag,
                                                        "marks": stage.marks, "clicks": stage.clicks}, indent=1),
                                            encoding="utf8")
    shutil.rmtree(home, ignore_errors=True)
    conform(video, SPEED)
    print(video, stage.marks[-1])


if __name__ == "__main__":
    main()
