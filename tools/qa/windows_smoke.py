"""Open a freshly unpacked Windows build and photograph the running editor.

    python tools/qa/windows_smoke.py dist/RoofReviewStudio-Windows-x64.zip --out smoke

1. Unpacks the portable ZIP into a clean folder.
2. Starts RoofReviewStudio.exe exactly as a user would, waits for its window and
   screenshots the desktop, then closes it.
3. Runs the packaged runtime against the packaged modules at 100 % and at 150 %
   chrome scale, drives a short review (views, zoom, trace, curve, language) through
   the editor's own event bindings and screenshots each state. Timings, the chosen
   typeface and the display scale are written to smoke/report.json.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import zipfile

SCENE = r'''
import json, os, sys, time, tempfile
app = sys.argv[1]; out = sys.argv[2]
sys.path.insert(0, app)
os.environ["LOCALAPPDATA"] = tempfile.mkdtemp()
import whu_ui_theme
dpi_aware = whu_ui_theme.enable_dpi_awareness()
import tkinter as tk
from PIL import ImageGrab
import roof_review, whu_editor_ui
win = tk.Tk()
project = roof_review.prepare_project()
ws = whu_editor_ui.open_whu_editor(win, project)
sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
win.geometry(f"{sw}x{sh-60}+0+0"); win.deiconify(); win.lift(); win.focus_force()
report = {"screen": [sw, sh], "dpi_aware": dpi_aware, "tk_scaling": float(win.tk.call("tk", "scaling")),
          "ui_scale": ws.S, "type": ws.type.describe(), "reduced_motion": ws.reduced_motion, "timings_ms": {}}
def pump(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        win.update(); time.sleep(.01)
def shot(name):
    pump(.6)
    x, y = win.winfo_rootx(), win.winfo_rooty()
    ImageGrab.grab(bbox=(x, y, x + win.winfo_width(), y + win.winfo_height())).save(os.path.join(out, name + ".png"))
def click(px, py, button=1):
    c = ws.canvas
    c.event_generate("<Motion>", x=px, y=py); pump(.05)
    c.event_generate(f"<ButtonPress-{button}>", x=px, y=py); pump(.08)
    c.event_generate(f"<ButtonRelease-{button}>", x=px, y=py); pump(.15)
def control(key):
    x, y, X, Y = ws.controls[key].box; return round((x+X)/2), round((y+Y)/2)
def at(nx, ny):
    sx, sy = ws.screen_point(nx, ny); click(round(sx), round(sy))
def timed(label, fn, n=8):
    fn(); t = time.perf_counter()
    for i in range(n): fn(i)
    report["timings_ms"][label] = round((time.perf_counter() - t) / n * 1000, 1)
pump(1.5); shot("01-fit-image")
click(*control("mask")); shot("02-fit-mask")
for _ in range(12):
    sx, sy = ws.screen_point(127.5, 142.5); ws.zoom(1.17, sx, sy); pump(.05)
shot("03-zoom-mask")
click(*control("image")); shot("04-zoom-image")
click(*control("overlay")); shot("05-zoom-overlay")
def pan(i):
    ws.center = (ws.center[0] + .6, ws.center[1]); ws.redraw_base(); win.update()
timed("pan_frame_at_zoom", lambda i=0: pan(i))
click(*control("fit")); pump(.6)
timed("static_redraw_at_fit", lambda i=0: (ws.redraw_base(), win.update()))
ws.canvas.event_generate("<KeyPress-a>"); pump(.2)
end = time.monotonic() + 30
while ws.proposals is None and time.monotonic() < end: pump(.05)
at(127.5, 142.5); shot("06-proposal")
click(*control("adopt")); pump(.25); shot("07-adopting"); pump(1.0)
click(*control("dismiss")); pump(.3)
click(*control("next")); pump(.6)
click(*control("curve")); pump(.3)
for p in ((305.3, 216.5), (322.3, 175.3), (363.5, 158.3), (404.7, 175.3)):
    at(*p)
sx, sy = ws.screen_point(421.7, 216.5); ws.canvas.event_generate("<Motion>", x=round(sx), y=round(sy))
shot("08-curve-drawing")
t = time.perf_counter()
for i in range(20):
    ws.canvas.event_generate("<Motion>", x=round(sx) + i, y=round(sy)); win.update()
report["timings_ms"]["pointer_move_while_drawing"] = round((time.perf_counter() - t) / 20 * 1000, 1)
at(421.7, 216.5); ws.canvas.event_generate("<KeyPress-Escape>"); pump(.2); shot("09-curve-saved")
report["curve_saved"] = ws.editor.shapes[-1]["edges"][0]["line_type"] == "curve" and len(ws.editor.shapes[-1]["edges"][0]["relays"]) == 3
ws.canvas.event_generate("<KeyPress-question>"); shot("10-shortcuts"); ws.canvas.event_generate("<KeyPress-Escape>")
ws.canvas.event_generate("<KeyPress-F6>"); shot("11-chinese"); ws.canvas.event_generate("<KeyPress-F6>")
json.dump(report, open(os.path.join(out, "report.json"), "w"), indent=1)
ws.close()
'''


def find_window(title, timeout=40):
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        n = user32.GetWindowTextLengthW(hwnd)
        if n and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            if buf.value == title:
                found.append(hwnd)
        return True
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        found.clear()
        user32.EnumWindows(proc(visit), 0)
        if found:
            return found[0]
        time.sleep(.5)
    return None


def log_images(out):
    import base64
    import io
    from PIL import Image
    for path in sorted(out.rglob("*.png")):
        buffer = io.BytesIO()
        Image.open(path).convert("RGB").save(buffer, "JPEG", quality=88)
        data = base64.b64encode(buffer.getvalue()).decode("ascii")
        print(f"::group::image {path.relative_to(out).as_posix()}")
        for i in range(0, len(data), 3000):
            print("B64 " + data[i:i + 3000])
        print("::endgroup::", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--out", type=Path, default=Path("smoke"))
    parser.add_argument("--log-images", action="store_true",
                        help="also print each screenshot as base64 JPEG in the log, for reviewers who cannot "
                             "download workflow artifacts")
    args = parser.parse_args()
    out = args.out.resolve(); out.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="rrs-smoke-"))
    with zipfile.ZipFile(args.archive) as archive:
        archive.extractall(root)
    app = root / "RoofReviewStudio"
    summary = {"archive": str(args.archive), "files": sum(1 for p in app.rglob("*") if p.is_file())}
    env = dict(os.environ, LOCALAPPDATA=str(root / "appdata"))
    # 1. The launcher, as a user would open it.
    launcher = subprocess.Popen([str(app / "RoofReviewStudio.exe")], env=env)
    hwnd = find_window("Roof Review Studio")
    summary["launcher_window"] = bool(hwnd)
    if hwnd:
        time.sleep(4)
        from PIL import ImageGrab
        ImageGrab.grab().save(out / "00-launcher-desktop.png")
        import ctypes
        ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        try:
            launcher.wait(20)
        except subprocess.TimeoutExpired:
            pass
    summary["launcher_exit"] = launcher.poll()
    if launcher.poll() is None:
        launcher.kill()
    # 2. The packaged runtime driving the packaged editor, at 100 % and 150 %.
    runtime = app / "runtime" / "python.exe"
    scene = root / "scene.py"
    scene.write_text(SCENE, encoding="utf8")
    env.update(TCL_LIBRARY=str(app / "runtime" / "tcl" / "tcl8.6"), TK_LIBRARY=str(app / "runtime" / "tcl" / "tk8.6"))
    for scale in ("1", "1.5"):
        folder = out / f"scale-{scale.replace('.', '_')}"
        folder.mkdir(exist_ok=True)
        run_env = dict(env, ROOF_REVIEW_UI_SCALE=scale) if scale != "1" else env
        result = subprocess.run([str(runtime), "-B", "-X", "utf8", str(scene), str(app), str(folder)],
                                env=run_env, capture_output=True, text=True, timeout=300)
        summary[f"scene_{scale}"] = {"returncode": result.returncode, "stderr": result.stderr[-3000:]}
        report = folder / "report.json"
        if report.exists():
            summary[f"scene_{scale}"]["report"] = json.loads(report.read_text())
    (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf8")
    print(json.dumps(summary, indent=1))
    if args.log_images:
        log_images(out)
    failed = not summary["launcher_window"] or any(summary[f"scene_{s}"]["returncode"] for s in ("1", "1.5"))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
