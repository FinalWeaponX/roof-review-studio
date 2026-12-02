"""Visual system for the Roof Review Studio desktop client.

Everything the chrome draws comes from here: display scale, typefaces, colour,
antialiased sprites (pills, rings, icons) and the liquid-glass material. Tk canvas
shapes are aliased on Windows and X11, so every rounded or curved control surface is
rendered by Pillow with supersampling and handed to Tk as an RGBA photo.
"""
import math
import os

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

# ---- colour -------------------------------------------------------------------
# Graphite matte, high-contrast text and the geometry colours, whose meaning is fixed:
# jade = straight edge, amber = curve, ice = proposal, pink = end point.
MATTE = "#090b0e"
TEXT = "#f4f6f8"
TEXT_2 = "#b6bfc7"
TEXT_3 = "#7c868f"
ON_LIGHT = "#0b0e11"
FOCUS = "#6fc3ff"
JADE = "#5ff0b4"
AMBER = "#ffc378"
ICE = "#93ddff"
PINK = "#ff9cb9"
VIOLET = "#c4b2ff"
HALO = "#07110e"
# Each tool wears the colour of the geometry it makes.
TOOL_COLORS = {"select": TEXT, "polygon": JADE, "straight": JADE, "curve": AMBER,
               "lasso": VIOLET, "auto": ICE}


def rgb(color):
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))


def rgba(color, alpha=1.0):
    return rgb(color) + (round(255 * max(0.0, min(1.0, alpha))),)


def blend(a, b, t):
    t = max(0.0, min(1.0, t))
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(rgb(a), rgb(b)))


# ---- display scale and type -----------------------------------------------------

