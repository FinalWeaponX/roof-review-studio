"""Desktop workspace for aligned WHU aerial tiles and hand-drawn vector labels.

The canvas owns the window. Floating liquid-glass controls are grouped by what the
reviewer needs: where am I and what am I looking at (top bar), what am I doing (tool
rail), and what comes next (the moment bar at the bottom, which changes with the task).
"""
import copy
from concurrent.futures import CancelledError, ThreadPoolExecutor
from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path
import sqlite3
import time
import tkinter as tk
from tkinter import filedialog, messagebox

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps, ImageTk

from whu_annotations import AnnotationEditor, AnnotationStore, curve_points, edge_points
from whu_pair_source import WHUPairSource
from whu_draft_cache import get_proposals
from whu_edge_tools import MagneticLasso, phase_contrast
import whu_ui_theme as theme
from whu_ui_theme import (AMBER, FOCUS, HALO, ICE, JADE, MATTE, ON_LIGHT, PINK, TEXT, TEXT_2, TEXT_3,
                          TOOL_COLORS, VIOLET, blend, rgba)

DARK = MATTE
MINT = TEXT
CHINESE = json.loads((Path(__file__).resolve().parent / "locales" / "zh.json").read_text("utf8"))
# The mark from tools/make_brand.py (128-unit grid): mask stairs and the accepted edge.
LOGO_STAIRS = ((22,106),(22,78),(50,78),(50,50),(78,50),(78,22),(106,22),(106,106))
LOGO_EDGE = ((16,84),(84,16))
TOOLS = ("select", "polygon", "straight", "curve", "lasso", "auto")
TOOL_NAMES = {"select": "Select", "polygon": "Polygon", "straight": "Line", "curve": "Curve",
              "lasso": "Magnetic lasso", "auto": "Trace mask"}
TOOL_KEYS = {"select": "V", "polygon": "P", "straight": "L", "curve": "C", "lasso": "G", "auto": "A"}
SHORTCUTS = (
    ("Tools", (("Select", "V"), ("Polygon", "P"), ("Line", "L"), ("Curve", "C"), ("Magnetic lasso", "G"),
               ("Trace original mask", "A"))),
    ("Views", (("Image / Mask", "M"), ("Cycle views", "Tab"), ("Phase contrast", "H"), ("Fit image", "F"),
               ("Zoom in / out", "+ / −"), ("Pan", "Space + drag"), ("Hide controls", "\\"))),
    ("Drawing", (("Finish curve", "Esc / right-click"), ("Close polygon", "Enter"), ("Remove last point", "Backspace"))),
    ("Project", (("Undo / Redo", "Ctrl Z / Ctrl Y"), ("Export JSON", "Ctrl E"), ("Previous / next tile", "← / →"),
                 ("Move focus", "Ctrl Tab"), ("Language", "F6"), ("Shortcuts", "?"))),
)
TIPS = {"jump": ("Browse tiles", "Ctrl O"), "fit": ("Fit image", "F"), "prev": ("Previous tile", "←"),
        "next": ("Next tile", "→"), "export": ("Export JSON", "Ctrl E"), "undo": ("Undo", "Ctrl Z"),
        "redo": ("Redo", "Ctrl Y"), "delete": ("Delete selection", "Del"), "cancel": ("Discard current drawing", ""),
        "phase": ("Phase contrast", "H"), "image": ("Image", "M"), "mask": ("Mask", "M"),
        "overlay": ("Image and mask overlay", "Tab"), "keys": ("Keyboard shortcuts", "?"), "lang": ("Language", "F6"),
        "minus": ("Zoom out", "−"), "plus": ("Zoom in", "+"), "dismiss": ("Hide suggestions", "Esc"),
        "finish": ("Finish", "Esc"), "adopt": ("Adopt the selected roof", ""), "adopt_all": ("Adopt every roof", ""),
        "to_straight": ("Make this edge straight", "L"), "to_curve": ("Redraw this edge as a curve", "C"),
        "to_lasso": ("Trace this edge with the lasso", "G"),
        **{k: (TOOL_NAMES[k], TOOL_KEYS[k]) for k in TOOLS}}
FONT = "Segoe UI" if os.name == "nt" else "TkDefaultFont"


def _animation_speed():
    """ROOF_REVIEW_ANIMATION_SPEED below 1 runs every animation slower, like a "slow animations"
    developer setting. Screen captures on a slow machine use it and speed the footage up again."""
    try:
        return max(.05,min(1.,float(os.environ.get("ROOF_REVIEW_ANIMATION_SPEED") or 1)))
    except ValueError:
        return 1.


ANIMATION_SPEED=_animation_speed()


def clock():
    return time.monotonic()*ANIMATION_SPEED


def _reduced_motion():
    if os.environ.get("ROOF_REVIEW_REDUCED_MOTION"):return os.environ["ROOF_REVIEW_REDUCED_MOTION"]!="0"
    if os.name!="nt":return False
    try:
        import ctypes
        enabled=ctypes.c_int(1)
        ok=ctypes.windll.user32.SystemParametersInfoW(0x1042,0,ctypes.byref(enabled),0)
        return bool(ok and not enabled.value)
    except (AttributeError,OSError):
        return False


@dataclass
class Control:
    box: tuple
    icon: str = ""
    text: str = ""
    active: bool = False
    enabled: bool = True
    kind: str = "icon"
    panel: str = ""
    color: str = ""
    keycap: str = ""


@dataclass
class Panel:
    key: str
    rect: tuple
    radius: float
    glass: bool = True


@dataclass
class Spring:
    """A damped spring: indicators travel with weight and settle without a bounce."""
    x: float
    v: float = 0.0
    target: float = None
    k: float = 380.0
    zeta: float = .84

    def __post_init__(self):
        if self.target is None:
            self.target = self.x

    def step(self, dt, k=None):
        k = k or self.k
        c = 2 * self.zeta * math.sqrt(k)
        n = max(1, math.ceil(dt / (1 / 240)))
        h = dt / n
        for _ in range(n):
            self.v += (-k * (self.x - self.target) - c * self.v) * h
            self.x += self.v * h
        return self.settled

    @property
    def settled(self):
        return abs(self.x - self.target) < .2 and abs(self.v) < 3

    def snap(self, value):
        self.x = self.target = value
        self.v = 0.0


def ease_out(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def ease_in_out(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def ease_back(t, s=1.9):
    t = max(0.0, min(1.0, t)) - 1
    return t * t * ((s + 1) * t + s) + 1


def _nearest_on_segment(p,a,b):
    dx,dy=b[0]-a[0],b[1]-a[1]
    denom=dx*dx+dy*dy
    t=0 if denom==0 else max(0,min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/denom))
    return math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy)


def _inside(p, pts):
    x,y=p; hit=False
    for a,b in zip(pts,pts[1:]+pts[:1]):
        if (a[1]>y)!=(b[1]>y) and x<(b[0]-a[0])*(y-a[1])/(b[1]-a[1])+a[0]:
            hit=not hit
    return hit


def _ring_path(ring):
    return [point for i in range(len(ring["edges"])) for point in edge_points(ring,i)[:-1]]


def _ring_geometry(ring):
    segments=[edge_points(ring,i) for i in range(len(ring["edges"]))]
    outline=[point for segment in segments for point in segment[:-1]]
    xs,ys=zip(*outline)
    return segments,outline,(min(xs),min(ys),max(xs),max(ys))


def _mask_overlay(rgb,mask):
    """Tint foreground lightly and show the native inner boundary against both light and dark roofs."""
    fill=Image.composite(Image.blend(rgb,Image.new("RGB",rgb.size,"#1fae85"),.25),rgb,mask)
    boundary=ImageChops.subtract(mask,mask.filter(ImageFilter.MinFilter(3)))
    outside=ImageChops.subtract(mask.filter(ImageFilter.MaxFilter(3)),mask)
    fill.paste("#244c49",mask=outside.point(lambda value:round(value*.66)))
    fill.paste("#b4ffe1",mask=boundary.point(lambda value:round(value*.9)))
    return fill


def _polyline_length(pts):
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


def _cut(pts, length):
    """The first `length` units of a polyline."""
    out = [pts[0]]
    left = length
    for a, b in zip(pts, pts[1:]):
        d = math.dist(a, b)
        if d >= left:
            t = left / d if d else 0
            out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            return out
        out.append(b)
        left -= d
    return out


