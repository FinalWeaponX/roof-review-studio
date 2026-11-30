"""Desktop workspace for aligned WHU aerial tiles and hand-drawn vector labels."""
import copy
from concurrent.futures import CancelledError, ThreadPoolExecutor
import json
import math
import os
from pathlib import Path
import sqlite3
import time
import tkinter as tk
from tkinter import filedialog, messagebox
from dataclasses import dataclass

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps, ImageTk

from whu_annotations import AnnotationEditor, AnnotationStore, curve_points, edge_points
from whu_pair_source import WHUPairSource
from whu_draft_cache import get_proposals
from whu_edge_tools import MagneticLasso, phase_contrast


# Graphite and frosted-glass palette. Geometry colors keep their meaning:
# jade = straight edge, amber = curve, ice = proposal, pink = end point.
DARK = "#0b0d10"
PANEL = "#1c2126"
TEXT = "#f3f6f8"
SOFT = "#a7b1b9"
MUTED = "#6f7a83"
MINT = "#f3f6f8"        # selected control surface (bright glass)
SELECT = "#f3f6f8"
ON_SELECT = "#0d1114"
HOVER = "#3a434b"
FOCUS = "#7cc8ff"
JADE = "#5ff0b4"
AMBER = "#ffc378"
ICE = "#93ddff"
PINK = "#ff9cb9"
ON_MINT = ON_SELECT
FONT = "Segoe UI" if os.name == "nt" else "TkDefaultFont"
CHINESE = json.loads((Path(__file__).resolve().parent / "locales" / "zh.json").read_text("utf8"))
# The mark from tools/make_brand.py (128-unit grid): mask stairs and the accepted edge.
LOGO_STAIRS = ((22,106),(22,78),(50,78),(50,50),(78,50),(78,22),(106,22),(106,106))
LOGO_EDGE = ((16,84),(84,16))
SHORTCUTS = (("Select","V"),("Polygon","P"),("Line","L"),("Curve","C"),("Magnetic lasso","G"),
             ("Trace original mask","A"),("Image / Mask","M"),("Cycle views","Tab"),("Phase contrast","H"),
             ("Fit image","F"),("Pan","Space + drag"),("Finish curve","Esc / right-click"),
             ("Close polygon","Enter"),("Undo / Redo","Ctrl Z / Ctrl Y"),("Export JSON","Ctrl E"),
             ("Previous / next tile","← / →"),("Move focus","Ctrl Tab"),("Language","F6"),("Shortcuts","?"))


def _pick_font():
    global FONT
    if os.name=="nt":return
    try:
        import tkinter.font as tkfont
        families=set(tkfont.families())
        FONT=next((f for f in ("Inter","Cantarell","DejaVu Sans") if f in families),FONT)
    except tk.TclError:pass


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


_MASKS={}


def _rounded_mask(w,h,radius,aa=3):
    key=(w,h,radius)
    if key not in _MASKS:
        mask=Image.new("L",(w*aa,h*aa))
        ImageDraw.Draw(mask).rounded_rectangle((0,0,w*aa-1,h*aa-1),radius*aa,fill=255)
        _MASKS[key]=mask.resize((w,h),Image.Resampling.LANCZOS)
    return _MASKS[key]


def _glass(image, bounds, radius=21):
    """Liquid glass for controls only: a soft contact shadow, a frosted and slightly
    magnified (refracted) sample of what lies beneath, an adaptive tint that keeps
    white labels legible on a bright roof and on a black mask, and a thin specular rim."""
    x, y, xx, yy = map(round, bounds)
    w, h = xx-x, yy-y
    if min(w, h) <= 3:
        return
    # Contact shadow lifts the slab off bright imagery without darkening the data elsewhere.
    pad=10
    sx,sy=max(0,x-pad),max(0,y-pad+3)
    shadow_box=(sx,sy,min(image.width,xx+pad),min(image.height,yy+pad+3))
    if shadow_box[2]>sx and shadow_box[3]>sy:
        region=image.crop(shadow_box)
        sh=Image.new("L",region.size)
        ImageDraw.Draw(sh).rounded_rectangle((x-sx,y-sy+3,xx-sx,yy-sy+3),radius,fill=90)
        sh=sh.filter(ImageFilter.GaussianBlur(6))
        image.paste(Image.composite(Image.new("RGB",region.size,(0,0,0)),region,sh),shadow_box[:2])
    # Refraction: sample a slightly larger area so edges beneath appear gently magnified.
    sample = image.crop((x-6, y-6, xx+6, yy+6)).resize((w, h), Image.Resampling.BILINEAR)
    slab = sample.filter(ImageFilter.GaussianBlur(11))
    lum = sum(ImageOps.grayscale(slab.resize((8,4))).getdata())/(32*255)
    # Bright roofs get a deeper graphite tint; black masks get a lifted smoky tint.
    tint,amount=((14,17,20),.62) if lum>.45 else ((48,55,62),.58) if lum<.12 else ((22,26,30),.58)
    slab = Image.blend(slab, Image.new("RGB", slab.size, tint), amount)
    paint = ImageDraw.Draw(slab, "RGBA")
    for j in range(min(h,18)):
        alpha = round(26*(1-j/18)**2)
        if alpha:
            paint.line((0,j,w,j), fill=(255,255,255,alpha))
    paint.rounded_rectangle((0,0,w-1,h-1),radius,outline=(255,255,255,46 if lum<.12 else 34),width=1)
    paint.arc((1,1,2*radius,2*radius),185,265,fill=(255,255,255,120),width=1)
    paint.line((radius,1,w-radius,1),fill=(255,255,255,92))
    paint.arc((w-2*radius-1,h-2*radius-1,w-2,h-2),5,80,fill=(255,255,255,38),width=1)
    image.paste(slab,(x,y),_rounded_mask(w,h,radius))


def _logo(c,x,y,size,tag="chrome",edge=JADE,stairs=TEXT):
    """Draw the product mark centered at x, y on a Tk canvas."""
    k=size/128;ox,oy=x-size/2,y-size/2
    c.create_polygon(*[v for px,py in LOGO_STAIRS for v in (ox+px*k,oy+py*k)],fill=stairs,outline="",tags=tag)
    (a,b),(A,B)=[(ox+px*k,oy+py*k) for px,py in LOGO_EDGE]
    c.create_line(a,b,A,B,fill=DARK,width=max(2,15*k),capstyle="round",tags=tag)
    c.create_line(a,b,A,B,fill=edge,width=max(1.5,7*k),capstyle="round",tags=tag)
    for px,py in ((a,b),(A,B)):
        r=9*k;c.create_oval(px-r,py-r,px+r,py+r,fill=edge,outline="",tags=tag)
        r=3.5*k;c.create_oval(px-r,py-r,px+r,py+r,fill=DARK,outline="",tags=tag)