def enable_dpi_awareness():
    """Ask Windows for real pixels so text is not bitmap-stretched at 125 % or 150 %."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        try:
            return ctypes.windll.shcore.SetProcessDpiAwareness(1) == 0
        except (AttributeError, OSError):
            return bool(ctypes.windll.user32.SetProcessDPIAware())
    except (AttributeError, OSError):
        return False


def ui_scale(window):
    """Chrome scale: the Windows display scale, or ROOF_REVIEW_UI_SCALE for previews."""
    override = os.environ.get("ROOF_REVIEW_UI_SCALE")
    if override:
        try:
            return max(.75, min(3.0, float(override)))
        except ValueError:
            pass
    if os.name == "nt":
        try:
            return max(1.0, min(3.0, round(window.winfo_fpixels("1i") / 96 * 4) / 4))
        except Exception:  # noqa: BLE001 - a missing DPI query falls back to 100 %
            return 1.0
    return 1.0


TYPE_CANDIDATES = {
    # role: ((family, weight), ...) in order of preference
    "text": (("Segoe UI Variable Text", "normal"), ("Segoe UI", "normal"), ("Inter", "normal"),
             ("Cantarell", "normal"), ("DejaVu Sans", "normal")),
    "medium": (("Segoe UI Variable Text Semibold", "normal"), ("Segoe UI Semibold", "normal"),
               ("Inter Medium", "normal"), ("Cantarell", "bold"), ("DejaVu Sans", "bold")),
    "strong": (("Segoe UI Variable Text Semibold", "normal"), ("Segoe UI Semibold", "normal"),
               ("Inter SemiBold", "normal"), ("Cantarell", "bold"), ("DejaVu Sans", "bold")),
    # GDI truncates family names to 31 characters, so Windows lists the display cut as "...Semib".
    "display": (("Segoe UI Variable Display Semibold", "normal"), ("Segoe UI Variable Display Semib", "normal"),
                ("Segoe UI Semibold", "normal"),
                ("Inter Display SemiBold", "normal"), ("Cantarell", "bold"), ("DejaVu Sans", "bold")),
}


def pick_type(window):
    """Choose one family per role from what the system actually has."""
    import tkinter.font as tkfont
    try:
        families = set(tkfont.families(window))
    except Exception:  # noqa: BLE001
        families = set()
    # fontconfig answers to style names ("Inter SemiBold") that families() does not list.
    linux_named = {"Inter Medium", "Inter SemiBold", "Inter Display SemiBold"} if "Inter" in families else set()
    chosen = {}
    for role, options in TYPE_CANDIDATES.items():
        for family, weight in options:
            if family in families or family in linux_named:
                chosen[role] = (family, weight)
                break
        else:
            chosen[role] = ("TkDefaultFont", "bold" if role != "text" else "normal")
    return chosen


class Type:
    """Font tuples at the current scale. Sizes are CSS pixels at 100 %."""

    def __init__(self, window, scale):
        import tkinter.font as tkfont
        self.window, self.scale, self.roles = window, scale, pick_type(window)
        self._fonts = {}
        self._tk = tkfont

    def __call__(self, size, role="text"):
        family, weight = self.roles[role]
        return (family, -max(8, round(size * self.scale)), weight)

    def measure(self, text, size, role="text"):
        key = (size, role)
        if key not in self._fonts:
            self._fonts[key] = self._tk.Font(self.window, font=self(size, role))
        return self._fonts[key].measure(text)

    def describe(self):
        return {role: family for role, (family, _) in self.roles.items()}


# ---- sprites -------------------------------------------------------------------
SS = 4  # supersampling factor for sprites


def _shape(size, draw):
    w, h = size
    img = Image.new("RGBA", (max(1, round(w * SS)), max(1, round(h * SS))), (0, 0, 0, 0))
    draw(ImageDraw.Draw(img), SS)
    return img.resize((max(1, round(w)), max(1, round(h))), Image.Resampling.LANCZOS)


def pill(w, h, r, fill, top=None, outline=None, outline_width=1.0, highlight=0.0, shade=0.0):
    """A rounded rectangle with an optional vertical gradient, rim and inner top highlight."""
    w, h = max(2, w), max(2, h)
    r = min(r, w / 2, h / 2)
    W, H = max(1, round(w * SS)), max(1, round(h * SS))
    mask = Image.new("L", (W, H))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), r * SS, fill=255)
    if top is None:
        body = Image.new("RGBA", (W, H), fill)
    else:
        grad = Image.new("RGBA", (1, 2))
        grad.putdata([top, fill])
        body = grad.resize((W, H), Image.Resampling.BILINEAR)
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    out.paste(body, (0, 0), ImageChops.multiply(mask, body.getchannel("A")))
    d = ImageDraw.Draw(out, "RGBA")
    if highlight:
        # A thin inner specular line along the top, fading towards the sides.
        hl = Image.new("L", (W, H))
        ImageDraw.Draw(hl).rounded_rectangle((SS, SS, W - 1 - SS, H - 1 - SS), (r - 1) * SS,
                                             outline=255, width=max(1, round(SS * 1.0)))
        fade = Image.linear_gradient("L").resize((W, H)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        fade = fade.point(lambda v: 255 if v > 200 else round(v * v / 200 / 200 * 255 * .5))
        hl = ImageChops.multiply(hl, fade).point(lambda v: round(v * highlight))
        out = _over(out, (255, 255, 255), hl)
    if shade:
        sh = Image.new("L", (W, H))
        ImageDraw.Draw(sh).rounded_rectangle((SS, SS, W - 1 - SS, H - 1 - SS), (r - 1) * SS,
                                             outline=255, width=max(1, round(SS * 1.0)))
        fade = Image.linear_gradient("L").resize((W, H)).point(lambda v: round(max(0, v - 160) / 95 * 255))
        out = _over(out, (0, 0, 0), ImageChops.multiply(sh, fade).point(lambda v: round(v * shade)))
    if outline:
        d.rounded_rectangle((0, 0, W - 1, H - 1), r * SS, outline=outline, width=max(1, round(outline_width * SS)))
    return out.resize((max(1, round(w)), max(1, round(h))), Image.Resampling.LANCZOS)


def _over(img, color, alpha):
    """Paint `color` over an RGBA image through an L mask, keeping the image's alpha."""
    a = img.getchannel("A")
    painted = Image.composite(Image.new("RGB", img.size, color), img.convert("RGB"), alpha)
    painted.putalpha(a)
    return painted


