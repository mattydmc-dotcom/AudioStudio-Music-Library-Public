"""User corrections, independent of imported tags and automatic analysis."""
import math
import re

_UNSET = object()

def correct(catalog, track_id, bpm=_UNSET, camelot=_UNSET):
    if bpm is not _UNSET and bpm is not None and (isinstance(bpm,bool) or not isinstance(bpm,(int,float)) or not math.isfinite(bpm) or bpm <= 0):
        raise ValueError("BPM non valido")
    if camelot is not _UNSET and camelot is not None and (not isinstance(camelot,str) or not re.fullmatch(r"(?:[1-9]|1[0-2])[AB]",camelot)):
        raise ValueError("Tonalità Camelot non valida")
    with catalog.connect() as c:
        c.execute("CREATE TABLE IF NOT EXISTS analysis_corrections(track_id TEXT PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,bpm REAL,camelot TEXT)")
        c.execute("BEGIN IMMEDIATE") if not c.in_transaction else None
        previous = c.execute("SELECT bpm,camelot FROM analysis_corrections WHERE track_id=?", (track_id,)).fetchone()
        if bpm is _UNSET: bpm = previous[0] if previous else None
        if camelot is _UNSET: camelot = previous[1] if previous else None
        c.execute("INSERT INTO analysis_corrections VALUES(?,?,?) ON CONFLICT(track_id) DO UPDATE SET bpm=excluded.bpm,camelot=excluded.camelot",(track_id,bpm,camelot))
    return {"bpm":bpm,"camelot":camelot}

def scale_bpm(catalog, track_id, current_bpm, factor, camelot=_UNSET):
    if factor not in (0.5,2):
        raise ValueError("Fattore non valido")
    if isinstance(current_bpm,bool) or not isinstance(current_bpm,(int,float)):
        raise ValueError("BPM non valido")
    return correct(catalog,track_id,current_bpm*factor,camelot)
