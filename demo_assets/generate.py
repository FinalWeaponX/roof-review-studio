"""Draw three fictional review exercises and registered binary masks using Pillow.

Run `python demo_assets/generate.py` to rebuild the PNGs. Coordinates below
are in native tile pixels before camera rotation. All textures are procedural.
"""
import math
from pathlib import Path
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps


ROOT = Path(__file__).resolve().parent
SIZE = 512
SCALE = 2
PAD = 128
SIDE = (SIZE + 2 * PAD) * SCALE


def pixel(point):
    return tuple(round((v + PAD) * SCALE) for v in point)


def bounds(rect):
    return (*pixel(rect[:2]), *pixel(rect[2:]))


def texture(rng, low, high):
    gray = Image.new("L", (SIDE, SIDE), 128)
    for width, amount in ((12, .8), (65, .5), (250, .25), (SIDE, .16)):
        noise = Image.frombytes("L", (width, width), rng.randbytes(width * width))
        gray = Image.blend(gray, noise.resize(gray.size, Image.Resampling.BICUBIC), amount)
    return ImageOps.colorize(gray, low, high)


class Scene:
    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.rgb = texture(self.rng, "#465542", "#82916a")
        self.mask = Image.new("L", self.rgb.size)

    def surface(self, rect, low, high):
        box = bounds(rect)
        layer = texture(self.rng, low, high)
        self.rgb.paste(layer.crop(box), box[:2])

    def line(self, points, color, width=1):
        ImageDraw.Draw(self.rgb).line([pixel(p) for p in points], fill=color,
                                      width=max(1, round(width * SCALE)), joint="curve")

    def pavement(self, rect):
        self.surface(rect, "#9c9d96", "#d6cdbb")
        left, top, right, bottom = rect
        for x in range(left + 20, right, 35):
            self.line([(x, top), (x, bottom)], "#a9a79d", .5)
        for y in range(top + 18, bottom, 35):
            self.line([(left, y), (right, y)], "#a8a69b", .5)

    def road(self, y, width):
        self.surface((-120, y, 640, y + width), "#505655", "#94958d")
        self.line([(-120, y + 2), (640, y + 2)], "#afb1a2")
        self.line([(-120, y + width - 2), (640, y + width - 2)], "#a3a69b")
        for x in range(-125, 650, 27):
            self.line([(x, y + width / 2), (x + 13, y + width / 2)], "#d6ceab", 1.4)

    def parking(self, x, y, count):
        for n in range(count):
            left = x + n * 14
            self.line([(left, y), (left, y + 18)], "#d9dbce", .8)
            if n % 3 == 1:
                box = (left + 3, y + 2, left + 10, y + 15)
                draw = ImageDraw.Draw(self.rgb)
                draw.rounded_rectangle(bounds(box), radius=2 * SCALE,
                                       fill=self.rng.choice(["#576369", "#93948c", "#c9c6a8"]))
                self.line([(left + 4, y + 6), (left + 9, y + 6)], "#425057", 1.6)

    def trees(self, rect, count):
        draw = ImageDraw.Draw(self.rgb)
        for _ in range(count):
            x = self.rng.uniform(rect[0], rect[2])
            y = self.rng.uniform(rect[1], rect[3])
            r = self.rng.uniform(5, 12)
            draw.ellipse(bounds((x - r + 4, y - r + 5, x + r + 4, y + r + 5)), fill="#485547")
            for _ in range(23):
                angle = self.rng.uniform(0, math.tau)
                length = math.sqrt(self.rng.random()) * r * .74
                dx, dy = length * math.cos(angle), length * math.sin(angle)
                size = self.rng.uniform(.2, .48) * r
                light = round((-dx - dy) / r * 10 + self.rng.uniform(-7, 8))
                draw.ellipse(bounds((x+dx-size, y+dy-size, x+dx+size, y+dy+size)),
                             fill=(81+light, 99+light, 67+light))

    def roof(self, footprint, metal):
        shadow = ImageChops.offset(footprint, 5*SCALE, 8*SCALE).filter(ImageFilter.GaussianBlur(2*SCALE))
        self.rgb.paste("#414942", (0, 0), shadow.point(lambda p: round(p * .65)))
        self.rgb.paste(metal, (0, 0), footprint)
        self.mask = ImageChops.lighter(self.mask, footprint)

    def hall(self, ring, holes=(), palette=("#a9b4b1", "#e4ded1")):
        footprint = Image.new("L", self.rgb.size)
        draw = ImageDraw.Draw(footprint)
        draw.polygon([pixel(p) for p in ring], fill=255)
        for hole in holes:
            draw.polygon([pixel(p) for p in hole], fill=0)
        metal = texture(self.rng, *palette)
        ribs = ImageDraw.Draw(metal)
        for x in range(-90, 630, 5):
            ribs.line((pixel((x, -90)), pixel((x, 630))), fill="#acb6b2", width=1)
        self.roof(footprint, metal)
        for boundary in (ring, *holes):
            self.line([*boundary, boundary[0]], "#7d8980", 1.4)

    def equipment(self, x, y):
        draw = ImageDraw.Draw(self.rgb)
        draw.rectangle(bounds((x + 2, y + 3, x + 18, y + 14)), fill="#79867f")
        draw.rectangle(bounds((x, y, x + 16, y + 11)), fill="#c6cbc0", outline="#9ca8a3", width=2)
        for center in (x+5, x+11):
            draw.ellipse(bounds((center-2, y+3, center+2, y+7)), fill="#83908a")

    def tank(self, center, radius):
        cx, cy = center
        box = bounds((cx-radius, cy-radius, cx+radius, cy+radius))
        footprint = Image.new("L", self.rgb.size)
        ImageDraw.Draw(footprint).ellipse(box, fill=255)
        metal = Image.new("RGB", self.rgb.size)
        draw = ImageDraw.Draw(metal)
        for start in range(0, 360, 3):
            shade = round(169 + 20*math.cos(math.radians(start+115)))
            draw.pieslice(box, start=start, end=start+3, fill=(shade, shade+4, shade-3))
        self.roof(footprint, metal)
        draw = ImageDraw.Draw(self.rgb)
        for r in (radius*.3, radius*.61, radius*.93, radius):
            draw.ellipse(bounds((cx-r, cy-r, cx+r, cy+r)), outline="#a1aaa0", width=1)
        for n in range(20):
            a = math.tau*n/20
            self.line([(cx+10*math.cos(a), cy+10*math.sin(a)),
                       (cx+(radius-1)*math.cos(a), cy+(radius-1)*math.sin(a))],
                      "#a1aaa0", .5)
        draw.ellipse(bounds((cx-5, cy-5, cx+5, cy+5)), fill="#c9cbbd", outline="#8d978b", width=2)

    def save(self, split, name, angle):
        crop = (PAD*SCALE, PAD*SCALE, (PAD+SIZE)*SCALE, (PAD+SIZE)*SCALE)
        for layer, image in (("image", self.rgb), ("label", self.mask)):
            image = image.rotate(angle, resample=Image.Resampling.BICUBIC).crop(crop)
            image = image.resize((SIZE, SIZE), Image.Resampling.LANCZOS)
            if layer == "label":
                image = image.point(lambda v: 255 if v >= 128 else 0)
            folder = ROOT / split / layer
            folder.mkdir(parents=True, exist_ok=True)
            image.save(folder / (name + ".png"), optimize=True)


