"""Native-pixel photographic edge aids for the WHU desktop editor."""
from array import array
from functools import lru_cache
from heapq import heappop, heappush
from math import cos, exp, floor, hypot, pi, sin, sqrt
from threading import Lock

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageMath, ImageOps

from whu_preprocess import simplify_chain


def _padded(image, radius):
    """Extend the outer pixels before convolution; the frame is not an edge."""
    w, h = image.size
    padded = ImageOps.expand(image, radius)
    for source, dest in (((0, 0, 1, h), (0, radius)), ((w - 1, 0, w, h), (w + radius, radius))):
        padded.paste(image.crop(source).resize((radius, h)), dest)
    W = padded.width
    for row, dest in ((radius, 0), (radius + h - 1, radius + h)):
        padded.paste(padded.crop((0, row, W, row + 1)).resize((W, radius)), (0, dest))
    return padded


@lru_cache(maxsize=4)
def _quadrature(orientation):
    # Local complex Fourier coefficient in a Gaussian window. Remove the DC
    # component of each kernel to prevent a uniform roof from becoming a ridge.
    axis = orientation * pi / 4
    window, real, imag = [], [], []
    for y in range(-2, 3):
        for x in range(-2, 3):
            weight = exp(-(x * x + y * y) / (2 * 1.15 ** 2))
            phase = 2 * pi * 0.235 * (cos(axis) * x + sin(axis) * y)
            window.append(weight)
            real.append(weight * cos(phase))
            imag.append(weight * sin(phase))
    pair = []
    for coeff in (real, imag):
        dc = sum(coeff) / sum(window)
        zero_mean = [c - dc * w for c, w in zip(coeff, window)]
        pair.append(ImageFilter.Kernel((5, 5), zero_mean, scale=sum(map(abs, zero_mean)), offset=128))
    return pair


def _phase_energy(values):
    responses = [(values[f"e{i}"] - 128, values[f"o{i}"] - 128) for i in range(3)]
    amplitudes = [(e * e + o * o) ** 0.5 for e, o in responses]
    real = responses[0][0] + responses[1][0] + responses[2][0]
    imag = responses[0][1] + responses[1][1] + responses[2][1]
    total = amplitudes[0] + amplitudes[1] + amplitudes[2]
    energy = (real * real + imag * imag) ** 0.5
    # Local phase agreement is |sum z| / sum |z|. Require support at a second
    # scale and suppress chance agreement in near-zero responses.
    support = total - values["max"](amplitudes[0], values["max"](amplitudes[1], amplitudes[2]))
    contrast = (energy - 0.75 * total) / (0.25 * total + 1)
    return values["convert"](255 * contrast * support / (support + 12), "L")


def phase_contrast(image):
    """Show multiscale local phase agreement as a dark-to-bright RGB edge view.

    Uses three octave scales and four orientations of a quadrature Gabor bank.
    This is a derived inspection image. Its size and coordinates match the RGB.
    """
    image = image.convert("L")
    low, high = image.getextrema()
    if low == high:
        return Image.new("RGB", image.size)
    scales = [image, image.reduce(2), image.reduce(4)]
    levels = [(_padded(plane, 2), (2, 2, plane.width + 2, plane.height + 2)) for plane in scales]
    strongest = Image.new("L", image.size)
    for angle in range(4):
        responses = {}
        for component, kernel in zip(("e", "o"), _quadrature(angle)):
            for i, (padded, box) in enumerate(levels):
                band = padded.filter(kernel).crop(box)
                if band.size != image.size:
                    band = band.resize(image.size, Image.Resampling.BILINEAR)
                responses[component + str(i)] = band
        strength = ImageMath.lambda_eval(_phase_energy, **responses)
        strongest = ImageChops.lighter(strongest, strength)
    return strongest.convert("RGB")


_SOBEL_X = (-1, 0, 1, -2, 0, 2, -1, 0, 1)
# Pillow flips kernel rows before convolution. Negate Y so the signed
# derivative is in the same raster coordinate system as X.
_SOBEL_Y = (1, 2, 1, 0, 0, 0, -1, -2, -1)
_ABS = [min(255, abs(v - 128) * 2) for v in range(256)]


