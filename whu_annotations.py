"""Native-pixel manual roof labels, shared by the Windows editor and JSON export."""
import json
import math
import os
import sqlite3
import tempfile
import uuid
from contextlib import closing
from copy import deepcopy
from pathlib import Path

from PIL import Image, ImageDraw
from workflow import cross, draw_area, finite, intersects, point_in_ring, ring_edges


SCHEMA = "whu.manual.annotations/v2"
LAYERS = {"image", "mask", "overlay"}
LINE_TYPES = {"straight", "curve"}
CURVE_TOLERANCE = 0.2  # Native pixels, independent of display zoom.


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _point(point):
    _require(isinstance(point, (tuple, list)) and len(point) == 2 and
             all(finite(value) for value in point), "Invalid point")
    return list(point)


def _in_image(point, width, height):
    _require(0 <= point[0] <= width and 0 <= point[1] <= height,
             "Point outside the image")


def _slope(left, right, d_left, d_right):
    # Per-axis monotone cubic interpolation avoids overshooting an image border.
    if d_left * d_right <= 0:
        return 0.0
    w1, w2 = 2 * right + left, right + 2 * left
    return (w1 + w2) / (w1 / d_left + w2 / d_right)


def _mid(a, b):
    return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)


def _chord_distance(p, start, end):
    dx, dy = end[0] - start[0], end[1] - start[1]
    sq = dx * dx + dy * dy
    if not sq:
        return math.dist(p, start)
    t = max(0, min(1, ((p[0]-start[0])*dx + (p[1]-start[1])*dy) / sq))
    return math.hypot(p[0]-start[0]-t*dx, p[1]-start[1]-t*dy)


def _flatten(start, a, b, end, output):
    if max(_chord_distance(a, start, end), _chord_distance(b, start, end)) <= CURVE_TOLERANCE:
        output.append(end)
        return
    ab = _mid(a, b)
    sa, be = _mid(start, a), _mid(b, end)
    left, right = _mid(sa, ab), _mid(ab, be)
    center = _mid(left, right)
    _flatten(start, sa, left, center, output)
    _flatten(center, right, be, end, output)


def curve_points(points):
    """Smooth path through every click. Accept short drafts for previewing."""
    points = [tuple(_point(p)) for p in points]
    points = [p for i, p in enumerate(points) if i == 0 or p != points[i-1]]
    if len(points) < 3:
        return points
    intervals = [math.dist(a, b) for a, b in zip(points, points[1:])]
    slopes = [tuple((b[axis]-a[axis])/h for axis in (0, 1))
              for a, b, h in zip(points, points[1:], intervals)]
    tangents = [slopes[0]]
    for i in range(1, len(points)-1):
        tangents.append(tuple(_slope(intervals[i-1], intervals[i], slopes[i-1][j], slopes[i][j])
                              for j in (0, 1)))
    tangents.append(slopes[-1])
    path = [points[0]]
    for i, h in enumerate(intervals):
        start, end = points[i], points[i+1]
        a = tuple(start[j]+h*tangents[i][j]/3 for j in (0, 1))
        b = tuple(end[j]-h*tangents[i+1][j]/3 for j in (0, 1))
        _flatten(start, a, b, end, path)
    return path


def edge_controls(shape, index):
    edge = shape["edges"][index]
    vertices = shape["vertices"]
    return [vertices[index], *edge["relays"], vertices[(index+1) % len(vertices)]]


def edge_points(shape, index):
    controls = edge_controls(shape, index)
    if shape["edges"][index]["line_type"] == "curve":
        return curve_points(controls)
    return [tuple(p) for p in controls]


def _outline(shape):
    return [p for i in range(len(shape["edges"])) for p in edge_points(shape, i)[:-1]]