def assembly_hall():
    s = Scene(7241)
    s.pavement((38, 68, 463, 399))
    s.road(396, 34)
    s.parking(120, 333, 15)
    s.trees((15, 12, 485, 44), 48)
    s.trees((43, 443, 487, 553), 62)
    s.hall([(92, 106), (350, 106), (350, 170), (390, 170), (390, 242),
            (350, 242), (350, 303), (92, 303)])
    s.line([(221, 107), (221, 301)], "#e3e4d6", 2)
    for y in (127, 153, 179):
        s.equipment(113, y)
        s.equipment(140, y)
    for y in (229, 249, 269):
        s.line([(266, y), (325, y)], "#abb7b2", 4)
    s.save("train", "01-assembly-hall", -24)


def tank_farm():
    s = Scene(7302)
    s.pavement((46, 62, 477, 426))
    s.road(433, 28)
    s.trees((-22, 16, 32, 420), 42)
    s.trees((20, 490, 482, 577), 40)
    for y in (302, 310, 318):
        s.line([(82, y), (294, y), (294, 261)], "#818f82", 2)
    for cx, cy, radius in ((177, 194, 92), (353, 195, 58), (347, 352, 41)):
        s.tank((cx, cy), radius)
    s.hall([(78, 346), (203, 346), (203, 396), (78, 396)], palette=("#748b8b", "#acb5ac"))
    s.equipment(94, 355)
    s.save("val", "02-storage-tanks", -12)


def courtyard():
    s = Scene(9024)
    s.pavement((33, 57, 473, 427))
    s.surface((165, 169, 339, 301), "#627257", "#a5aa84")
    s.road(429, 33)
    s.parking(102, 390, 22)
    s.trees((35, 8, 469, 44), 36)
    s.trees((25, 482, 471, 548), 46)
    s.trees((205, 210, 287, 254), 9)
    s.line([(173, 231), (324, 231)], "#c9c6b2", 6)
    s.line([(247, 177), (247, 290)], "#c9c6b2", 6)
    s.hall([(75, 94), (418, 94), (418, 366), (75, 366)],
           holes=([(173, 169), (328, 169), (328, 295), (173, 295)],))
    for x in (98, 127, 327, 355):
        s.equipment(x, 123)
    for x in (101, 124, 147):
        s.line([(x, 207), (x, 258)], "#9ca9a3", 4)
    s.save("test", "03-courtyard", 17)


if __name__ == "__main__":
    assembly_hall()
    tank_farm()
    courtyard()
