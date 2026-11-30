import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from whu_annotations import AnnotationEditor, AnnotationStore
from whu_auto_trace import trace_mask
from whu_pair_source import WHUPairSource
import roof_review


class PublicDemoTest(unittest.TestCase):
    def test_demo_shapes_cover_straight_curved_and_interior_boundaries(self):
        with tempfile.TemporaryDirectory() as folder, patch("roof_review.project_home", return_value=Path(folder)):
            project = roof_review.prepare_project()
            with WHUPairSource(project) as source:
                self.assertEqual(source.status()["dataset"], "Roof Review Studio synthetic demo")
                self.assertEqual(len(source.items()), 3)
                def shapes(item_id):
                    return trace_mask(source.frame(item_id)["mask"])
                hall, = shapes("whu:train:01-assembly-hall")
                tanks = shapes("whu:val:02-storage-tanks")
                courtyard, = shapes("whu:test:03-courtyard")
                self.assertTrue(all(edge["line_type"] == "straight" for edge in hall["edges"]))
                self.assertTrue(any(edge["line_type"] == "curve" and edge["relays"] for roof in tanks for edge in roof["edges"]))
                self.assertEqual(len(courtyard["holes"]), 1)

    def test_moving_installation_relinks_demo_and_keeps_saved_labels(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            demo = Path(shutil.copytree(roof_review.DEMO_ASSETS, base / "original"))
            with patch("roof_review.project_home", return_value=base / "projects"):
                with patch("roof_review.DEMO_ASSETS", demo):
                    project = roof_review.prepare_project()
                    with WHUPairSource(project) as source:
                        row = source.first_item()
                    def editor():
                        return AnnotationEditor(AnnotationStore(project), row["item_id"], row["width"],
                                                row["height"], source_digest=row["source_digest"])
                    saved = editor().add_line("straight", [(1, 1), (32, 40)], "image")
                moved = demo.rename(base / "new-location")
                with patch("roof_review.DEMO_ASSETS", moved):
                    self.assertEqual(roof_review.prepare_project(), project)
                with WHUPairSource(project) as source:
                    self.assertTrue(source.source_path.samefile(moved))
                    self.assertEqual(source.frame(row["item_id"])["source_digest"], row["source_digest"])
                self.assertEqual(editor().shapes[0]["id"], saved)
