"""Read local audio tags without modifying source files or requiring FFmpeg."""
from pathlib import Path
import math
from tinytag import TinyTag

AAC_RATES = (96000, 88200, 64000, 48000, 44100, 32000, 24000,
             22050, 16000, 12000, 11025, 8000, 7350)

def _aac_header(path):
    with path.open("rb") as stream:
        return stream.read(10)

def _raw_aac(path):
    return path.suffix.lower() == ".aac" and _aac_header(path)[4:8] != b"ftyp"

def _aac_id3_offset(header):
    if not header.startswith(b"ID3"):
        return 0
    if len(header) != 10 or any(b & 0x80 for b in header[6:10]):
        raise ValueError("Tag ID3 AAC non valido")
    size = 0
    for b in header[6:10]:
        size = (size << 7) | b
    return 10 + size + (10 if header[3] == 4 and header[5] & 0x10 else 0)

def _aac_info(path):
    """Read ADTS framing (not decode audio); reject truncated or invalid frames."""
    with path.open("rb") as stream:
        header = stream.read(10)
        offset = _aac_id3_offset(header)
        stream.seek(0, 2)
        end = stream.tell()
        stream.seek(offset)
        rate, samples, payload_bytes = None, 0, 0
        while stream.tell() < end:
            pos = stream.tell()
            h = stream.read(7)
            if h.startswith(b"TAG") and end - pos == 128:
                break  # optional trailing ID3v1
            if len(h) != 7 or h[0] != 255 or h[1] & 0xf6 != 0xf0:
                raise ValueError("Flusso AAC ADTS non valido")
            index = (h[2] >> 2) & 15
            if index >= len(AAC_RATES):
                raise ValueError("Frequenza AAC non riconosciuta")
            current_rate = AAC_RATES[index]
            if rate is not None and current_rate != rate:
                raise ValueError("Frequenza AAC variabile non supportata")
            rate = current_rate
            size = ((h[3] & 3) << 11) | (h[4] << 3) | (h[5] >> 5)
            if size <= (7 if h[1] & 1 else 9) or pos + size > end:
                raise ValueError("Frame AAC incompleto")
            samples += 1024 * ((h[6] & 3) + 1)
            payload_bytes += size
            stream.seek(pos + size)
        if not samples or not rate:
            raise ValueError("Nessun frame AAC disponibile")
    duration = samples / rate
    return duration, payload_bytes * 8 / duration, rate

def read_tag(path, *, image=False, duration=True):
    path = Path(path)
    if _raw_aac(path):
        if not _aac_header(path).startswith(b"ID3"):
            return TinyTag()
        with path.open("rb") as stream:
            # Explicitly read just the ID3 tag, not the ADTS stream as MP3.
            return TinyTag.get(filename="audio.mp3", file_obj=stream, duration=False, image=image)
    if path.suffix.lower() == ".aac":
        with path.open("rb") as stream:
            return TinyTag.get(filename="audio.m4a", file_obj=stream, duration=duration, image=image)
    return TinyTag.get(path, duration=duration, image=image)

def _first(*values):
    for value in values:
        if isinstance(value, (list, tuple)):
            value = _first(*value)
        if value is not None:
            clean = str(value).strip()
            if clean:
                return clean
    return None

def _positive(value):
    try:
        n = float(value)
        return n if math.isfinite(n) and n > 0 else None
    except (ValueError, TypeError):
        return None

def read_metadata(path):
    path = Path(path)
    tag = read_tag(path)
    other = {k.casefold().replace(" ", "_"): v for k, v in tag.other.items()}
    def extra(*keys):
        return _first(*(other.get(key) for key in keys))
    date = _first(tag.year, extra("originaldate", "original_date", "originalyear", "original_year"))
    year = int(date[:4]) if date and len(date)>=4 and date[:4].isascii() and date[:4].isdigit() else None
    duration = _positive(tag.duration)
    bitrate = _positive(tag.bitrate)
    sample_rate = _positive(tag.samplerate)
    # TinyTag reports kbit/s; the catalog stores bit/s.
    bitrate = bitrate * 1000 if bitrate is not None else None
    if _raw_aac(path):
        duration, bitrate, sample_rate = _aac_info(path)
    if duration is None and sample_rate is None:
        raise ValueError("Formato audio non riconosciuto o file audio non valido")
    return {
        "title": _first(tag.title),
        "artist": _first(tag.artist),
        "album": _first(tag.album),
        "label": extra("label", "organization", "organisation", "publisher"),
        "genre": _first(tag.genre),
        "year": year,
        "duration": duration,
        "bpm": _positive(extra("bpm", "tempo")),
        "musical_key": extra("initial_key", "initialkey", "key", "musical_key"),
        "bitrate": bitrate,
        "sample_rate": sample_rate,
        "format": path.suffix.lower().lstrip("."),
    }