def _edge_fields(image):
    bands = image.convert("RGB").split() if image.mode not in ("1", "L") else (image.convert("L"),)
    padded = [_padded(b, 1) for b in bands]
    box = (1, 1, image.width + 1, image.height + 1)
    # For each link tangent, measure the derivative perpendicular to travel.
    directions = ((0, 1), (1, 0), (1/sqrt(2), -1/sqrt(2)), (1/sqrt(2), 1/sqrt(2)))
    edges = []
    for dx, dy in directions:
        weights = [dx * a + dy * b for a, b in zip(_SOBEL_X, _SOBEL_Y)]
        kernel = ImageFilter.Kernel((3, 3), weights, scale=8, offset=128)
        strength = padded[0].filter(kernel).crop(box).point(_ABS)
        for channel in padded[1:]:
            strength = ImageChops.lighter(strength, channel.filter(kernel).crop(box).point(_ABS))
        edges.append(strength)
    strongest = ImageChops.lighter(ImageChops.lighter(edges[0], edges[1]), ImageChops.lighter(edges[2], edges[3]))
    histogram = strongest.histogram()
    target = 0.75 * sum(histogram[6:])
    count = 0
    ref = 6
    for ref in range(6, 256):
        count += histogram[ref]
        if count >= target:
            break
    half = max(9, ref * 0.38)
    lookup = [round(4 + 76 / (1 + (value / half) ** 2.3)) for value in range(256)]
    return strongest, [ImageOps.expand(edge.point(lookup), 1, fill=80).tobytes() for edge in edges]


class _PathTree:
    """Incremental 8-connected Dijkstra search from the last fixed anchor."""
    def __init__(self, seed, allowed, links):
        self.seed = seed
        self.allowed = allowed
        self.links = links
        self.dist = array("I", [0xffffffff]) * len(allowed)
        self.prev = bytearray(len(allowed))
        self.done = bytearray(len(allowed))
        self.dist[seed] = 0
        self.heap = [(0, seed)]

    def route(self, target):
        dist, prev, done, heap = self.dist, self.prev, self.done, self.heap
        allowed, links = self.allowed, self.links
        while not done[target] and heap:
            total, p = heappop(heap)
            if done[p]:
                continue
            done[p] = 1
            for direction, (delta, weights, length) in enumerate(links, 1):
                q = p + delta
                if allowed[q] and not done[q]:
                    cost = total + length * (weights[p] + weights[q])
                    if cost < dist[q]:
                        dist[q] = cost
                        prev[q] = direction
                        heappush(heap, (cost, q))
        if not done[target]:
            return []
        route = [target]
        while route[-1] != self.seed:
            p = route[-1]
            route.append(p - links[prev[p] - 1][0])
        route.reverse()
        return route


