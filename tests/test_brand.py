import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import make_brand  # noqa: E402
import whu_editor_ui  # noqa: E402


class BrandTest(unittest.TestCase):
    def test_app_draws_the_same_mark_as_the_masters(self):
        self.assertEqual(tuple(map(tuple, make_brand.STAIRS)), whu_editor_ui.LOGO_STAIRS)
        self.assertEqual(tuple(map(tuple, make_brand.EDGE)), whu_editor_ui.LOGO_EDGE)

    def test_icon_has_every_windows_size_and_reads_at_16_px(self):
        with tempfile.TemporaryDirectory() as folder:
            make_brand.main(Path(folder))
            # Close the file before the temporary folder is removed (Windows locks open files).
            with Image.open(Path(folder) / "studio.ico") as icon:
                sizes = {w for w, h in icon.info["sizes"]}
            self.assertTrue({16, 20, 24, 32, 40, 48, 64, 128, 256} <= sizes)
            small = make_brand.render(16).convert("RGBA")
            # Stairs (light), edge (jade) and tile (dark) all survive at 16 px.
            colors = [p for p in small.getdata() if p[3] > 200]
            self.assertTrue(any(min(p[:3]) > 200 for p in colors))
            self.assertTrue(any(p[1] > 150 and p[0] < 140 for p in colors))
            self.assertTrue(any(max(p[:3]) < 50 for p in colors))
            for theme in ("dark", "light"):
                svg = (Path(folder) / f"mark-{theme}.svg").read_text(encoding="utf8")
                self.assertIn('id="mask-pixels"', svg)
                self.assertIn('id="accepted-edge"', svg)


if __name__ == "__main__":
    unittest.main()
