"""Geometry regressions at native pixel resolution; official cases use the local source."""
import math
import os
from pathlib import Path
import unittest

from PIL import Image, ImageChops, ImageDraw

from whu_annotations import _outline, _validate, edge_controls, edge_points
from whu_auto_trace import trace_mask
from whu_pair_source import WHUPairSource
from whu_preprocess import twice_area
from workflow import draw_area


def render(shapes,size):
    mask=Image.new("L",size)
    for shape in shapes:
        component=Image.new("L",size)
        pen=ImageDraw.Draw(component)
        draw_area(pen,_outline(shape),255,size)
        for hole in shape["holes"]:
            draw_area(pen,_outline(hole),0,size)
        mask=ImageChops.lighter(mask,component)
    return mask


def iou(a,b):
    both=ImageChops.darker(a,b).histogram()[255]
    any_pixels=ImageChops.lighter(a,b).histogram()[255]
    return both/any_pixels if any_pixels else 1


class TraceTests(unittest.TestCase):
    def test_diagonal_rectangle_and_real_recess(self):
        im=Image.new("L",(150,140))
        ImageDraw.Draw(im).polygon([(13,31),(45,10),(112,113),(80,134)],fill=255)
        [shape]=trace_mask(im)
        self.assertEqual(4,len(shape["vertices"]))
        self.assertTrue(all(e["line_type"]=="straight" for e in shape["edges"]))
        self.assertGreater(iou(im,render([shape],im.size)),.95)
        im=Image.new("L",(120,100));d=ImageDraw.Draw(im)
        d.rectangle((11,7,101,58),fill=255);d.rectangle((50,7,55,11),fill=0)
        d.rectangle((92,58,96,61),fill=255)
        [shape]=trace_mask(im);out=render([shape],im.size)
        self.assertEqual(out.getpixel((52,9)),0)
        self.assertEqual(out.getpixel((94,60)),255)

    def test_round_controls_and_polygonal_counterexample(self):
        im=Image.new("L",(150,140));d=ImageDraw.Draw(im)
        d.ellipse((12,12,92,92),fill=255);[shape]=trace_mask(im)
        self.assertEqual(4,len(shape["edges"]))
        for i,e in enumerate(shape["edges"]):
            self.assertEqual(e["line_type"],"curve")
            self.assertGreaterEqual(len(e["relays"]),2)
            path=edge_points(shape,i)
            for point in edge_controls(shape,i):
                self.assertIn(tuple(point),path)
        self.assertGreater(iou(im,render([shape],im.size)),.985)
        im=Image.new("L",(140,140));d=ImageDraw.Draw(im)
        d.polygon([(int(70+32*math.cos(i*math.pi/4)),int(70+32*math.sin(i*math.pi/4)))
                   for i in range(8)],fill=255)
        [shape]=trace_mask(im)
        self.assertTrue(all(e["line_type"]=="straight" for e in shape["edges"]))
        # A round-ended roof must retain both the straight and curved boundaries.
        im=Image.new("L",(150,140));d=ImageDraw.Draw(im)
        d.pieslice((45,22,119,96),270,90,fill=255);d.rectangle((9,22,82,96),fill=255)
        [shape]=trace_mask(im)
        self.assertEqual({e["line_type"] for e in shape["edges"]},{"straight","curve"})
        self.assertGreater(iou(im,render([shape],im.size)),.98)

    def test_nesting_bridge_clipping_and_diagonal_touch(self):
        im=Image.new("L",(120,80));d=ImageDraw.Draw(im)
        d.rectangle((0,8,42,68),fill=255);d.rectangle((70,8,108,68),fill=255)
        d.line((42,36,70,36),fill=255)
        d.rectangle((3,12,35,60),fill=0);d.rectangle((8,17,28,52),fill=255)
        d.rectangle((13,25,20,35),fill=0)
        shapes=trace_mask(im)
        self.assertEqual(len(shapes),2)
        self.assertEqual(sum(s["clipped"] for s in shapes),1)
        self.assertEqual([len(s["holes"]) for s in shapes],[1,1])
        self.assertEqual(iou(im,render(shapes,im.size)),1)
        # Pixel-edge connectedness separates footprints that meet at just one corner.
        im=Image.new("1",(40,40));d=ImageDraw.Draw(im)
        d.rectangle((3,3,11,11),fill=1);d.rectangle((12,12,19,19),fill=1)
        self.assertEqual(len(trace_mask(im)),2)
        self.assertEqual(trace_mask(Image.new("1",(64,48))),[])
        bad=Image.new("L",(10,10),128)
        with self.assertRaises(ValueError): trace_mask(bad)

    def test_ids_are_independent_of_neighbours(self):
        im=Image.new("L",(90,72));d=ImageDraw.Draw(im)
        d.rectangle((45,35,86,59),fill=255)
        [first]=trace_mask(im);d.rectangle((4,2,20,12),fill=255)
        new=trace_mask(im)
        self.assertEqual(len(new),2)
        self.assertIn(first,new)

    def test_official_diagonal_and_both_round_tanks(self):
        project=Path(os.environ.get("WHU_TEST_PROJECT", Path(__file__).resolve().parents[1]/"WHU-Annotation"))
        if not WHUPairSource.is_project(project):
            self.skipTest("Official local WHU source index unavailable")
        with WHUPairSource(project) as src:
            if not src.available():
                self.skipTest("Official local WHU dataset unavailable")
            available={row["item_id"] for row in src.items()}
            if not {"whu:test:2_887", "whu:test:2_910"} <= available:
                self.skipTest("The two official regression tiles are absent")
            frames=[src.frame("whu:test:"+name) for name in ("2_887","2_910")]
        diag,rounds=(trace_mask(f["mask"]) for f in frames)
        self.assertEqual(len(diag),26)
        self.assertEqual(len(rounds),14)
        for s in diag+rounds:
            _validate(s,512,512)
        large=[s for s in diag if abs(twice_area(_outline(s)))>20000]
        self.assertEqual(len(large),2)
        for s in large:
            self.assertLess(len(s["vertices"]),16)
            self.assertTrue(all(e["line_type"]=="straight" for e in s["edges"]))
            v=s["vertices"]
            self.assertTrue(any(math.dist(a,b)>85 and min(abs(a[0]-b[0]),abs(a[1]-b[1]))>40
                                for a,b in zip(v,v[1:]+v[:1])))
        tanks=[s for s in rounds if abs(twice_area(_outline(s)))>40000]
        self.assertEqual(len(tanks),2)
        for s in tanks:
            self.assertEqual(len(s["edges"]),4)
            self.assertTrue(all(e["line_type"]=="curve" and len(e["relays"])>1 for e in s["edges"]))
        self.assertGreater(iou(frames[0]["mask"],render(diag,(512,512))),.976)
        self.assertGreater(iou(frames[1]["mask"],render(rounds,(512,512))),.983)


if __name__=="__main__":
    unittest.main()