class MagneticLasso:
    """Live-wire edge routing in native pixel coordinates, usable on RGB or Mask.

    Reuse one instance per image. Repeated targets from the same seed share
    shortest-path trees, and long strokes refine a lower-resolution route.
    """
    def __init__(self, image):
        self._lock = Lock()
        if image.mode not in ("L", "RGB"):
            image = image.convert("L" if image.mode == "1" else "RGB")
        self.image = image
        self.width, self.height = image.size
        self.stride = self.width + 2
        self.edges, fields = _edge_fields(image)
        self.strength = self.edges.tobytes()
        self.has_edges = self.edges.getextrema()[1] >= 6
        v = self.stride
        self.links = [(delta, fields[i], length) for delta, i, length in (
            (-1, 0, 10), (1, 0, 10), (-v, 1, 10), (v, 1, 10),
            (-v - 1, 2, 14), (v + 1, 2, 14), (-v + 1, 3, 14), (v - 1, 3, 14))]
        self.all_pixels = ImageOps.expand(Image.new("L", image.size, 255), 1).tobytes()
        self.tree = self.corridor = self.coarse = None

    def _clip(self, point):
        return (max(0.0, min(float(point[0]), self.width)), max(0.0, min(float(point[1]), self.height)))

    def _pixel(self, point):
        return (max(0, min(floor(point[0]), self.width - 1)), max(0, min(floor(point[1]), self.height - 1)))

    def snap(self, point, radius=5):
        point = self._clip(point)
        px, py = self._pixel(point)
        radius = max(0, int(radius))
        best, best_score = point, 4.0
        for y in range(max(0, py - radius), min(self.height, py + radius + 1)):
            for x in range(max(0, px - radius), min(self.width, px + radius + 1)):
                distance = hypot(x + 0.5 - point[0], y + 0.5 - point[1])
                if distance <= radius:
                    score = self.strength[y * self.width + x] / (1 + 0.15 * distance)
                    if score > best_score:
                        best, best_score = (x + 0.5, y + 0.5), score
        return best

    def _id(self, xy):
        return (xy[1] + 1) * self.stride + xy[0] + 1

    def _shortest(self, start, end):
        seed, target = self._id(start), self._id(end)
        if self.corridor and self.corridor.seed == seed and self.corridor.allowed[target]:
            tree = self.corridor
        elif max(self.image.size) <= 128 or hypot(start[0] - end[0], start[1] - end[1]) <= 48:
            if not self.tree or self.tree.seed != seed:
                self.tree = _PathTree(seed, self.all_pixels, self.links)
            tree = self.tree
        else:
            if self.coarse is None:
                self.coarse = MagneticLasso(self.image.reduce(2))
            half = self.coarse._shortest((start[0] // 2, start[1] // 2), (end[0] // 2, end[1] // 2))
            # Keep the interior of the corridor on the original 8-connected
            # graph. Only the search region is approximated by the coarse path.
            corridor = Image.new("L", self.image.size)
            draw = ImageDraw.Draw(corridor)
            nodes = [(x * 2 + 1, y * 2 + 1) for x, y in half]
            draw.line([start, *nodes, end], fill=255, width=25)
            for x, y in (start, end):
                draw.ellipse((x - 12, y - 12, x + 12, y + 12), fill=255)
            self.corridor = tree = _PathTree(seed, ImageOps.expand(corridor, 1).tobytes(), self.links)
        route = tree.route(target)
        return [(i % self.stride - 1, i // self.stride - 1) for i in route]

    def path(self, start, end):
        """Return the ordered native-pixel trace, including the exact anchors."""
        start, end = self._clip(start), self._clip(end)
        if start == end:
            return [start]
        a, b = self._pixel(start), self._pixel(end)
        if a == b or not self.has_edges:
            return [start, end]
        with self._lock:
            route = self._shortest(a, b)
        return [start, *((x + 0.5, y + 0.5) for x, y in route[1:-1]), end]

    @staticmethod
    def simplify(points, tolerance=0.85):
        """Thin a committed trace to editable vertices while retaining its ends."""
        return simplify_chain(points, tolerance) if len(points) > 2 else list(points)

    @staticmethod
    def closed_outline(paths):
        """Join live-wire segments and remove tiny retraced spurs at snapped anchors."""
        segments = list(paths)
        for i, outgoing in enumerate(segments):
            incoming = segments[i - 1]
            shared = 0
            # The snap radius is five native pixels. Only trim an exact retrace
            # within that neighborhood, leaving at least one edge on either side.
            limit = min(len(incoming), len(outgoing)) - 1
            while shared < limit and incoming[-2-shared] == outgoing[1+shared]:
                shared += 1
            if 0 < shared <= 5 and shared < limit:
                x, y = outgoing[0]
                if all((px-x)**2 + (py-y)**2 <= 25 for px, py in outgoing[1:shared+1]):
                    segments[i - 1] = incoming[:-shared]
                    segments[i] = outgoing[shared:]
        return [point for segment in segments for point in MagneticLasso.simplify(segment)[:-1]]
