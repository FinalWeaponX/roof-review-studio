"""Read original WHU aerial image/raster pairs from an indexed ZIP or extracted tree."""
import argparse
from collections import Counter, namedtuple
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import tempfile
import threading
import zipfile

from PIL import Image


APPLICATION_ID = 0x57485550
SCHEMA_VERSION = 1
EXPECTED = {"train": 4736, "val": 1036, "test": 2416}
SPLITS = {"train":"train", "training":"train", "val":"val", "validation":"val",
          "test":"test", "testing":"test"}
LAYERS = {"image":"Image", "images":"Image", "label":"Mask", "labels":"Mask",
          "mask":"Mask", "masks":"Mask"}
DATASET_NAME = "WHU Aerial Building Dataset"
Member = namedtuple("Member", "filename")
PUBLIC_FIELDS = "item_id,split,name,width,height,foreground_pixels,source_digest"


def _ro(path):
    return Path(path).resolve().as_uri() + "?mode=ro"


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _file_sha(path):
    with Path(path).open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(block)
        return digest.hexdigest()


def _atomic_json(path, value):
    name = None
    try:
        with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8",
                                         suffix=".tmp", delete=False) as out:
            name = out.name
            json.dump(value, out, ensure_ascii=False, indent=2)
            out.write("\n")
        os.replace(name, path)
    finally:
        if name:
            Path(name).unlink(missing_ok=True)


def _natural(name):
    return tuple((1, int(token)) if token.isdigit() else (0, token.casefold())
                 for token in re.split(r"(\d+)", name))


def paired_assets(assets):
    """Pair a sequence of entries with .filename by split and original basename."""
    groups = {}
    for asset in assets:
        path = PurePosixPath(asset.filename.replace("\\", "/"))
        if path.suffix.lower() not in {".tif", ".tiff", ".png"} or len(path.parts) < 3:
            continue
        folders = [part.lower() for part in path.parts[:-1]]
        split = next((SPLITS[word] for word in reversed(folders) if word in SPLITS), None)
        layer = next((LAYERS[word] for word in reversed(folders) if word in LAYERS), None)
        if split and layer:
            pair = groups.setdefault((split, path.stem), {})
            if layer in pair:
                raise ValueError(f"Duplicate tile: {split}/{path.stem}/{layer}")
            pair[layer] = asset
    if not groups:
        raise ValueError("No paired aerial images and masks in train, val or test folders.")
    absent = [key for key,pair in groups.items() if pair.keys() != {"Image","Mask"}]
    if absent:
        raise ValueError(f"Missing an image or mask for {len(absent)} tiles, including {absent[:3]}.")
    return groups


def _pairs(names):
    return {key: (parts["Image"].filename, parts["Mask"].filename)
            for key, parts in paired_assets(Member(name) for name in names).items()}


class _SourceFiles:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.archive = None if self.path.is_dir() else zipfile.ZipFile(self.path)
        self.directory_pairs = None

    def pairs(self):
        if self.archive:
            return _pairs(i.filename for i in self.archive.infolist() if not i.is_dir())
        if self.directory_pairs is None:
            names = (p.relative_to(self.path).as_posix() for p in self.path.rglob("*")
                     if p.suffix.lower() in {".png", ".tif", ".tiff"} and p.is_file())
            self.directory_pairs = _pairs(names)
        return self.directory_pairs

    def read(self, names, *, key=None):
        if self.archive:
            return tuple(self.archive.read(name) for name in names)
        if key is not None:
            names = self.pairs()[key]
        return tuple((self.path / name).read_bytes() for name in names)

    def close(self):
        if self.archive:
            self.archive.close()


def _images(image_bytes, mask_bytes):
    with Image.open(io.BytesIO(image_bytes)) as original:
        rgb = original.convert("RGB")
    with Image.open(io.BytesIO(mask_bytes)) as original:
        if original.mode not in {"L", "P", "1"}:
            raise ValueError("The mask must be a single-channel binary image.")
        if original.mode == "P":
            mask = Image.frombytes("L", original.size, original.tobytes())
        else:
            mask = original.convert("L")
    if mask.size != rgb.size:
        raise ValueError(f"Image size {rgb.size} differs from mask size {mask.size}.")
    hist = mask.histogram()
    if len([v for v in range(1, 256) if hist[v]]) > 1 or sum(hist[2:255]):
        raise ValueError("The source mask contains non-binary pixels.")
    if hist[1]:
        mask = mask.point([0] + [255] * 255)
    return rgb, mask, hist[1] + hist[255]


