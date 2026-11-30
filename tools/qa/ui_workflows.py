"""End-to-end check of the redesigned editor through real X11 pointer and keyboard input.

    xvfb-run -s "-screen 0 1920x1080x24" python tools/qa/ui_workflows.py --out qa-output

Every step drives the visible window with xdotool and then asserts on the editor's
saved state, the exported JSON and a reopened project. Screenshots land in --out.
"""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "film"))
from driver import Stage  # noqa: E402

LOG = []


def check(condition, message):
    LOG.append(("PASS" if condition else "FAIL", message))
    print(("PASS  " if condition else "FAIL  ") + message, flush=True)
    if not condition:
        raise AssertionError(message)


def near(a, b, tol=1.0):
    return len(a) == len(b) and all(abs(float(p) - float(q)) <= tol for u, v in zip(a, b) for p, q in zip(u, v))


def first_session(s, out, export):
    ws = s.ws
    s.screenshot(out / "01-fit-image.png")
    # 1. Bright roof and dark mask, ordinary and high zoom.
    s.press("mask"); s.wait(.5)
    check(ws.layer == "mask", "Mask view selected from the glass segmented control")
    s.screenshot(out / "02-fit-mask.png")
    vertex = (87, 233)
    s.wheel(12, *s.screen(127.5, 142.5)); s.wait(.6)
    check(ws.scale > 8, f"Wheel zoom reached {ws.scale:.1f}x on the diagonal edge")
    before = (ws.scale, ws.center, s.screen(*vertex))
    s.screenshot(out / "03-high-zoom-mask.png")
    for view in ("overlay", "image", "mask"):
        s.press(view, duration=.35); s.wait(.4)
        check((ws.scale, ws.center, s.screen(*vertex)) == before,
              f"{view}: same zoom, centre and screen position for native vertex {vertex}")
        s.screenshot(out / f"04-high-zoom-{view}.png")
    # Native pixel alignment: the mask pixel under a screen point matches its native coordinate.
    px = (120, 150)
    sx, sy = s.screen(px[0] + .5, px[1] + .5)
    s.move(sx, sy, .3); s.wait(.3)
    check(ws.readout == px, f"Pointer readout reports native pixel {px}")
    s.press("fit"); s.wait(.8)
    check(ws.fit_mode, "Fit restores the whole tile after an eased zoom")

    # 2. Proposal: straight edge on the assembly hall.
    s.press("image"); s.key("a"); s.until(lambda: ws.proposals is not None)
    s.wait(.3)
    s.at(127.5, 142.5); s.wait(.4)
    roof = next(p for p in ws.proposals if p["id"] == ws.proposal_id)
    ri, i = ws.proposal_edge
    check(roof["edges"][i]["line_type"] == "straight" and ri == 0, "Hall diagonal selected as a straight proposal edge")
    s.screenshot(out / "05-straight-proposal.png")
    s.press("adopt"); s.wait(.4)
    hall = ws.editor.shapes
    check(len(hall) == 1 and len(hall[0]["edges"]) == 8 and all(e["line_type"] == "straight" for e in hall[0]["edges"]),
          "Adopted hall: one polygon, eight straight edges")
    s.press("dismiss"); s.wait(.3)

    # Manual straight line (two clicks) and polygon (Enter closes).
    s.key("l"); s.at(30, 470); s.at(110, 490); s.wait(.3)
    check(ws.editor.shapes[-1]["kind"] == "line" and ws.editor.shapes[-1]["edges"][0]["line_type"] == "straight",
          "Line tool: two clicks save a straight line")
    s.key("p")
    for p in ((440, 420), (500, 420), (500, 500), (440, 500)):
        s.at(*p, duration=.3)
    s.key("Return"); s.wait(.3)
    check(ws.editor.shapes[-1]["kind"] == "polygon" and len(ws.editor.shapes[-1]["vertices"]) == 4,
          "Polygon tool: four vertices closed with Enter")
    n = len(ws.editor.shapes)
    s.key("ctrl+z"); s.wait(.3)
    check(len(ws.editor.shapes) == n - 1, "Ctrl+Z removes the polygon")
    s.key("ctrl+y"); s.wait(.3)
    check(len(ws.editor.shapes) == n, "Ctrl+Y restores it")
    s.press("undo"); s.wait(.2); s.press("redo"); s.wait(.2)
    check(len(ws.editor.shapes) == n, "Undo and redo buttons in the glass bar")

    # 3. Curved roof: proposal relays, then manual curves finished by Esc and by right-click.
    s.press("next"); s.wait(.8)
    check(ws.item["name"] == "02-storage-tanks", "Next tile opens the storage tanks")
    s.key("a"); s.until(lambda: ws.proposals is not None); s.wait(.3)
    big = next(p for p in ws.proposals if len(p["edges"][0]["relays"]) == 7)
    relay = big["edges"][0]["relays"][3]
    s.at(*relay); s.wait(.4)
    roof = next(p for p in ws.proposals if p["id"] == ws.proposal_id)
    ri, i = ws.proposal_edge
    check(roof["edges"][i]["line_type"] == "curve" and len(roof["edges"][i]["relays"]) == 7,
          "Tank arc selected: curve proposal with seven ordered intermediate points")
    s.screenshot(out / "06-curve-proposal.png")
    s.press("adopt"); s.wait(.3); s.press("dismiss"); s.wait(.3)
    s.key("c")
    pts = ((305.3, 216.5), (322.3, 175.3), (363.5, 158.3), (404.7, 175.3), (421.7, 216.5))
    for p in pts:
        s.at(*p, duration=.35)
    s.key("Escape"); s.wait(.3)
    line = ws.editor.shapes[-1]
    print("      curve saved:", line["vertices"], line["edges"][0]["relays"], flush=True)
    check(line["kind"] == "line" and line["edges"][0]["line_type"] == "curve"
          and near(line["edges"][0]["relays"], pts[1:-1]) and near(line["vertices"], [pts[0], pts[-1]]),
          "Curve tool + Esc: ends at the final left-click with three ordered intermediate points")
    s.screenshot(out / "07-manual-curve.png")
    s.key("c")
    for p in ((284.3, 369.0), (296.4, 339.9), (325.5, 327.8)):
        s.at(*p, duration=.35)
    s.at(330, 340, button=3, duration=.2); s.wait(.3)
    line = ws.editor.shapes[-1]
    check(line["edges"][0]["line_type"] == "curve" and len(line["edges"][0]["relays"]) == 1
          and near([line["vertices"][1]], [(325.5, 327.8)]),
          "Curve tool + right-click: commits at the last left-click, not at the right-click position")

    # 4. Courtyard: overlay, inner ring, phase contrast, magnetic lasso.
    s.press("next"); s.wait(.8)
    s.press("overlay"); s.key("a"); s.until(lambda: ws.proposals is not None); s.wait(.3)
    s.at((151 + 188) / 2, (197 + 318) / 2); s.wait(.4)
    check(ws.proposal_edge is not None and ws.proposal_edge[0] == 1, "Courtyard inner ring edge selectable")
    s.screenshot(out / "08-courtyard-hole.png")
    s.press("adopt"); s.wait(.3)
    yard = ws.editor.shapes[-1]
    check(len(yard.get("holes", [])) == 1, "Adopted courtyard keeps its interior hole")
    s.press("dismiss"); s.wait(.2)
    s.key("h"); s.until(lambda: "phase" in ws.views); s.wait(.4)
    check(ws.phase_enabled, "Phase contrast computed and shown (H)")
    s.screenshot(out / "09-phase.png")
    s.key("g")
    for p in ((364, 54), (444, 314), (115, 414), (36, 154)):
        s.at(*p, duration=.5); s.wait(.25)
    s.key("Return"); s.wait(.5)
    lasso = ws.editor.shapes[-1]
    check(lasso["method"] == "magnetic_lasso" and lasso["kind"] == "polygon", "Magnetic lasso: four anchors closed with Enter")
    s.screenshot(out / "10-lasso.png")
    s.key("h"); s.wait(.3)

    # 5. Keyboard focus, shortcuts, language.
    s.key("question"); s.wait(.4)
    check(ws.show_keys, "? opens the shortcut sheet"); s.screenshot(out / "11-shortcuts.png")
    s.key("Escape"); s.wait(.3)
    check(not ws.show_keys, "Esc closes the shortcut sheet")
    s.key("ctrl+Tab"); s.wait(.2)
    check(ws.focus_key is not None, f"Ctrl+Tab shows a focus ring on '{ws.focus_key}'")
    while ws.focus_key != "mask":
        s.key("ctrl+Tab", pause=.05)
    s.screenshot(out / "12-focus-ring.png")
    s.key("Return"); s.wait(.3)
    check(ws.layer == "mask", "Enter activates the focused control")
    s.key("Escape"); s.key("F6"); s.wait(.3)
    check(not ws.en and ws.controls["image"].text == "原图", "F6 switches the interface to Chinese")
    s.screenshot(out / "13-chinese.png")
    s.key("F6"); s.wait(.3)

    # 6. Export.
    s.key("ctrl+e"); s.until(lambda: export.exists())
    data = json.loads(export.read_text(encoding="utf8"))
    by_item = {img["item_id"]: img for img in data["images"]}
    yard_x = by_item["whu:test:03-courtyard"]
    tank_x = by_item["whu:val:02-storage-tanks"]
    check(any(p["holes"] for p in yard_x["polygons"]), "Export keeps the courtyard hole with its building")
    curves = [l for l in tank_x["lines"] if l["line_type"] == "curve"]
    check(curves and all(l["points"][0]["role"] == "start" and l["points"][-1]["role"] == "end" for l in curves)
          and any(sum(p["role"] == "relay" for p in l["points"]) == 7 for l in curves),
          "Export lists curve start, ordered relays and end")
    check(all(img["width"] == 512 and img["height"] == 512 for img in data["images"]), "Export in 512 x 512 native pixels")
    return {item: [len(i["polygons"]), len(i["lines"])] for item, i in by_item.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("qa-output"))
    args = parser.parse_args()
    out = args.out.resolve(); out.mkdir(parents=True, exist_ok=True)
    home = Path(tempfile.mkdtemp(prefix="rrs-qa-"))
    os.environ["XDG_DATA_HOME"] = str(home)
    export = out / "roof-review-labels.json"
    if export.exists():
        export.unlink()
    summary = {}
    stage = Stage(export_to=export)
    project = stage.ws.project
    stage.run(lambda s: summary.update(first_session(s, out, export)))
    # Reopen the same project and compare persisted geometry.
    stage = Stage()

    def reopen(s):
        check(s.ws.project == project, "Reopened the same project folder")
        check(s.ws.item["name"] == "03-courtyard", "Reopen restores the last tile")
        from whu_annotations import AnnotationStore
        store = AnnotationStore(project)
        counts = store.counts()
        check(counts == {"whu:train:01-assembly-hall": 3, "whu:val:02-storage-tanks": 3, "whu:test:03-courtyard": 2},
              f"Saved shape counts after reopen: {counts}")
        frame = s.ws.item
        check((frame["width"], frame["height"]) == (512, 512) and s.ws.raw.size == (512, 512),
              "Source image dimensions unchanged after reopen")
        s.screenshot(out / "14-reopened.png")
    stage.run(reopen)
    (out / "qa-log.txt").write_text("\n".join(f"{a}  {b}" for a, b in LOG) + "\n", encoding="utf8")
    print(f"{sum(a == 'PASS' for a, _ in LOG)} checks passed")


if __name__ == "__main__":
    main()