def flag(cell_w, cell_h, r, tab_w, tab_h, fill, top=None):
    """The active-tool flag: a rounded tool cell with a tab that breaks out of the rail."""
    w, h = cell_w + tab_w, cell_h
    W, H = round(w * SS), round(h * SS)
    mask = Image.new("L", (W, H))
    d = ImageDraw.Draw(mask)
    d.rounded_rectangle((0, 0, round(cell_w * SS) - 1, H - 1), r * SS, fill=255)
    if tab_w > 1:
        ty = (cell_h - tab_h) / 2
        d.rounded_rectangle((round(cell_w * .5 * SS), round(ty * SS), W - 1, round((ty + tab_h) * SS) - 1),
                            tab_h / 2 * SS, fill=255)
        # A small concave fillet where the tab leaves the cell.
        f = 5 * SS
        for sign in (-1, 1):
            y0 = ty * SS if sign < 0 else (ty + tab_h) * SS
            cx = cell_w * SS
            box = (cx, y0 - f if sign < 0 else y0, cx + f, y0 if sign < 0 else y0 + f)
            d.rectangle(box, fill=255)
            cy = y0 - f if sign < 0 else y0 + f
            d.ellipse((cx, cy - f, cx + 2 * f, cy + f), fill=0)
        d.rounded_rectangle((0, 0, round(cell_w * SS) - 1, H - 1), r * SS, fill=255)
    if top is None:
        body = Image.new("RGBA", (W, H), fill)
    else:
        grad = Image.new("RGBA", (1, 2))
        grad.putdata([top, fill])
        body = grad.resize((W, H), Image.Resampling.BILINEAR)
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    out.paste(body, (0, 0), mask)
    return out.resize((max(1, round(w)), max(1, round(h))), Image.Resampling.LANCZOS)


def ring(radius, width, color, fill=None):
    size = 2 * radius + width + 4
    def draw(d, k):
        c = size * k / 2
        r = radius * k
        if fill:
            d.ellipse((c - r, c - r, c + r, c + r), fill=fill)
        d.ellipse((c - r, c - r, c + r, c + r), outline=color, width=max(1, round(width * k)))
    return _shape((size, size), draw)


def disc(radius, color, inner=None, inner_radius=0):
    size = 2 * radius + 4
    def draw(d, k):
        c = size * k / 2
        d.ellipse((c - radius * k, c - radius * k, c + radius * k, c + radius * k), fill=color)
        if inner:
            r = inner_radius * k
            d.ellipse((c - r, c - r, c + r, c + r), fill=inner)
    return _shape((size, size), draw)


def diamond(radius, color, fill, width=2.0):
    size = 2 * radius + width + 4
    def draw(d, k):
        c = size * k / 2
        r = radius * k
        pts = [(c, c - r), (c + r, c), (c, c + r), (c - r, c)]
        d.polygon(pts, fill=fill)
        d.line(pts + [pts[0], pts[1]], fill=color, width=max(1, round(width * k)), joint="curve")
    return _shape((size, size), draw)


def glow(radius, color, strength=1.0):
    """A soft light used for the leading point of a sweep."""
    size = round(radius * 4)
    img = Image.new("L", (size, size))
    ImageDraw.Draw(img).ellipse((size / 2 - radius, size / 2 - radius, size / 2 + radius, size / 2 + radius), fill=255)
    img = img.filter(ImageFilter.GaussianBlur(radius * .55)).point(lambda v: round(v * strength))
    out = Image.new("RGBA", (size, size), rgb(color) + (0,))
    out.putalpha(img)
    return out


# ---- icons ---------------------------------------------------------------------
# A 24-unit grid, 1.75-unit strokes with round caps and joins.

