import tempfile
import unittest
from pathlib import Path

from PIL import Image

from whu_pair_source import WHUPairSource, build_index


class PortableSourceTest(unittest.TestCase):
    def test_bundled_image_and_mask_follow_project_when_moved(self):
        with tempfile.TemporaryDirectory() as temporary:
            original = Path(temporary) / "first"
            samples = original / "samples"
            for layer, mode, color in (("image", "RGB", (28, 49, 122)), ("label", "L", 255)):
                member = samples / "train" / layer / "1.tif"
                member.parent.mkdir(parents=True)
                Image.new(mode, (6, 5), color).save(member)
            build_index(samples, original, expected={"train": 1})
            moved = original.rename(original.with_name("portable é demo"))
            with WHUPairSource(moved) as source:
                self.assertTrue(source.source_path.samefile(moved / "samples"))
                frame = source.frame("whu:train:1")
                self.assertEqual(frame["rgb"].getpixel((2, 2)), (28, 49, 122))
                self.assertEqual(frame["mask"].getpixel((2, 2)), 255)
