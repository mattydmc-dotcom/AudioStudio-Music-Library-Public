"""Offline analysis cache; never modifies source audio or imported metadata."""
import json
from pathlib import Path
from .catalog import _sha256_file, _assert_file_signature

def analyze_track(catalog, track_id, ffmpeg, ffprobe):
    from music_analysis import inspect_audio, ANALYSIS_VERSION
    with catalog.connect() as c:
        row = c.execute("SELECT path,digest FROM locations WHERE track_id=? AND available=1 ORDER BY id LIMIT 1",(track_id,)).fetchone()
    if not row:
        raise ValueError("Brano non disponibile")
    path = Path(row["path"])
    digest, signature = _sha256_file(path)
    if digest != row["digest"]:
        raise ValueError("File modificato: aggiornare il catalogo")
    with catalog.connect() as c:
        cached = c.execute("SELECT payload FROM analysis_cache WHERE digest=? AND version=?",(digest,ANALYSIS_VERSION)).fetchone()
    if cached:
        with catalog.connect() as c:
            _assert_file_signature(path,signature)
            if not c.execute("SELECT 1 FROM locations WHERE track_id=? AND path=? AND digest=? AND available=1",(track_id,str(path),digest)).fetchone():
                raise ValueError("Catalogo modificato durante l'analisi")
        return json.loads(cached[0])
    result = inspect_audio(path,ffmpeg,ffprobe,disk_backed=None)
    payload = json.dumps(result,allow_nan=False)
    with catalog.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        _assert_file_signature(path,signature)
        if not c.execute("SELECT 1 FROM locations WHERE track_id=? AND path=? AND digest=? AND available=1",(track_id,str(path),digest)).fetchone():
            raise ValueError("Catalogo modificato durante l'analisi")
        c.execute("INSERT OR IGNORE INTO analysis_cache VALUES(?,?,?)",(digest,ANALYSIS_VERSION,payload))
    return result