def _catmull(points, steps=10):
    pts = [points[0]] + list(points) + [points[-1]]
    out = []
    for i in range(1, len(pts) - 2):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[i + 1], pts[i + 2]
        for s in range(steps):
            t = s / steps
            t2, t3 = t * t, t * t * t
            out.append(tuple(.5 * (2 * p1[j] + (-p0[j] + p2[j]) * t + (2 * p0[j] - 5 * p1[j] + 4 * p2[j] - p3[j]) * t2
                                   + (-p0[j] + 3 * p1[j] - 3 * p2[j] + p3[j]) * t3) for j in (0, 1)))
    out.append(points[-1])
    return out


ICONS = {}


def _icon(name):
    def register(fn):
        ICONS[name] = fn
        return fn
    return register


class _Pen:
    def __init__(self, draw, k, color, stroke):
        self.d, self.k, self.color, self.w = draw, k, color, stroke * k

    def P(self, x, y):
        return (x * self.k, y * self.k)

    def line(self, *xy, smooth=False, closed=False):
        pts = [(xy[i], xy[i + 1]) for i in range(0, len(xy), 2)]
        if smooth:
            pts = _catmull(pts)
        if closed:
            pts = pts + [pts[0]]
        P = [self.P(*p) for p in pts]
        self.d.line(P, fill=self.color, width=round(self.w), joint="curve")
        for p in (P[0], P[-1]):
            r = self.w / 2
            self.d.ellipse((p[0] - r, p[1] - r, p[0] + r, p[1] + r), fill=self.color)

    def dot(self, x, y, r, filled=True, width=None):
        cx, cy = self.P(x, y)
        r *= self.k
        if filled:
            self.d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=self.color)
        else:
            self.d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=self.color,
                           width=round((width or 1.5) * self.k))

    def poly(self, *xy, fill=True):
        pts = [self.P(xy[i], xy[i + 1]) for i in range(0, len(xy), 2)]
        self.d.polygon(pts, fill=self.color if fill else None)

    def rect(self, x, y, X, Y, r, filled=False):
        box = (*self.P(x, y), *self.P(X, Y))
        if filled:
            self.d.rounded_rectangle(box, r * self.k, fill=self.color)
        else:
            self.d.rounded_rectangle(box, r * self.k, outline=self.color, width=round(self.w))


@_icon("select")
def _(p):
    p.poly(6, 3.5, 6, 19.5, 10.2, 15.6, 13.1, 21.2, 15.6, 20, 12.8, 14.5, 18.3, 14.2)


@_icon("polygon")
def _(p):
    pts = (4.5, 15.5, 8, 4.5, 19.5, 7.5, 18, 19.5)
    p.line(*pts, closed=True)
    for i in range(0, len(pts), 2):
        p.dot(pts[i], pts[i + 1], 2.1)


@_icon("straight")
def _(p):
    p.line(5.5, 18.5, 18.5, 5.5)
    p.dot(5.5, 18.5, 2.6)
    p.dot(18.5, 5.5, 2.6)


@_icon("curve")
def _(p):
    p.line(4, 19, 7.5, 10, 13, 6, 20, 5, smooth=True)
    p.dot(4, 19, 2.4)
    p.dot(20, 5, 2.4)
    cx, cy, r = 8.6, 8.8, 2.2
    p.poly(cx, cy - r, cx + r, cy, cx, cy + r, cx - r, cy)


@_icon("lasso")
def _(p):
    p.line(12, 17, 5.5, 15, 3.5, 10.5, 6.5, 5.5, 12.5, 4, 18.5, 5.5, 20.5, 10, 18, 14.5, 12, 17, smooth=True)
    p.line(10.5, 16.5, 9, 19.5, 11, 21.5)
    p.dot(12, 17, 1.8)


@_icon("auto")
def _(p):
    # Trace: a dashed contour around a roof corner, with a spark where it becomes an outline.
    p.line(4, 12, 4, 20, 12, 20)
    p.line(4, 8.5, 4, 7, 5.5, 5.5, 7, 5)
    p.line(16, 20, 18.5, 20, 20, 18.5, 20, 17)
    cx, cy = 15.5, 8.5
    p.poly(cx, cy - 5, cx + 1.3, cy - 1.3, cx + 5, cy, cx + 1.3, cy + 1.3, cx, cy + 5, cx - 1.3, cy + 1.3, cx - 5, cy, cx - 1.3, cy - 1.3)