def _index_pair(files, entry):
    ordinal, (split, name), paths = entry
    image_bytes, mask_bytes = files.read(paths)
    rgb, mask, foreground = _images(image_bytes, mask_bytes)
    width, height = rgb.size
    rgb_sha = _sha(rgb.tobytes())
    mask_sha = _sha(mask.tobytes())
    source_digest = _sha(f"{width}x{height}:{rgb_sha}:{mask_sha}".encode("ascii"))
    row = (ordinal, f"whu:{split}:{name}", split, name, width, height, foreground,
           source_digest, paths[0], paths[1], _sha(image_bytes), _sha(mask_bytes), rgb_sha, mask_sha)
    return row


def build_index(source, project, *, workers=6, expected=EXPECTED, progress=None, dataset_name=None):
    """Index original image members without copying the several-gigabyte dataset."""
    source = Path(source).resolve()
    project = Path(project).resolve()
    project.mkdir(parents=True, exist_ok=True)
    index = project / "source.sqlite"
    if index.exists():
        with WHUPairSource(project) as existing:
            existing.relocate(source)
            return existing.status()
    with tempfile.TemporaryDirectory(dir=project, prefix="building-") as temporary:
        staged = Path(temporary) / "source.sqlite"
        with closing(_SourceFiles(source)) as files, closing(sqlite3.connect(staged)) as db:
            pairs = files.pairs()
            splits = dict(Counter(split for split, name in pairs))
            if expected is not None and splits != expected:
                raise ValueError(f"Unexpected split sizes: {splits}. Expected {expected}.")
            order = {split: n for n, split in enumerate(EXPECTED)}
            keys = sorted(pairs, key=lambda k: (order[k[0]], _natural(k[1]), k[1]))
            db.executescript(f"""
                PRAGMA application_id={APPLICATION_ID};
                PRAGMA user_version={SCHEMA_VERSION};
                CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE items(ordinal INTEGER PRIMARY KEY,item_id TEXT NOT NULL UNIQUE,
                    split TEXT NOT NULL,name TEXT NOT NULL,width INTEGER NOT NULL,height INTEGER NOT NULL,
                    foreground_pixels INTEGER NOT NULL,source_digest TEXT NOT NULL,
                    image_member TEXT NOT NULL,mask_member TEXT NOT NULL,
                    image_file_sha256 TEXT NOT NULL,mask_file_sha256 TEXT NOT NULL,
                    rgb_sha256 TEXT NOT NULL,mask_sha256 TEXT NOT NULL,UNIQUE(split,name));
                CREATE INDEX items_split ON items(split,ordinal);
            """)
            catalog_digest = hashlib.sha256()
            entries = ((n, key, pairs[key]) for n, key in enumerate(keys))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for row in pool.map(lambda entry: _index_pair(files, entry), entries):
                    if expected == EXPECTED and row[4:6] != (512, 512):
                        raise ValueError(f"Unexpected native tile dimensions for {row[1]}: {row[4:6]}.")
                    db.execute("INSERT INTO items VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)", row)
                    catalog_digest.update(f"{row[1]}\t{row[7]}\n".encode("utf8"))
                    if progress and ((row[0]+1) % 512 == 0 or row[0]+1 == len(keys)):
                        progress(row[0]+1, len(keys))
            name = dataset_name or (DATASET_NAME if expected == EXPECTED else "Paired aerial images and building masks")
            summary = dict(dataset=name, total=len(keys), splits=splits,
                           dimensions={f"{w}x{h}": n for w,h,n in db.execute(
                               "SELECT width,height,count(*) FROM items GROUP BY width,height")},
                           empty_masks=db.execute("SELECT count(*) FROM items WHERE foreground_pixels=0").fetchone()[0],
                           foreground_pixels=db.execute("SELECT sum(foreground_pixels) FROM items").fetchone()[0],
                           source_digest=catalog_digest.hexdigest(),
                           original_source=(source.relative_to(project).as_posix()
                                            if source.is_relative_to(project) else str(source)),
                           archive_sha256=_file_sha(source) if files.archive else None)
            db.execute("INSERT INTO metadata VALUES('manifest',?)",(json.dumps(summary,ensure_ascii=False),))
            db.commit()
            if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Index integrity check failed.")
        # The destination is an immutable catalog. An overlapping import should
        # never replace a catalog that another process published meanwhile.
        try:
            if os.name == "nt":
                # Windows rename is atomic and refuses an existing destination.
                staged.rename(index)
            else:
                os.link(staged, index)
        except FileExistsError:
            with WHUPairSource(project) as other:
                if other.status()["source_digest"] != summary["source_digest"]:
                    raise ValueError("This project already contains a different WHU index.")
    _atomic_json(project / "source-manifest.json", summary)
    return summary


