"""Portable, private Music Library export. No network or original-file writes."""
import hashlib
import json
import os
import struct
import tempfile
from pathlib import Path
from .mobile_manifest import snapshot

MAGIC = b"ASLIB001"
MAX_MANIFEST = 32 * 1024 * 1024
MIMES = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac",
         ".wav": "audio/wav", ".flac": "audio/flac", ".aiff": "audio/aiff",
         ".aif": "audio/aiff", ".mp4": "audio/mp4"}


def export(catalog, destination, track_ids=None, artwork=None):
    """Export all, or the selected track IDs; skip unavailable/unsupported files."""
    destination = Path(destination)
    if destination.suffix.lower() != ".aslibrary":
        raise ValueError("Estensione richiesta: .aslibrary")
    manifest = snapshot(catalog)
    selected = None if track_ids is None else set(track_ids)
    locations = {}
    with catalog.connect() as c:
        for row in c.execute("SELECT track_id,path,digest FROM locations WHERE available=1 ORDER BY id"):
            locations.setdefault(row["track_id"], []).append((Path(row["path"]), row["digest"]))
    if any(p.resolve() == destination.resolve() for rows in locations.values() for p, _ in rows):
        raise ValueError("La destinazione coincide con un audio originale")
    tracks = []
    skipped = 0
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".aslibrary-", delete=False) as out:
            temp = Path(out.name)
            out.write(MAGIC)
            for track in manifest["tracks"]:
                if selected is not None and track["id"] not in selected:
                    continue
                found = next(((p, d) for p,d in locations.get(track["id"], [])
                              if p.suffix.lower() in MIMES and p.is_file()), None)
                if found is None:
                    skipped += 1
                    continue
                path, expected_digest = found
                start = out.tell()
                digest = hashlib.sha256()
                with path.open("rb") as stream:
                    before = os.fstat(stream.fileno())
                    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                        out.write(chunk)
                        digest.update(chunk)
                    after = os.fstat(stream.fileno())
                size = out.tell() - start
                if size == 0 or size != before.st_size or before.st_mtime_ns != after.st_mtime_ns or before.st_size != after.st_size or (expected_digest and digest.hexdigest() != expected_digest):
                    raise ValueError(f"File cambiato durante l'esportazione: {path.name}. Aggiorna il catalogo.")
                item = dict(track, name=path.name, offset=start, size=size,
                            mime=MIMES[path.suffix.lower()], digest=digest.hexdigest())
                if artwork:
                    image = artwork(track["id"])
                    if image and image.startswith("data:image/jpeg;base64,") and len(image) <= 1400000:
                        import base64
                        data = base64.b64decode(image.split(",", 1)[1], validate=True)
                        if data.startswith(b"\xff\xd8"):
                            item.update(cover_offset=out.tell(), cover_size=len(data))
                            out.write(data)
                tracks.append(item)
            if not tracks:
                raise ValueError("Nessun brano disponibile da esportare")
            available = {t["id"] for t in tracks}
            playlists = []
            for p in manifest["playlists"]:
                ids = [i for i in p["track_ids"] if i in available]
                if ids:
                    playlists.append(dict(p, track_ids=ids))
            payload = json.dumps({"version": 1, "tracks": tracks, "playlists": playlists},
                                 ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
            if len(payload) > MAX_MANIFEST:
                raise ValueError("Pacchetto troppo grande: esporta una selezione più piccola")
            out.write(payload)
            out.write(struct.pack("<I", len(payload)))
            out.write(MAGIC)
        os.replace(temp, destination)
        return {"exported": len(tracks), "skipped": skipped, "playlists": len(playlists)}
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