@_icon("prev")
def _(p):
    p.line(14.5, 5.5, 8, 12, 14.5, 18.5)


@_icon("next")
def _(p):
    p.line(9.5, 5.5, 16, 12, 9.5, 18.5)


@_icon("undo")
def _(p):
    p.line(8.5, 4.5, 4, 9, 8.5, 13.5)
    p.line(4.5, 9, 14, 9, 19.5, 11, 20, 15.5, 16.5, 19.5, 12, 19.5, smooth=True)


@_icon("redo")
def _(p):
    p.line(15.5, 4.5, 20, 9, 15.5, 13.5)
    p.line(19.5, 9, 10, 9, 4.5, 11, 4, 15.5, 7.5, 19.5, 12, 19.5, smooth=True)


@_icon("plus")
def _(p):
    p.line(5.5, 12, 18.5, 12)
    p.line(12, 5.5, 12, 18.5)


@_icon("minus")
def _(p):
    p.line(5.5, 12, 18.5, 12)


@_icon("export")
def _(p):
    p.line(12, 3.5, 12, 14.5)
    p.line(7.5, 8, 12, 3.5, 16.5, 8)
    p.line(5, 12.5, 5, 18.5, 6.5, 20, 17.5, 20, 19, 18.5, 19, 12.5)


@_icon("image")
def _(p):
    p.rect(3.5, 5, 20.5, 19, 3)
    p.line(4.5, 17, 9.5, 11.5, 13, 15, 15.5, 12.5, 19.5, 16.5)
    p.dot(15.5, 9, 1.7)


@_icon("mask")
def _(p):
    # Mask pixels: the stair from the product mark.
    p.poly(4, 20, 4, 14, 9.5, 14, 9.5, 9, 14.5, 9, 14.5, 4, 20, 4, 20, 20)


@_icon("overlay")
def _(p):
    p.rect(3.5, 3.5, 15, 15, 3)
    p.rect(9, 9, 20.5, 20.5, 3, filled=True)


@_icon("phase")
def _(p):
    p.line(2.5, 12, 5.5, 12, 8, 6, 11, 18, 14, 4, 16.5, 16, 18.5, 12, 21.5, 12)


@_icon("help")
def _(p):
    p.dot(12, 12, 9, filled=False, width=1.75)
    p.line(9.3, 9.6, 10.2, 7.9, 12, 7.2, 13.9, 7.9, 14.8, 9.5, 14, 11.2, 12, 12.4, 12, 13.8, smooth=True)
    p.dot(12, 16.9, 1.3)


@_icon("close")
def _(p):
    p.line(6.5, 6.5, 17.5, 17.5)
    p.line(17.5, 6.5, 6.5, 17.5)


@_icon("trash")
def _(p):
    p.line(4.5, 7, 19.5, 7)
    p.line(6.5, 7, 7.5, 19, 9, 20.5, 15, 20.5, 16.5, 19, 17.5, 7)
    p.line(9.5, 7, 9.5, 4.5, 14.5, 4.5, 14.5, 7)


@_icon("check")
def _(p):
    p.line(5, 12.5, 10, 17.5, 19, 6.5)


@_icon("fit")
def _(p):
    for xy in ((4, 9, 4, 4, 9, 4), (15, 4, 20, 4, 20, 9), (20, 15, 20, 20, 15, 20), (9, 20, 4, 20, 4, 15)):
        p.line(*xy)


@_icon("lock")
def _(p):
    p.rect(5.5, 10.5, 18.5, 20, 2.5, filled=True)
    p.line(8.5, 10.5, 8.5, 7.5, 12, 4.5, 15.5, 7.5, 15.5, 10.5, smooth=True)