class WHUPairSource:
    """Read-only tile catalog. User polygon/line labels live in a separate store."""
    def __init__(self, project_dir):
        path = Path(project_dir).resolve()
        self.project = path.parent if path.name.lower() == "source.sqlite" else path
        self.index = self.project / "source.sqlite"
        if not self.is_project(self.index):
            raise ValueError("Select a paired raster project or its source.sqlite index.")
        self._db = sqlite3.connect(_ro(self.index), uri=True, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._manifest = json.loads(self._db.execute(
            "SELECT value FROM metadata WHERE key='manifest'").fetchone()[0])
        self._source = self.project / self._manifest["original_source"]
        location = self.project / "source-location.json"
        if location.exists():
            value = json.loads(location.read_text(encoding="utf8"))
            if value["source_digest"] == self._manifest["source_digest"]:
                self._source = Path(value["path"])
        self._files = None

    @staticmethod
    def is_project(path):
        path = Path(path)
        if path.is_dir():
            path = path / "source.sqlite"
        if not path.is_file():
            return False
        try:
            with closing(sqlite3.connect(_ro(path), uri=True)) as db:
                return (db.execute("PRAGMA application_id").fetchone()[0] == APPLICATION_ID
                        and db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION)
        except (sqlite3.Error,OSError):
            return False

    @property
    def source_path(self):
        return self._source

    def available(self):
        return self._source.is_file() or self._source.is_dir()

    def status(self):
        return dict(self._manifest, source_path=str(self.source_path), available=self.available())

    def items(self, split=None, query=""):
        conditions = []
        args = []
        if split:
            conditions.append("split=?")
            args.append(split)
        if query:
            conditions.append("(instr(lower(name),lower(?))>0 OR instr(lower(item_id),lower(?))>0)")
            args.extend((query.strip(), query.strip()))
        where = " WHERE "+" AND ".join(conditions) if conditions else ""
        with self._lock:
            return [dict(r) for r in self._db.execute(
                "SELECT "+PUBLIC_FIELDS+" FROM items"+where+" ORDER BY ordinal", args)]

    def first_item(self):
        with self._lock:
            row = self._db.execute("SELECT "+PUBLIC_FIELDS+" FROM items "
                "ORDER BY foreground_pixels=0,ordinal LIMIT 1").fetchone()
            return dict(row) if row else None

    def frame(self, item_id):
        with self._lock:
            row = self._db.execute("SELECT * FROM items WHERE item_id=?", (item_id,)).fetchone()
            if row is None:
                raise KeyError(item_id)
            if not self._files:
                self._files = _SourceFiles(self.source_path)
            data = self._files.read((row["image_member"],row["mask_member"]), key=(row["split"],row["name"]))
        if (_sha(data[0]),_sha(data[1])) != (row["image_file_sha256"],row["mask_file_sha256"]):
            raise ValueError(f"The source image or mask does not match the index for {item_id}.")
        rgb, mask, _ = _images(*data)
        return dict(row, rgb=rgb, mask=mask)

    def relocate(self, source):
        """Verify replacement source before atomically changing its local path."""
        source = Path(source).resolve()
        if source.is_file() and self._manifest["archive_sha256"]:
            if _file_sha(source) != self._manifest["archive_sha256"]:
                raise ValueError("The archive checksum differs from the one recorded in the project.")
        else:
            with closing(_SourceFiles(source)) as files:
                pairs = files.pairs()
                with self._lock:
                    rows = self._db.execute("SELECT split,name,image_member,mask_member,"
                        "image_file_sha256,mask_file_sha256 FROM items").fetchall()
                if len(pairs) != len(rows):
                    raise ValueError("The number of image and mask pairs differs from the project.")
                for row in rows:
                    key = (row["split"],row["name"])
                    if key not in pairs:
                        raise ValueError(f"The selected source is missing {key}.")
                    if files.archive and pairs[key] != (row["image_member"],row["mask_member"]):
                        raise ValueError(f"The archive member paths differ from the original for {key}.")
                    img, mask = files.read(pairs[key])
                    if (_sha(img),_sha(mask)) != (row["image_file_sha256"],row["mask_file_sha256"]):
                        raise ValueError(f"The image or mask checksum differs for {key}.")
        with self._lock:
            if self._source != source:
                _atomic_json(self.project / "source-location.json",
                             dict(path=str(source),source_digest=self._manifest["source_digest"]))
            if self._files:
                self._files.close()
                self._files = None
            self._source = source

    def close(self):
        with self._lock:
            if self._files:
                self._files.close()
                self._files = None
            self._db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Original WHU ZIP or extracted directory.")
    parser.add_argument("project", type=Path)
    parser.add_argument("--workers",type=int,default=6)
    args = parser.parse_args()
    result = build_index(args.source,args.project,workers=args.workers,
                         progress=lambda n,total:print(f"{n}/{total}",flush=True))
    print(json.dumps(result,ensure_ascii=False,indent=2))
