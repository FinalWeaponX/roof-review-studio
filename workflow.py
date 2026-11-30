"""Pixel geometry and rasterization for desktop roof labels."""

import math

SIDE = 512


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def cross(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def intersects(a, b, c, d):
    if any(
        max(min(a[axis], b[axis]), min(c[axis], d[axis]))
        > min(max(a[axis], b[axis]), max(c[axis], d[axis]))
        for axis in (0, 1)
    ):
        return False
    return cross(a, b, c) * cross(a, b, d) <= 0 and cross(c, d, a) * cross(c, d, b) <= 0


def ring_edges(ring):
    return zip(ring, ring[1:] + ring[:1])


def point_in_ring(point, ring):
    x, y = point
    return sum((a[1] > y) != (b[1] > y)
               and x < a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
               for a, b in ring_edges(ring)) % 2 == 1


def fill_interval(draw, y, left, right, value=1, width=SIDE):
    x0 = max(0, math.ceil(left - 0.5))
    x1 = min(width, math.ceil(right - 0.5)) - 1
    if x0 <= x1:
        draw.line((x0, y, x1, y), fill=value)


def draw_area(draw, ring, value=1, size=(SIDE, SIDE)):
    # Even–odd fill sampled at pixel centers in the shared pixel-edge coordinates.
    first = max(0, math.ceil(min(p[1] for p in ring) - 0.5))
    last = min(size[1], math.ceil(max(p[1] for p in ring) - 0.5))
    edges = list(ring_edges(ring))
    for row in range(first, last):
        y = row + 0.5
        cuts = sorted(a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
                      for a, b in edges if min(a[1], b[1]) <= y < max(a[1], b[1]))
        for left, right in zip(cuts[::2], cuts[1::2]):
            fill_interval(draw, row, left, right, value, size[0])