def _valid_polygon(ring):
    count = len(ring)
    _require(count >= 3 and len(set(ring)) == count, "Repeated polygon point")
    area = sum(a[0]*b[1] - a[1]*b[0] for a, b in ring_edges(ring))
    _require(abs(area) > 1.e-8, "Polygon has zero area")
    # Adjacent collinear edges may share an endpoint, but cannot double back.
    for i, point in enumerate(ring):
        a, b = ring[i-1], ring[(i+1) % count]
        dot = (a[0]-point[0])*(b[0]-point[0]) + (a[1]-point[1])*(b[1]-point[1])
        _require(cross(a, point, b) != 0 or dot <= 0, "Overlapping edges")
    segments = sorted((min(a[0],b[0]), max(a[0],b[0]), i, a, b)
                      for i,(a,b) in enumerate(ring_edges(ring)))
    active = []
    for left, right, i, a, b in segments:
        active = [s for s in active if s[0] >= left]
        for _, other, c, d in active:
            if abs(i-other) not in {1, count-1}:
                _require(not intersects(a,b,c,d), "Polygon crosses itself")
        active.append((right,i,a,b))


def _validate_path(shape, width, height, closed):
    vertices, edges = shape["vertices"], shape["edges"]
    if closed:
        _require(len(vertices) >= 3 and len(edges) == len(vertices),
                 "A polygon needs three corners")
    else:
        _require(len(vertices) == 2 and len(edges) == 1, "Invalid line")
    for point in vertices:
        _in_image(_point(point), width, height)
    for i, edge in enumerate(edges):
        style, relays = edge["line_type"], edge["relays"]
        _require(style in LINE_TYPES, "Unknown line type")
        _require((style == "straight" and not relays) or (style == "curve" and len(relays) >= 1),
                 "A curve needs a start, a relay and an end")
        for point in relays:
            _in_image(_point(point), width, height)
        controls = edge_controls(shape, i)
        _require(len({tuple(p) for p in controls}) == len(controls),
                 "Repeated point in a segment")
    if closed:
        ring = _outline(shape)
        _valid_polygon(ring)
        return ring


def _midpoints(ring):
    return [_mid(a,b) for a,b in ring_edges(ring)]


def _rings_cross(first, second):
    """A single shared corner is possible in raster rings. Shared edges and crossings are invalid."""
    for a,b in ring_edges(first):
        for c,d in ring_edges(second):
            if not intersects(a,b,c,d):
                continue
            c_side, d_side = cross(a,b,c),cross(a,b,d)
            if c_side*d_side < 0 and cross(c,d,a)*cross(c,d,b)<0:
                return True
            if c_side == d_side == 0:
                axis = 0 if a[0]!=b[0] else 1
                if max(min(a[axis],b[axis]),min(c[axis],d[axis])) < min(max(a[axis],b[axis]),max(c[axis],d[axis])):
                    return True
    return False


def _validate(shape, width, height):
    _require(shape["source_layer"] in LAYERS, "Invalid drawing layer")
    _require(shape["kind"] in {"line","polygon"}, "Invalid shape type")
    closed = shape["kind"]=="polygon"
    outside = _validate_path(shape,width,height,closed)
    holes = shape.get("holes", [])
    _require(isinstance(holes,list) and (closed or not holes), "Holes require a polygon")
    siblings = []
    for hole in holes:
        ring = _validate_path(hole,width,height,True)
        mids = _midpoints(ring)
        _require(all(point_in_ring(p,outside) for p in mids) and not _rings_cross(outside,ring),
                 "Hole outside polygon")
        for earlier, earlier_mids in siblings:
            _require(not _rings_cross(ring,earlier) and not any(point_in_ring(p,earlier) for p in mids)
                     and not any(point_in_ring(p,ring) for p in earlier_mids),
                     "Overlapping holes")
        siblings.append((ring,mids))


def _bbox(shape):
    points = shape["vertices"] + [p for edge in shape["edges"] for p in edge["relays"]]
    xs, ys = zip(*points)
    return min(xs),min(ys),max(xs),max(ys)


def _intersecting_boxes(a, b):
    return a[0]<b[2] and b[0]<a[2] and a[1]<b[3] and b[1]<a[3]


def _roof_pixels(shape, size):
    bitmap = Image.new("1",size)
    pen = ImageDraw.Draw(bitmap)
    draw_area(pen,_outline(shape),1,size)
    for hole in shape.get("holes",[]):
        draw_area(pen,_outline(hole),0,size)
    return int.from_bytes(bitmap.tobytes(),"little")


