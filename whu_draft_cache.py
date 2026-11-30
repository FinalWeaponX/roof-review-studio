"""Precompute or retrieve reviewable WHU mask proposals, apart from accepted labels."""
import argparse
import hashlib
import json
import sqlite3
import zlib
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from whu_pair_source import WHUPairSource


CACHE_NAME = "mask-proposals.sqlite"
SCHEMA = """CREATE TABLE IF NOT EXISTS proposals(
    item_id TEXT PRIMARY KEY, source_digest TEXT NOT NULL, algorithm TEXT NOT NULL,
    objects INTEGER NOT NULL, straight INTEGER NOT NULL, curves INTEGER NOT NULL,
    relays INTEGER NOT NULL, holes INTEGER NOT NULL, payload BLOB NOT NULL)"""


@lru_cache(maxsize=1)
def algorithm_key():
    import whu_auto_trace
    return hashlib.sha256(Path(whu_auto_trace.__file__).read_bytes()).hexdigest()


def _record(item_id, digest, shapes):
    straight = curves = relays = holes = 0
    for shape in shapes:
        holes += len(shape.get("holes", ()))
        for ring in (shape, *shape.get("holes", ())):
            for edge in ring["edges"]:
                if edge["line_type"] == "straight":
                    straight += 1
                else:
                    curves += 1
                    relays += len(edge["relays"])
    raw = json.dumps(shapes, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    return (item_id, digest, algorithm_key(), len(shapes), straight, curves, relays, holes, zlib.compress(raw))


def get_proposals(project_dir, item_id, source_digest, mask):
    """Use a verified, matching source/algorithm entry or trace the open mask on demand."""
    from whu_auto_trace import trace_mask
    path = Path(project_dir).resolve() / CACHE_NAME
    if path.is_file():
        try:
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=0.25)) as db:
                row = db.execute("SELECT payload FROM proposals WHERE item_id=? AND source_digest=? AND algorithm=?",
                                 (item_id, source_digest, algorithm_key())).fetchone()
            if row:
                return json.loads(zlib.decompress(row[0]))
        except (sqlite3.Error, ValueError, zlib.error):
            pass  # A damaged or unavailable optional cache must never block manual review.
    return trace_mask(mask)


def _open_worker(project):
    global _worker_source
    _worker_source = WHUPairSource(project)


def _trace_item(item_id):
    from whu_auto_trace import trace_mask
    frame = _worker_source.frame(item_id)
    return _record(item_id, frame["source_digest"], trace_mask(frame["mask"]))


def precompute(project, workers=8):
    project = Path(project).resolve()
    with WHUPairSource(project) as source:
        items = source.items()
    with closing(sqlite3.connect(project / CACHE_NAME, timeout=30)) as db:
        db.execute(SCHEMA)
        db.commit()
        cached = dict(db.execute("SELECT item_id,source_digest FROM proposals WHERE algorithm=?", (algorithm_key(),)))
        pending = [row["item_id"] for row in items if cached.get(row["item_id"]) != row["source_digest"]]
        processed = len(items) - len(pending)
        if pending:
            with ProcessPoolExecutor(max_workers=workers, initializer=_open_worker, initargs=(project,)) as pool:
                for entry in pool.map(_trace_item, pending, chunksize=6):
                    db.execute("INSERT OR REPLACE INTO proposals VALUES (?,?,?,?,?,?,?,?,?)", entry)
                    processed += 1
                    if processed % 64 == 0:
                        db.commit()
                    if processed % 512 == 0:
                        print(f"{processed:,}/{len(items):,}", flush=True)
                db.commit()
        print(f"{processed:,}/{len(items):,}", flush=True)
        return dict(zip(("tiles", "objects", "straight", "curves", "relays", "holes"),
                        db.execute("""SELECT count(*),coalesce(sum(objects),0),coalesce(sum(straight),0),
                            coalesce(sum(curves),0),coalesce(sum(relays),0),coalesce(sum(holes),0)
                            FROM proposals WHERE algorithm=?""", (algorithm_key(),)).fetchone()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("--workers", type=int, default=8, choices=range(1, 33), metavar="1..32")
    arguments = parser.parse_args()
    print(json.dumps(precompute(arguments.project, arguments.workers)))