def _blend(a,b,t):
    def rgb(v):return [int(v[i:i+2],16) for i in (1,3,5)]
    return "#"+"".join(f"{round(x+(y-x)*t):02x}" for x,y in zip(rgb(a),rgb(b)))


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


def _round(canvas,box,r,**options):
    x,y,X,Y=box;r=min(r,(X-x)/2,(Y-y)/2)
    return canvas.create_polygon(x+r,y,X-r,y,X,y,X,y+r,X,Y-r,X,Y,X-r,Y,x+r,Y,x,Y,x,Y-r,x,y+r,x,y,
                                 smooth=True,splinesteps=14,**options)


def _icon(c,name,x,y,s,color,tag="chrome"):
    """Draw a small set of consistent 24-unit outline icons (including curve knots)."""
    def pt(a,b):return (x+(a-12)*s/24,y+(b-12)*s/24)
    def line(*values,smooth=False):
        c.create_line(*[k for i in range(0,len(values),2) for k in pt(values[i],values[i+1])],
                      fill=color,width=max(1.5,s/12),capstyle="round",joinstyle="round",smooth=smooth,tags=tag)
    def dot(a,b,r=1.5,filled=True):
        X,Y=pt(a,b);rr=r*s/24
        c.create_oval(X-rr,Y-rr,X+rr,Y+rr,fill=color if filled else "",outline=color,width=1.3,tags=tag)
    if name=="select":line(5,3,19,13,12,14,9,21,5,3)
    elif name=="polygon":
        line(4,15,7,5,19,8,18,19,4,15)
        for a,b in ((4,15),(7,5),(19,8),(18,19)):dot(a,b)
    elif name=="straight":
        line(5,18,19,6);dot(5,18,2);dot(19,6,2)
    elif name=="curve":
        line(3,18,6,18,9,6,13,7,16,16,21,6,smooth=True)
        for a,b in ((3,18),(12,8),(21,6)):dot(a,b,1.55)
    elif name=="prev":line(14,5,7,12,14,19)
    elif name=="next":line(10,5,17,12,10,19)
    elif name=="undo":line(8,4,3,9,8,14);line(4,9,12,9,20,9,20,18,smooth=True)
    elif name=="redo":line(16,4,21,9,16,14);line(20,9,12,9,4,9,4,18,smooth=True)
    elif name=="plus":line(5,12,19,12);line(12,5,12,19)
    elif name=="minus":line(5,12,19,12)
    elif name=="fit":
        for a in ((3,9,3,4,8,4),(16,4,21,4,21,9),(21,15,21,20,16,20),(8,20,3,20,3,15)):line(*a)
    elif name=="export":line(12,3,12,15);line(7,10,12,15,17,10);line(4,15,4,20,20,20,20,15)
    elif name=="mask":
        X,Y=pt(12,12);rr=s*.34
        c.create_oval(X-rr,Y-rr,X+rr,Y+rr,outline=color,width=1.8,tags=tag)
        c.create_arc(X-rr,Y-rr,X+rr,Y+rr,start=90,extent=180,style="pieslice",fill=color,outline=color,tags=tag)
    elif name=="overlay":line(2,9,12,4,22,9,12,14,2,9);line(3,13,12,18,21,13);line(4,17,12,21,20,17)
    elif name=="phase":line(2,13,5,13,8,7,11,19,15,4,18,12,22,12)
    elif name=="lasso":
        line(8,16,2,13,3,8,7,4,15,4,21,8,20,14,13,17,8,16,smooth=True)
        line(10,15,8,18,10,21,14,21,smooth=True)
    elif name=="auto":
        line(6,19,16,9);line(11,18,7,14);line(16,3,16,6);line(20,7,23,7);line(6,6,6,10);line(4,8,8,8)
        dot(20,16,1.2)
    elif name=="image":line(3,5,21,5,21,19,3,19,3,5);line(4,17,10,11,13,14,16,11,21,17);dot(16,9,1)
    elif name=="list":line(3,6,21,6);line(3,12,21,12);line(3,18,15,18)
    elif name=="close":line(6,6,18,18);line(18,6,6,18)
    elif name=="trash":line(5,7,19,7);line(7,7,8,20,16,20,17,7);line(9,5,15,5)
    elif name=="mark":line(2,14,11,4,21,9,12,19,2,14);line(4,18,12,22,21,13)
    elif name=="help":
        X,Y=pt(12,12);rr=s*.4
        c.create_oval(X-rr,Y-rr,X+rr,Y+rr,outline=color,width=max(1.5,s/13),tags=tag)
        line(9.5,9.5,10.5,7.8,12,7.3,13.6,7.8,14.6,9.4,13.8,11,12,12.2,12,13.6,smooth=True);dot(12,16.6,1.2)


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
        self.anim_job=None;self.duration=.22;self.redraw_job=None;self.tip_job=None
        self.focus_key=None;self.show_keys=False;self.zoom_anim=None;self.zoom_job=None
        self.tool_flash=None;self.readout=None;self.readout_box=None;self.brand_box=None;self.keys_box=None
        self.selection_motion={};self.reduced_motion=_reduced_motion()
        self.tip_key=None;self.toast="";self.toast_job=None;self.dialog=None
        self.scale=1.;self.center=(0,0);self.fit_mode=True;self.photo=None;self.base=None;self.closed=False
        self.viewport=None;_pick_font()
        self.win.title(self.L("Roof Review Studio"));self.win.configure(bg=DARK)
        self.mark_photo=None
        icon=Path(__file__).resolve().parent/"assets"/"brand"/"mark-dark-64.png"
        if icon.is_file():
            try:
                mark=Image.open(icon).convert("RGBA")
                self.icon_photo=ImageTk.PhotoImage(mark,master=self.win);self.win.iconphoto(True,self.icon_photo)
                self.mark_photo=ImageTk.PhotoImage(mark.resize((30,30),Image.Resampling.LANCZOS),master=self.win)
            except (OSError,tk.TclError):pass
        sw,sh=self.win.winfo_screenwidth(),self.win.winfo_screenheight()
        w,h=min(1390,round(sw*.9)),min(860,round(sh*.84))
        self.win.geometry(f"{w}x{h}+{max(0,(sw-w)//2)}+{max(0,(sh-h)//2-18)}")
        self.win.minsize(770,520)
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
                        "Control-e":"export","Control-z":"undo","Control-y":"redo","Control-s":"saved"}.items():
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
        self.backdrops={}
        self.center=(self.raw.width/2,self.raw.height/2);self.fit_mode=True
        self.selected=None;self.edge=None;self.points=[];self.edge_target=None;self.drag=None;self.cursor_pt=None
        self.win.title(self.L("Roof Review Studio"))
        self.queue_base()

    def visible_image(self):
        if self.layer=="mask":return self.mask
        img=self.raw
        if self.phase_enabled:
            if "phase" in self.views:img=self.views["phase"]
            elif self.view_future is None:
                self.view_future=self.pool.submit(phase_contrast,self.raw)
                self.poll_assists()
        if self.layer=="overlay":
            key="enhanced_overlay" if img is not self.raw else "overlay"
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
            self.update_proposals();return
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

    def queue_base(self):
        if not self.redraw_job and not self.closed:
            self.redraw_job=self.canvas.after_idle(self.redraw_base)

    def _stage(self):
        # The canvas owns the window: only a slim top bar and an icon rail are reserved.
        w,h=self._size();m=12
        return (m+46+m,m+46+m,w-m,h-m)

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

    def compose(self):
        w,h=self._size()
        if self.fit_mode:
            self.scale=max(.05,self._fit_scale());self.center=(self.raw.width/2,self.raw.height/2)
        if (w,h) not in self.backdrops:
            reduced=ImageOps.fit(self.raw.convert("RGB"),(max(1,w//10),max(1,h//10)))
            reduced=reduced.filter(ImageFilter.GaussianBlur(3.6))
            reduced=Image.blend(reduced,Image.new("RGB",reduced.size,(9,11,13)),.86)
            self.backdrops={(w,h):reduced.resize((w,h),Image.Resampling.BILINEAR)}
        scene=self.backdrops[w,h].copy()
        ax,ay=self.screen_point(0,0);right,bottom=self.screen_point(self.raw.width,self.raw.height)
        x0,y0=max(0,math.floor(ax)),max(0,math.floor(ay))
        x1,y1=min(w,math.ceil(right)),min(h,math.ceil(bottom))
        if x1>x0 and y1>y0:
            img=self.visible_image()
            # Sample from native coordinates. Never allocate the entire zoomed image.
            step=1/self.scale
            im=img.transform((x1-x0,y1-y0),Image.Transform.AFFINE,
                (step,0,(x0-ax)*step,0,step,(y0-ay)*step),
                Image.Resampling.NEAREST if self.layer=="mask" or self.scale>=3 else Image.Resampling.BILINEAR)
            scene.paste(im,(x0,y0))
            draw=ImageDraw.Draw(scene,"RGBA")
            draw.rectangle((round(ax)-1,round(ay)-1,round(right),round(bottom)),outline=(255,255,255,40))
        self.layout()
        for rect,radius in self.panels:_glass(scene,rect,radius)
        return scene

    def redraw_base(self):
        self.redraw_job=None
        if self.closed or self.item is None:return
        self.base=self.compose()
        self.photo=ImageTk.PhotoImage(self.base,master=self.canvas)
        self.canvas.delete("back")
        self.canvas.create_image(0,0,image=self.photo,anchor="nw",tags="back")
        self.canvas.tag_lower("back")
        # Chrome floats above plotted geometry even when the image is panned underneath it.
        self.canvas.delete("slab");self.slab_images=[]
        for rect,radius in self.panels:
            x,y,X,Y=rect
            if not (self.screen_point(0,0)[0]<X and self.screen_point(self.raw.width,self.raw.height)[0]>x and
                    self.screen_point(0,0)[1]<Y and self.screen_point(self.raw.width,self.raw.height)[1]>y):
                continue
            tile=self.base.crop(rect).convert("RGBA");alpha=Image.new("L",tile.size)
            ImageDraw.Draw(alpha).rounded_rectangle((0,0,tile.width-1,tile.height-1),radius,fill=255)
            tile.putalpha(alpha);photo=ImageTk.PhotoImage(tile,master=self.canvas);self.slab_images.append(photo)
            self.canvas.create_image(x,y,image=photo,anchor="nw",tags="slab")
        self.geometry();self.chrome()

    def layout(self):
        w,h=self._size();L=self.L;self.controls={};self.panels=[];self.brand_box=None
        M=12;BH=46;top=M;bottom=top+BH;compact=w<1100
        def panel(x,y,X,Y,r=None):self.panels.append(((x,y,X,Y),r if r is not None else min(18,(Y-y)//2)))
        def add(key,x,y,X,Y,icon="",label="",active=False,enabled=True):
            self.controls[key]=Control((x,y,X,Y),icon,label,active,enabled)
        idx=self.indices[self.item["item_id"]]
        # Top left: the mark, then which tile is open.
        jw=124 if compact else 176;x=M
        panel(x,top,x+4+40+36+jw+36+4,bottom)
        self.brand_box=(x+4,top+4,x+44,bottom-4)
        add("prev",x+44,top+4,x+80,bottom-4,"prev",enabled=idx>0)
        add("jump",x+80,top+4,x+80+jw,bottom-4,label=self.item["name"])
        add("next",x+80+jw,top+4,x+116+jw,bottom-4,"next",enabled=idx<len(self.items)-1)
        # Top center: the three views travel together, phase contrast sits beside them.
        views=(("image",L("Image"),84),("mask",L("Mask"),80),("overlay",L("Overlay"),96))
        if compact:views=tuple((k,"",44) for k,_,_ in views)
        seg=sum(v[2] for v in views)+8;phase_w=44 if compact else 92
        begin=w//2-(seg+8+phase_w)//2
        panel(begin,top,begin+seg,bottom);left=begin+4
        for key,title,size in views:
            add(key,left,top+4,left+size,bottom-4,key,title,self.layer==key);left+=size
        left=begin+seg+8;panel(left,top,left+phase_w,bottom)
        add("phase",left+4,top+4,left+phase_w-4,bottom-4,"phase","" if compact else L("Phase"),
            active=self.phase_enabled and self.layer!="mask",enabled=self.layer!="mask")
        # Top right: history and output, then help and language.
        start=w-M-(4+38*4+44+4);panel(start,top,w-M,bottom);x=start+4
        add("undo",x,top+4,x+38,bottom-4,"undo",enabled=bool(self.points) or self.editor.can_undo);x+=38
        add("redo",x,top+4,x+38,bottom-4,"redo",enabled=self.editor.can_redo and not self.points);x+=38
        add("export",x,top+4,x+38,bottom-4,"export");x+=38
        add("keys",x,top+4,x+38,bottom-4,"help",active=self.show_keys);x+=38
        add("lang",x,top+4,x+44,bottom-4,label="中" if self.en else "EN")
        # Left rail: icon-only tools; names and shortcuts appear on hover or when a tool changes.
        tools=("select","polygon","straight","curve","lasso","auto");step=42
        rh=len(tools)*step+6;y=max(bottom+M,h//2-rh//2);x=M
        panel(x,y,x+46,y+rh)
        for i,key in enumerate(tools):
            add(key,x+4,y+4+i*step,x+42,y+4+i*step+38,key,"",self.tool==key)
        ctx_y=y+rh+10
        if self.selected and self.tool=="select":
            panel(x,ctx_y,x+46,ctx_y+46);add("delete",x+4,ctx_y+4,x+42,ctx_y+42,"trash")
        if self.points or self.edge_target:
            panel(x,ctx_y,x+46,ctx_y+46);add("cancel",x+4,ctx_y+4,x+42,ctx_y+42,"close")
        # Bottom right: zoom, with the native pixel under the pointer beside it.
        bot=h-M;zw=156;start=w-M-zw;panel(start,bot-42,w-M,bot)
        add("minus",start+4,bot-38,start+40,bot-4,"minus")
        add("fit",start+40,bot-38,start+zw-40,bot-4,"",f"{round(self.scale*100)}%")
        add("plus",start+zw-40,bot-38,start+zw-4,bot-4,"plus")
        self.readout_box=None
        if not compact:
            rw=138;self.readout_box=(start-8-rw,bot-42,start-8,bot);panel(*self.readout_box)
        mid=w//2
        if self.tool=="auto":
            self.update_proposals()
            count=sum(s=="available" for s in self.proposal_status.values())
            ww=318;left=mid-ww//2;panel(left,bot-46,left+ww,bot)
            add("adopt",left+4,bot-42,left+134,bot-4,label=L("Adopt roof"),enabled=self.proposal_id is not None)
            add("adopt_all",left+134,bot-42,left+ww-48,bot-4,label=L("Adopt all")+f"  {count}",enabled=bool(count))
            add("dismiss",left+ww-46,bot-42,left+ww-4,bot-4,"close")
        if self.show_keys:
            rows=(len(SHORTCUTS)+1)//2;kw,kh=640,72+rows*30
            self.keys_box=(mid-kw//2,h//2-kh//2,mid+kw//2,h//2+kh//2);panel(*self.keys_box,r=22)

    def _text(self,x,y,value,size=17,color=TEXT,tags="chrome",anchor="center",bold=False):
        return self.canvas.create_text(x,y,text=value,fill=color,font=(FONT,-size,"bold" if bold else "normal"),anchor=anchor,tags=tags)

    def _pill(self,box,r,**options):
        return _round(self.canvas,box,r,tags="chrome",**options)

    def chrome(self):
        if self.closed:return
        c=self.canvas;c.delete("chrome");w,h=self._size()
        now=time.monotonic()
        traveling={}
        for group,(old,new,at) in list(self.selection_motion.items()):
            phase=min(1,(now-at)/self.duration)
            if phase>=1 or old not in self.controls or new not in self.controls:
                self.selection_motion.pop(group,None);continue
            oa,nb=self.controls[old].box,self.controls[new].box
            t=1-(1-phase)**3
            # The indicator stretches toward its destination, then settles: it travels, the roof stays put.
            lead=1-(1-min(1,phase*1.45))**3
            x0,y0,X0,Y0=oa;x1,y1,X1,Y1=nb
            if x1>=x0 or y1>=y0:
                box=(x0+(x1-x0)*t,y0+(y1-y0)*t,X0+(X1-X0)*lead,Y0+(Y1-Y0)*lead)
            else:
                box=(x0+(x1-x0)*lead,y0+(y1-y0)*lead,X0+(X1-X0)*t,Y0+(Y1-Y0)*t)
            x,y,X,Y=box
            self._pill((x,y,X,Y),12,fill=SELECT,outline="")
            c.create_line(x+12,y+2,X-12,y+2,fill="#ffffff",tags="chrome")
            traveling[new]=True
        if self.brand_box:
            x,y,X,Y=self.brand_box
            if self.mark_photo:c.create_image((x+X)/2,(y+Y)/2,image=self.mark_photo,tags="chrome")
            else:_logo(c,(x+X)/2,(y+Y)/2,28)
        for key,part in self.controls.items():
            x,y,X,Y=part.box;s=self.hover_strength.get(key,0) if part.enabled else 0
            if key not in traveling and (part.active or s>.01):
                fill=_blend(SELECT,"#ffffff",s*.5) if part.active else _blend(PANEL,HOVER,s)
                self._pill((x,y,X,Y),12,fill=fill,outline="")
                if part.active:c.create_line(x+12,y+2,X-12,y+2,fill="#ffffff",tags="chrome")
                elif s>.03:
                    lx=x+10+min(10,(X-x)*.1)*s
                    c.create_line(lx,y+2,lx+(X-x)*.42,y+2,fill=_blend(fill,"#ffffff",s*.55),tags="chrome")
            color=ON_SELECT if part.active and key not in traveling or key in traveling else TEXT if part.enabled else MUTED
            cy=(y+Y)/2
            if key=="jump":
                self._text(x+10,cy-7,self.item["name"],14,TEXT,anchor="w",bold=True)
                self._text(x+10,cy+9,f"{self.indices[self.item['item_id']]+1} / {len(self.items)}  ·  {self.item['split']}",12,SOFT,anchor="w")
            elif part.icon and part.text:
                _icon(c,part.icon,x+19,cy,18,color)
                self._text(x+33,cy,part.text,14,color,anchor="w",bold=part.active)
            elif part.icon:_icon(c,part.icon,(x+X)/2,cy,19,color)
            else:self._text((x+X)/2,cy,part.text,14,color,bold=part.active or key=="fit")
            if key==self.focus_key:
                self._pill((x-3,y-3,X+3,Y+3),15,fill="",outline=FOCUS,width=2)
        if self.readout_box:
            x,y,X,Y=self.readout_box
            if self.readout:
                self._text(x+14,(y+Y)/2,"x",12,SOFT,anchor="w")
                self._text(x+26,(y+Y)/2,f"{self.readout[0]}",14,TEXT,anchor="w")
                self._text(x+70,(y+Y)/2,"y",12,SOFT,anchor="w")
                self._text(x+82,(y+Y)/2,f"{self.readout[1]}",14,TEXT,anchor="w")
            else:self._text((x+X)/2,(y+Y)/2,self.L("Native pixel"),12,MUTED)
        if self.show_keys:self._shortcut_sheet()
        self._tool_flash(now)
        self._hint()
        c.tag_raise("chrome")

    def _shortcut_sheet(self):
        x,y,X,Y=self.keys_box;c=self.canvas
        self._text(x+28,y+32,self.L("Keyboard shortcuts"),17,TEXT,anchor="w",bold=True)
        self._text(X-28,y+32,self.L("Esc to close"),12,MUTED,anchor="e")
        rows=(len(SHORTCUTS)+1)//2
        for i,(label,key) in enumerate(SHORTCUTS):
            col,row=divmod(i,rows);cx=x+28+col*(X-x)//2;cy=y+72+row*30
            self._text(cx,cy,self.L(label),14,SOFT,anchor="w")
            t=self._text(cx+(X-x)//2-56,cy,key,13,TEXT,anchor="e")
            a,b,A,B=c.bbox(t);k=self._pill((a-7,b-2,A+7,B+2),7,fill="#2a3138",outline="#48525b");c.tag_lower(k,t)

    def _tool_flash(self,now):
        if not self.tool_flash:return
        key,at=self.tool_flash
        age=now-at
        if age>1.3 or key not in self.controls or self.tool!=key:self.tool_flash=None;return
        names={"select":"Select","polygon":"Polygon","straight":"Line","curve":"Curve","lasso":"Magnetic lasso","auto":"Trace mask"}
        x,y,X,Y=self.controls[key].box
        slide=0 if self.reduced_motion else 8*(1-min(1,age/.18))**3
        t=self._text(X+20-slide,(y+Y)/2,self.L(names[key]),14,TEXT,anchor="w",bold=True)
        a,b,A,B=self.canvas.bbox(t)
        k=self._pill((a-10,b-5,A+10,B+5),11,fill=PANEL,outline="#4a545d");self.canvas.tag_lower(k,t)

    def _hint(self):
        w,h=self._size()
        if self.toast:msg=self.toast
        elif self.tool=="auto":
            if self.auto_loading:msg=self.L("Tracing original mask…")
            elif not self.proposals:msg=self.L("No roof contours in this mask")
            elif not any(s=="available" for s in self.proposal_status.values()):msg=self.L("Suggestions adopted or covered by manual labels")
            elif self.proposal_id and self.proposal_edge is not None:
                roof=next(s for s in self.proposals if s["id"]==self.proposal_id)
                ri,i=self.proposal_edge
                ring=([roof]+roof.get("holes",[]))[ri]
                curve=ring["edges"][i]["line_type"]=="curve"
                msg=self.L("Curve  ·  Start / End  ·  ◇ Relay") if curve else self.L("Line  ·  Start / End")
                if ri>0:msg+=self.L("  ·  Inner ring kept open")
                if roof.get("pixel_edge_fallback") or ring.get("pixel_edge_fallback"):
                    msg+=self.L("  ·  Pixel contour, review")
            else:msg=self.L("Select a roof or edge  ·  Line / Curve")
        elif self.tool=="lasso" and self.edge_target:msg=self.L("Fixed ends  ·  Add anchors  ·  Enter / right-click to replace edge")
        elif self.tool=="lasso":msg=self.L("Anchor the edge  ·  Backspace to undo  ·  Enter or right-click to close")
        elif self.phase_enabled and self.layer!="mask" and self.view_future:msg=self.L("Computing phase contrast…")
        elif self.edge_target:msg=self.L("Add relay points  ·  Esc / right-click to finish")
        elif self.tool=="curve":msg=self.L("Start → relay points → end  ·  Esc / right-click to finish")
        elif self.tool=="polygon":msg=self.L("Place vertices  ·  Click start or Enter to close")
        elif self.tool=="straight":msg=self.L("Click start and end")
        elif self.edge is not None:msg=self.L("Edge selected  ·  Line / Curve / Lasso")
        else:msg=""
        if msg:
            y=h-12-46-22 if self.tool=="auto" else h-12-21
            tmp=self.canvas.create_text(w/2,y,text=msg,font=(FONT,-14),fill=TEXT,tags="chrome")
            x,y,X,Y=self.canvas.bbox(tmp)
            slab=_round(self.canvas,(x-14,y-7,X+14,Y+7),13,fill=PANEL,outline="#4a545d",tags="chrome")
            self.canvas.tag_lower(slab,tmp)
        if self.tip_key and self.tip_key in self.controls and self.tip_key==self.hover and not self.toast:
            hints={"jump":"Browse tiles · Ctrl O","fit":"Fit image · F","prev":"Previous tile · ←","next":"Next tile · →",
                   "export":"Export JSON · Ctrl E","undo":"Undo · Ctrl Z","redo":"Redo · Ctrl Y",
                   "delete":"Delete selection","cancel":"Discard current drawing",
                   "phase":"Phase contrast · H","lasso":"Magnetic lasso · G","image":"Image · M","mask":"Mask · M",
                   "overlay":"Image and mask overlay · Tab","auto":"Trace original mask · A","select":"Select · V",
                   "polygon":"Polygon · P","straight":"Line · L","curve":"Curve · C","keys":"Keyboard shortcuts · ?",
                   "lang":"Language · F6","minus":"Zoom out","plus":"Zoom in","dismiss":"Hide suggestions"}
            if self.tip_key in hints:
                x,y,X,Y=self.controls[self.tip_key].box
                if x<80:xx,yy,anchor=X+18,(y+Y)/2,"w"
                else:xx,yy,anchor=max(95,min(w-95,(x+X)/2)),(Y+22 if y<h/2 else y-20),"center"
                idx=self.canvas.create_text(xx,yy,text=self.L(hints[self.tip_key]),font=(FONT,-13),fill=TEXT,anchor=anchor,tags="chrome")
                x,y,X,Y=self.canvas.bbox(idx)
                bg=_round(self.canvas,(x-9,y-5,X+9,Y+5),9,fill=PANEL,outline="#4a545d",tags="chrome")
                self.canvas.tag_lower(bg,idx)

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
            self.tip_job=self.canvas.after(580,show)
        if self.reduced_motion:
            self.hover_strength={key:1} if key else {};self.chrome()
        else:self._start_animation()

    def _start_animation(self):
        if not self.anim_job:
            self._last_anim=time.monotonic()
            self.animate()

    def _transition(self,group,old,new):
        if not self.reduced_motion and old!=new and old in self.controls and new in self.controls:
            self.selection_motion[group]=(old,new,time.monotonic())
            self._start_animation()

    def animate(self):
        self.anim_job=None
        if self.closed:return
        now=time.monotonic();step=max(.04,min(1,(now-self._last_anim)/self.duration))
        self._last_anim=now;more=False
        for key in set(self.hover_strength)|({self.hover} if self.hover else set()):
            val=self.hover_strength.get(key,0)
            v=min(1,val+step) if key==self.hover else max(0,val-step)
            if v>0:self.hover_strength[key]=v
            else:self.hover_strength.pop(key,None)
            more|=(0<v<1)
        self.chrome()
        sliding=self.tool_flash and time.monotonic()-self.tool_flash[1]<.2
        if more or self.selection_motion or sliding:self.anim_job=self.canvas.after(16,self.animate)

    def _draw_line(self,pts,color,width=2,**kwargs):
        if len(pts)<2:return
        flat=[v for p in pts for v in self.screen_point(*p)]
        self.canvas.create_line(*flat,fill=color,width=width,capstyle="round",joinstyle="round",tags="geometry",**kwargs)

    def _node(self,p,color,r=4,relay=False):
        x,y=self.screen_point(*p)
        if relay:
            self.canvas.create_polygon(x,y-r,x+r,y,x,y+r,x-r,y,fill=DARK,outline=color,width=2,tags="geometry")
        else:self.canvas.create_oval(x-r,y-r,x+r,y+r,fill=DARK,outline=color,width=2,tags="geometry")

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
        c=self.canvas;c.delete("geometry")
        for shape in self.drawn_shapes():
            sel=shape["id"]==self.selected
            for ri,ring in enumerate((shape,*shape.get("holes",[]))):
                for i,edge in enumerate(ring["edges"]):
                    pts=edge_points(ring,i)
                    col=AMBER if edge["line_type"]=="curve" else JADE
                    self._draw_line(pts,"#102b23",4 if sel else 3)
                    self._draw_line(pts,col,3.2 if sel and ri==(0 if self.hole is None else self.hole+1) and i==self.edge else 2)
                    if sel:
                        for p in edge["relays"]:self._node(p,AMBER,4,True)
                if sel:
                    for p in ring["vertices"]:self._node(p,MINT,4)
        if self.tool=="auto" and self.proposals:
            self.draw_proposals()
        pts=list(self.points)
        if self.tool=="lasso":
            for path in self.lasso_paths:self._draw_line(path,JADE,2.6)
            if self.edge_target and self.lasso_tail:
                self._draw_line(self.lasso_tail,MINT,2.5,dash=(5,3))
                self._node(self.lasso_tail[-1],PINK,5)
            if self.lasso_preview:self._draw_line(self.lasso_preview,ICE,2.4)
            for p in pts:self._node(p,MINT,5)
            if self.lasso_preview:self._node(self.lasso_preview[-1],ICE,4)
        elif self.edge_target:
            ring,i=self.target_ring()
            if ring:
                start=ring["vertices"][i];end=ring["vertices"][(i+1)%len(ring["vertices"])]
                internal=pts+[self.cursor_pt] if self.cursor_pt else pts
                pts=[start]+internal+[end]
                self._draw_line(curve_points(pts) if len(pts)>2 else pts,AMBER,3)
                for p in self.points:self._node(p,AMBER,5,True)
        elif pts:
            track=pts+[self.cursor_pt] if self.cursor_pt else pts
            if self.tool=="curve" and len(track)>=3:track=curve_points(track)
            self._draw_line(track,AMBER if self.tool=="curve" else MINT,2.5)
            if self.tool=="polygon" and len(pts)>1 and self.cursor_pt:
                self._draw_line([self.cursor_pt,pts[0]],MINT,1,dash=(4,5))
            for i,p in enumerate(pts):
                self._node(p,AMBER if self.tool=="curve" else MINT,5 if i==0 else 4,self.tool=="curve" and 0<i<len(pts)-1)
        c.tag_raise("slab");c.tag_raise("chrome")

    def draw_proposals(self):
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
                        self._draw_line(pts,DARK,7);self._draw_line(pts,color,3.5)
                    else:
                        self._draw_line(pts,"#1d3438",3)
                        self._draw_line(pts,color,1.75,dash=(6,3))
                    if sel:
                        for relay in edge["relays"]:self._node(relay,AMBER,5 if self.proposal_edge==(ri,i) else 3.5,True)
                for node in ring["vertices"]:self._node(node,ICE,3.6 if sel else 2.3)
            if sel and self.proposal_edge is not None:
                ri,i=self.proposal_edge
                ring=([shape]+shape.get("holes",[]))[ri]
                for role,node,color in ((self.L("S"),ring["vertices"][i],MINT),
                        (self.L("E"),ring["vertices"][(i+1)%len(ring["vertices"])],PINK)):
                    x,y=self.screen_point(*node);self._node(node,color,4)
                    self.canvas.create_oval(x-10,y-24,x+10,y-4,fill=DARK,outline=color,tags="geometry")
                    self._text(x,y-14,role,15,color,"geometry",bold=True)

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
        self.toast="";self.queue_base()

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
        self.cancel_preview();self.points.append(end);self.update_lasso_tail();self.cursor_pt=None;self.toast="";self.queue_base()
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

    def press(self,event):
        self.canvas.focus_set()
        if self.focus_key:self.focus_key=None;self.chrome()
        key=self.hover_key(event.x,event.y)
        if key:
            if self.controls[key].enabled:self.invoke(key)
            return "break"
        if self.space:return self.middle(event)
        if any("chrome" in self.canvas.gettags(obj) for obj in self.canvas.find_overlapping(event.x,event.y,event.x,event.y)):
            return "break"
        # Pill padding is part of the control surface and must not place hidden points.
        if any(x<=event.x<=X and y<=event.y<=Y for (x,y,X,Y),r in self.panels):return "break"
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
        if self.tool=="straight" and len(self.points)==2:return self.finish()
        self.queue_base();return "break"

    def motion(self,event):
        key=self.hover_key(event.x,event.y);self._hover(key)
        over=None if key or any(x<=event.x<=X and y<=event.y<=Y for (x,y,X,Y),r in self.panels) else self.native_point(event.x,event.y)
        readout=None if over is None else (min(self.raw.width-1,int(over[0])),min(self.raw.height-1,int(over[1])))
        if readout!=self.readout:
            self.readout=readout
            if self.readout_box and not (self.points or self.edge_target):self.chrome()
        self.canvas.configure(cursor="hand2" if key else "fleur" if self.space else "arrow" if self.tool=="select" else "crosshair")
        if self.points or self.edge_target:
            self.cursor_pt=None if key else self.native_point(event.x,event.y)
            if self.tool=="lasso":
                if self.cursor_pt is not None:self.schedule_preview()
                else:self.cancel_preview();self.geometry()
                return
            self.geometry()

    def leave(self,event=None):
        self._hover(None);self.cursor_pt=None
        if self.tool=="lasso":self.cancel_preview()
        self.geometry()

    def middle(self,event):
        self.pan=(event.x,event.y,self.center);self.canvas.configure(cursor="fleur");return "break"

    def space_down(self,event=None):self.space=True;self.canvas.configure(cursor="fleur");return "break"
    def space_up(self,event=None):self.space=False;self.canvas.configure(cursor="arrow");return "break"

    def drag_motion(self,event):
        if self.pan:
            if self.zoom_anim:self._stop_zoom()
            x,y,center=self.pan;self.fit_mode=False
            self.center=(center[0]-(event.x-x)/self.scale,center[1]-(event.y-y)/self.scale)
            self.queue_base()
        elif self.drag and math.dist(self.drag["start"],(event.x,event.y))>2:
            self.drag["point"]=self.native_point(event.x,event.y,True);self.geometry()
        return "break"

    def release(self,event):
        if self.drag and self.drag["point"]:
            drag=self.drag
            try:
                if drag["kind"]=="vertex":self.editor.move_vertex(drag["id"],drag["index"],drag["point"],hole_index=drag["hole"])
                else:self.editor.move_relay(drag["id"],drag["edge"],drag["index"],drag["point"],hole_index=drag["hole"])
            except (ValueError,RuntimeError,OSError,sqlite3.Error) as exc:self.error(exc)
        self.drag=None;self.pan=None;self.queue_base();return "break"

    def zoom(self,factor,x=None,y=None):
        """Zoom about a screen point. Buttons and keys ease over 260 ms, the wheel over 140 ms;
        a new step continues from the destination of a step that is still moving."""
        wheel=x is not None
        if x is None:x,y=self._anchor()
        base_scale,base_center=(self.zoom_anim[2],self.zoom_anim[3]) if self.zoom_anim else (self.scale,self.center)
        ax,ay=self._anchor();scale=max(.16,min(18.,base_scale*factor))
        center=(base_center[0]+(x-ax)*(1/base_scale-1/scale),base_center[1]+(y-ay)*(1/base_scale-1/scale))
        return self.animate_view(scale,center,duration=.14 if wheel else .26)

    def _stop_zoom(self):
        if self.zoom_job:self.canvas.after_cancel(self.zoom_job);self.zoom_job=None
        self.zoom_anim=None

    def animate_view(self,scale,center,fit=False,duration=.26):
        """Ease the view to a new scale and centre. Panning stays direct; reduced motion jumps."""
        self._stop_zoom()
        if self.reduced_motion or (abs(scale-self.scale)<1e-6 and center==self.center):
            self.scale,self.center,self.fit_mode=scale,center,fit;self.queue_base();return "break"
        self.zoom_anim=(self.scale,self.center,scale,center,time.monotonic(),fit,duration);self.fit_mode=False
        self._zoom_tick();return "break"

    def _zoom_tick(self):
        self.zoom_job=None
        if self.closed or not self.zoom_anim:return
        s0,c0,s1,c1,t0,fit,duration=self.zoom_anim
        p=min(1,(time.monotonic()-t0)/duration);e=1-(1-p)**3
        self.scale=s0*(s1/s0)**e
        self.center=(c0[0]+(c1[0]-c0[0])*e,c0[1]+(c1[1]-c0[1])*e)
        if p>=1:self.zoom_anim=None;self.fit_mode=fit
        if self.redraw_job:self.canvas.after_cancel(self.redraw_job);self.redraw_job=None
        self.redraw_base()
        if self.zoom_anim:self.zoom_job=self.canvas.after(12,self._zoom_tick)

    def escape(self):
        if self.show_keys:self.show_keys=False;self.queue_base();return "break"
        if self.focus_key and not (self.points or self.edge_target):self.focus_key=None;self.chrome();return "break"
        return self.finish()

    def enter(self):
        if self.focus_key in self.controls and not (self.points or self.edge_target):
            if self.controls[self.focus_key].enabled:self.invoke(self.focus_key)
            return "break"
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
        old_tool=self.tool
        self._clear_draft();self.edge=None;self.tool="select"
        self._transition("tool",old_tool,"select")
        self.notice(self.L("Saved"),1200);self.queue_base();return "break"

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
            if key!=self.tool:self.notice(self.L("Finish or click × to discard"))
            return
        if key in ("straight","curve","lasso") and self.tool=="select" and self.selected and self.edge is not None:
            shape=self.shape(self.selected)
            if shape and shape["kind"]=="polygon":
                if key=="straight":
                    self.editor.set_edge(self.selected,self.edge,"straight",hole_index=self.hole)
                    self.notice(self.L("Straight edge saved"))
                else:
                    self.edge_target=(self.selected,self.edge,self.hole);self.tool=key;self.toast=""
                    if key=="lasso":
                        self.start_lasso()
                        ring,i=self.target_ring()
                        self.points=[tuple(ring["vertices"][i])]
                        self.update_lasso_tail()
                return
        self.tool=key;self.selected=None;self.edge=None;self.cursor_pt=None
        self.toast=""
        if key=="auto":self.begin_auto()

    def can_leave(self):
        if self.points or self.edge_target:
            self.notice(self.L("Finish or click × to discard"))
            return False
        return True

    def invoke(self,key):
        old_tool,old_layer=self.tool,self.layer
        try:
            if key in ("select","polygon","straight","curve","lasso","auto"):self.change_tool(key)
            elif key in ("image","mask","overlay","toggle_layer","cycle_layer"):
                if key=="toggle_layer":self.layer="image" if self.layer=="mask" else "mask"
                elif key=="cycle_layer":
                    layers=("image","mask","overlay");self.layer=layers[(layers.index(self.layer)+1)%3]
                else:self.layer=key
            elif key=="phase" and self.layer!="mask":
                self.phase_enabled=not self.phase_enabled;self.toast=""
            elif key=="dismiss" and self.tool=="auto":
                self.change_tool("select")
            elif key in ("adopt","adopt_all") and self.tool=="auto" and self.proposals:
                if key=="adopt" and self.proposal_id is None:return "break"
                selected=[self.proposal_id] if key=="adopt" else None
                added=self.editor.accept_proposals(self.proposals,selected_ids=selected)
                self.update_proposals()
                if added:self.notice(self.L("Adopted {count} · Undo available").format(count=len(added)))
                else:self.notice(self.L("Selected roof already labeled"))
            elif key in ("prev","next"):
                if not self.can_leave():return "break"
                idx=self.indices[self.item["item_id"]]+(-1 if key=="prev" else 1)
                if 0<=idx<len(self.items):self.load_item(self.items[idx]["item_id"])
            elif key in ("open","jump"):
                if self.can_leave():self.browse()
            elif key=="undo":
                if self.points:self.backspace()
                elif self.edge_target:return self.cancel()
                elif self.editor.can_undo:self.editor.undo();self.selected=None;self.edge=None;self._clear_draft()
            elif key=="redo" and not self.points and self.editor.can_redo:
                self.editor.redo();self.selected=None;self.edge=None;self._clear_draft()
            elif key=="delete" and self.selected:
                self.editor.delete(self.selected);self.selected=None;self.edge=None
            elif key=="cancel":return self.cancel()
            elif key=="fit":
                self._stop_zoom();x,y,X,Y=self._stage()
                return self.animate_view(max(.05,min((X-x)/self.raw.width,(Y-y)/self.raw.height)),
                                         (self.raw.width/2,self.raw.height/2),fit=True)
            elif key=="keys":self.show_keys=not self.show_keys
            elif key in ("plus","minus"):return self.zoom(1.25 if key=="plus" else .8)
            elif key=="lang":self.en=not self.en;self.win.title(self.L("Roof Review Studio"))
            elif key=="export" and self.can_leave():self.export()
            elif key=="saved":self.notice(self.L("Completed labels are saved"))
        except (ValueError,RuntimeError,OSError,sqlite3.Error) as exc:self.error(exc)
        self._transition("tool",old_tool,self.tool);self._transition("layer",old_layer,self.layer)
        if self.tool!=old_tool:self._flash_tool()
        self.queue_base();return "break"

    def _flash_tool(self):
        self.tool_flash=(self.tool,time.monotonic())
        if not self.reduced_motion:self._start_animation()
        self.canvas.after(1350,lambda:None if self.closed else self.chrome())

    def error(self,exc):
        msg=str(exc).splitlines()[0] or self.L("Could not save")
        if "Image changed in another window" in msg:
            self.editor.reload()
            self.selected=None;self.edge=None
            if self.edge_target:self._clear_draft();self.tool="select"
            msg=self.L("Other window's changes loaded · review and retry")
        else:
            msg=self.L(msg)
        self.notice(msg,3500)

    def notice(self,text,millis=2100):
        self.toast=text;self.tip_key=None
        if self.toast_job:self.canvas.after_cancel(self.toast_job)
        def done():self.toast="";self.toast_job=None;self.chrome()
        self.toast_job=self.canvas.after(millis,done);self.chrome()

    def browse(self):
        if self.dialog and self.dialog.winfo_exists():self.dialog.lift();return
        L=self.L;dlg=tk.Toplevel(self.win);self.dialog=dlg;dlg.transient(self.win)
        dlg.configure(bg=DARK);dlg.title(L("Browse tiles"))
        dlg.geometry(f"440x520+{self.win.winfo_rootx()+38}+{self.win.winfo_rooty()+62}")
        dlg.minsize(365,380)
        tk.Label(dlg,text=L("Browse tiles"),anchor="w",foreground=TEXT,background=DARK,font=(FONT,-22,"bold")).pack(fill="x",padx=20,pady=(18,10))
        query=tk.StringVar();group=tk.StringVar(value="all")
        entry=tk.Entry(dlg,textvariable=query,background="#293b36",foreground=TEXT,insertbackground=MINT,font=(FONT,-18),relief="flat",highlightthickness=1,highlightbackground="#5b7468")
        entry.pack(fill="x",padx=20,ipady=6)
        bar=tk.Frame(dlg,bg=DARK);bar.pack(fill="x",padx=20,pady=10)
        for value,label in (("all","All"),("train","Train"),("val","Val"),("test","Test")):
            tk.Radiobutton(bar,text=L(label),value=value,variable=group,indicatoron=False,background=PANEL,foreground=TEXT,selectcolor="#416453",activebackground="#446756",activeforeground=TEXT,relief="flat",borderwidth=0,font=(FONT,-15),padx=9,pady=4).pack(side="left",padx=(0,4))
        frame=tk.Frame(dlg,bg=DARK);frame.pack(fill="both",expand=True,padx=20,pady=(0,10))
        box=tk.Listbox(frame,background="#172422",foreground=TEXT,selectbackground="#a1dabd",selectforeground=ON_MINT,highlightthickness=0,borderwidth=0,font=(FONT,-17),activestyle="none",exportselection=False)
        scroll=tk.Scrollbar(frame,command=box.yview);box.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y");box.pack(side="left",fill="both",expand=True)
        arr=[]
        def refresh(*_):
            nonlocal arr
            term=query.get().strip().lower();split=group.get()
            arr=[r for r in self.items if (split=="all" or r["split"]==split) and (not term or term in r["name"].lower() or term in r["item_id"].lower())]
            box.delete(0,"end")
            if arr:box.insert("end",*(f"  {r['name']}     ·     {r['split']}" for r in arr));box.selection_set(0)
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
        tk.Button(dlg,text=L("Open"),command=accept,background=MINT,foreground=ON_MINT,activebackground="#dcffe8",activeforeground=ON_MINT,borderwidth=0,font=(FONT,-16,"bold"),pady=6).pack(fill="x",padx=20,pady=(0,15))
        query.trace_add("write",refresh);group.trace_add("write",refresh)
        dlg.bind("<Escape>",lambda e:close());dlg.bind("<Return>",accept)
        box.bind("<Double-Button-1>",accept);dlg.protocol("WM_DELETE_WINDOW",close)
        refresh();dlg.grab_set();entry.focus_set()

    def export(self):
        target=filedialog.asksaveasfilename(parent=self.win,title=self.L("Export manual labels"),initialdir=str(self.project),
               initialfile="roof-review-labels.json",defaultextension=".json",filetypes=[("JSON","*.json")])
        if target:
            self.store.export(target, dataset=self.source.status()["dataset"]);self.notice(self.L("Labels exported"))

    def close(self):
        if self.points or self.edge_target:
            if not messagebox.askyesno(self.L("Close workspace"),self.L("Discard the unfinished drawing and close?"),parent=self.win):return
        self.closed=True
        self.cancel_preview()
        if self.assist_poll:
            self.canvas.after_cancel(self.assist_poll);self.assist_poll=None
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