@_icon("keyboard")
def _(p):
    p.rect(2.5, 6, 21.5, 18, 3)
    for x in (6.5, 10, 13.5, 17):
        p.dot(x, 10, 1)
    p.line(8, 14.5, 16, 14.5)


def icon(name, size, color, stroke=1.75):
    """Render an icon at `size` px with antialiasing."""
    k = size * SS / 24
    img = Image.new("RGBA", (round(size * SS), round(size * SS)), (0, 0, 0, 0))
    ICONS[name](_Pen(ImageDraw.Draw(img), k, color, stroke))
    return img.resize((round(size), round(size)), Image.Resampling.LANCZOS)


def mark(size, edge=JADE, stairs="#e9eef1", tile=True):
    """The product mark (tools/make_brand.py geometry) as an antialiased sprite."""
    import whu_editor_ui as ui
    k = size * SS / 128
    big = round(size * SS)
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if tile:
        grad = Image.new("RGBA", (1, 2))
        grad.putdata([rgba("#20262c"), rgba("#0c0f12")])
        body = grad.resize((big, big), Image.Resampling.BILINEAR)
        m = Image.new("L", (big, big))
        ImageDraw.Draw(m).rounded_rectangle((0, 0, big - 1, big - 1), 30 * k, fill=255)
        img.paste(body, (0, 0), m)
        d.rounded_rectangle((k, k, big - 1 - k, big - 1 - k), 29 * k, outline=(255, 255, 255, 46), width=max(1, round(2 * k)))
    d.polygon([(x * k, y * k) for x, y in ui.LOGO_STAIRS], fill=rgba(stairs))
    (x1, y1), (x2, y2) = [(x * k, y * k) for x, y in ui.LOGO_EDGE]
    for width, color in ((15, rgba("#0c0f12")), (7, rgba(edge))):
        d.line((x1, y1, x2, y2), fill=color, width=round(width * k))
        for x, y in ((x1, y1), (x2, y2)):
            r = width * k / 2
            d.ellipse((x - r, y - r, x + r, y + r), fill=color)
    for x, y in ((x1, y1), (x2, y2)):
        r = 9 * k
        d.ellipse((x - r, y - r, x + r, y + r), fill=rgba(edge))
        r = 3.5 * k
        d.ellipse((x - r, y - r, x + r, y + r), fill=rgba("#0c0f12"))
    return img.resize((round(size), round(size)), Image.Resampling.LANCZOS)


# ---- liquid glass -------------------------------------------------------------
_MASKS = {}
GLASS_TINT = (15, 18, 22)
GLASS_LIFT = (30, 35, 42)


def _edge_frame(px, py, w, h, r):
    """Distance to the rounded-rectangle boundary (inside positive) and outward normal."""
    cx, cy = min(max(px, r), w - r), min(max(py, r), h - r)
    dx, dy = px - cx, py - cy
    if (px < r or px > w - r) and (py < r or py > h - r):
        dist = math.hypot(dx, dy)
        if dist > 1e-6:
            return r - dist, dx / dist, dy / dist
    return min((px, -1.0, 0.0), (w - px, 1.0, 0.0), (py, 0.0, -1.0), (h - py, 0.0, 1.0))


_KNOTS = {}


def _knots(n, band, depth):
    """Piecewise-linear lens profile: (output start, output end, source start, source end) pieces.

    Near each rim the source is pulled outwards (offset grows as (1 - d/band)^2.4), so
    content from just outside the control is squeezed into its edge, as through a lens.
    """
    key = (n, round(band, 1), round(depth, 1))
    if key in _KNOTS:
        return _KNOTS[key]
    band = min(band, n / 2)
    def src(i):
        d = min(i, n - i)
        t = max(0.0, min(1.0, 1 - d / band)) if band > 0 else 0.0
        off = depth * t ** 2.4
        return i - off if i < n / 2 else i + off
    marks = sorted({0.0, band * .18, band * .45, band, n - band, n - band * .45, n - band * .18, float(n)})
    pieces = []
    for a, b in zip(marks, marks[1:]):
        ia, ib = round(a), round(b)
        if ib > ia:
            pieces.append((ia, ib, src(ia), src(ib)))
    _KNOTS[key] = pieces
    return pieces


