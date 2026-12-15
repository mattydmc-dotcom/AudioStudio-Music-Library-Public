"""Explicit artwork preview; no persistent storage or credential forwarding."""
from io import BytesIO
from urllib.parse import urlsplit
from urllib.request import Request, build_opener
from PIL import Image, ImageOps
from .discogs_provider import NoRedirect

MAX_BYTES = 8_000_000
MAX_PIXELS = 20_000_000

def preview(url, opener=None):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc != "i.discogs.com":
        raise ValueError("Indirizzo copertina non consentito")
    request = Request(url, headers={"User-Agent":"AudioStudioMusicLibrary/0.1","Accept":"image/jpeg,image/png"})
    open_url = opener or build_opener(NoRedirect()).open
    with open_url(request, timeout=15) as response:
        raw = response.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError("Copertina troppo grande")
    with Image.open(BytesIO(raw)) as image:
        if image.format not in ("JPEG","PNG") or image.width*image.height>MAX_PIXELS:
            raise ValueError("Formato o dimensioni copertina non validi")
        result = ImageOps.exif_transpose(image).convert("RGB")
        result.thumbnail((512,512))
        output = BytesIO()
        result.save(output,format="JPEG",quality=88)
        return output.getvalue()
