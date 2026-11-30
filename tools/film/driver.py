"""Drive the real Roof Review Studio window with X11 input for QA and film capture.

The editor runs in this process on the Tk main thread. A choreography thread sends
real pointer and keyboard events with xdotool, so every action goes through the
application's own bindings, selection, history and save logic. The thread only
reads workspace state to locate features in native image coordinates.

Requires Linux with an X server (Xvfb), xdotool and, for recording, ffmpeg.
"""
import json
import math
import os
import re
from pathlib import Path
import subprocess
import sys
import threading
import time
import tkinter as tk

# ROOF_REVIEW_APP points the driver at another checkout, for example the previous release
# when recording a before-and-after comparison.
ROOT = Path(os.environ.get("ROOF_REVIEW_APP") or Path(__file__).resolve().parents[2]).resolve()
sys.path.insert(0, str(ROOT))

import roof_review  # noqa: E402
import whu_editor_ui  # noqa: E402

SIZE = (1920, 1080)
# With ROOF_REVIEW_ANIMATION_SPEED below 1 the editor animates in slow motion; the driver
# slows every gesture to match and logs times on the film clock, so the renderer can play
# every 1/SPEED-th captured frame and restore real speed.
SPEED = getattr(whu_editor_ui, "ANIMATION_SPEED", None)


class _SlowClock:
    """Stands in for the time module inside an older editor that has no speed setting."""

    def __init__(self, speed):
        self.speed = speed

    def monotonic(self):
        return time.monotonic() * self.speed

    def __getattr__(self, name):
        return getattr(time, name)


if SPEED is None:
    SPEED = max(.05, min(1., float(os.environ.get("ROOF_REVIEW_ANIMATION_SPEED") or 1)))
    if SPEED != 1:
        whu_editor_ui.time = _SlowClock(SPEED)


def xdo(*args):
    subprocess.run(["xdotool", *map(str, args)], check=True)