def _refract(region, w, h, margin, band, depth):
    """Separable lens: rows bend at the top and bottom rims, columns at the ends.

    Each axis is a handful of linear pieces, resampled in one call each.
    """
    W = w + 2 * margin
    step1 = Image.new("RGB", (W, h))
    for a, b, s0, s1 in _knots(h, band, depth):
        box = (0, max(0.0, margin + s0), W, min(float(region.height), margin + s1))
        step1.paste(region.resize((W, b - a), Image.Resampling.BILINEAR, box=box), (0, a))
    out = Image.new("RGB", (w, h))
    for a, b, s0, s1 in _knots(w, band, depth):
        box = (max(0.0, margin + s0), 0, min(float(W), margin + s1), h)
        out.paste(step1.resize((b - a, h), Image.Resampling.BILINEAR, box=box), (a, 0))
    return out


def _masks(w, h, r, band, shadow, scale):
    key = (w, h, round(r, 1), round(band, 1), shadow, round(scale, 2))
    if key in _MASKS:
        return _MASKS[key]
    k = 4
    big = Image.new("L", (w * k, h * k))
    ImageDraw.Draw(big).rounded_rectangle((0, 0, w * k - 1, h * k - 1), r * k, fill=255)
    shape = big.resize((w, h), Image.Resampling.LANCZOS)
    # Rim weight: high at the boundary, zero inside the band.
    inner = shape.filter(ImageFilter.GaussianBlur(max(1.0, band * .55)))
    rim = ImageChops.subtract(shape, inner).point(lambda v: min(255, round(v * 2.6)))
    # A one-pixel specular line on the rim, brighter along the top.
    ring_big = Image.new("L", (w * k, h * k))
    ImageDraw.Draw(ring_big).rounded_rectangle((k // 2, k // 2, w * k - 1 - k // 2, h * k - 1 - k // 2), r * k,
                                               outline=255, width=round(k * max(1.0, scale)))
    ring_line = ring_big.resize((w, h), Image.Resampling.LANCZOS)
    vertical = Image.linear_gradient("L").resize((w, h)).point(lambda v: round(255 - v * .72))
    spec = ImageChops.multiply(ring_line, vertical)
    pad = shadow
    sh = Image.new("L", (w + 2 * pad, h + 2 * pad))
    ImageDraw.Draw(sh).rounded_rectangle((pad, pad + round(3 * scale), pad + w, pad + h + round(3 * scale)), r, fill=255)
    sh = sh.filter(ImageFilter.GaussianBlur(7 * scale))
    ramp = Image.linear_gradient("L").resize((w, h))
    sheen = ImageChops.multiply(ramp.point(lambda v: round(max(0, 120 - v) * .14)), shape)
    edge = ImageChops.multiply(rim, ramp.point(lambda v: round(v * .16)))
    _MASKS[key] = (shape, rim, spec, sh, sheen, edge)
    return _MASKS[key]


def luminance_under(base, rect):
    """Mean and spread of the luminance beneath a control, from a coarse sample."""
    x, y, X, Y = (round(v) for v in rect)
    sample = ImageOps.grayscale(base.crop((x, y, X, Y)).resize((max(1, (X - x) // 16), max(1, (Y - y) // 8)),
                                                               Image.Resampling.BOX))
    data = list(sample.getdata()) or [0]
    return sum(data) / len(data), min(data), max(data)


def appearance_for(mean, previous=None):
    """Light glass over bright content, dark glass over dark content, with hysteresis."""
    if previous == "light":
        return "light" if mean > 118 else "dark"
    if previous == "dark":
        return "light" if mean > 156 else "dark"
    return "light" if mean > 140 else "dark"


LIGHT_TINT = (247, 249, 251)


def glass(base, rect, radius, scale=1.0, appearance="dark", strength=1.0, shadow=True):
    """Liquid glass over `base` (RGB) for the rounded rectangle `rect`.

    The content beneath is refracted: gently magnified in the middle and bent inwards at
    the rim, as a thick lens would, so a roof edge or a mask boundary visibly bends as it
    passes under a control. The middle is frosted so labels stay legible; the rim stays
    sharp and catches light from bright content. Over a bright roof the material turns to
    light glass with dark labels; over a black mask it stays dark with light labels. In
    both, the tint is set from the content beneath so labels keep at least 7:1 contrast.

    Returns an RGBA image and the screen position of its top-left corner.
    """
    x, y, X, Y = (round(v) for v in rect)
    w, h = X - x, Y - y
    if w < 4 or h < 4:
        return None, (x, y)
    r = min(radius, w / 2, h / 2)
    depth = round(min(16.0, h * .34) * strength * max(1.0, scale * .9), 1)
    band = min(h, w) * .40
    margin = math.ceil(depth) + 4
    region = base.crop((x - margin, y - margin, X + margin, Y + margin))
    refracted = _refract(region, w, h, margin, band, depth)
    shape, rim, spec, shadow_mask, sheen, edge = _masks(w, h, r, band, round(16 * scale) if shadow else 0, scale)
    # Frost at quarter resolution: it is a wide blur, so nothing is lost and it is 10x cheaper.
    q = 4 if min(w, h) >= 16 else 1
    frost = refracted.reduce(q).filter(ImageFilter.GaussianBlur(8 * scale / q)).resize((w, h), Image.Resampling.BILINEAR)
    crisp = refracted
    slab = Image.composite(crisp, frost, rim)
    small = ImageOps.grayscale(frost).resize((max(1, w // 24), max(1, h // 12)), Image.Resampling.BOX)
    lo, hi = small.getextrema()
    mean = sum(small.getdata()) / (small.width * small.height)
    if appearance == "light":
        # Dark labels need a bright ground: lift the darkest content to about 0.45 luminance.
        amount = max(.5, min(.9, (190 - lo) / max(1, 250 - lo)))
        slab = Image.blend(slab, Image.new("RGB", (w, h), LIGHT_TINT), amount)
        catch = ImageOps.grayscale(crisp).point(lambda v: round(120 + v * .5))
        light = ImageChops.multiply(spec, catch)
        slab = Image.composite(Image.new("RGB", (w, h), (255, 255, 255)), slab, light)
        slab = Image.composite(Image.new("RGB", (w, h), (60, 70, 80)), slab, edge)
    else:
        # Light labels need a deep ground: keep the brightest content under about 0.08.
        amount = max(.46, min(.88, (hi - 78) / max(1, hi - 16)))
        slab = Image.blend(slab, Image.new("RGB", (w, h), GLASS_TINT), amount)
        slab = ImageChops.screen(slab, Image.new("RGB", (w, h), GLASS_LIFT if mean < 40 else (16, 19, 24)))
        catch = ImageOps.grayscale(crisp).point(lambda v: round(64 + v * .76))
        light = ImageChops.multiply(spec, catch).point(lambda v: min(255, round(v * (1.3 if mean < 40 else 1.05))))
        slab = Image.composite(Image.new("RGB", (w, h), (255, 255, 255)), slab, light)
        slab = Image.composite(Image.new("RGB", (w, h), (255, 255, 255)), slab, sheen)
    pad = (shadow_mask.width - w) // 2 if shadow else 0
    out = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (0, 0, 0, 0))
    if shadow:
        out.putalpha(shadow_mask.point(lambda v: round(v * (.30 if appearance == "light" else .42))))
    piece = slab.convert("RGBA")
    piece.putalpha(shape)
    out.alpha_composite(piece, (pad, pad))
    return out, (x - pad, y - pad)


def contrast_ratio(fg, bg):
    def lum(c):
        def ch(v):
            v /= 255
            return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
        r, g, b = c[:3]
        return .2126 * ch(r) + .7152 * ch(g) + .0722 * ch(b)
    a, b = sorted((lum(fg), lum(bg)), reverse=True)
    return (a + .05) / (b + .05)