class WhuEditorWorkspace:
    def __init__(self,window,project,en=True):
        self.win=window;self.project=Path(project).resolve();self.en=en
        self.source=WHUPairSource(self.project);self.store=AnnotationStore(self.project)
        self.items=self.source.items();self.indices={r["item_id"]:i for i,r in enumerate(self.items)}
        if not self.items:raise ValueError("No paired WHU tiles")
        self.prefs=self.project/"editor-view.json";preferences={}
        try:preferences=json.loads(self.prefs.read_text(encoding="utf8"))
        except (OSError,ValueError):pass
        self.en=bool(preferences.get("en",en))
        self.item=None;self.editor=None;self.layer="image";self.tool="select"
        self.phase_enabled=False;self.views={};self.fields={}
        self.lasso_field=None;self.lasso_paths=[];self.lasso_preview=[];self.lasso_snap=None;self.lasso_tail=[]
        self.lasso_hover_job=None;self.lasso_future=None;self.lasso_epoch=0
        self.pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix="whu-assist")
        self.assist_poll=None;self.view_future=None;self.auto_future=None
        self.proposals=None;self.proposal_status={};self.proposal_generation=None
        self.proposal_id=None;self.proposal_edge=None;self.auto_paths={};self.auto_loading=False
        self.points=[];self.draft_layer="image";self.edge_target=None
        self.selected=None;self.edge=None;self.hole=None;self.drag=None;self.pan=None;self.cursor_pt=None
        self.space=False;self.controls={};self.panels=[];self.hover=None;self.hover_strength={}
        self.pressed=None;self.redraw_job=None;self.tip_job=None;self.anim_job=None
        self.focus_key=None;self.show_keys=False;self.zoom_anim=None;self.zoom_job=None
        self.readout=None;self.readout_box=None;self.brand_box=None;self.keys_box=None;self.moment_box=None
        self.reduced_motion=_reduced_motion()
        self.tip_key=None;self.toast=None;self.toast_job=None;self.dialog=None
        self.scale=1.;self.center=(0,0);self.fit_mode=True;self.photo=None;self.base=None;self.closed=False
        self.viewport=None;self.backdrops={};self.compose_cache=None;self.shown=None
        # Motion state.
        self.springs={};self.appearance={};self.glass_cache={};self.slab_photos={};self.sprites={}
        self.drops=[];self.sweeps=[];self.ghosts=[];self.fade=None;self.panel_fade={}
        self.hover_target=None;self._last_tick=clock();self.sequence=None;self.sequence_until=0;self.kicks={};self.controls_shown=True;self.reveal=None
        self.S=theme.ui_scale(self.win);self.type=theme.Type(self.win,self.S)
        global FONT
        FONT=self.type.roles["text"][0]
        self.win.title(self.L("Roof Review Studio"));self.win.configure(bg=DARK)
        icon=Path(__file__).resolve().parent/"assets"/"brand"/"mark-dark-64.png"
        if icon.is_file():
            try:
                mark=Image.open(icon).convert("RGBA")
                self.icon_photo=ImageTk.PhotoImage(mark,master=self.win);self.win.iconphoto(True,self.icon_photo)
            except (OSError,tk.TclError):pass
        sw,sh=self.win.winfo_screenwidth(),self.win.winfo_screenheight()
        w,h=min(round(1440*self.S),round(sw*.9)),min(round(900*self.S),round(sh*.86))
        self.win.geometry(f"{w}x{h}+{max(0,(sw-w)//2)}+{max(0,(sh-h)//2-18)}")
        # A large chrome scale on a small screen must not push the window past the screen edge.
        self.win.minsize(min(round(780*self.S),sw-40),min(round(540*self.S),sh-80))
        self.canvas=tk.Canvas(self.win,background=DARK,highlightthickness=0,borderwidth=0,takefocus=True)
        self.canvas.pack(fill="both",expand=True);self._bindings()
        key=preferences.get("item_id")
        if key not in self.indices:
            featured=next((r for r in self.items if r["split"]=="test" and r["name"]=="2_887"),None)
            key=(featured or self.source.first_item())["item_id"]
        self.load_item(key)
        self.win.protocol("WM_DELETE_WINDOW",self.close)
        self.win.after_idle(self.canvas.focus_set)

    def L(self, english):
        return english if self.en else CHINESE.get(english, english)

    def u(self, value):
        return value*self.S

    def count(self, n, one, many):
        return self.L("{n} "+(one if n==1 else many)).format(n=n)

    def _bindings(self):
        c=self.canvas
        c.bind("<Configure>",self.resized)
        c.bind("<Motion>",self.motion);c.bind("<Leave>",self.leave)
        c.bind("<ButtonPress-1>",self.press);c.bind("<ButtonRelease-1>",self.release)
        c.bind("<B1-Motion>",self.drag_motion)
        c.bind("<Button-3>",lambda e:self.finish())
        c.bind("<ButtonPress-2>",self.middle);c.bind("<B2-Motion>",self.drag_motion);c.bind("<ButtonRelease-2>",self.release)
        c.bind("<MouseWheel>",self.wheel);c.bind("<Button-4>",lambda e:self.zoom(1.16,e.x,e.y))
        c.bind("<Button-5>",lambda e:self.zoom(1/1.16,e.x,e.y))
        c.bind("<KeyPress-space>",self.space_down);c.bind("<KeyRelease-space>",self.space_up)
        c.bind("<FocusOut>",self.space_up)
        for key,cmd in {"v":"select","p":"polygon","l":"straight","c":"curve","m":"toggle_layer","f":"fit",
                        "g":"lasso","a":"auto","h":"phase",
                        "Left":"prev","Right":"next","F6":"lang","Delete":"delete","Control-o":"open",
                        "Control-e":"export","Control-z":"undo","Control-y":"redo","Control-s":"saved",
                        "backslash":"controls","minus":"minus","KP_Subtract":"minus","equal":"plus",
                        "plus":"plus","KP_Add":"plus"}.items():
            c.bind("<"+key+">",lambda e,action=cmd:self.invoke(action))
        c.bind("<BackSpace>",lambda e:self.backspace())
        c.bind("<Escape>",lambda e:self.escape())
        for key in ("Return","KP_Enter"):c.bind("<"+key+">",lambda e:self.enter())
        c.bind("<Tab>",lambda e:self.invoke("cycle_layer"))
        c.bind("<question>",lambda e:self.invoke("keys"));c.bind("<F1>",lambda e:self.invoke("keys"))
        c.bind("<Control-Tab>",lambda e:self.move_focus(1))
        for seq in ("<Control-Shift-Tab>","<Control-ISO_Left_Tab>"):
            try:c.bind(seq,lambda e:self.move_focus(-1))
            except tk.TclError:pass

    def resized(self,event):
        self.viewport=max(30,event.width),max(30,event.height)
        self.springs={}
        self.queue_base()

    def _size(self):
        return self.viewport or (max(30,self.canvas.winfo_width()),max(30,self.canvas.winfo_height()))

    def load_item(self,item_id):
        frame=self.source.frame(item_id)
        editor=AnnotationEditor(self.store,item_id,frame["width"],frame["height"],source_digest=frame["source_digest"])
        self.item,self.editor=frame,editor
        self.raw,self.mask=frame["rgb"],frame["mask"]
        self.cancel_preview()
        for name in ("view_future","auto_future"):
            future=getattr(self,name)
            if future:future.cancel();setattr(self,name,None)
        self.views={};self.fields={};self.lasso_field=None;self.lasso_paths=[];self.lasso_tail=[]
        self.proposals=None;self.proposal_status={};self.proposal_id=None;self.proposal_edge=None
        self.proposal_generation=None;self.auto_paths={};self.auto_loading=False
        if self.tool=="auto":self.tool="select"
        self.backdrops={};self.compose_cache=None;self.drops=[];self.sweeps=[];self.ghosts=[];self.fade=None
        self.center=(self.raw.width/2,self.raw.height/2);self.fit_mode=True
        self.selected=None;self.edge=None;self.points=[];self.edge_target=None;self.drag=None;self.cursor_pt=None
        self.win.title(self.L("Roof Review Studio"))
        self.warm=self.pool.submit(_mask_overlay,self.raw,self.mask)
        self.queue_base()

    # ---- background work -------------------------------------------------------
    def visible_image(self,layer=None):
        layer=layer or self.layer
        if layer=="mask":return self.mask
        img=self.raw
        if self.phase_enabled:
            if "phase" in self.views:img=self.views["phase"]
            elif self.view_future is None:
                self.view_future=self.pool.submit(phase_contrast,self.raw)
                self.poll_assists()
        if layer=="overlay":
            key="enhanced_overlay" if img is not self.raw else "overlay"
            if key=="overlay" and key not in self.views and getattr(self,"warm",None):
                try:self.views[key]=self.warm.result()
                except Exception:pass
            if key not in self.views:self.views[key]=_mask_overlay(img,self.mask)
            return self.views[key]
        return img

    def poll_assists(self):
        if self.assist_poll is None and not self.closed:
            self.assist_poll=self.canvas.after(18,self._poll)

    def _poll(self):
        self.assist_poll=None
        if self.closed:return
        if self.view_future and self.view_future.done():
            future=self.view_future;self.view_future=None
            try:self.views["phase"]=future.result()
            except Exception as exc:self.phase_enabled=False;self.error(exc)
            self.queue_base()
        if self.auto_future and self.auto_future.done():
            future=self.auto_future;self.auto_future=None;self.auto_loading=False
            try:
                self.proposals=future.result()
                self.auto_paths={s["id"]:[_ring_geometry(r) for r in [s,*s.get("holes",[])]] for s in self.proposals}
                self.update_proposals()
                self._reveal_proposals()
            except Exception as exc:self.tool="select";self.error(exc)
            self.queue_base()
        if self.lasso_future and self.lasso_future[0].done():
            future,epoch,end=self.lasso_future;self.lasso_future=None
            if epoch==self.lasso_epoch and self.tool=="lasso" and self.points:
                latest=self.lasso_field.snap(self.cursor_pt) if self.cursor_pt is not None else None
                if latest==end:
                    try:self.lasso_preview=future.result();self.lasso_snap=end
                    except CancelledError:pass
                    except Exception as exc:self.error(exc)
                    self.geometry()
                elif latest is not None:self.schedule_preview()
        if self.view_future or self.auto_future or self.lasso_future:self.poll_assists()

    def begin_auto(self):
        if self.proposals is not None:
            self.update_proposals();self._reveal_proposals();return
        if self.auto_future is None:
            self.auto_loading=True
            self.auto_future=self.pool.submit(get_proposals,self.project,self.item["item_id"],self.item["source_digest"],self.mask)
            self.poll_assists()

    def update_proposals(self):
        if self.proposals is None:return
        if self.proposal_generation!=self.editor.generation:
            self.proposal_status=self.editor.proposal_statuses(self.proposals)
            self.proposal_generation=self.editor.generation
        if self.proposal_status.get(self.proposal_id)!="available":
            self.proposal_id=None;self.proposal_edge=None

    def cancel_preview(self):
        self.lasso_epoch+=1;self.lasso_snap=None;self.lasso_preview=[]
        if self.lasso_hover_job:
            self.canvas.after_cancel(self.lasso_hover_job);self.lasso_hover_job=None
        if self.lasso_future:
            self.lasso_future[0].cancel();self.lasso_future=None

    def schedule_preview(self):
        if self.lasso_hover_job is None and self.lasso_future is None:
            self.lasso_hover_job=self.canvas.after(16,self.trace_hover)

    def trace_hover(self):
        self.lasso_hover_job=None
        if self.tool!="lasso" or not self.points or self.cursor_pt is None or self.lasso_future is not None:return
        end=self.lasso_field.snap(self.cursor_pt)
        if end==self.lasso_snap:return
        future=self.pool.submit(self.lasso_field.path,self.points[-1],end)
        self.lasso_future=(future,self.lasso_epoch,end)
        self.poll_assists()

    # ---- view transform --------------------------------------------------------
    def queue_base(self):
        if not self.redraw_job and not self.closed:
            self.redraw_job=self.canvas.after_idle(self.redraw_base)

    def _stage(self):
        # Only a slim top bar and the tool rail are reserved; the image owns the rest.
        w,h=self._size();m=self.u(14);bar=self.u(48)
        return (m+self.u(50)+m,m+bar+m,w-m,h-m)

    def _anchor(self):
        x,y,X,Y=self._stage();return ((x+X)/2,(y+Y)/2)

    def _fit_scale(self):
        x,y,X,Y=self._stage();return min((X-x)/self.raw.width,(Y-y)/self.raw.height)

    def screen_point(self,x,y):
        a,b=self._anchor()
        return (a+(x-self.center[0])*self.scale,b+(y-self.center[1])*self.scale)

    def native_point(self,x,y,clamp=False):
        a,b=self._anchor()
        px=(x-a)/self.scale+self.center[0];py=(y-b)/self.scale+self.center[1]
        if clamp:
            return max(0,min(self.raw.width,px)),max(0,min(self.raw.height,py))
        # An outer vertex may lie on the full image edge; pixel centers are at n + 0.5.
        if 0<=px<=self.raw.width and 0<=py<=self.raw.height:
            return (px,py)
        return None

    # ---- composition -----------------------------------------------------------
    def _backdrop(self,w,h):
        if (w,h) not in self.backdrops:
            reduced=ImageOps.fit(self.raw.convert("RGB"),(max(1,w//12),max(1,h//12)))
            reduced=reduced.filter(ImageFilter.GaussianBlur(3.2))
            reduced=Image.blend(reduced,Image.new("RGB",reduced.size,theme.rgb(MATTE)),.88)
            self.backdrops={(w,h):reduced.resize((w,h),Image.Resampling.BILINEAR)}
        return self.backdrops[w,h]

    def compose(self,layer=None):
        """The matte and the image at the current view. Controls are glass layers above it."""
        w,h=self._size();layer=layer or self.layer
        if self.fit_mode:
            self.scale=max(.05,self._fit_scale());self.center=(self.raw.width/2,self.raw.height/2)
        img=self.visible_image(layer)
        key=(w,h,layer,id(img),round(self.scale,6),round(self.center[0],4),round(self.center[1],4))
        if self.compose_cache and self.compose_cache[0]==key:return self.compose_cache[1]
        scene=self._backdrop(w,h).copy()
        ax,ay=self.screen_point(0,0);right,bottom=self.screen_point(self.raw.width,self.raw.height)
        x0,y0=max(0,math.floor(ax)),max(0,math.floor(ay))
        x1,y1=min(w,math.ceil(right)),min(h,math.ceil(bottom))
        if x1>x0 and y1>y0:
            if ax>0 or ay>0 or right<w or bottom<h:
                # A soft contact shadow lifts the tile off the matte.
                k=8;sw,sh=max(1,w//k),max(1,h//k)
                shade=Image.new("L",(sw,sh))
                ImageDraw.Draw(shade).rectangle((ax/k,(ay+self.u(10))/k,right/k,(bottom+self.u(10))/k),fill=150)
                shade=shade.filter(ImageFilter.GaussianBlur(2.6)).resize((w,h),Image.Resampling.BILINEAR)
                scene.paste((0,0,0),mask=shade)
            # Sample from native coordinates. Never allocate the entire zoomed image.
            step=1/self.scale
            box=(max(0.,(x0-ax)*step),max(0.,(y0-ay)*step),
                 min(float(img.width),(x1-ax)*step),min(float(img.height),(y1-ay)*step))
            nearest=layer=="mask" or self.scale>=3
            im=img.resize((x1-x0,y1-y0),Image.Resampling.NEAREST if nearest else Image.Resampling.BILINEAR,box=box)
            scene.paste(im,(x0,y0))
            draw=ImageDraw.Draw(scene,"RGBA")
            draw.rectangle((round(ax)-1,round(ay)-1,round(right),round(bottom)),outline=(255,255,255,34))
        self.compose_cache=(key,scene)
        return scene

    def redraw_base(self):
        self.redraw_job=None
        if self.closed or self.item is None:return
        base=self.compose()
        changed=base is not self.base
        self.base=base
        self.layout()
        shown=self.base
        if self.fade:
            old,t0,duration=self.fade
            p=(clock()-t0)/duration
            if p>=1 or old.size!=self.base.size:self.fade=None;changed=True
            else:shown=Image.blend(old,self.base,ease_out(p));changed=True
        if self.photo is not None and self.photo.width()==shown.width and self.photo.height()==shown.height:
            if changed or self.shown is not shown:self.photo.paste(shown)
        else:
            self.photo=ImageTk.PhotoImage(shown,master=self.canvas)
            self.canvas.delete("back")
            self.canvas.create_image(0,0,image=self.photo,anchor="nw",tags="back")
        self.shown=shown
        self.canvas.tag_lower("back")
        self.render_panels()
        self.geometry();self.chrome()
        if self.fade:self._start_animation()

    def render_panels(self,draft=False):
        """Glass slabs float above the plotted geometry, refracting the image beneath them."""
        c=self.canvas;c.delete("slab");photos={}
        for panel in self.panels:
            if not panel.glass:continue
            mean,lo,hi=theme.luminance_under(self.base,panel.rect)
            previous=self.appearance.get(panel.key)
            appearance=theme.appearance_for(mean,previous)
            if previous and previous!=appearance and not self.reduced_motion:
                self.panel_fade[panel.key]=(previous,clock())
                self._start_animation()
            self.appearance[panel.key]=appearance
            x,y,X,Y=(round(v) for v in panel.rect);m=round(self.u(20))
            region=self.base.crop((x-m,y-m,X+m,Y+m)).reduce(4)
            sig=(panel.rect,round(panel.radius,1),appearance,hash(region.tobytes()))
            cached=self.glass_cache.get(panel.key)
            if cached and cached[0]==sig:
                image,pos=cached[1],cached[2]
            else:
                image,pos=theme.glass(self.base,panel.rect,panel.radius,self.S,appearance)
                self.glass_cache[panel.key]=(sig,image,pos)
            if image is None:continue
            photo=self.slab_photos.get(panel.key)
            if cached and cached[0]==sig and photo is not None:
                photos[panel.key]=photo
            elif photo is not None and (photo.width(),photo.height())==image.size:
                photo.paste(image);photos[panel.key]=photo
            else:
                photos[panel.key]=photo=ImageTk.PhotoImage(image,master=c)
            c.create_image(pos[0],pos[1],image=photo,anchor="nw",tags=("slab",f"slab:{panel.key}"))
        self.slab_photos=photos
        c.tag_raise("slab")

    def ink(self,panel,role="text",key=None):
        """Label colour for a control on a light or dark glass panel, crossfading when it flips."""
        light={"text":ON_LIGHT,"soft":"#3c4650","dim":"#8e979f"}
        dark={"text":TEXT,"soft":TEXT_2,"dim":TEXT_3}
        ap=self.appearance.get(panel,"dark")
        target=(light if ap=="light" else dark)[role]
        fade=self.panel_fade.get(panel)
        if fade:
            p=ease_out((clock()-fade[1])/.28)
            if p>=1:self.panel_fade.pop(panel,None)
            else:
                source=(light if fade[0]=="light" else dark)[role]
                return blend(source,target,p)
        return target

    # ---- layout ------------------------------------------------------------------
    def _elide(self,text,size,role,width):
        """Shorten text with an ellipsis so it fits a measured width."""
        T=self.type
        if T.measure(text,size,role)<=width:return text
        while text and T.measure(text+"…",size,role)>width:text=text[:-1]
        return text.rstrip()+"…"

    def layout(self):
        """Group controls by the reviewer's questions; measure every label so spacing is exact."""
        w,h=self._size();L=self.L;T=self.type;u=self.u
        self.controls={};self.panels=[];self.brand_box=None;self.readout_box=None;self.keys_box=None;self.moment_box=None
        M=u(14);BH=u(48);P=u(5);CH=BH-2*P;top=M;bottom=top+BH;compact=w<u(1180)
        drawing=bool(self.points or self.edge_target)
        def panel(key,x,y,X,Y,r=None,glass=True):self.panels.append(Panel(key,(x,y,X,Y),r if r is not None else (Y-y)/2,glass))
        def add(key,box,panel_key,**kw):self.controls[key]=Control(tuple(box),panel=panel_key,**kw)
        idx=self.indices[self.item["item_id"]]
        # 1. Where am I: the mark, then the open tile with its position in the set.
        title=self.item["name"]
        sub=L("{i} of {n}").format(i=idx+1,n=len(self.items))+"  ·  "+L(self.item["split"].title())
        tw=max(T.measure(title,15,"strong"),T.measure(sub,13))+u(18)
        tw=min(tw,u(150) if compact else u(260));nav=u(34)
        # Measure all three groups first; on a narrow window the title gives up width, then the
        # views move off-centre, so nothing overlaps.
        segs=(("image",L("Image")),("mask",L("Mask")),("overlay",L("Overlay")))
        widths=[u(46) if compact else u(14+18+8+16)+T.measure(t,15,"strong") for _,t in segs]
        seg_w=P+sum(widths)+P
        pw=u(46) if compact else u(14+18+8+16)+T.measure(L("Phase"),15,"strong")
        group_w=seg_w+(u(10)+pw+2*P if self.layer!="mask" else 0)
        ew=u(46) if compact else u(12+18+8+16)+T.measure(L("Export"),15,"strong")
        lw=u(40);kw=u(40)
        right_w=(P+ew+kw+lw+P)+u(10)+(P+2*u(40)+P)
        tile_fixed=P+CH+nav+nav+P;gap=u(10)
        over=M+tile_fixed+tw+gap+group_w+gap+right_w+M-w
        if over>0:tw=max(u(64),tw-over)
        x=M;X=x+P+CH+nav+tw+nav+P
        panel("tile",x,top,X,bottom)
        self.brand_box=(x+P,top+P,x+P+CH,bottom-P);x+=P+CH
        add("prev",(x,top+P,x+nav,bottom-P),"tile",icon="prev",enabled=idx>0 and not drawing);x+=nav
        add("jump",(x,top+P,x+tw,bottom-P),"tile",kind="title",text=title,enabled=not drawing);x+=tw
        add("next",(x,top+P,x+nav,bottom-P),"tile",icon="next",enabled=idx<len(self.items)-1 and not drawing)
        # 2. What am I looking at: the three views stay together at the centre.
        begin=w/2-seg_w/2
        lo,hi=X+gap,w-M-right_w-gap-group_w
        begin=max(lo,min(begin,hi)) if lo<=hi else lo
        panel("views",begin,top,begin+seg_w,bottom);left=begin+P
        for (key,title),width in zip(segs,widths):
            add(key,(left,top+P,left+width,bottom-P),"views",kind="segment",icon=key,text="" if compact else title,
                active=self.layer==key);left+=width
        # Phase contrast only exists for the image views, so it appears beside them only there.
        if self.layer!="mask":
            x=begin+seg_w+u(10);panel("phase",x,top,x+pw+2*P,bottom)
            add("phase",(x+P,top+P,x+P+pw,bottom-P),"phase",kind="toggle",icon="phase",
                text="" if compact else L("Phase"),active=self.phase_enabled,color=ICE)
        # 3. Output: export is a labelled action; help and language sit at the end.
        X=w-M;x=X-(P+ew+kw+lw+P)
        panel("output",x,top,X,bottom);x+=P
        add("export",(x,top+P,x+ew,bottom-P),"output",kind="button",icon="export",text="" if compact else L("Export"),
            enabled=not drawing);x+=ew
        add("keys",(x,top+P,x+kw,bottom-P),"output",icon="help",active=self.show_keys);x+=kw
        add("lang",(x,top+P,x+lw,bottom-P),"output",kind="text",text="中" if self.en else "EN")
        X=self.controls["export"].box[0]-P-u(10);x=X-(P+2*u(40)+P)
        panel("history",x,top,X,bottom);x+=P
        add("undo",(x,top+P,x+u(40),bottom-P),"history",icon="undo",enabled=bool(self.points) or self.editor.can_undo);x+=u(40)
        add("redo",(x,top+P,x+u(40),bottom-P),"history",icon="redo",enabled=self.editor.can_redo and not self.points)
        # 4. What am I doing: the tool rail. The active tool breaks out of the rail as a flag.
        cell=u(40);gap=u(2);sep=u(13)
        rh=P+len(TOOLS)*cell+(len(TOOLS)-1)*gap+sep+P
        y=max(bottom+M,h/2-rh/2);x=M
        panel("rail",x,y,x+P+cell+P,y+rh,r=u(18))
        yy=y+P
        for key in TOOLS:
            if key=="auto":yy+=sep
            busy=drawing and key!=self.tool
            add(key,(x+P,yy,x+P+cell,yy+cell),"rail",kind="tool",icon=key,active=self.tool==key,
                enabled=not busy,color=TOOL_COLORS[key],keycap=TOOL_KEYS[key])
            yy+=cell+gap
        self.rail_box=(x,y,x+P+cell+P,y+rh)
        # 5. Zoom and the native pixel under the pointer.
        Y=h-M;zw=P+u(36)+u(66)+u(36)+P;X=w-M;x=X-zw
        panel("zoom",x,Y-BH,X,Y)
        add("minus",(x+P,Y-BH+P,x+P+u(36),Y-P),"zoom",icon="minus")
        add("fit",(x+P+u(36),Y-BH+P,x+P+u(36)+u(66),Y-P),"zoom",kind="text",text=f"{round(self.scale*100)}%")
        add("plus",(X-P-u(36),Y-BH+P,X-P,Y-P),"zoom",icon="plus")
        if not compact:
            rw=u(156);self.readout_box=(x-u(10)-rw,Y-BH,x-u(10),Y);panel("readout",*self.readout_box)
        # 6. What comes next: the moment bar changes with the task.
        self._layout_moment(w,h,compact)
        self._apply_reveal(w,h)
        if self.show_keys:
            kw,kh=u(760),u(118)+u(31)*max(len(rows) for _,rows in SHORTCUTS[:2])+u(31)*max(len(rows) for _,rows in SHORTCUTS[2:])+u(40)
            self.keys_box=(w/2-kw/2,h/2-kh/2,w/2+kw/2,h/2+kh/2);panel("keys_sheet",*self.keys_box,r=u(26))

    REVEAL_ORDER={"tile":0,"views":.05,"phase":.09,"history":.12,"output":.15,"rail":.07,"zoom":.18,
                  "readout":.21,"moment":.24}

    def reveal_progress(self,key,now=None):
        """How far a panel has travelled into view: 0 hidden, 1 in place."""
        if self.reveal is None:return 1.0 if self.controls_shown else 0.0
        start,target,t0=self.reveal
        if self.reduced_motion:return target
        t=(now or clock())-t0-self.REVEAL_ORDER.get(key,.1)*(1 if target else .4)
        p=ease_out(t/.55) if target else ease_in_out(t/.32)
        return start+(target-start)*max(0.0,min(1.0,p))

    def _apply_reveal(self,w,h):
        """Hidden controls slide off the nearest edge; showing them brings each panel back in turn."""
        now=clock()
        if self.reveal and now-self.reveal[2]>1.0:
            self.reveal=None
        if self.controls_shown and self.reveal is None:return
        offsets={}
        for panel in self.panels:
            p=self.reveal_progress(panel.key,now)
            x,y,X,Y=panel.rect
            if panel.key=="rail":dx,dy=-(X+self.u(24)),0
            elif y<h/2:dx,dy=0,-(Y+self.u(24))
            else:dx,dy=0,(h-y)+self.u(24)
            offsets[panel.key]=(dx*(1-p),dy*(1-p),p)
        kept=[]
        for panel in self.panels:
            dx,dy,p=offsets[panel.key]
            if p<=.001:continue
            x,y,X,Y=panel.rect;panel.rect=(x+dx,y+dy,X+dx,Y+dy);kept.append(panel)
        self.panels=kept
        for key,ctrl in list(self.controls.items()):
            dx,dy,p=offsets.get(ctrl.panel,(0,0,1))
            if p<=.001:self.controls.pop(key);continue
            x,y,X,Y=ctrl.box;ctrl.box=(x+dx,y+dy,X+dx,Y+dy)
        def move(box,key):
            if box is None:return None
            dx,dy,p=offsets.get(key,(0,0,1))
            if p<=.001:return None
            return (box[0]+dx,box[1]+dy,box[2]+dx,box[3]+dy)
        self.brand_box=move(self.brand_box,"tile");self.readout_box=move(self.readout_box,"readout")
        moment=move(self.moment_box,"moment")
        if moment and self.moment_box:
            dy=moment[1]-self.moment_box[1]
            c,st,hi,(a,b,A,B),sw=self.moment_status;self.moment_status=(c,st,hi,(a,b+dy,A,B+dy),sw)
        self.moment_box=moment
        if self.reveal:
            self._snap_motion()

    def moment(self):
        """Status, hint and actions for what the reviewer is doing right now."""
        L=self.L
        if self.tool=="auto":
            self.update_proposals()
            count=sum(s=="available" for s in self.proposal_status.values())
            actions=[("adopt",L("Adopt roof"),"check","primary",self.proposal_id is not None),
                     ("adopt_all",L("Adopt all")+f"  {count}","","secondary",bool(count)),
                     ("dismiss",L("Done"),"close","quiet",True)]
            if self.auto_loading:return ICE,L("Tracing the mask…"),"",actions
            if not self.proposals:return ICE,L("No roof contours in this mask"),"",actions
            if not count:return ICE,L("Every suggestion is adopted or covered"),"",actions
            if self.proposal_id and self.proposal_edge is not None:
                roof=next(s for s in self.proposals if s["id"]==self.proposal_id)
                ri,i=self.proposal_edge
                ring=([roof]+roof.get("holes",[]))[ri]
                edge=ring["edges"][i]
                if edge["line_type"]=="curve":
                    status,color=L("Curve"),AMBER
                    hint=L("{n} intermediate points, in order").format(n=len(edge["relays"]))
                else:status,color,hint=L("Straight edge"),ICE,L("Start and end")
                if ri>0:hint+=L("  ·  Inner ring kept open")
                if roof.get("pixel_edge_fallback") or ring.get("pixel_edge_fallback"):hint+=L("  ·  Pixel contour, review")
                return color,status,hint,actions
            if self.proposal_id:return ICE,L("Roof selected"),L("Pick an edge to inspect it"),actions
            return ICE,L("Suggested outlines"),L("Select a roof or an edge to inspect it"),actions
        if self.points or self.edge_target:
            color=TOOL_COLORS.get(self.tool,TEXT)
            n=len(self.points)
            finish=[("cancel",L("Discard"),"close","quiet",True)]
            if self.tool=="lasso":
                hint=L("Enter or right-click to replace the edge") if self.edge_target else L("Enter or right-click to close")
                return VIOLET,L("Lasso")+"  ·  "+self.count(n,"anchor","anchors"),hint,[("finish",L("Finish"),"check","primary",n>=2)]+finish
            if self.edge_target:
                return AMBER,L("Curve edge")+"  ·  "+self.count(n,"intermediate point","intermediate points"),L("Esc or right-click to finish"),\
                    [("finish",L("Finish"),"check","primary",n>=1)]+finish
            if self.tool=="curve":
                hint=L("Esc or right-click ends at the last point") if n>=3 else L("Start, intermediate points, end")
                return color,L("Curve")+"  ·  "+self.count(n,"point","points"),hint,[("finish",L("Finish"),"check","primary",n>=3)]+finish
            if self.tool=="polygon":
                return color,L("Polygon")+"  ·  "+self.count(n,"corner","corners"),L("Click the first corner or press Enter to close"),\
                    [("finish",L("Close"),"check","primary",n>=3)]+finish
            if self.tool=="straight":return color,L("Line"),L("Click the end point"),finish
        if self.tool=="select" and self.selected:
            shape=self.shape(self.selected)
            if shape and self.edge is not None and shape["kind"]=="polygon":
                kind=shape["holes"][self.hole]["edges"][self.edge]["line_type"] if self.hole is not None else shape["edges"][self.edge]["line_type"]
                return (AMBER if kind=="curve" else JADE),L("Curved edge" if kind=="curve" else "Straight edge"),"",\
                    [("to_straight",L("Straight"),"straight","secondary",kind=="curve"),
                     ("to_curve",L("Curve"),"curve","secondary",True),
                     ("to_lasso",L("Lasso"),"lasso","secondary",True),
                     ("delete",L("Delete"),"trash","quiet",True)]
            if shape:
                n=len(shape["edges"])
                name=L("Roof") if shape["kind"]=="polygon" else L("Line")
                hint=self.count(n,"edge","edges") if shape["kind"]=="polygon" else ""
                if shape.get("holes"):hint+=L("  ·  {n} inner ring").format(n=len(shape["holes"]))
                return JADE,name,hint,[("delete",L("Delete"),"trash","quiet",True)]
        if self.tool in ("polygon","straight","curve","lasso"):
            hints={"polygon":L("Click the corners of a roof"),"straight":L("Click a start and an end point"),
                   "curve":L("Click a start, intermediate points and an end"),
                   "lasso":L("Click anchors along a visible edge")}
            return TOOL_COLORS[self.tool],L(TOOL_NAMES[self.tool]),hints[self.tool],[]
        return None

    def _layout_moment(self,w,h,compact):
        state=self.moment()
        if state is None:return
        color,status,hint,actions=state
        T=self.type;u=self.u;P=u(5);BH=u(48);M=u(14)
        sw=u(18)+u(9)+T.measure(status,15,"strong")+u(14)
        hw=T.measure(hint,14)+u(16) if hint and not compact else 0
        widths=[]
        for key,label,icon,style,enabled in actions:
            if style=="quiet" and compact:widths.append(u(40));continue
            widths.append(u(16)+(u(18)+u(8) if icon else 0)+T.measure(label,15,"strong")+u(16))
        total=P+sw+hw+sum(widths)+u(4)*max(0,len(widths)-1)+(u(6) if widths else u(8))+P
        x=w/2-total/2;Y=h-M
        if self.readout_box and x+total>self.readout_box[0]-u(10):
            hw=0;total=P+sw+sum(widths)+u(4)*max(0,len(widths)-1)+u(6)+P;x=w/2-total/2
        self.moment_box=(x,Y-BH,x+total,Y)
        self.panels.append(Panel("moment",self.moment_box,BH/2))
        self.moment_status=(color,status,hint,(x+P,Y-BH+P,x+P+sw+hw,Y-P),sw)
        xx=x+P+sw+hw+(u(6) if widths else 0)
        for (key,label,icon,style,enabled),width in zip(actions,widths):
            self.controls[key]=Control((xx,Y-BH+P,xx+width,Y-P),icon,"" if (style=="quiet" and compact) else label,
                                       False,enabled,style,"moment",(JADE if key=="adopt" else color) if style=="primary" else "")
            xx+=width+u(4)

    # ---- sprites -------------------------------------------------------------------
    def sprite(self,key,factory):
        photo=self.sprites.get(key)
        if photo is None:
            if len(self.sprites)>900:
                for k in list(self.sprites)[:300]:self.sprites.pop(k,None)
            photo=self.sprites[key]=ImageTk.PhotoImage(factory(),master=self.canvas)
        return photo

    def _image(self,x,y,key,factory,tags="chrome",anchor="center"):
        return self.canvas.create_image(round(x),round(y),image=self.sprite(key,factory),anchor=anchor,tags=tags)

    def _pill_sprite(self,box,r,fill,alpha=1.0,top=None,highlight=0.0,outline=None,tags="chrome",shade=0.0):
        x,y,X,Y=box;w,h=round(X-x),round(Y-y)
        key=("pill",w,h,round(r,1),fill,round(alpha,2),top,round(highlight,2),outline,round(shade,2))
        def make():
            return theme.pill(w,h,r,rgba(fill,alpha),top=rgba(top,alpha) if top else None,highlight=highlight,
                              outline=rgba(outline[0],outline[1]) if outline else None,shade=shade)
        return self._image(x,y,key,make,tags=tags,anchor="nw")

    def _icon(self,name,x,y,size,color,tags="chrome"):
        size=round(size)
        return self._image(x,y,("icon",name,size,color),lambda:theme.icon(name,size,rgba(color)),tags=tags)

    def _text(self,x,y,value,size=15,color=TEXT,tags="chrome",anchor="center",role="text"):
        return self.canvas.create_text(round(x),round(y),text=value,fill=color,font=self.type(size,role),anchor=anchor,tags=tags)

    def _keycap(self,x,y,label,panel_ink,dark_cap=True,tags="chrome",anchor="w",size=12):
        """A small keyboard key: the shortcut, shown with the name it belongs to."""
        u=self.u;tw=self.type.measure(label,size,"medium");w=max(u(20),tw+u(12));h=u(20)
        x0=x if anchor=="w" else x-w if anchor=="e" else x-w/2
        fill,alpha=("#000000",.22) if dark_cap else ("#ffffff",.16)
        self._pill_sprite((x0,y-h/2,x0+w,y+h/2),u(6),fill,alpha,tags=tags)
        self._text(x0+w/2,y,label,size,panel_ink,tags=tags,role="medium")
        return w

    # ---- chrome ------------------------------------------------------------------
    def chrome(self):
        if self.closed:return
        c=self.canvas;c.delete("chrome");now=clock();u=self.u
        self._indicators(now)
        if self.brand_box:
            x,y,X,Y=self.brand_box;size=round(u(28))
            self._image((x+X)/2,(y+Y)/2,("mark",size),lambda:theme.mark(size))
        for key,part in self.controls.items():
            self._control(key,part,now)
        if self.moment_box:self._moment_status()
        if self.readout_box:self._readout()
        if self.show_keys and self.keys_box:self._shortcut_sheet()
        self._toast(now)
        self._tooltip()
        c.tag_raise("slab");c.tag_raise("chrome")

    def _indicators(self,now):
        """The selected view and the active tool are drawn by travelling indicators."""
        u=self.u
        layer=self.controls.get(self.layer)
        if layer:
            x,y,X,Y=self._spring_box("layer",layer.box)
            ap=self.appearance.get("views","dark")
            if ap=="light":
                self._pill_sprite((x,y,X,Y),(Y-y)/2,"#161a1f",.96,top="#2a3037",highlight=.25)
            else:
                self._pill_sprite((x,y,X,Y),(Y-y)/2,"#e9eef2",.97,top="#ffffff",highlight=.0,shade=.18)
        tool=self.controls.get(self.tool)
        if tool:
            self._tool_flag(tool,now)

    def _spring_box(self,name,target,vertical=False):
        """Current box of a travelling indicator: the leading edge moves first, then the trailing edge."""
        a0,a1=(target[1],target[3]) if vertical else (target[0],target[2])
        s0,s1=self.springs.get(name+"0"),self.springs.get(name+"1")
        if s0 is None or self.reduced_motion:
            s0,s1=Spring(a0),Spring(a1);self.springs[name+"0"],self.springs[name+"1"]=s0,s1
        s0.target,s1.target=a0,a1
        x0,x1=s0.x,s1.x
        if vertical:return (target[0],x0,target[2],x1)
        return (x0,target[1],x1,target[3])

    def _tool_flag(self,tool,now):
        u=self.u;x,y,X,Y=self._spring_box("tool",tool.box,vertical=True)
        name=self.L(TOOL_NAMES[self.tool])
        tab_target=u(14)+self.type.measure(name,14,"strong")+u(8)+max(u(20),self.type.measure(TOOL_KEYS[self.tool],12,"medium")+u(12))+u(10)
        tab=self.springs.get("tool_tab")
        if tab is None or self.reduced_motion:tab=self.springs["tool_tab"]=Spring(tab_target,k=300)
        tab.target=tab_target
        color=TOOL_COLORS.get(self.tool,TEXT)
        prev=self.springs.get("tool_color")
        if prev is None or prev[1]!=color:
            old=prev[1] if prev else color
            shown=self._flag_color(now) if prev else color
            self.springs["tool_color"]=(shown if prev else old,color,now)
        fill=self._flag_color(now)
        ap=self.appearance.get("rail","dark")
        if self.tool=="select" and ap=="light":fill="#171b20"
        cell_w=X-x;cell_h=Y-y;tab_w=max(0,tab.x)+u(6)
        key=("flag",round(cell_w),round(cell_h),round(tab_w),fill)
        self._image(x,y,key,lambda:theme.flag(round(cell_w),round(cell_h),u(12),round(tab_w),round(u(30)),
                                              rgba(fill),top=rgba(blend(fill,"#ffffff",.28))),anchor="nw")
        on=ON_LIGHT if not (self.tool=="select" and ap=="light") else TEXT
        tx=X+u(12);cy=(y+Y)/2
        if tab.x>u(30):
            t=self._text(tx,cy,name,14,on,anchor="w",role="strong")
            a,b,A,B=self.canvas.bbox(t)
            self._keycap(A+u(8),cy,TOOL_KEYS[self.tool],on,dark_cap=True)

    def _flag_color(self,now):
        state=self.springs.get("tool_color")
        if not state:return TEXT
        old,new,t0=state
        p=1.0 if self.reduced_motion else ease_out((now-t0)/.22)
        return blend(old,new,p)

    def _control(self,key,part,now):
        u=self.u;x,y,X,Y=part.box;r=(Y-y)/2
        panel=part.panel;ap=self.appearance.get(panel,"dark")
        s=self.hover_strength.get(key,0) if part.enabled else 0
        pressed=self.pressed==key and part.enabled
        if pressed:x,y,X,Y=x+u(1.5),y+u(1.5),X-u(1.5),Y-u(1.5)
        ink=self.ink(panel,"text");soft=self.ink(panel,"soft");dim=self.ink(panel,"dim")
        hover_fill="#000000" if ap=="light" else "#ffffff"
        if part.kind=="tool":r=u(12)
        # Surface: primary actions are filled, toggles take their colour when on, the rest only on hover/press.
        if part.kind=="primary":
            fill=part.color or JADE
            if not part.enabled:
                self._pill_sprite((x,y,X,Y),r,hover_fill,.08)
            else:
                shade=blend(fill,"#ffffff",.22*s) if not pressed else blend(fill,"#000000",.12)
                self._pill_sprite((x,y,X,Y),r,shade,1.0,top=blend(shade,"#ffffff",.25),highlight=.35)
        elif part.kind=="toggle" and part.active:
            self._pill_sprite((x,y,X,Y),r,blend(part.color,"#ffffff",.18*s) if not pressed else blend(part.color,"#000000",.1),
                              1.0,top=blend(part.color,"#ffffff",.3),highlight=.3)
        elif part.kind=="secondary" and part.enabled:
            self._pill_sprite((x,y,X,Y),r,hover_fill,(.10 if ap=="dark" else .07)+.08*s+(.06 if pressed else 0))
        elif part.kind not in ("segment",) or not part.active:
            if (s>.02 or pressed) and not (part.kind=="tool" and part.active):
                self._pill_sprite((x,y,X,Y),r,hover_fill,round((.11 if ap=="dark" else .08)*s+(.07 if pressed else 0),2))
        elif s>.02 and part.active and part.kind=="segment":
            pass
        # Content colour.
        if not part.enabled:color=dim
        elif part.kind=="primary":color=ON_LIGHT
        elif part.kind=="toggle" and part.active:color=ON_LIGHT
        elif part.kind=="segment":
            over=self._overlap("layer",part.box)
            selected_ink=TEXT if ap=="light" else ON_LIGHT
            color=blend(blend(soft,ink,s),selected_ink,over)
        elif part.kind=="tool":
            over=self._overlap("tool",part.box,vertical=True)
            on=TEXT if (self.tool=="select" and ap=="light") else ON_LIGHT
            color=blend(blend(soft,ink,s),on,over)
        elif part.kind=="title":color=ink
        else:color=blend(soft,ink,max(s,.55 if part.kind in ("button","secondary","quiet") else 0))
        if part.active and part.kind=="icon":color=ink
        cx,cy=(x+X)/2,(y+Y)/2
        if part.kind=="title":
            room=X-x-u(18)
            self._text(x+u(9),cy-u(8),self._elide(part.text,15,"strong",room),15,ink,anchor="w",role="strong")
            idx=self.indices[self.item["item_id"]]
            sub=self.L("{i} of {n}").format(i=idx+1,n=len(self.items))+"  ·  "+self.L(self.item["split"].title())
            self._text(x+u(9),cy+u(10),self._elide(sub,13,"text",room),13,soft,anchor="w")
        elif part.icon and part.text:
            pad=u(14) if part.kind in ("segment","toggle") else u(12) if part.kind=="button" else u(16)
            self._icon(part.icon,x+pad+u(9),cy,u(18),color)
            self._text(x+pad+u(18)+u(8),cy,part.text,15,color,anchor="w",role="strong")
        elif part.icon:
            kick=self.kicks.get(key)
            if kick and not self.reduced_motion:
                p=(now-kick)/.34
                if p<1:cx+=(-1 if key=="undo" else 1)*u(4)*math.sin(math.pi*min(1,p*1.4))*(1-p)
                else:self.kicks.pop(key,None)
            self._icon(part.icon,cx,cy,u(20),color)
        else:self._text(cx,cy,part.text,15 if key!="lang" else 15,color,role="strong" if key in ("fit","lang") or part.kind in ("secondary","primary","quiet") else "text")
        if key==self.focus_key:self._focus_ring(part.box,r)

    def _focus_ring(self,box,r):
        u=self.u;x,y,X,Y=box;w,h=round(X-x+u(8)),round(Y-y+u(8))
        key=("focus",w,h,round(r,1))
        def make():
            img=theme.pill(w,h,r+u(4),(0,0,0,0),outline=rgba(FOCUS),outline_width=2*self.S)
            return img
        self._image(x-u(4),y-u(4),key,make,anchor="nw")

    def _overlap(self,name,box,vertical=False):
        s0,s1=self.springs.get(name+"0"),self.springs.get(name+"1")
        if not s0:return 0.0
        a,b=(box[1],box[3]) if vertical else (box[0],box[2])
        lo,hi=max(a,min(s0.x,s1.x)),min(b,max(s0.x,s1.x))
        return max(0.0,min(1.0,(hi-lo)/max(1,b-a)))

    def _moment_status(self):
        u=self.u;color,status,hint,box,sw=self.moment_status
        x,y,X,Y=box;cy=(y+Y)/2;ink=self.ink("moment","text");soft=self.ink("moment","soft")
        d=round(u(10))
        self._image(x+u(13),cy,("dot",d,color),lambda:theme.disc(d/2,rgba(color)))
        self._text(x+u(27),cy,status,15,ink,anchor="w",role="strong")
        if hint and X-x>sw+u(8):self._text(x+sw,cy,hint,14,soft,anchor="w")

    def _readout(self):
        x,y,X,Y=self.readout_box;u=self.u;cy=(y+Y)/2
        ink=self.ink("readout","text");soft=self.ink("readout","soft");dim=self.ink("readout","dim")
        if self.readout:
            self._text(x+u(18),cy,"X",12,soft,anchor="w",role="medium")
            self._text(x+u(34),cy,f"{self.readout[0]}",15,ink,anchor="w",role="strong")
            self._text(x+u(84),cy,"Y",12,soft,anchor="w",role="medium")
            self._text(x+u(100),cy,f"{self.readout[1]}",15,ink,anchor="w",role="strong")
        else:
            self._text((x+X)/2,cy,self.L("Native pixel"),13,dim)

    def _shortcut_sheet(self):
        x,y,X,Y=self.keys_box;u=self.u;ink=self.ink("keys_sheet","text");soft=self.ink("keys_sheet","soft")
        self._text(x+u(34),y+u(42),self.L("Keyboard shortcuts"),22,ink,anchor="w",role="display")
        self._keycap(X-u(34),y+u(42),"Esc",soft,anchor="e")
        col_w=(X-x-u(68))/2
        top=y+u(92)
        for i,(section,rows) in enumerate(SHORTCUTS):
            col=i%2;cx=x+u(34)+col*(col_w+u(0))
            cy=top if i<2 else top+u(31)*max(len(r) for _,r in SHORTCUTS[:2])+u(40)
            self._text(cx,cy,self.L(section).upper(),12,soft,anchor="w",role="medium")
            for j,(label,key) in enumerate(rows):
                yy=cy+u(30)+j*u(31)
                self._text(cx,yy,self.L(label),15,ink,anchor="w")
                self._keycap(cx+col_w-u(28),yy,key,ink,dark_cap=self.appearance.get("keys_sheet")=="light",anchor="e",size=13)

    def _tooltip(self):
        if self.reveal:return
        key=self.tip_key
        if not key or key not in self.controls or key!=self.hover or self.toast or self.pressed:return
        if key not in TIPS:return
        u=self.u;w,h=self._size();label,shortcut=TIPS[key]
        x,y,X,Y=self.controls[key].box
        text=self.L(label);tw=self.type.measure(text,14,"medium")
        kw=(max(u(20),self.type.measure(shortcut,12,"medium")+u(12))+u(8)) if shortcut else 0
        bw,bh=tw+kw+u(24),u(32)
        if self.controls[key].panel=="rail":
            bx,by=X+u(16),(y+Y)/2-bh/2
            if self.controls[key].active:return
        else:
            bx=max(u(8),min(w-bw-u(8),(x+X)/2-bw/2));by=Y+u(12) if y<h/2 else y-u(12)-bh
        self._pill_sprite((bx,by,bx+bw,by+bh),u(10),"#14181d",.96,outline=("#ffffff",.12))
        self._text(bx+u(12),by+bh/2,text,14,TEXT,anchor="w",role="medium")
        if shortcut:self._keycap(bx+u(12)+tw+u(8),by+bh/2,shortcut,TEXT_2,dark_cap=False)

    def _toast(self,now):
        if not self.toast or not self.controls_shown:return
        text,kind,t0=self.toast;u=self.u;w,h=self._size()
        p=1.0 if self.reduced_motion else ease_out((now-t0)/.24)
        tw=self.type.measure(text,15,"medium")
        bw,bh=tw+u(56),u(40)
        base_y=(self.moment_box[1] if self.moment_box else h-u(14))-u(12)-bh
        y=base_y+u(10)*(1-p);x=w/2-bw/2
        color={"ok":JADE,"undo":ICE,"warn":AMBER}.get(kind,TEXT_2)
        self._pill_sprite((x,y,x+bw,y+bh),bh/2,"#12161a",.95*min(1,p*1.6),outline=("#ffffff",.14))
        if kind=="ok":self._icon("check",x+u(22),y+bh/2,u(18),color)
        elif kind=="undo":self._icon("undo",x+u(22),y+bh/2,u(18),color)
        else:
            d=round(u(9));self._image(x+u(22),y+bh/2,("dot",d,color),lambda:theme.disc(d/2,rgba(color)))
        self._text(x+u(40),y+bh/2,text,15,blend("#12161a",TEXT,p),anchor="w",role="medium")

    # ---- motion ------------------------------------------------------------------
    def _start_animation(self):
        if not self.anim_job and not self.closed:
            self._last_tick=clock()
            self.anim_job=self.canvas.after(1,self._tick)

    def _tick(self):
        """One clock for every transition. Input is never blocked: each tick does a few ms of work."""
        self.anim_job=None
        if self.closed:return
        now=clock();dt=min(.05,max(.001,now-self._last_tick));self._last_tick=now
        busy=False
        for name,spring in list(self.springs.items()):
            if not isinstance(spring,Spring):continue
            k=spring.k
            if name in ("layer0","layer1","tool0","tool1"):
                other=self.springs[name[:-1]+("1" if name.endswith("0") else "0")]
                moving_forward=spring.target>spring.x if name.endswith("1") else spring.target<spring.x
                k=520 if moving_forward else 250
            if not spring.step(dt,k):busy=True
        for key in set(self.hover_strength)|({self.hover} if self.hover else set()):
            val=self.hover_strength.get(key,0);target=1.0 if key==self.hover else 0.0
            val+=(target-val)*(1-math.exp(-dt/.055))
            if abs(val-target)<.02:val=target
            if val>0:self.hover_strength[key]=val
            else:self.hover_strength.pop(key,None)
            busy|=val not in (0.0,1.0)
        state=self.springs.get("tool_color")
        if state and now-state[2]<.24:busy=True
        if self.panel_fade:busy=True
        if self.toast and now-self.toast[2]<.26:busy=True
        if any(now-k<.36 for k in self.kicks.values()):busy=True
        geometry=bool(self.drops or self.sweeps or self.ghosts) or now<self.sequence_until+.05
        self.drops=[d for d in self.drops if now-d["t0"]<d["life"]]
        self.sweeps=[s for s in self.sweeps if now-s["t0"]<s["life"]]
        self.ghosts=[g for g in self.ghosts if now-g["t0"]<g["life"]]
        if self.reveal:busy=True
        if self.fade or self.reveal:
            self.redraw_base();busy=busy or bool(self.fade)
        else:
            if geometry:self.geometry()
            self.chrome()
        if busy or self.drops or self.sweeps or self.ghosts or self.fade or now<self.sequence_until:
            self.anim_job=self.canvas.after(12,self._tick)
        # Paint now: back-to-back timer callbacks would otherwise starve Tk's idle redisplay.
        self.canvas.update_idletasks()

    def _snap_motion(self):
        for spring in self.springs.values():
            if isinstance(spring,Spring):spring.snap(spring.target)

    # ---- geometry ------------------------------------------------------------------
    def _draw_line(self,pts,color,width=2,**kwargs):
        if len(pts)<2:return
        flat=[v for p in pts for v in self.screen_point(*p)]
        self.canvas.create_line(*flat,fill=color,width=width*self.S,capstyle="round",joinstyle="round",tags="geometry",**kwargs)

    def _node(self,p,color,r=4.5,relay=False,scale=1.0,fill=None):
        x,y=self.screen_point(*p);R=round(r*self.S*scale*2)/2
        fill=fill or "#0b0e11"
        if relay:
            key=("diamond",R,color,fill)
            self._image(x,y,key,lambda:theme.diamond(R*1.25,rgba(color),rgba(fill),2*self.S),tags="geometry")
        else:
            key=("node",R,color,fill)
            self._image(x,y,key,lambda:theme.ring(R,1.9*self.S,rgba(color),fill=rgba(fill)),tags="geometry")

    def drawn_shapes(self):
        if not self.drag or not self.drag.get("point"):return self.editor.shapes
        out=list(self.editor.shapes)
        for i,original in enumerate(out):
            if original["id"]!=self.drag["id"]:continue
            shape=copy.deepcopy(original);out[i]=shape
            ring=shape if self.drag["hole"] is None else shape["holes"][self.drag["hole"]]
            if self.drag["kind"]=="vertex":ring["vertices"][self.drag["index"]]=list(self.drag["point"])
            else:ring["edges"][self.drag["edge"]]["relays"][self.drag["index"]]=list(self.drag["point"])
        return out

    def geometry(self):
        c=self.canvas;c.delete("geometry");now=clock()
        sweeping={sid:s for s in self.sweeps for sid in s["ids"]}
        for shape in self.drawn_shapes():
            if shape["id"] in sweeping:continue
            sel=shape["id"]==self.selected
            for ri,ring in enumerate((shape,*shape.get("holes",[]))):
                for i,edge in enumerate(ring["edges"]):
                    pts=edge_points(ring,i)
                    col=AMBER if edge["line_type"]=="curve" else JADE
                    chosen=sel and ri==(0 if self.hole is None else self.hole+1) and i==self.edge
                    self._draw_line(pts,HALO,6 if chosen else 4.2 if sel else 3.6)
                    self._draw_line(pts,col,3.4 if chosen else 2.2)
                    if sel:
                        for p in edge["relays"]:self._node(p,AMBER,4.2,True)
                if sel:
                    for p in ring["vertices"]:self._node(p,TEXT,4.6)
        for sweep in self.sweeps:self._draw_sweep(sweep,now)
        for ghost in self.ghosts:self._draw_ghost(ghost,now)
        if self.tool=="auto" and self.proposals:
            self.draw_proposals(now)
        pts=list(self.points)
        if self.tool=="lasso":
            for path in self.lasso_paths:self._draw_line(path,HALO,4.4);self._draw_line(path,VIOLET,2.4)
            if self.edge_target and self.lasso_tail:
                self._draw_line(self.lasso_tail,TEXT,2.2,dash=(5,4))
                self._node(self.lasso_tail[-1],PINK,5)
            if self.lasso_preview:self._draw_line(self.lasso_preview,HALO,4);self._draw_line(self.lasso_preview,blend(VIOLET,"#ffffff",.35),1.8,dash=(6,4))
            for i,p in enumerate(pts):self._node(p,VIOLET,5.2 if i==0 else 4.4,scale=self._drop_scale(p,now))
            if self.lasso_preview:self._node(self.lasso_preview[-1],blend(VIOLET,"#ffffff",.35),3.6)
        elif self.edge_target:
            ring,i=self.target_ring()
            if ring:
                start=ring["vertices"][i];end=ring["vertices"][(i+1)%len(ring["vertices"])]
                fixed=[start]+pts+[end]
                self._draw_line(curve_points(fixed) if len(fixed)>2 else fixed,HALO,5.2)
                self._draw_line(curve_points(fixed) if len(fixed)>2 else fixed,AMBER,2.8)
                if self.cursor_pt:
                    live=[start]+pts+[self.cursor_pt]+[end]
                    self._draw_line(curve_points(live),blend(AMBER,"#ffffff",.4),1.4,dash=(5,4))
                for j,p in enumerate(self.points):self._node(p,AMBER,5,True,scale=self._drop_scale(p,now))
                self._node(start,TEXT,4.6);self._node(end,PINK,4.6)
        elif pts:
            color=TOOL_COLORS.get(self.tool,TEXT)
            committed=curve_points(pts) if self.tool=="curve" and len(pts)>=3 else pts
            if len(committed)>1:
                self._draw_line(committed,HALO,5.2);self._draw_line(committed,color,2.8)
                last=next((d for d in self.drops if d["p"]==tuple(pts[-1])),None)
                if last and len(pts)>=2:
                    # The span that just settled glows once, then cools to the line colour.
                    g=1-ease_out((now-last["t0"])/.45)
                    if g>0:
                        k=next((j for j,q in enumerate(committed) if math.dist(q,pts[-2])<1e-6),0)
                        self._draw_line(committed[k:],blend(color,"#ffffff",.55*g),2.8+2.6*g)
            if self.cursor_pt:
                if self.tool=="curve" and len(pts)>=2:
                    live=curve_points(pts+[self.cursor_pt])
                    tail=live[next((k for k,q in enumerate(live) if math.dist(q,pts[-1])<1e-6),0):]
                else:tail=[pts[-1],self.cursor_pt]
                self._draw_line(tail,blend(color,"#ffffff",.4),1.5,dash=(5,4))
            if self.tool=="polygon" and len(pts)>1 and self.cursor_pt:
                self._draw_line([self.cursor_pt,pts[0]],blend(color,"#000000",.25),1,dash=(3,6))
            for i,p in enumerate(pts):
                relay=self.tool=="curve" and 0<i<len(pts)-1
                if self.tool=="curve" and i==len(pts)-1 and i>0:relay=True
                self._node(p,color,5.2 if i==0 else 4.6,relay and self.tool=="curve",scale=self._drop_scale(p,now),
                           fill=color if i==0 else None)
                if relay and self.tool=="curve":
                    x,y=self.screen_point(*p);u=self.u;d=u(18)
                    self._pill_sprite((x+u(8),y-u(8)-d,x+u(8)+d,y-u(8)),d/2,"#0b0e11",.86,tags="geometry")
                    self._text(x+u(8)+d/2,y-u(8)-d/2,str(i),12,color,tags="geometry",role="strong")
        for drop in self.drops:self._draw_drop(drop,now)
        c.tag_raise("slab");c.tag_raise("chrome")

    def _drop(self,p,color):
        """A placed point settles onto the line: a ring contracts onto it as the node lands."""
        if self.reduced_motion:return
        self.drops.append(dict(p=tuple(p),color=color,t0=clock(),life=.55))
        self._start_animation()

    def _drop_scale(self,p,now):
        for d in self.drops:
            if d["p"]==tuple(p):
                t=(now-d["t0"])/.30
                return 1.0+.7*(1-ease_back(t))
        return 1.0

    def _draw_drop(self,drop,now):
        t=(now-drop["t0"])/drop["life"]
        if t>=1:return
        e=ease_out(t);x,y=self.screen_point(*drop["p"]);u=self.u
        radius=round((u(28)-(u(28)-u(7))*e)*2)/2;alpha=round(min(1,(1-t)**1.3*1.1),1)
        key=("dropring",radius,drop["color"],alpha)
        self._image(x,y,key,lambda:theme.ring(radius,2.2*self.S,rgba(drop["color"],alpha)),tags="geometry")
        # Crosshair ticks pin the exact native position while the ring closes.
        if t<.7:
            col=blend(drop["color"],"#ffffff",.25);g=u(10)+u(8)*(1-e);l=u(6)
            for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)):
                self.canvas.create_line(x+dx*g,y+dy*g,x+dx*(g+l),y+dy*(g+l),fill=col,width=max(1,self.S*1.6),tags="geometry")

    def _celebrate(self,ids,kind,origin=None):
        """Proposal → saved geometry: a solid line sweeps the dashed outline, corners lock in, the roof glows once."""
        if self.reduced_motion or not ids:return
        life={"adopt":1.05,"commit":.6,"redo":.55}[kind]
        self.sweeps.append(dict(ids=set(ids),kind=kind,t0=clock(),life=life,origin=origin,fill={}))
        self._start_animation()

    def _ring_runs(self,ring,first=0):
        runs=[];total=0.0;n=len(ring["edges"])
        for i in [(first+k)%n for k in range(n)]:
            edge=ring["edges"][i]
            pts=[tuple(p) for p in edge_points(ring,i)];n=_polyline_length(pts)
            runs.append((pts,total,n,AMBER if edge["line_type"]=="curve" else JADE,i));total+=n
        return runs,total

    def _draw_sweep(self,sweep,now):
        t=(now-sweep["t0"])/sweep["life"];kind=sweep["kind"]
        span={"adopt":.62,"commit":.0,"redo":.7}[kind]
        p=1.0 if span==0 else ease_in_out(t/span)
        for shape in self.editor.shapes:
            if shape["id"] not in sweep["ids"]:continue
            self._fill_flash(shape,sweep,now)
            for ri,ring in enumerate((shape,*shape.get("holes",[]))):
                origin=sweep.get("origin")
                first=origin[1] if origin and origin[0]==ri and len(sweep["ids"])==1 else 0
                runs,total=self._ring_runs(ring,first);done=p*total
                for pts,start,n,col,i in runs:
                    if start+n<=done:
                        self._draw_line(pts,HALO,4.2);self._draw_line(pts,col,2.6 if kind!="adopt" else 2.4+1.2*(1-ease_out((t-.62)/.38)))
                    elif start<done:
                        part=_cut(pts,done-start)
                        if kind=="adopt":self._draw_line(pts,ICE,1.6,dash=(6,3))
                        self._draw_line(part,HALO,5);self._draw_line(part,col,3.4)
                        hx,hy=self.screen_point(*part[-1]);r=round(self.u(16))
                        self._image(hx,hy,("glow",r,col),lambda:theme.glow(r/2,col),tags="geometry")
                    elif kind=="adopt":
                        self._draw_line(pts,"#1d3438",3);self._draw_line(pts,ICE,1.75,dash=(6,3))
                # Corners lock in as the sweep passes them.
                for pts,start,n,col,i in runs:
                    if start<=done or p>=1:
                        age=t-(start/total*span if total else 0)
                        scale=1.0+.8*(1-ease_back(age/.22)) if age<.3 else 1.0
                        self._node(ring["vertices"][i],TEXT,4.4,scale=max(.2,scale))
                    for relay in ring["edges"][i]["relays"]:
                        if start+n*.5<=done:self._node(relay,AMBER,3.6,True)

    def _fill_flash(self,shape,sweep,now):
        t=(now-sweep["t0"])/sweep["life"]
        a=(.34*ease_out(t/.25) if t<.25 else .34*(1-ease_in_out((t-.25)/.75)))
        if sweep["kind"]=="adopt":a=.30*ease_out((t-.45)/.2) if t<.65 else .30*(1-ease_in_out((t-.65)/.35))
        if a<=.01 or shape["kind"]!="polygon":return
        key=(shape["id"],self.scale,self.center)
        cache=sweep["fill"]
        if cache.get("key")!=key:
            outline=[self.screen_point(*q) for q in _ring_path(shape)]
            xs=[q[0] for q in outline];ys=[q[1] for q in outline]
            w,h=self._size();x0,y0=max(0,int(min(xs))-2),max(0,int(min(ys))-2);x1,y1=min(w,int(max(xs))+2),min(h,int(max(ys))+2)
            if x1<=x0 or y1<=y0:return
            m=Image.new("L",(x1-x0,y1-y0))
            d=ImageDraw.Draw(m);d.polygon([(q[0]-x0,q[1]-y0) for q in outline],fill=255)
            for hole in shape.get("holes",[]):
                d.polygon([(lambda s:(s[0]-x0,s[1]-y0))(self.screen_point(*q)) for q in _ring_path(hole)],fill=0)
            cache.clear();cache.update(key=key,mask=m,pos=(x0,y0),photos={})
        level=round(a*20)/20
        photos=cache["photos"]
        if level not in photos:
            img=Image.new("RGBA",cache["mask"].size,theme.rgb(JADE)+(0,))
            img.putalpha(cache["mask"].point(lambda v:round(v*level)))
            photos[level]=ImageTk.PhotoImage(img,master=self.canvas)
        self.canvas.create_image(*cache["pos"],image=photos[level],anchor="nw",tags="geometry")

    def _draw_ghost(self,ghost,now):
        """An undone shape lifts away: it holds for a beat, turns to a dashed outline and fades out."""
        t=(now-ghost["t0"])/ghost["life"];e=ease_in_out((t-.18)/.82)
        for shape in ghost["shapes"]:
            for ring in (shape,*shape.get("holes",[])):
                for i,edge in enumerate(ring["edges"]):
                    col=AMBER if edge["line_type"]=="curve" else JADE
                    pts=edge_points(ring,i)
                    if t<.18:
                        self._draw_line(pts,blend(col,"#ffffff",.5*(1-t/.18)),3.2)
                    else:
                        self._draw_line(pts,blend(blend(col,ICE,.5),"#20262c",e),max(.6,2.6*(1-e*.75)),dash=(6,5))
                for p in ring["vertices"]:
                    self._node(p,blend(TEXT,"#20262c",e),4.2,scale=max(.35,1-.55*e))

    def _reveal_proposals(self):
        self.sequence=None

    def draw_proposals(self,now):
        for shape in self.proposals:
            sid=shape["id"]
            if self.proposal_status.get(sid)!="available":continue
            sel=sid==self.proposal_id
            for ri,ring in enumerate((shape,*shape.get("holes",[]))):
                for i,edge in enumerate(ring["edges"]):
                    pts=self.auto_paths[sid][ri][0][i]
                    color=AMBER if edge["line_type"]=="curve" else ICE
                    if sel and self.proposal_edge==(ri,i):
                        # The chosen edge resolves from a dashed suggestion into one solid line.
                        self._draw_line(pts,HALO,7.5);self._draw_line(pts,color,3.6)
                    else:
                        self._draw_line(pts,"#13272c",3.2)
                        self._draw_line(pts,color if sel else blend(color,"#5d7480",.25),1.75,dash=(6,3))
                    if sel:
                        chosen=self.proposal_edge==(ri,i)
                        for j,relay in enumerate(edge["relays"]):
                            appear=self._sequence(("relay",sid,ri,i),j,len(edge["relays"]),now) if chosen else 1.0
                            if appear>0:self._node(relay,AMBER,(4.8 if chosen else 3.4)*appear,True)
                for node in ring["vertices"]:self._node(node,ICE,3.8 if sel else 2.6)
            if sel and self.proposal_edge is not None:
                ri,i=self.proposal_edge
                ring=([shape]+shape.get("holes",[]))[ri]
                for role,node,color in ((self.L("S"),ring["vertices"][i],TEXT),
                        (self.L("E"),ring["vertices"][(i+1)%len(ring["vertices"])],PINK)):
                    x,y=self.screen_point(*node);self._node(node,color,4.6)
                    d=round(self.u(22))
                    self._image(x,y-self.u(19),("badge",d,color),lambda:theme.disc(d/2,rgba(color)),tags="geometry")
                    self._text(x,y-self.u(19),role,13,ON_LIGHT,"geometry",role="strong")

    def _sequence(self,key,j,n,now):
        """Intermediate points of a selected curve appear one after another, in order."""
        if self.reduced_motion:return 1.0
        if self.sequence is None or self.sequence[0]!=key:
            self.sequence=(key,now)
            self.sequence_until=now+n*.075+.4
            self._start_animation()
        t=now-self.sequence[1]-j*.075
        if t<=0:return 0.0
        return max(.05,min(1.25,ease_back(t/.26)))

    def select_proposal(self,p):
        distance=9/self.scale;best=None;inside=None
        for shape in self.proposals or []:
            sid=shape["id"]
            if self.proposal_status.get(sid)!="available":continue
            paths=self.auto_paths[sid]
            x,y,X,Y=paths[0][2]
            if not (x-distance<=p[0]<=X+distance and y-distance<=p[1]<=Y+distance):continue
            if _inside(p,paths[0][1]) and not any(_inside(p,hole[1]) for hole in paths[1:]):
                inside=(sid,(0,0))
            for ri,(segments,outline,bounds) in enumerate(paths):
                for i,pts in enumerate(segments):
                    d=min((_nearest_on_segment(p,a,b) for a,b in zip(pts,pts[1:])),default=float("inf"))
                    if d<distance:distance=d;best=(sid,(ri,i))
        self.proposal_id,self.proposal_edge=best or inside or (None,None)
        self.toast=None;self.queue_base()

    def start_lasso(self):
        self.draft_layer=self.layer
        field_key="mask" if self.layer=="mask" else "image"
        if field_key not in self.fields:
            self.fields[field_key]=MagneticLasso(self.mask if field_key=="mask" else self.raw)
        self.lasso_field=self.fields[field_key]

    def update_lasso_tail(self):
        if self.tool=="lasso" and self.edge_target and self.points:
            ring,i=self.target_ring()
            end=ring["vertices"][(i+1)%len(ring["vertices"])]
            self.lasso_tail=self.lasso_field.path(self.points[-1],end)

    def add_anchor(self,p):
        if not self.points:self.start_lasso()
        end=self.lasso_field.snap(p)
        if self.edge_target and self.lasso_tail and math.dist(p,self.lasso_tail[-1])*self.scale<=7:return self.finish()
        if not self.edge_target and len(self.points)>=3 and math.dist(end,self.points[0])*self.scale<=9:return self.finish()
        if self.points and math.dist(self.points[-1],end)<.5:return "break"
        if self.points:
            path=self.lasso_preview if self.lasso_snap==end and self.lasso_preview else self.lasso_field.path(self.points[-1],end)
            self.lasso_paths.append(path)
        self.cancel_preview();self.points.append(end);self.update_lasso_tail();self.cursor_pt=None;self.toast=None
        self._drop(end,VIOLET);self.queue_base()
        return "break"

    def shape(self,id_):
        return next((shape for shape in self.editor.shapes if shape["id"]==id_),None)

    def target_ring(self):
        shape_id,i,hole=self.edge_target
        shape=self.shape(shape_id)
        return (shape if hole is None or shape is None else shape["holes"][hole]),i

    def pick(self,p):
        tol=9/self.scale
        shape=self.shape(self.selected)
        if shape:
            for ri,ring in enumerate((shape,*shape.get("holes",[]))):
                hole=None if ri==0 else ri-1
                for i,vertex in enumerate(ring["vertices"]):
                    if math.dist(p,vertex)<=tol:return (shape["id"],"vertex",i,None,hole)
                for i,edge in enumerate(ring["edges"]):
                    for j,relay in enumerate(edge["relays"]):
                        if math.dist(p,relay)<=tol:return (shape["id"],"relay",j,i,hole)
        best=None;distance=tol
        for s in reversed(self.editor.shapes):
            for ri,ring in enumerate((s,*s.get("holes",[]))):
                for i in range(len(ring["edges"])):
                    seg=edge_points(ring,i)
                    d=min((_nearest_on_segment(p,a,b) for a,b in zip(seg,seg[1:])),default=float("inf"))
                    if d<distance:distance=d;best=(s["id"],"edge",i,None,None if ri==0 else ri-1)
        if best:return best
        for s in reversed(self.editor.shapes):
            if s["kind"]=="polygon":
                contour=_ring_path(s)
                if contour and _inside(p,contour) and not any(_inside(p,_ring_path(hole)) for hole in s.get("holes",[])):
                    return (s["id"],"body",None,None,None)
        return None

    # ---- input -------------------------------------------------------------------
    def _over_chrome(self,x,y):
        if any(px<=x<=PX and py<=y<=PY for panel in self.panels for (px,py,PX,PY) in [panel.rect]):return True
        return False

    def press(self,event):
        self.canvas.focus_set()
        if self.focus_key:self.focus_key=None;self.chrome()
        key=self.hover_key(event.x,event.y)
        if key:
            # Controls show their pressed state at once and act on release, like native buttons.
            if self.controls[key].enabled:self.pressed=key;self.tip_key=None;self.chrome()
            return "break"
        if self.space:return self.middle(event)
        if self._over_chrome(event.x,event.y):return "break"
        if any("chrome" in self.canvas.gettags(obj) for obj in self.canvas.find_overlapping(event.x,event.y,event.x,event.y)):
            return "break"
        p=self.native_point(event.x,event.y)
        if p is None:return "break"
        if self.tool=="auto":
            self.select_proposal(p);return "break"
        if self.tool=="lasso":
            try:return self.add_anchor(p)
            except (ValueError,RuntimeError,OSError) as exc:self.error(exc);return "break"
        if self.tool=="select":
            picked=self.pick(p);self.edge=None;self.hole=None;self.selected=None
            if picked:
                self.selected,kind,i,e,self.hole=picked
                if kind=="edge":self.edge=i
                elif kind in ("relay","vertex"):
                    self.edge=e;self.drag=dict(id=self.selected,kind=kind,index=i,edge=e,hole=self.hole,start=(event.x,event.y),point=None)
            self.queue_base();return "break"
        if self.tool=="polygon" and len(self.points)>=3 and math.dist(p,self.points[0])*self.scale<=9:
            return self.finish()
        if self.edge_target:
            ring,i=self.target_ring()
            if ring:
                anchors=(ring["vertices"][i],ring["vertices"][(i+1)%len(ring["vertices"])])
                if any(math.dist(p,a)*self.scale<=5 for a in anchors):return "break"
        if not self.points:self.draft_layer=self.layer
        if self.points and math.dist(self.points[-1],p)*self.scale<2:return "break"
        self.points.append(p);self.cursor_pt=None
        self._drop(p,AMBER if self.tool=="curve" or self.edge_target else TOOL_COLORS.get(self.tool,TEXT))
        if self.tool=="straight" and len(self.points)==2:return self.finish()
        self.queue_base();return "break"

    def motion(self,event):
        key=self.hover_key(event.x,event.y);self._hover(key)
        if self.pressed and key!=self.pressed:self.pressed=None;self.chrome()
        over=None if key or self._over_chrome(event.x,event.y) else self.native_point(event.x,event.y)
        readout=None if over is None else (min(self.raw.width-1,int(over[0])),min(self.raw.height-1,int(over[1])))
        if readout!=self.readout:
            self.readout=readout
            if self.readout_box:self.chrome()
        self.canvas.configure(cursor="hand2" if key else "fleur" if self.space else "arrow" if self.tool in ("select","auto") else "crosshair")
        if self.points or self.edge_target:
            self.cursor_pt=None if key else self.native_point(event.x,event.y)
            if self.tool=="lasso":
                if self.cursor_pt is not None:self.schedule_preview()
                else:self.cancel_preview();self.geometry()
                return
            self.geometry()

    def leave(self,event=None):
        self._hover(None);self.cursor_pt=None;self.pressed=None
        if self.tool=="lasso":self.cancel_preview()
        self.geometry()

    def hover_key(self,x,y):
        for key,ctrl in self.controls.items():
            a,b,A,B=ctrl.box
            if a<=x<=A and b<=y<=B:return key
        return None

    def _hover(self,key):
        if key==self.hover:return
        self.hover=key;self.tip_key=None
        if self.tip_job:self.canvas.after_cancel(self.tip_job);self.tip_job=None
        if key:
            def show():self.tip_job=None;self.tip_key=key;self.chrome()
            self.tip_job=self.canvas.after(round(520/ANIMATION_SPEED),show)
        if self.reduced_motion:
            self.hover_strength={key:1} if key else {};self.chrome()
        else:self._start_animation()

    def middle(self,event):
        self.pan=(event.x,event.y,self.center);self.canvas.configure(cursor="fleur");return "break"

    def space_down(self,event=None):self.space=True;self.canvas.configure(cursor="fleur");return "break"
    def space_up(self,event=None):self.space=False;self.canvas.configure(cursor="arrow");return "break"

    def drag_motion(self,event):
        if self.pan and self.hover:self._hover(None)
        if self.pan:
            if self.zoom_anim:self._stop_zoom()
            x,y,center=self.pan;self.fit_mode=False
            self.center=(center[0]-(event.x-x)/self.scale,center[1]-(event.y-y)/self.scale)
            self.queue_base()
        elif self.drag and math.dist(self.drag["start"],(event.x,event.y))>2:
            self.drag["point"]=self.native_point(event.x,event.y,True);self.geometry()
        return "break"

    def release(self,event):
        if self.pressed:
            key=self.pressed;self.pressed=None
            if self.hover_key(event.x,event.y)==key and self.controls.get(key) and self.controls[key].enabled:
                self.invoke(key)
            else:self.chrome()
            return "break"
        if self.drag and self.drag["point"]:
            drag=self.drag
            try:
                if drag["kind"]=="vertex":self.editor.move_vertex(drag["id"],drag["index"],drag["point"],hole_index=drag["hole"])
                else:self.editor.move_relay(drag["id"],drag["edge"],drag["index"],drag["point"],hole_index=drag["hole"])
                self._drop(drag["point"],TEXT if drag["kind"]=="vertex" else AMBER)
            except (ValueError,RuntimeError,OSError,sqlite3.Error) as exc:self.error(exc)
        self.drag=None;self.pan=None;self.queue_base();return "break"

    def zoom(self,factor,x=None,y=None):
        """Zoom about a screen point. Buttons and keys ease over 280 ms, the wheel over 150 ms;
        a new step continues from the destination of a step that is still moving."""
        wheel=x is not None
        if x is None:x,y=self._anchor()
        base_scale,base_center=(self.zoom_anim[2],self.zoom_anim[3]) if self.zoom_anim else (self.scale,self.center)
        ax,ay=self._anchor();scale=max(.16,min(24.,base_scale*factor))
        center=(base_center[0]+(x-ax)*(1/base_scale-1/scale),base_center[1]+(y-ay)*(1/base_scale-1/scale))
        return self.animate_view(scale,center,duration=.15 if wheel else .28)

    def _stop_zoom(self):
        if self.zoom_job:self.canvas.after_cancel(self.zoom_job);self.zoom_job=None
        self.zoom_anim=None

    def animate_view(self,scale,center,fit=False,duration=.28):
        """Ease the view to a new scale and centre. Panning stays direct; reduced motion jumps."""
        self._stop_zoom()
        if self.reduced_motion or (abs(scale-self.scale)<1e-6 and center==self.center):
            self.scale,self.center,self.fit_mode=scale,center,fit;self.queue_base();return "break"
        self.zoom_anim=(self.scale,self.center,scale,center,clock(),fit,duration);self.fit_mode=False
        self._zoom_tick();return "break"

    def _zoom_tick(self):
        self.zoom_job=None
        if self.closed or not self.zoom_anim:return
        s0,c0,s1,c1,t0,fit,duration=self.zoom_anim
        p=min(1,(clock()-t0)/duration);e=1-(1-p)**3
        self.scale=s0*(s1/s0)**e
        # Keep the zoom focus fixed on screen while the scale changes.
        k=(1/s0-1/self.scale)/(1/s0-1/s1) if abs(s1-s0)>1e-9 else e
        self.center=(c0[0]+(c1[0]-c0[0])*k,c0[1]+(c1[1]-c0[1])*k)
        if p>=1:self.zoom_anim=None;self.fit_mode=fit;self.scale,self.center=s1,c1
        if self.redraw_job:self.canvas.after_cancel(self.redraw_job);self.redraw_job=None
        self.redraw_base()
        if self.zoom_anim:self.zoom_job=self.canvas.after(4,self._zoom_tick)
        self.canvas.update_idletasks()

    def escape(self):
        if self.show_keys:self.show_keys=False;self.queue_base();return "break"
        if self.focus_key and not (self.points or self.edge_target):self.focus_key=None;self.chrome();return "break"
        if self.tool=="auto" and not (self.points or self.edge_target):
            return self.invoke("dismiss")
        return self.finish()

    def enter(self):
        if self.focus_key in self.controls and not (self.points or self.edge_target):
            if self.controls[self.focus_key].enabled:self.invoke(self.focus_key)
            return "break"
        if self.tool=="auto" and not (self.points or self.edge_target):
            # Enter accepts the roof under review.
            return self.invoke("adopt") if self.proposal_id else "break"
        return self.finish()

    def move_focus(self,direction):
        keys=[k for k,ctrl in self.controls.items() if ctrl.enabled]
        if not keys:return "break"
        if self.focus_key in keys:self.focus_key=keys[(keys.index(self.focus_key)+direction)%len(keys)]
        else:self.focus_key=keys[0 if direction>0 else -1]
        self.chrome();return "break"

    def wheel(self,event):
        return self.zoom(1.17 if event.delta>0 else 1/1.17,event.x,event.y)

    def _clear_draft(self):
        self.cancel_preview();self.lasso_paths=[];self.lasso_field=None;self.lasso_tail=[]
        self.points=[];self.cursor_pt=None;self.edge_target=None

    def finish(self):
        if not self.points and not self.edge_target:
            self.selected=None;self.edge=None;self.tool="select";self.queue_base();return "break"
        try:
            if self.edge_target:
                if not self.points:return self.cancel()
                shape_id,i,hole=self.edge_target
                if self.tool=="lasso":
                    outline=[pt for segment in (*self.lasso_paths,self.lasso_tail)
                             for pt in self.lasso_field.simplify(segment,tolerance=.85)[:-1]]
                    outline.append(self.lasso_tail[-1])
                    self.editor.replace_edge_path(shape_id,i,outline,hole_index=hole)
                else:self.editor.set_edge(shape_id,i,"curve",self.points,hole_index=hole)
                self.selected=shape_id
            elif self.tool=="polygon":
                if len(self.points)<3:return self.cancel(incomplete=True)
                self.selected=self.editor.add_polygon(self.points,self.draft_layer)
            elif self.tool=="lasso":
                if len(self.points)<3:return self.cancel(incomplete=True)
                closed=self.lasso_field.path(self.points[-1],self.points[0])
                outline=self.lasso_field.closed_outline((*self.lasso_paths,closed))
                self.selected=self.editor.add_polygon(outline,self.draft_layer,method="magnetic_lasso")
            elif self.tool in ("straight","curve"):
                if len(self.points)<(3 if self.tool=="curve" else 2):return self.cancel(incomplete=True)
                self.selected=self.editor.add_line(self.tool,self.points,self.draft_layer)
        except (ValueError,RuntimeError,OSError,sqlite3.Error) as exc:
            self.error(exc);return "break"
        self._celebrate([self.selected],"commit")
        self._clear_draft();self.edge=None;self.tool="select"
        self.notice(self.L("Saved"),1300,"ok");self.queue_base();return "break"

    def cancel(self,incomplete=False):
        self._clear_draft();self.tool="select";self.edge=None
        self.notice(self.L("Too few points · canceled") if incomplete else self.L("Drawing canceled"),1400)
        self.queue_base();return "break"

    def backspace(self):
        if self.points:
            if self.tool=="lasso":
                if self.edge_target and len(self.points)==1:return self.cancel()
                self.cancel_preview()
                if self.lasso_paths:self.lasso_paths.pop()
            self.points.pop();self.update_lasso_tail();self.cursor_pt=None;self.queue_base()
        elif self.tool=="select":self.invoke("delete")
        return "break"

    def change_tool(self,key):
        if self.points or self.edge_target:
            if key!=self.tool:self.notice(self.L("Finish or click × to discard"),kind="warn")
            return
        if key in ("straight","curve","lasso") and self.tool=="select" and self.selected and self.edge is not None:
            shape=self.shape(self.selected)
            if shape and shape["kind"]=="polygon":
                if key=="straight":
                    self.editor.set_edge(self.selected,self.edge,"straight",hole_index=self.hole)
                    self.notice(self.L("Straight edge saved"),kind="ok")
                else:
                    self.edge_target=(self.selected,self.edge,self.hole);self.tool=key;self.toast=None
                    if key=="lasso":
                        self.start_lasso()
                        ring,i=self.target_ring()
                        self.points=[tuple(ring["vertices"][i])]
                        self.update_lasso_tail()
                return
        self.tool=key;self.selected=None;self.edge=None;self.cursor_pt=None
        self.toast=None
        if key=="auto":self.begin_auto()

    def can_leave(self):
        if self.points or self.edge_target:
            self.notice(self.L("Finish or click × to discard"),kind="warn")
            return False
        return True

    def _snapshot(self):
        return {s["id"]:copy.deepcopy(s) for s in self.editor.shapes}

    def _history_motion(self,before,kind):
        after={s["id"]:s for s in self.editor.shapes}
        gone=[s for sid,s in before.items() if sid not in after or after[sid]!=s]
        back=[sid for sid,s in after.items() if sid not in before or before[sid]!=s]
        if not self.reduced_motion:
            if gone:self.ghosts.append(dict(shapes=gone,t0=clock(),life=.62));self._start_animation()
            if back:self._celebrate(back,"redo")
        def describe(shapes):
            if len(shapes)>1:return self.L("{n} shapes").format(n=len(shapes))
            if not shapes:return ""
            s=shapes[0]
            if s["kind"]=="polygon":return self.L("Roof")
            return self.L("Curve") if s["edges"][0]["line_type"]=="curve" else self.L("Line")
        if kind=="undo":
            what=describe(gone if gone else [after[i] for i in back])
            self.notice(self.L("Undone")+("  ·  "+what if what else ""),1600,"undo")
        elif kind=="redo":
            what=describe([after[i] for i in back] or gone)
            self.notice(self.L("Redone")+("  ·  "+what if what else ""),1400,"undo")
        if kind in ("undo","redo"):self.kicks[kind]=clock();self._start_animation()

    def invoke(self,key):
        old_tool,old_layer=self.tool,self.layer
        try:
            if key in TOOLS:self.change_tool(key)
            elif key in ("to_straight","to_curve","to_lasso"):
                self.change_tool({"to_straight":"straight","to_curve":"curve","to_lasso":"lasso"}[key])
            elif key in ("image","mask","overlay","toggle_layer","cycle_layer"):
                if key=="toggle_layer":layer="image" if self.layer=="mask" else "mask"
                elif key=="cycle_layer":
                    layers=("image","mask","overlay");layer=layers[(layers.index(self.layer)+1)%3]
                else:layer=key
                if layer!=self.layer and self.base is not None and not self.reduced_motion:
                    # Crossfade the picture; the roof, the zoom and every vertex stay exactly where they are.
                    self.fade=(self.base,clock(),.18)
                self.layer=layer
            elif key=="phase" and self.layer!="mask":
                self.phase_enabled=not self.phase_enabled;self.toast=None
                if self.base is not None and not self.reduced_motion and ("phase" in self.views or not self.phase_enabled):
                    self.fade=(self.base,clock(),.22)
            elif key=="dismiss" and self.tool=="auto":
                self.change_tool("select")
            elif key in ("adopt","adopt_all") and self.tool=="auto" and self.proposals:
                if key=="adopt" and self.proposal_id is None:return "break"
                selected=[self.proposal_id] if key=="adopt" else None
                origin=self.proposal_edge
                added=self.editor.accept_proposals(self.proposals,selected_ids=selected)
                self.update_proposals()
                if added:
                    self._celebrate(added,"adopt",origin)
                    self.notice(self.L("Adopted {count} · Undo available").format(count=len(added)),2200,"ok")
                else:self.notice(self.L("Selected roof already labeled"),kind="warn")
            elif key in ("prev","next"):
                if not self.can_leave():return "break"
                idx=self.indices[self.item["item_id"]]+(-1 if key=="prev" else 1)
                if 0<=idx<len(self.items):self.load_item(self.items[idx]["item_id"])
            elif key in ("open","jump"):
                if self.can_leave():self.browse()
            elif key=="undo":
                if self.points:self.backspace()
                elif self.edge_target:return self.cancel()
                elif self.editor.can_undo:
                    before=self._snapshot();self.editor.undo();self.selected=None;self.edge=None;self._clear_draft()
                    self._history_motion(before,"undo")
            elif key=="redo" and not self.points and self.editor.can_redo:
                before=self._snapshot();self.editor.redo();self.selected=None;self.edge=None;self._clear_draft()
                self._history_motion(before,"redo")
            elif key=="delete" and self.selected:
                before=self._snapshot();self.editor.delete(self.selected);self.selected=None;self.edge=None
                self._history_motion(before,"delete");self.notice(self.L("Deleted  ·  Ctrl Z to undo"),1800,"undo")
            elif key=="cancel":return self.cancel()
            elif key=="finish":return self.finish()
            elif key=="fit":
                self._stop_zoom();x,y,X,Y=self._stage()
                return self.animate_view(max(.05,min((X-x)/self.raw.width,(Y-y)/self.raw.height)),
                                         (self.raw.width/2,self.raw.height/2),fit=True,duration=.36)
            elif key=="keys":self.show_keys=not self.show_keys
            elif key=="controls":
                start=self.reveal_progress("tile") if self.reveal else (1.0 if self.controls_shown else 0.0)
                self.controls_shown=not self.controls_shown;self.show_keys=False;self.tip_key=None
                self.reveal=(start,1.0 if self.controls_shown else 0.0,clock())
                self._start_animation()
            elif key in ("plus","minus"):return self.zoom(1.25 if key=="plus" else .8)
            elif key=="lang":self.en=not self.en;self.win.title(self.L("Roof Review Studio"))
            elif key=="export" and self.can_leave():self.export()
            elif key=="saved":self.notice(self.L("Completed labels are saved"),kind="ok")
        except (ValueError,RuntimeError,OSError,sqlite3.Error) as exc:self.error(exc)
        if self.tool!=old_tool or self.layer!=old_layer:self._start_animation()
        self.queue_base();return "break"

    def error(self,exc):
        msg=str(exc).splitlines()[0] or self.L("Could not save")
        if "Image changed in another window" in msg:
            self.editor.reload()
            self.selected=None;self.edge=None
            if self.edge_target:self._clear_draft();self.tool="select"
            msg=self.L("Other window's changes loaded · review and retry")
        else:
            msg=self.L(msg)
        self.notice(msg,3500,"warn")

    def notice(self,text,millis=2100,kind="info"):
        self.toast=(text,kind,clock());self.tip_key=None
        if self.toast_job:self.canvas.after_cancel(self.toast_job)
        def done():self.toast=None;self.toast_job=None;self.chrome()
        self.toast_job=self.canvas.after(round(millis/ANIMATION_SPEED),done);self._start_animation();self.chrome()

    def browse(self):
        if self.dialog and self.dialog.winfo_exists():self.dialog.lift();return
        L=self.L;T=self.type;u=self.u;dlg=tk.Toplevel(self.win);self.dialog=dlg;dlg.transient(self.win)
        dlg.configure(bg="#111418");dlg.title(L("Browse tiles"))
        dlg.geometry(f"{round(u(460))}x{round(u(540))}+{self.win.winfo_rootx()+round(u(40))}+{self.win.winfo_rooty()+round(u(70))}")
        dlg.minsize(round(u(380)),round(u(400)))
        tk.Label(dlg,text=L("Browse tiles"),anchor="w",foreground=TEXT,background="#111418",font=T(22,"display")).pack(fill="x",padx=round(u(22)),pady=(round(u(20)),round(u(12))))
        query=tk.StringVar();group=tk.StringVar(value="all")
        entry=tk.Entry(dlg,textvariable=query,background="#1b2026",foreground=TEXT,insertbackground=TEXT,font=T(16),relief="flat",highlightthickness=1,highlightbackground="#323a42",highlightcolor=FOCUS)
        entry.pack(fill="x",padx=round(u(22)),ipady=round(u(7)))
        bar=tk.Frame(dlg,bg="#111418");bar.pack(fill="x",padx=round(u(22)),pady=round(u(12)))
        for value,label in (("all","All"),("train","Train"),("val","Val"),("test","Test")):
            tk.Radiobutton(bar,text=L(label),value=value,variable=group,indicatoron=False,background="#1b2026",foreground=TEXT,selectcolor="#e9eef2",activebackground="#2a3037",activeforeground=TEXT,relief="flat",borderwidth=0,font=T(14,"medium"),padx=round(u(12)),pady=round(u(5))).pack(side="left",padx=(0,round(u(6))))
        frame=tk.Frame(dlg,bg="#111418");frame.pack(fill="both",expand=True,padx=round(u(22)),pady=(0,round(u(12))))
        box=tk.Listbox(frame,background="#161a1f",foreground=TEXT,selectbackground="#e9eef2",selectforeground=ON_LIGHT,highlightthickness=0,borderwidth=0,font=T(16),activestyle="none",exportselection=False)
        scroll=tk.Scrollbar(frame,command=box.yview);box.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y");box.pack(side="left",fill="both",expand=True)
        arr=[]
        def refresh(*_):
            nonlocal arr
            term=query.get().strip().lower();split=group.get()
            arr=[r for r in self.items if (split=="all" or r["split"]==split) and (not term or term in r["name"].lower() or term in r["item_id"].lower())]
            box.delete(0,"end")
            if arr:box.insert("end",*(f"  {r['name']}     ·     {L(r['split'].title())}" for r in arr));box.selection_set(0)
        def close():
            self.dialog=None;dlg.destroy();self.canvas.focus_set()
        def accept(event=None):
            sel=box.curselection()
            if sel:
                key=arr[sel[0]]["item_id"]
                try:self.load_item(key)
                except (ValueError,RuntimeError,OSError,sqlite3.Error) as exc:self.error(exc);return
                close()
            return "break"
        tk.Button(dlg,text=L("Open"),command=accept,background=JADE,foreground=ON_LIGHT,activebackground=blend(JADE,"#ffffff",.25),activeforeground=ON_LIGHT,borderwidth=0,font=T(15,"strong"),pady=round(u(8))).pack(fill="x",padx=round(u(22)),pady=(0,round(u(18))))
        query.trace_add("write",refresh);group.trace_add("write",refresh)
        dlg.bind("<Escape>",lambda e:close());dlg.bind("<Return>",accept)
        box.bind("<Double-Button-1>",accept);dlg.protocol("WM_DELETE_WINDOW",close)
        refresh();dlg.grab_set();entry.focus_set()

    def export(self):
        target=filedialog.asksaveasfilename(parent=self.win,title=self.L("Export manual labels"),initialdir=str(self.project),
               initialfile="roof-review-labels.json",defaultextension=".json",filetypes=[("JSON","*.json")])
        if target:
            self.store.export(target, dataset=self.source.status()["dataset"]);self.notice(self.L("Labels exported"),kind="ok")

    def close(self):
        if self.points or self.edge_target:
            if not messagebox.askyesno(self.L("Close workspace"),self.L("Discard the unfinished drawing and close?"),parent=self.win):return
        self.closed=True
        self.cancel_preview()
        for job in (self.assist_poll,self.anim_job,self.zoom_job,self.redraw_job,self.tip_job,self.toast_job):
            if job:
                try:self.canvas.after_cancel(job)
                except tk.TclError:pass
        self.assist_poll=self.anim_job=self.zoom_job=self.redraw_job=None
        self.pool.shutdown(wait=False,cancel_futures=True)
        if self.item:
            try:
                tmp=self.prefs.with_suffix(f".{os.getpid()}.tmp")
                tmp.write_text(json.dumps(dict(item_id=self.item["item_id"],en=self.en)),encoding="utf8");tmp.replace(self.prefs)
            except OSError:pass
        self.source.close()
        if hasattr(self.store,"close"):self.store.close()
        self.win.destroy()


def open_whu_editor(window, project, en=True):
    return WhuEditorWorkspace(window, project, en=en)