def _same_roof(first, second):
    common = (first & second).bit_count()
    # A majority IoU tolerates small differences between a hand trace and the mask.
    return common>0 and common*2 >= (first|second).bit_count()


def _record_ring(ring):
    boundary = _outline(ring)
    return {"vertices":ring["vertices"], "boundary":[*boundary,boundary[0]]}


def _provenance(shape):
    result = {"source_layer":shape["source_layer"],"origin":shape.get("origin","manual"),
              "method":shape.get("method","manual")}
    result.update((name,shape[name]) for name in ("proposal_id","clipped","user_modified") if name in shape)
    return result


def _for_export(item_id, width, height, digest, shapes):
    polygons, lines = [], []
    for shape in shapes:
        polygon = shape["kind"] == "polygon"
        source = _provenance(shape)
        holes = shape.get("holes", [])
        if polygon:
            polygons.append({"id":shape["id"], **source, **_record_ring(shape),
                             "holes":[_record_ring(hole) for hole in holes]})
        for ring_index,ring in enumerate([shape,*holes]):
            role = "hole" if ring_index else ("exterior" if polygon else None)
            prefix = shape["id"] if not ring_index else f"{shape['id']}:hole:{ring_index-1}"
            for i, edge in enumerate(ring["edges"]):
                controls = edge_controls(ring,i)
                roles = ["start"] + ["relay"] * (len(controls)-2) + ["end"]
                lines.append({"id":f"{prefix}:{i}", "shape_id":shape["id"],
                              "polygon_id":shape["id"] if polygon else None, "edge_index":i,
                              "ring_role":role, "hole_index":ring_index-1 if ring_index else None,
                              **source, "line_type":edge["line_type"],
                              **({"edit_method":edge["edit_method"]} if "edit_method" in edge else {}),
                              "points":[{"xy":xy, "role":role} for xy,role in zip(controls,roles)],
                              "path":edge_points(ring,i)})
    return {"item_id":item_id,"width":width,"height":height,"source_digest":digest,
            "polygons":polygons, "lines":lines}


