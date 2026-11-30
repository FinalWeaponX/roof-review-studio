"""Regression checks for manual WHU polygon and line editing in native coordinates."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from whu_annotations import AnnotationEditor, AnnotationStore, Draft, curve_points, edge_points


def rectangle(x0,y0,x1,y1):
    return {"vertices":[[x0,y0],[x1,y0],[x1,y1],[x0,y1]],
            "edges":[{"line_type":"straight","relays":[]} for _ in range(4)]}


def roof(key, x0,y0,x1,y1, holes=()):
    return {**rectangle(x0,y0,x1,y1),"id":key,"kind":"polygon","origin":"auto_mask",
            "source_layer":"mask","method":"test-trace","holes":list(holes),"clipped":x0==0}


class ManualLabelsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = Path(self.temp.name)
        self.store = AnnotationStore(self.project)
        self.item = "whu:train:tile-007"
        self.editor = self.reopen()

    def reopen(self, digest="reference-pair"):
        return AnnotationEditor(self.store, self.item, 120, 80, source_digest=digest)

    def test_last_clicked_point_is_end_and_relays_survive_export(self):
        draft = Draft("curve","mask")
        for point in [(1,8),(10,19),(29,9),(62,61)]:
            draft.click(point)
        self.assertFalse(self.store.counts())
        label_id = draft.finish(self.editor)
        self.assertEqual(draft.points, [])
        shape = self.reopen().shapes[0]
        self.assertEqual(shape["id"], label_id)
        self.assertEqual(shape["source_layer"], "mask")
        self.assertEqual(shape["vertices"], [[1,8],[62,61]])
        self.assertEqual(shape["edges"][0]["relays"], [[10,19],[29,9]])
        path = edge_points(shape,0)
        self.assertLess(path.index((10,19)),path.index((29,9)))
        self.assertGreater(len(path),4)
        target = self.project/"labels.json"
        self.assertEqual(self.store.export(target),1)
        record = json.loads(target.read_text("utf8"))["images"][0]
        self.assertEqual(record["item_id"],self.item)
        line = record["lines"][0]
        self.assertIsNone(line["polygon_id"])
        self.assertEqual([p["role"] for p in line["points"]],["start","relay","relay","end"])
        self.assertEqual(line["path"],[list(point) for point in path])

    def test_polygon_curves_keep_shared_corners_and_close_in_export(self):
        corners=[(5,5),(70,5),(70,60),(5,60)]
        shape_id = self.editor.add_polygon([*corners,corners[0]],"image")
        self.editor.set_edge(shape_id,1,"curve",[(76,18),(83,34)])
        self.editor.set_edge(shape_id,3,"curve",[(2,34)])
        self.editor.move_vertex(shape_id,0,(6,5))
        self.editor.move_relay(shape_id,1,0,(75,18))
        shape=self.editor.shapes[0]
        self.assertEqual(edge_points(shape,3)[-1],edge_points(shape,0)[0])
        self.assertEqual(edge_points(shape,1)[0],(70,5))
        self.assertEqual(edge_points(shape,1)[-1],(70,60))
        target=self.project/"labels.json"
        self.store.export(target)
        data=json.loads(target.read_text("utf8"))["images"][0]
        self.assertEqual(len(data["polygons"]),1)
        self.assertEqual([s["line_type"] for s in data["lines"]],["straight","curve","straight","curve"])
        self.assertTrue(all(s["polygon_id"]==shape_id for s in data["lines"]))
        ring=data["polygons"][0]["boundary"]
        self.assertEqual(ring[0],ring[-1])
        self.assertIn([75,18],ring)
        self.editor.set_edge(shape_id,1,"straight")
        self.assertEqual(self.editor.shapes[0]["edges"][1],{"line_type":"straight","relays":[]})
        self.assertTrue(self.editor.undo())
        self.assertEqual(self.reopen().shapes[0]["edges"][1]["relays"],[[75,18],[83,34]])

    def test_invalid_drafts_do_not_write_or_replace_good_content(self):
        curve=Draft("curve")
        curve.click((1,1));curve.click((5,7))
        with self.assertRaises(ValueError):
            curve.finish(self.editor)
        self.assertEqual(len(curve.points),2)
        with closing(sqlite3.connect(self.store.path)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM revisions").fetchone()[0],0)
        sid=self.editor.add_polygon([(10,10),(75,10),(75,55),(10,55)])
        before=self.editor.generation
        for points in [[(0,0),(2,2),(3,3)],[(8,4),(20,5),(8,20),(18,0)]]:
            with self.assertRaises(ValueError):
                self.editor.add_polygon(points)
        with self.assertRaises(ValueError):
            self.editor.set_edge(sid,0,"curve",[(33,66)])
        with self.assertRaises(ValueError):
            self.editor.move_vertex(sid,0,(121,80))
        self.assertEqual(self.reopen().generation,before)

    def test_undo_redo_branch_and_concurrent_aba(self):
        stale=self.reopen()
        first=self.editor.add_line("straight",[(0,0),(12,10)])
        self.assertTrue(self.editor.undo())
        self.assertTrue(self.reopen().can_redo)
        with self.assertRaisesRegex(ValueError,"reload"):
            stale.add_line("straight",[(0,1),(2,9)])
        self.assertTrue(self.editor.redo())
        self.editor.delete(first)
        self.assertEqual(self.store.counts(),{})
        self.assertTrue(self.editor.undo())
        self.editor.add_line("straight",[(1,6),(3,4)])
        self.assertFalse(self.reopen().can_redo)
        self.assertEqual(self.store.counts(),{self.item:2})
        with self.assertRaisesRegex(ValueError,"source"):
            self.reopen("different-image")

    def test_curve_stays_in_image_and_preserves_every_anchor(self):
        points=[(0,0),(0,60),(30,80),(120,80)]
        path=curve_points(points)
        self.assertEqual([p for p in path if p in points],points)
        self.assertTrue(all(0<=x<=120 and 0<=y<=80 for x,y in path))

    def test_single_accept_then_batch_undo_and_restart_idempotence(self):
        roofs = [roof("auto-1",3,5,20,23),roof("auto-2",25,10,55,35),roof("auto-3",68,12,90,33)]
        self.assertEqual(len(self.editor.available_proposals(roofs)),3)
        self.assertEqual(self.store.counts(),{})
        first, = self.editor.accept_proposals(roofs,["auto-2"])
        self.assertEqual(self.editor.shapes[0]["id"],first)
        self.assertEqual(len(self.editor.accept_proposals(roofs)),2)
        self.assertEqual(self.editor.generation,2)
        self.assertEqual(self.reopen().accept_proposals(roofs),[])
        self.editor.undo()
        self.assertEqual([s["proposal_id"] for s in self.reopen().shapes],["auto-2"])
        self.editor.redo()
        self.assertEqual(self.reopen().available_proposals(roofs),set())

    def test_adopted_geometry_edits_remain_linked_and_clustered_holes_export(self):
        donut = roof("auto-donut",5,3,115,75,[rectangle(20,15,52,58),rectangle(67,10,95,45)])
        island = roof("auto-island",24,24,48,48)
        local, = self.editor.accept_proposals(donut)
        self.editor.move_vertex(local,1,[114,2])
        self.editor.move_vertex(local,0,[21,14],hole_index=0)
        self.editor.set_edge(local,0,"curve",[[34,12]],hole_index=0)
        self.editor.move_relay(local,0,0,[33,13],hole_index=0)
        with self.assertRaisesRegex(ValueError,"Hole"):
            self.editor.move_vertex(local,0,[2,13],hole_index=0)
        self.assertTrue(self.reopen().shapes[0]["user_modified"])
        self.assertEqual(self.editor.proposal_statuses([donut,island]),
                         {"auto-donut":"adopted","auto-island":"available"})
        self.assertEqual(self.editor.accept_proposals(donut),[])
        self.editor.accept_proposals(island)
        target=self.project/"labels.json"
        self.store.export(target)
        item=json.loads(target.read_text("utf8"))["images"][0]
        outer=next(p for p in item["polygons"] if p["proposal_id"]=="auto-donut")
        self.assertTrue(outer["user_modified"])
        self.assertEqual(outer["method"],"test-trace")
        self.assertEqual(len(outer["holes"]),2)
        self.assertIn([33,13],outer["holes"][0]["boundary"])
        for hole in outer["holes"]:
            self.assertEqual(hole["boundary"][0],hole["boundary"][-1])
        edges=[e for e in item["lines"] if e["polygon_id"]==local]
        self.assertEqual(len(edges),12)
        self.assertEqual([e["hole_index"] for e in edges if e["ring_role"]=="hole"],[0]*4+[1]*4)
        self.assertEqual(len({e["id"] for e in edges}),len(edges))

    def test_manual_lasso_blocks_a_matching_roof_and_keeps_separate_neighbors(self):
        self.editor.add_polygon(rectangle(10,10,40,40)["vertices"],"overlay",method="magnetic_lasso")
        existing=self.editor.shapes.copy()
        suggestions=[roof("auto-same",11,9,41,39),roof("auto-neighbor",40,9,66,39)]
        self.assertEqual(self.editor.proposal_statuses(suggestions),
                         {"auto-same":"manual_overlap","auto-neighbor":"available"})
        self.assertEqual(len(self.editor.accept_proposals(suggestions)),1)
        self.assertEqual(existing,self.editor.shapes[:1])
        target=self.project/"labels.json"
        self.store.export(target)
        polygon=json.loads(target.read_text("utf8"))["images"][0]["polygons"][0]
        self.assertEqual((polygon["origin"],polygon["method"],polygon["source_layer"]),
                         ("manual","magnetic_lasso","overlay"))

    def test_bad_holes_or_mismatched_source_cannot_partially_commit(self):
        first=roof("good",0,0,10,10)
        bad=roof("bad",70,10,97,38,[rectangle(75,20,100,30)])
        with self.assertRaisesRegex(ValueError,"Hole"):
            self.editor.accept_proposals([first,bad])
        self.assertFalse(self.reopen().can_undo)
        with self.assertRaisesRegex(ValueError,"source"):
            self.editor.accept_proposals({**first,"source_digest":"old-pair"})
        with self.assertRaisesRegex(ValueError,"Unknown"):
            self.editor.accept_proposals([first],["nonexistent"])
        self.assertEqual(self.store.counts(),{})

    def test_magnetic_refit_first_and_closing_edges_preserves_other_curves(self):
        sid=self.editor.add_polygon(rectangle(12,12,66,58)["vertices"])
        self.editor.set_edge(sid,1,"curve",[[70,32]])
        original=self.editor.shapes.copy()
        path=[[12,12],[32,10],[43,13],[66,12]]
        self.editor.replace_edge_path(sid,0,path)
        shape=self.editor.shapes[0]
        self.assertEqual(shape["vertices"],[*path,[66,58],[12,58]])
        self.assertEqual(shape["edges"][3],original[0]["edges"][1])
        for i in range(3):
            self.assertEqual(edge_points(shape,i),[tuple(path[i]),tuple(path[i+1])])
        self.editor.undo()
        self.assertEqual(self.editor.shapes,original)
        self.editor.replace_edge_path(sid,3,[[12,58],[9,40],[11,27],[12,12]])
        shape=self.editor.shapes[0]
        self.assertEqual(shape["vertices"],[*original[0]["vertices"],[9,40],[11,27]])
        self.assertEqual(edge_points(shape,5)[-1],(12,12))
        self.assertEqual(shape["edges"][:3],original[0]["edges"][:3])
        self.assertEqual(self.reopen().shapes,self.editor.shapes)

    def test_magnetic_hole_refit_rejects_bad_path_atomically_and_exports(self):
        proposal=roof("auto-donut",3,3,110,76,[rectangle(20,20,78,57)])
        sid,=self.editor.accept_proposals(proposal)
        before=self.editor.shapes.copy()
        for invalid in (
            [[78,20],[48,14],[20,20]],  # opposite order
            [[20,20],[49,4],[112,3],[78,20]],  # crosses outside the exterior
            [[20,20],[44,22],[44,22],[78,20]]
        ):
            with self.assertRaises(ValueError):
                self.editor.replace_edge_path(sid,0,invalid,hole_index=0)
        self.assertEqual(self.reopen().shapes,before)
        self.assertEqual(self.editor.generation,1)
        self.editor.replace_edge_path(sid,0,[[20,20],[47,15],[78,20]],hole_index=0)
        shape=self.editor.shapes[0]
        self.assertEqual(shape["vertices"],before[0]["vertices"])
        self.assertEqual(shape["holes"][0]["vertices"][:3],[[20,20],[47,15],[78,20]])
        self.assertTrue(shape["user_modified"])
        target=self.project/"magnetic-edge.json"
        self.store.export(target)
        data=json.loads(target.read_text("utf8"))["images"][0]
        edits=[line for line in data["lines"] if "edit_method" in line]
        self.assertEqual(len(edits),2)
        self.assertTrue(all(line["hole_index"]==0 and line["edit_method"]=="magnetic_lasso" for line in edits))
        self.editor.undo()
        self.assertEqual(self.editor.shapes,before)


if __name__=="__main__":
    unittest.main()
