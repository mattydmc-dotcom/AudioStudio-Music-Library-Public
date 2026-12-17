"""Read-only public MusicBrainz core metadata, conservative exact recording match."""
import json
from time import monotonic, sleep
from urllib.parse import urlencode
from urllib.request import Request, build_opener
from uuid import UUID
from .discogs_provider import NoRedirect
from .metadata_matching import normalize, split_title

class MusicBrainzProvider:
    def __init__(self, opener=None, pause=1.1):
        self._open = opener or build_opener(NoRedirect()).open
        self._pause = pause
        self._last = 0

    def _get(self, path, params):
        wait = self._pause - (monotonic() - self._last)
        if wait > 0:
            sleep(wait)
        self._last = monotonic()
        query = urlencode({**params, "fmt":"json"})
        req = Request("https://musicbrainz.org/ws/2/"+path+"?"+query, headers={
            "User-Agent":"AudioStudioMusicLibrary/0.1 (https://github.com/mattydmc-dotcom/AudioStudio-Music-Library-Public)",
            "Accept":"application/json"})
        with self._open(req, timeout=12) as res:
            data = res.read(2_000_001)
        if len(data) > 2_000_000:
            raise ValueError("Risposta MusicBrainz troppo grande")
        result = json.loads(data)
        if not isinstance(result, dict):
            raise ValueError("Risposta MusicBrainz non valida")
        return result

    @staticmethod
    def _artist(item):
        return "".join(str(a.get("name") or a.get("artist",{}).get("name") or "")+str(a.get("joinphrase") or "")
                       for a in item.get("artist-credit",[]) if isinstance(a,dict))

    @staticmethod
    def _artist_key(name):
        return " ".join(w for w in normalize(name).split() if w not in {"and","feat","ft","featuring"})

    @staticmethod
    def _quote(value):
        return '"' + value.replace(chr(92), chr(92)*2).replace('"', chr(92)+'"') + '"'

    def proposal(self, local):
        """Return only missing core fields, and only for one unambiguous release."""
        artist, title = local.get("artist") or "", local.get("title") or ""
        if not artist.strip() or not title.strip():
            return None
        base, version = split_title(title)
        if not base:
            return None
        search = "recording:"+self._quote(base)+" AND artist:"+self._quote(artist)
        data = self._get("recording", {"query":search,"limit":25})
        # A truncated result list is not sufficient evidence for automatic selection.
        if data.get("count",0)>25:
            return None
        matches = {}
        for recording in data.get("recordings",[]):
            if split_title(recording.get("title")) != (base,version):
                continue
            if self._artist_key(artist) != self._artist_key(self._artist(recording)):
                continue
            length = recording.get("length")
            duration = local.get("duration")
            if not isinstance(length,(int,float)) or not isinstance(duration,(int,float)) or abs(length/1000-duration)>10:
                continue
            for release in recording.get("releases",[]):
                if local.get("album") and normalize(local["album"]) != normalize(release.get("title")):
                    continue
                try:
                    identifier = str(UUID(release.get("id","")))
                except (ValueError,TypeError,AttributeError):
                    continue
                matches[identifier] = release
        if len(matches) != 1:
            return None
        identifier = next(iter(matches))
        release = self._get("release/"+identifier, {"inc":"labels"})
        if local.get("album") and normalize(local["album"]) != normalize(release.get("title")):
            return None
        date = str(release.get("date") or "")
        year = int(date[:4]) if date[:4].isascii() and date[:4].isdigit() and 1000 <= int(date[:4]) <= 9999 else None
        labels = list(dict.fromkeys(x.get("label",{}).get("name") for x in release.get("label-info",[])
                                    if isinstance(x.get("label"),dict) and x["label"].get("name")))
        values = {"album":release.get("title"),"label":", ".join(labels),"year":year}
        changes = [{"field":field,"current":local.get(field),"proposed":value}
                   for field,value in values.items() if not local.get(field) and value]
        return {"track_id":local["id"],"provider":"musicbrainz","external_id":identifier,
                "source_url":"https://musicbrainz.org/release/"+identifier,"changes":changes}