class Stage:
    def __init__(self, project=None, geometry=SIZE, export_to=None):
        self.win = tk.Tk()
        self.win.withdraw()
        project = roof_review.prepare_project(project)
        if export_to is not None:
            # The capture skips the platform save dialog; the export itself is the real code path.
            whu_editor_ui.filedialog.asksaveasfilename = lambda **kw: str(export_to)
        self.ws = whu_editor_ui.open_whu_editor(self.win, project)
        w, h = geometry
        self.size = geometry
        self.win.geometry(f"{w}x{h}+0+0")
        self.win.deiconify()
        self.pointer = (w // 2, h // 2)
        self.recorder = None
        self.error = None
        self.t0 = None
        self.marks = []
        self.clicks = []
        self.lag = 0.0

    # ---- coordinates -------------------------------------------------
    def screen(self, x, y):
        sx, sy = self.ws.screen_point(x, y)
        return round(sx), round(sy)

    def control(self, key):
        x, y, X, Y = self.ws.controls[key].box
        return round((x + X) / 2), round((y + Y) / 2)

    # ---- input -------------------------------------------------------
    def move(self, x, y, duration=.6, settle=.05):
        """Glide the pointer with an ease-in-out path at about 60 updates per second."""
        x0, y0 = self.pointer
        duration /= SPEED; settle /= SPEED
        steps = max(1, round(duration * 60))
        bend = (y - y0) * .06, (x0 - x) * .06
        for i in range(1, steps + 1):
            t = i / steps
            e = t * t * (3 - 2 * t)
            arc = math.sin(math.pi * e)
            xdo("mousemove", round(x0 + (x - x0) * e + bend[0] * arc), round(y0 + (y - y0) * e + bend[1] * arc))
            time.sleep(duration / steps * .6)
        xdo("mousemove", x, y)
        self.pointer = (x, y)
        time.sleep(settle)

    def click(self, x=None, y=None, button=1, duration=.6, hold=.08):
        if x is not None:
            self.move(x, y, duration)
        if self.t0 is not None:
            self.clicks.append(self.now())
        xdo("mousedown", button)
        time.sleep(hold / SPEED)
        xdo("mouseup", button)
        time.sleep(.12 / SPEED)

    def press(self, control, duration=.6):
        self.click(*self.control(control), duration=duration)

    def at(self, x, y, duration=.6, button=1):
        self.click(*self.screen(x, y), button=button, duration=duration)

    def pan(self, start, end, duration=.6):
        """Middle-button drag: the editor's own pan gesture."""
        self.move(*start, .2)
        xdo("mousedown", 2)
        self.move(*end, duration)
        xdo("mouseup", 2)
        time.sleep(.1)

    def center_on(self, x, y):
        """Pan so a native point sits in the middle of the canvas stage."""
        sx, sy = self.ws._anchor()
        self.pan(self.screen(x, y), (round(sx), round(sy)), .3)

    def key(self, *keys, pause=.15):
        for k in keys:
            xdo("key", "--clearmodifiers", k)
            time.sleep(pause / SPEED)

    def wheel(self, notches, x, y, interval=.07):
        self.move(x, y, .5)
        button = 4 if notches > 0 else 5
        for _ in range(abs(notches)):
            xdo("click", button)
            time.sleep(interval / SPEED)

    def wait(self, seconds):
        time.sleep(seconds / SPEED)

    def now(self):
        """Seconds since the recording started, on the film clock."""
        return round((time.monotonic() - self.t0) * SPEED, 3)

    def until(self, predicate, timeout=20):
        end = time.monotonic() + timeout / SPEED
        while time.monotonic() < end:
            if predicate():
                return True
            time.sleep(.05)
        raise TimeoutError("Condition not reached")

    # ---- capture -----------------------------------------------------
    def record(self, path, fps=30, region=None):
        """Record the screen from (0, 0), or a (x, y, w, h) region of it, at 1920 x 1080 or the region size.

        Recording starts a moment after ffmpeg is launched; x11grab reports the wall-clock
        time of its first frame, so stop() can move every mark onto the video's own clock."""
        display = os.environ.get("DISPLAY", ":99")
        x, y, w, h = region or (0, 0, *SIZE)
        self.log = open(str(path) + ".log", "w+")
        self.recorder = subprocess.Popen(
            ["ffmpeg", "-hide_banner", "-nostats", "-loglevel", "info", "-y", "-f", "x11grab", "-draw_mouse", "1",
             "-video_size", f"{w}x{h}", "-framerate", str(fps), "-i", f"{display}+{x},{y}",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv420p", str(path)],
            stdin=subprocess.PIPE, stderr=self.log)
        self.t0 = time.monotonic()
        self.t0_wall = time.time()
        time.sleep(.6)

    def mark(self, label, **data):
        """Note when an action happens, in seconds from the start of the recording.

        Extra keyword data (for example the screen position of a feature) is kept with
        the mark so the film renderer can align cuts and sound to it."""
        if self.t0 is not None:
            entry = [label, self.now()]
            if data:
                entry.append(data)
            self.marks.append(entry)

    def stop(self):
        if self.recorder:
            self.recorder.communicate(b"q", timeout=60)
            self.recorder = None
            self.log.seek(0)
            found = re.search(r"start: ([0-9.]+)", self.log.read())
            self.log.close(); os.unlink(self.log.name)
            # Seconds of film time between t0 and the first recorded frame.
            self.lag = round((float(found.group(1)) - self.t0_wall) * SPEED, 3) if found else 0.0
            for entry in self.marks:
                entry[1] = round(entry[1] - self.lag, 3)
            self.clicks = [round(c - self.lag, 3) for c in self.clicks]

    def park(self):
        """Move the pointer below the recorded area (run Xvfb taller than 1080 px)."""
        self.move(self.pointer[0], self.size[1] + 100, .25)
        # Without a window manager keyboard focus follows the pointer; pin it to the editor.
        self.win.after(0, self.ws.canvas.focus_force)
        time.sleep(.05)

    def screenshot(self, path):
        subprocess.run(["import", "-window", "root", str(path)], check=True)

    # ---- run -----------------------------------------------------------
    def run(self, choreography):
        def worker():
            try:
                time.sleep(1.2)
                # A previous take may have left the pointer outside the window; bring it
                # back and give the editor keyboard focus.
                xdo("mousemove", *self.pointer)
                self.win.after(0, self.ws.canvas.focus_force)
                time.sleep(.2)
                choreography(self)
            except BaseException as exc:  # reported after the window closes
                self.error = exc
            finally:
                self.stop()
                self.win.after(0, self.ws.close)
        threading.Thread(target=worker, daemon=True).start()
        self.win.mainloop()
        if self.error:
            raise self.error


def shapes_json(path):
    return json.loads(Path(path).read_text(encoding="utf8"))