class AnnotationStore:
    """Only manual edit revisions are writable; original images and masks are never opened here."""
    def __init__(self, project_dir):
        self.project = Path(project_dir).resolve()
        self.project.mkdir(parents=True, exist_ok=True)
        self.path = self.project / "manual-annotations.sqlite"
        with closing(self._connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS images(
                    item_id TEXT PRIMARY KEY, width INTEGER NOT NULL, height INTEGER NOT NULL,
                    source_digest TEXT NOT NULL, generation INTEGER NOT NULL, cursor INTEGER NOT NULL,
                    last_step INTEGER NOT NULL, n_shapes INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS revisions(
                    item_id TEXT NOT NULL REFERENCES images(item_id), step INTEGER NOT NULL,
                    shapes TEXT NOT NULL, PRIMARY KEY(item_id,step));
            """)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=12)
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def counts(self):
        with closing(self._connect()) as db:
            return dict(db.execute("SELECT item_id,n_shapes FROM images WHERE n_shapes>0"))

    def export(self, path, *, dataset="Paired aerial images and building masks"):
        """Atomic UTF-8 JSON export of current labels, with a consistent DB read snapshot."""
        target = Path(path).resolve()
        _require(target.suffix.lower() == ".json", "Choose a JSON file")
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = None
        count = 0
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf8", newline="\n",
                    dir=target.parent, prefix=target.name+".", suffix=".tmp", delete=False) as stream:
                tmp = Path(stream.name)
                header = {"schema": SCHEMA, "dataset": dataset,
                          "coordinates": "native-pixel edge coordinates, xy, top-left origin",
                          "polygon_fill": "exterior boundary minus all hole boundaries",
                          "curve": "chord-length monotone cubic through anchors; max tessellation error 0.2 px"}
                stream.write(json.dumps(header, ensure_ascii=False)[:-1]+', "images": [\n')
                with closing(self._connect()) as db:
                    rows = db.execute("""SELECT i.item_id,i.width,i.height,i.source_digest,r.shapes FROM images i
                        JOIN revisions r ON r.item_id=i.item_id AND r.step=i.cursor
                        WHERE i.n_shapes>0 ORDER BY i.item_id""")
                    for item,w,h,digest,payload in rows:
                        record = _for_export(item,w,h,digest,json.loads(payload))
                        if count:
                            stream.write(",\n")
                        json.dump(record, stream, ensure_ascii=False, allow_nan=False, separators=(",",":"))
                        count += 1
                stream.write("\n]}\n")
            os.replace(tmp,target)
        finally:
            if tmp and tmp.exists():
                tmp.unlink()
        return count


class AnnotationEditor:
    """One open image. Concurrent stale writes fail instead of overwriting another window."""
    def __init__(self, store, item_id, width, height, source_digest=""):
        _require(isinstance(item_id,str) and bool(item_id), "Missing image ID")
        _require(type(width) is int and width > 0 and type(height) is int and height > 0,
                 "Invalid native size")
        self.store, self.item_id = store,item_id
        self.width, self.height, self.source_digest = width,height,source_digest or ""
        self.reload()

    def reload(self):
        with closing(self.store._connect()) as db:
            row = db.execute("""SELECT width,height,source_digest,generation,cursor,last_step,r.shapes
                FROM images i LEFT JOIN revisions r ON i.item_id=r.item_id AND i.cursor=r.step
                WHERE i.item_id=?""",(self.item_id,)).fetchone()
        if row is None:
            self.generation = self.cursor = self.last_step = 0
            self.shapes = []
        else:
            w,h,digest,self.generation,self.cursor,self.last_step,payload = row
            _require((w,h)==(self.width,self.height) and
                     not (digest and self.source_digest and digest!=self.source_digest),
                     "Image source has changed")
            self.shapes = json.loads(payload) if self.cursor else []

    @property
    def can_undo(self):
        return self.cursor > 0

    @property
    def can_redo(self):
        return self.cursor < self.last_step

    def _lock(self, db):
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT generation FROM images WHERE item_id=?",(self.item_id,)).fetchone()
        _require((row[0] if row else 0)==self.generation,
                 "Image changed in another window; reload")

    def _save(self, shapes):
        if shapes == self.shapes:
            return
        payload = json.dumps(shapes, ensure_ascii=False, allow_nan=False, separators=(",",":"))
        step = self.cursor+1
        with closing(self.store._connect()) as db, db:
            self._lock(db)
            if self.generation == 0:
                db.execute("INSERT INTO images VALUES(?,?,?,?,0,0,0,0)",
                           (self.item_id,self.width,self.height,self.source_digest))
            db.execute("DELETE FROM revisions WHERE item_id=? AND step>?",(self.item_id,self.cursor))
            db.execute("INSERT INTO revisions VALUES(?,?,?)",(self.item_id,step,payload))
            db.execute("""UPDATE images SET cursor=?,last_step=?,n_shapes=?,generation=generation+1,
                       source_digest=CASE WHEN source_digest='' THEN ? ELSE source_digest END WHERE item_id=?""",
                       (step,step,len(shapes),self.source_digest,self.item_id))
        self.generation += 1
        self.cursor = self.last_step = step
        self.shapes = shapes

    def _travel(self, step):
        if not 0 <= step <= self.last_step:
            return False
        with closing(self.store._connect()) as db, db:
            self._lock(db)
            if step:
                payload = db.execute("SELECT shapes FROM revisions WHERE item_id=? AND step=?",
                                     (self.item_id,step)).fetchone()[0]
                shapes = json.loads(payload)
            else:
                shapes = []
            db.execute("UPDATE images SET cursor=?,n_shapes=?,generation=generation+1 WHERE item_id=?",
                       (step,len(shapes),self.item_id))
        self.generation += 1
        self.cursor,self.shapes = step,shapes
        return True

    def undo(self):
        return self._travel(self.cursor-1)

    def redo(self):
        return self._travel(self.cursor+1)

    def _append(self, kind, vertices, edges, layer, method="manual"):
        _require(method in {"manual","magnetic_lasso"}, "Invalid drawing method")
        shape = {"id":uuid.uuid4().hex, "kind":kind, "source_layer":layer, "origin":"manual","method":method,
                 "vertices":vertices,"edges":edges}
        _validate(shape, self.width, self.height)
        self._save([*self.shapes,shape])
        return shape["id"]

    def add_polygon(self, points, layer="image", method="manual"):
        points = [_point(p) for p in points]
        if len(points)>1 and points[0]==points[-1]:
            points.pop()
        edges = [{"line_type":"straight","relays":[]} for _ in points]
        return self._append("polygon",points,edges,layer,method)

    def add_line(self, kind, points, layer="image"):
        points = [_point(p) for p in points]
        _require(len(points)>=2, "Add a start and an end")
        edge = {"line_type":kind,"relays":points[1:-1]}
        return self._append("line",[points[0],points[-1]],[edge],layer)

    def _index_proposals(self, proposals):
        if isinstance(proposals,dict):
            proposals = [proposals]
        by_id = {}
        for proposal in proposals:
            key = proposal.get("id")
            _require(isinstance(key,str) and key and proposal.get("kind")=="polygon"
                     and proposal.get("origin","auto_mask")=="auto_mask" and proposal.get("source_layer")=="mask"
                     and proposal.get("ring_role","exterior")=="exterior",
                     "Expected a grouped roof suggestion")
            _require(proposal.get("item_id",self.item_id)==self.item_id and
                     (not self.source_digest or proposal.get("source_digest", self.source_digest)==self.source_digest),
                     "Suggestion is for a different source")
            _require(key not in by_id or by_id[key]==proposal, "Duplicate suggestion ID")
            by_id[key] = proposal
        return by_id

    def proposal_statuses(self, proposals):
        """Preview is read-only. Previously adopted IDs remain linked across manual vertex edits."""
        candidates = self._index_proposals(proposals)
        roofs = [shape for shape in self.shapes if shape["kind"]=="polygon"]
        linked = {shape["proposal_id"] for shape in roofs if "proposal_id" in shape}
        extents = [(shape,_bbox(shape)) for shape in roofs]
        rasters = {}
        result = {}
        for key,proposal in candidates.items():
            if key in linked:
                result[key] = "adopted"
                continue
            result[key] = "available"
            if not extents:
                continue
            bbox = _bbox(proposal)
            nearby = [shape for shape,bounds in extents if _intersecting_boxes(bbox,bounds)]
            if nearby:
                size = self.width,self.height
                pixels = _roof_pixels(proposal,size)
                for shape in nearby:
                    existing = shape["id"]
                    if existing not in rasters:
                        rasters[existing] = _roof_pixels(shape,size)
                    if _same_roof(pixels,rasters[existing]):
                        result[key] = "manual_overlap"
                        break
        return result

    def available_proposals(self, proposals):
        return {key for key,status in self.proposal_statuses(proposals).items() if status=="available"}

    def accept_proposals(self, proposals, selected_ids=None):
        """Explicit acceptance only. All newly adopted roofs go into a single undoable revision."""
        by_id = self._index_proposals(proposals)
        if selected_ids is not None:
            selected = {selected_ids} if isinstance(selected_ids,str) else set(selected_ids)
            _require(selected.issubset(by_id), "Unknown suggestion")
            by_id = {key:p for key,p in by_id.items() if key in selected}
        available = self.available_proposals(by_id.values())
        adopted = []
        for key,proposal in by_id.items():
            if key not in available:
                continue
            shape = {"id":uuid.uuid4().hex,"kind":"polygon","source_layer":"mask","origin":"auto_mask",
                     "method":proposal.get("method","mask_trace"),"proposal_id":key,"user_modified":False,
                     "clipped":bool(proposal.get("clipped",False)),
                     "vertices":deepcopy(proposal["vertices"]),"edges":deepcopy(proposal["edges"]),
                     "holes":deepcopy(proposal.get("holes",[]))}
            _validate(shape,self.width,self.height)
            adopted.append(shape)
        if adopted:
            self._save([*self.shapes,*adopted])
        return [s["id"] for s in adopted]

    def _copy_shape(self, shape_id):
        for i,shape in enumerate(self.shapes):
            if shape["id"]==shape_id:
                return i,deepcopy(shape)
        raise ValueError("Shape not found")

    def _replace(self, index, shape):
        if self.shapes[index] == shape:
            return
        _validate(shape,self.width,self.height)
        if shape.get("origin")=="auto_mask":
            shape["user_modified"] = True
        shapes = self.shapes.copy()
        shapes[index] = shape
        self._save(shapes)

    @staticmethod
    def _ring(shape,hole_index):
        if hole_index is None:
            return shape
        holes = shape.get("holes",[])
        _require(type(hole_index) is int and 0<=hole_index<len(holes), "Invalid hole")
        return holes[hole_index]

    def set_edge(self, shape_id, edge_index, kind, relays=(), hole_index=None):
        index,shape = self._copy_shape(shape_id)
        ring = self._ring(shape,hole_index)
        _require(0<=edge_index<len(ring["edges"]), "Invalid edge")
        ring["edges"][edge_index] = {"line_type":kind, "relays":[_point(p) for p in relays]}
        self._replace(index,shape)

    def replace_edge_path(self, shape_id, edge_index, points, hole_index=None):
        """Refit one polygon edge with an exact polyline and keep its two existing corners."""
        index,shape = self._copy_shape(shape_id)
        _require(shape["kind"]=="polygon", "Select a polygon edge")
        ring = self._ring(shape,hole_index)
        vertices,edges = ring["vertices"],ring["edges"]
        _require(type(edge_index) is int and 0<=edge_index<len(edges), "Invalid edge")
        path = [_point(point) for point in points]
        _require(len(path)>=2 and path[0]==vertices[edge_index] and path[-1]==vertices[(edge_index+1)%len(vertices)],
                 "Edge endpoints must remain fixed")
        if len(path)==2 and edges[edge_index]["line_type"]=="straight":
            return
        # For the closing edge, appending the interior points preserves vertex zero.
        vertices[edge_index+1:edge_index+1] = path[1:-1]
        edges[edge_index:edge_index+1] = [
            {"line_type":"straight","relays":[],"edit_method":"magnetic_lasso"} for _ in path[1:]
        ]
        self._replace(index,shape)

    def move_vertex(self, shape_id, vertex_index, point, hole_index=None):
        index,shape = self._copy_shape(shape_id)
        ring = self._ring(shape,hole_index)
        _require(0<=vertex_index<len(ring["vertices"]), "Invalid vertex")
        ring["vertices"][vertex_index] = _point(point)
        self._replace(index,shape)

    def move_relay(self, shape_id, edge_index, relay_index, point, hole_index=None):
        index,shape = self._copy_shape(shape_id)
        ring = self._ring(shape,hole_index)
        _require(0<=edge_index<len(ring["edges"]), "Invalid edge")
        relays = ring["edges"][edge_index]["relays"]
        _require(0<=relay_index<len(relays), "Invalid relay")
        relays[relay_index] = _point(point)
        self._replace(index,shape)

    def delete(self, shape_id):
        index,_ = self._copy_shape(shape_id)
        self._save(self.shapes[:index]+self.shapes[index+1:])


class Draft:
    """Transient points shared across original/mask views. A finish event adds no extra point."""
    def __init__(self, tool, layer="image"):
        _require(tool in {"polygon",*LINE_TYPES} and layer in LAYERS, "Invalid tool")
        self.tool,self.layer = tool,layer
        self.points = []

    def click(self, point):
        point = _point(point)
        if not self.points or self.points[-1]!=point:
            _require(self.tool!="straight" or len(self.points)<2,"Straight lines use two points")
            self.points.append(point)
        return self.tool=="straight" and len(self.points)==2

    def backspace(self):
        if self.points:
            self.points.pop()

    def finish(self, editor):
        if self.tool=="polygon":
            result = editor.add_polygon(self.points,self.layer)
        else:
            result = editor.add_line(self.tool,self.points,self.layer)
        self.points.clear()
        return result
