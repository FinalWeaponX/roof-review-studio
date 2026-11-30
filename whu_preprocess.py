"""Pixel-edge geometry for binary building masks."""

from math import hypot


def twice_area(ring):
    return sum(x * v - u * y for (x, y), (u, v) in zip(ring, ring[1:] + ring[:1]))


def mask_boundary_rings(mask):
    """Trace clockwise exterior rings using four-connected foreground pixels."""
    width, height = mask.size
    pixels = mask.tobytes()
    bounds = mask.getbbox()
    if bounds is None:
        return []
    left, top, right, bottom = bounds
    outgoing = {}

    def add(start, end):
        outgoing.setdefault(start, []).append(end)

    for y in range(top, bottom):
        row = y * width
        for x in range(left, right):
            i = row + x
            if not pixels[i]:
                continue
            if y == 0 or not pixels[i - width]:
                add((x, y), (x + 1, y))
            if x == width - 1 or not pixels[i + 1]:
                add((x + 1, y), (x + 1, y + 1))
            if y == height - 1 or not pixels[i + width]:
                add((x + 1, y + 1), (x, y + 1))
            if x == 0 or not pixels[i - 1]:
                add((x, y + 1), (x, y))

    directions = {(1, 0): 0, (0, 1): 1, (-1, 0): 2, (0, -1): 3}
    right_first = (1, 0, 3, 2)
    rings = []
    while outgoing:
        start = current = next(iter(outgoing))
        direction = None
        path = [start]
        indices = {start: 0}
        while True:
            x, y = current
            targets = outgoing[current]
            target = targets[0]
            if direction is not None and len(targets) > 1:
                target = min(targets, key=lambda p: right_first[(directions[(p[0] - x, p[1] - y)] - direction) % 4])
            targets.remove(target)
            if not targets:
                del outgoing[current]
            direction = directions[(target[0] - x, target[1] - y)]
            if target in indices:
                index = indices[target]
                section = path[index:]
                if len(section) >= 4:
                    ring = [p for j, p in enumerate(section)
                            if (section[j - 1][0] != section[(j + 1) % len(section)][0]
                                and section[j - 1][1] != section[(j + 1) % len(section)][1])]
                    rings.append(ring)
                for point in path[index + 1:]:
                    del indices[point]
                del path[index + 1:]
            else:
                indices[target] = len(path)
                path.append(target)
            if target == start:
                break
            current = target
    return rings


def distance_to_segment(point, start, end):
    dx, dy = end[0] - start[0], end[1] - start[1]
    length_squared = dx * dx + dy * dy
    if not length_squared:
        return hypot(point[0] - start[0], point[1] - start[1])
    t = ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length_squared
    t = min(1, max(0, t))
    return hypot(point[0] - start[0] - t * dx, point[1] - start[1] - t * dy)


def simplify_chain(points, tolerance):
    keep = {0, len(points) - 1}
    sections = [(0, len(points) - 1)]
    while sections:
        start, end = sections.pop()
        if end - start <= 1:
            continue
        distance, index = max((distance_to_segment(points[i], points[start], points[end]), i)
                              for i in range(start + 1, end))
        if distance > tolerance:
            keep.add(index)
            sections.extend([(start, index), (index, end)])
    return [points[i] for i in sorted(keep)]


def hole_point(ring):
    """Return a point a quarter pixel inside a counterclockwise ring."""
    (x, y), (u, v) = ring[:2]
    dx, dy = u - x, v - y
    span = hypot(dx, dy)
    return (x + u) / 2 + dy / (4 * span), (y + v) / 2 - dx / (4 * span)
