import math
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from whu_annotations import _valid_polygon
from whu_edge_tools import MagneticLasso, phase_contrast


class InspectionToolsTest(unittest.TestCase):
    def test_phase_finds_weak_step_and_keeps_uniform_border_dark(self):
        image = Image.new("RGB", (97, 95), (80, 80, 80))
        ImageDraw.Draw(image).rectangle((45, 0, 96, 94), fill=(99, 99, 99))
        original = image.tobytes()
        output = phase_contrast(image)
        self.assertEqual(output.mode, "RGB")
        self.assertEqual(output.size, image.size)
        self.assertEqual(image.tobytes(), original)
        self.assertGreater(output.getpixel((45, 45))[0], 75)
        for x in (0, 1, 11, 35, 65, 95, 96):
            self.assertEqual(output.getpixel((x, 45)), (0, 0, 0))
        self.assertEqual(phase_contrast(Image.new("L", (9, 11), 173)).getbbox(), None)

    def test_both_contrast_polarities_highlight_same_step(self):
        image = Image.new("L", (64, 64), 25)
        ImageDraw.Draw(image).rectangle((32, 0, 63, 63), fill=200)
        for source in (image, ImageChops.invert(image)):
            out = phase_contrast(source).getchannel("R")
            self.assertGreater(min(out.getpixel((x, 32)) for x in (31, 32)), 160)
            self.assertEqual(out.getpixel((16, 32)), 0)

    def test_lasso_follows_curved_boundary_instead_of_chord(self):
        image = Image.new("L", (128, 128), 12)
        ImageDraw.Draw(image).ellipse((16, 16, 112, 112), fill=222)
        wire = MagneticLasso(image)
        start, end = wire.snap((64, 14)), wire.snap((114, 65))
        trace = wire.path(start, end)
        self.assertEqual((trace[0], trace[-1]), (start, end))
        for point in trace:
            self.assertLess(abs(math.dist(point, (64.5, 64.5)) - 48), 1.7)
        reduced = wire.simplify(trace)
        self.assertTrue(3 < len(reduced) < len(trace)//2)
        self.assertEqual((reduced[0], reduced[-1]), (start, end))

    def test_long_one_bit_mask_and_concurrent_preview(self):
        image = Image.new("1", (511, 513))
        ImageDraw.Draw(image).polygon([(0, 0), (510, 510), (0, 510)], fill=1)
        wire = MagneticLasso(image)
        a = wire.snap((21, 20))
        goals = [wire.snap((x, x)) for x in (330, 340, 360, 319, 220)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            paths = list(pool.map(lambda b: wire.path(a, b), goals))
        for goal, trace in zip(goals, paths):
            self.assertEqual((trace[0], trace[-1]), (a, goal))
            self.assertLessEqual(max(abs(x-y) for x, y in trace), 1)

    def test_closed_lasso_removes_short_retrace_even_at_closing_seam(self):
        a, b, c, d = (0, 0), (12, 0), (12, 12), (0, 12)
        paths = [[a, b, (13, 0), (14, 0)], [(14, 0), (13, 0), b, c], [c, d], [d, a]]
        for offset in (0, 1):
            ring = MagneticLasso.closed_outline(paths[offset:] + paths[:offset])
            self.assertEqual(set(ring), {a, b, c, d})
            _valid_polygon(ring)
        with self.assertRaises(ValueError):
            _valid_polygon([a, b, (14, 0), b, c, d])

    def test_closed_lasso_keeps_long_retraces_and_crossings_invalid(self):
        a, b, c, d = (0, 0), (12, 0), (12, 12), (0, 12)
        spur = [(x, 0) for x in range(13, 19)]
        long_trace = [[a, b, *spur], [*reversed(spur), b, c], [c, d], [d, a]]
        crossing = [[a, c], [c, b], [b, d], [d, a]]
        for paths in (long_trace, crossing):
            with self.assertRaises(ValueError):
                _valid_polygon(MagneticLasso.closed_outline(paths))

    def test_flat_fallback_and_endpoints_at_image_extent(self):
        wire = MagneticLasso(Image.new("RGB", (32, 30), "gray"))
        self.assertEqual(wire.snap((2.25, 17.1)), (2.25, 17.1))
        self.assertEqual(wire.path((32, 30), (0, 0)), [(32, 30), (0, 0)])
        self.assertEqual(wire.path((7, 8), (7, 8)), [(7, 8)])
        self.assertEqual(wire.simplify([]), [])


if __name__ == "__main__":
    unittest.main()
