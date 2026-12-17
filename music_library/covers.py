"""Read embedded or local artwork; cache only validated thumbnails."""
import hashlib
import io
import os
import tempfile
from pathlib import Path
from tinytag import TinyTagException
from .metadata import read_tag
from PIL import Image, ImageOps

MAX_BYTES = 20 * 1024 * 1024
MAX_PIXELS = 40_000_000

def candidates(path):
    path = Path(path)
    try:
        images = read_tag(path, image=True, duration=False).images
    except (TinyTagException, ValueError):
        images = None
    if images is not None:
        for pic in (images.front_cover, images.back_cover, images.media):
            if pic is not None:
                yield pic.data
        for pictures in images.other.values():
            for pic in pictures:
                yield pic.data
    files = sorted(path.parent.iterdir(), key=lambda p: p.name.casefold())
    for stem in ("cover", "folder", "front", "artwork"):
        for item in files:
            if item.stem.casefold() == stem and item.suffix.lower() in (".jpg", ".jpeg", ".png") and not item.is_symlink() and item.is_file() and item.stat().st_size <= MAX_BYTES:
                with item.open("rb") as stream:
                    yield stream.read(MAX_BYTES + 1)
    # AudioStudio Release Organizer names the cover 00-artist-release-... .
    # Only use a unique candidate; folders with several covers need review.
    numbered = [item for item in files if item.name.startswith(("00-", "00_"))
                and item.suffix.lower() in (".jpg", ".jpeg", ".png")
                and not item.is_symlink() and item.is_file() and item.stat().st_size <= MAX_BYTES]
    if len(numbered) == 1:
        with numbered[0].open("rb") as stream:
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
