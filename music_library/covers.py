"""Read embedded or local artwork; cache only validated thumbnails."""
import hashlib
import io
import os
import tempfile
from pathlib import Path
import mutagen
from PIL import Image, ImageOps

MAX_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 40_000_000

def candidates(path):
    path = Path(path)
    audio = mutagen.File(path)
    if audio is not None:
        pictures = sorted(getattr(audio, "pictures", []), key=lambda p: p.type != 3)
        for picture in pictures:
            yield picture.data
        tags = audio.tags or {}
        if hasattr(tags, "getall"):
            for picture in sorted(tags.getall("APIC"), key=lambda p: p.type != 3):
                yield picture.data
        for picture in tags.get("covr", []):
            yield bytes(picture)
    files = sorted(path.parent.iterdir(), key=lambda p: p.name.casefold())
    for stem in ("cover", "folder", "front", "artwork"):
        for item in files:
            if item.stem.casefold() == stem and item.suffix.lower() in (".jpg", ".jpeg", ".png") and not item.is_symlink() and item.is_file() and item.stat().st_size <= MAX_BYTES:
                with item.open("rb") as stream:
                    yield stream.read(MAX_BYTES + 1)

def cache_cover(path, cache_dir):
    cache_dir = Path(cache_dir)
    for data in candidates(path):
        if not data or len(data) > MAX_BYTES:
            continue
        try:
            with Image.open(io.BytesIO(data)) as image:
                if image.width * image.height > MAX_PIXELS:
                    continue
                image = ImageOps.exif_transpose(image)
                image.thumbnail((512, 512))
                output = io.BytesIO()
                image.convert("RGB").save(output, "JPEG", quality=88)
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
        cache_dir.mkdir(parents=True, exist_ok=True)
        target = cache_dir / (hashlib.sha256(data).hexdigest() + ".jpg")
        if not target.exists():
            fd, name = tempfile.mkstemp(dir=cache_dir)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(output.getvalue())
                os.replace(name, target)
            finally:
                if os.path.exists(name):
                    os.unlink(name)
        return target
    return None
