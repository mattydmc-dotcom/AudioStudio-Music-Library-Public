"""Read local audio tags without modifying source files."""
from pathlib import Path
import math
import mutagen

def read_metadata(path):
    path = Path(path)
    audio = mutagen.File(path, easy=True)
    if audio is None:
        raise ValueError("Formato audio non riconosciuto")
    tags = audio.tags or {}
    raw = None
    if path.suffix.lower() in (".wav", ".aiff", ".aif", ".mp3"):
        raw = mutagen.File(path, easy=False)
    frames = {"title":"TIT2","artist":"TPE1","album":"TALB","label":"TPUB","genre":"TCON","date":"TDRC","originaldate":"TDOR","bpm":"TBPM","initialkey":"TKEY","key":"TKEY","publisher":"TPUB"}
    def first(*keys):
        for key in keys:
            value = tags.get(key)
            if not value and raw is not None and raw.tags is not None and key in frames:
                frame = raw.tags.get(frames[key])
                value = getattr(frame, "text", None)
            if value:
                cleaned = str(value[0] if isinstance(value, (list, tuple)) else value).strip()
                if cleaned:
                    return cleaned
        return None
    def number(value):
        try:
            n = float(value)
            return n if math.isfinite(n) and n > 0 else None
        except (ValueError, TypeError):
            return None
    date = first("date", "originaldate")
    year = int(date[:4]) if date and len(date)>=4 and date[:4].isascii() and date[:4].isdigit() else None
    info = audio.info
    return {
        "title": first("title"),
        "artist": first("artist"),
        "album": first("album"),
        "label": first("label", "organization", "publisher"),
        "genre": first("genre"),
        "year": year,
        "duration": number(getattr(info, "length", None)),
        "bpm": number(first("bpm")),
        "musical_key": first("initialkey", "key"),
        "bitrate": number(getattr(info, "bitrate", None)),
        "sample_rate": number(getattr(info, "sample_rate", None)),
        "format": path.suffix.lower().lstrip("."),
    }
