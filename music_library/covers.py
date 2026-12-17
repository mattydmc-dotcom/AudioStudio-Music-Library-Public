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

def cache_image(data, cache_dir):
    """Validate actual image bytes and store a bounded JPEG thumbnail."""
    cache_dir = Path(cache_dir)
    if not data or len(data)>MAX_BYTES:
        return None
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > MAX_PIXELS:
                return None
            image=ImageOps.exif_transpose(image)
            image.thumbnail((512,512))
            output=io.BytesIO()
            image.convert("RGB").save(output,"JPEG",quality=88)
    except (OSError,ValueError,Image.DecompressionBombError):
        return None
    cache_dir.mkdir(parents=True,exist_ok=True)
    target=cache_dir/(hashlib.sha256(data).hexdigest()+".jpg")
    if not target.exists():
        fd,name=tempfile.mkstemp(dir=cache_dir)
        try:
            with os.fdopen(fd,"wb") as stream:
                stream.write(output.getvalue())
            os.replace(name,target)
        finally:
            if os.path.exists(name):
                os.unlink(name)
    return target

def cache_cover(path, cache_dir):
    for data in candidates(path):
        target=cache_image(data,cache_dir)
        if target:
            return target
    return None

def import_missing_cover(catalog,track_id,path,cache_dir):
    """Attach an explicitly chosen image to a track with no artwork."""
    path=Path(path)
    if not path.is_file() or path.stat().st_size>MAX_BYTES:
        raise ValueError("Immagine mancante o troppo grande (massimo 20 MB)")
    with path.open("rb") as stream:
        target=cache_image(stream.read(MAX_BYTES+1),cache_dir)
    if not target:
        raise ValueError("Immagine non valida")
    with catalog.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        if not c.execute("SELECT 1 FROM tracks WHERE id=?",(track_id,)).fetchone():
            raise ValueError("Brano non presente")
        result=c.execute("""INSERT INTO imported_details(track_id,cover) VALUES(?,?)
            ON CONFLICT(track_id) DO UPDATE SET cover=excluded.cover
            WHERE imported_details.cover IS NULL OR imported_details.cover=''""",(track_id,target.name))
        if not result.rowcount:
            raise ValueError("Il brano ha già una copertina")
    return {"updated":1}
