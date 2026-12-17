"""Non-destructive incremental import; explicit rescans, no automatic deletion."""
from pathlib import Path
import json
from .catalog import _path_key, _sha256_file, _assert_file_signature, _file_signature
from .scanner import discover, EXTENSIONS
from .metadata import read_metadata
from .covers import cache_cover
from uuid import uuid4

def import_folder(catalog, root, cache_dir, force=False, cancelled=None, on_added=None):
    root = Path(root)
    if root.is_symlink():
        raise ValueError("Collegamento simbolico non supportato")
    root = root.resolve(strict=True)
    if root.is_file():
        if root.suffix.lower() not in EXTENSIONS:
            raise ValueError("Formato audio non supportato")
        paths = (root,)
    elif root.is_dir():
        paths = discover(root)
    else:
        raise ValueError("Percorso non valido")
    report = {"added": 0, "updated": 0, "unchanged": 0, "errors": [], "duplicates": [], "restored": 0}
    with catalog.connect() as c:
        c.execute("CREATE TABLE IF NOT EXISTS scan_signatures(path_key TEXT PRIMARY KEY, digest TEXT NOT NULL, signature TEXT NOT NULL)")
    for path in paths:
        if cancelled and cancelled():
            break
        try:
            key = _path_key(path)
            with catalog.connect() as c:
                existing = c.execute("SELECT track_id,digest,available FROM locations WHERE path_key=?", (key,)).fetchone()
                cached = c.execute("SELECT digest,signature FROM scan_signatures WHERE path_key=?", (key,)).fetchone()
            signature = _file_signature(path.stat())
            encoded = json.dumps(signature)
            if not force and existing and cached and tuple(cached) == (existing["digest"], encoded):
                with catalog.connect() as c:
                    c.execute("BEGIN IMMEDIATE")
                    _assert_file_signature(path, signature)
                    changed = c.execute("UPDATE locations SET available=1 WHERE path_key=? AND track_id=? AND digest=?", (key,existing["track_id"],existing["digest"])).rowcount
                    if changed != 1:
                        raise ValueError("Catalogo modificato durante la scansione")
                report["unchanged"] += 1
                report["restored"] += int(not existing["available"])
                continue
            digest, signature = _sha256_file(path)
            encoded = json.dumps(signature)
            if existing and existing["digest"] == digest:
                with catalog.connect() as c:
                    _assert_file_signature(path, signature)
                    c.execute("BEGIN IMMEDIATE")
                    changed = c.execute("UPDATE locations SET available=1 WHERE path_key=? AND track_id=? AND digest=?", (key,existing["track_id"],digest)).rowcount
                    if changed != 1:
                        raise ValueError("Catalogo modificato durante la scansione")
                    c.execute("INSERT OR REPLACE INTO scan_signatures VALUES(?,?,?)", (key,digest,encoded))
                report["unchanged"] += 1
                report["restored"] += int(not existing["available"])
                continue
            tags = read_metadata(path)
            cover = cache_cover(path, cache_dir)
            with catalog.connect() as c:
                c.execute("BEGIN IMMEDIATE")
                _assert_file_signature(path, signature)
                current = c.execute("SELECT track_id,digest,available FROM locations WHERE path_key=?", (key,)).fetchone()
                if (tuple(current) if current else None) != (tuple(existing) if existing else None):
                    raise ValueError("Catalogo modificato durante la scansione; riprovare")
                matches = c.execute("SELECT path FROM locations WHERE digest=? AND path_key<>?", (digest,key)).fetchall()
                if matches:
                    report["duplicates"].append({"path":str(path),"matches":[r[0] for r in matches]})
                identifier = current["track_id"] if current else uuid4().hex
                values = (tags["title"] or path.stem, tags["artist"] or "", tags["album"] or "", tags["label"] or "", tags["genre"] or "", tags["year"], tags["duration"])
                if current:
                    c.execute("UPDATE tracks SET title=?,artist=?,album=?,label=?,genre=?,year=?,duration=? WHERE id=?", (*values,identifier))
                    c.execute("UPDATE locations SET digest=?,available=1 WHERE path_key=?", (digest,key))
                else:
                    c.execute("INSERT INTO tracks(title,artist,album,label,genre,year,duration,id) VALUES(?,?,?,?,?,?,?,?)", (*values,identifier))
                    c.execute("INSERT INTO locations(track_id,path,path_key,digest) VALUES(?,?,?,?)", (identifier,str(path),key,digest))
                    c.execute("INSERT INTO user_metadata(track_id) VALUES(?)", (identifier,))
                c.execute("CREATE TABLE IF NOT EXISTS imported_details(track_id TEXT PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,bpm REAL,musical_key TEXT,bitrate REAL,sample_rate REAL,format TEXT,cover TEXT)")
                c.execute("INSERT INTO imported_details VALUES(?,?,?,?,?,?,?) ON CONFLICT(track_id) DO UPDATE SET bpm=excluded.bpm,musical_key=excluded.musical_key,bitrate=excluded.bitrate,sample_rate=excluded.sample_rate,format=excluded.format,cover=excluded.cover", (identifier,tags["bpm"],tags["musical_key"],tags["bitrate"],tags["sample_rate"],tags["format"],cover.name if cover else None))
                c.execute("INSERT OR REPLACE INTO scan_signatures VALUES(?,?,?)", (key,digest,encoded))
            report["updated" if existing else "added"] += 1
            # Notify only after the new recording is committed. Never queue a
            # duplicate, a rescan, a restored file or a complete recording.
            if on_added and not existing and not matches and tags["artist"] and (tags["title"] or path.stem):
                if not cover or any(not tags[field] for field in ("album","label","genre","year")):
                    try:
                        on_added(identifier,digest)
                    except Exception:
                        report["ai_queue_errors"]=report.get("ai_queue_errors",0)+1
        except Exception as exc:
            report["errors"].append({"path":str(path),"error":str(exc)})
    return report
