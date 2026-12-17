"""Independent iTunes catalog lookup: factual metadata only, never artwork or previews."""
import json
import math
import re
from datetime import date
from threading import RLock
from time import monotonic,sleep
from urllib.error import HTTPError,URLError
from urllib.parse import urlencode,urlsplit,parse_qs
from urllib.request import Request,build_opener
from .discogs_provider import NoRedirect
from .metadata_matching import normalize,split_title

class ITunesUnavailable(RuntimeError):
    pass

def artist_key(value):
    return " ".join(w for w in normalize(value).split() if w not in {"and","feat","ft","featuring"})

def track_link(value, identifier):
    if not isinstance(value,str) or len(value)>2048 or any(ord(c)<33 or ord(c)==127 for c in value) or "\\" in value:
        raise ValueError("Fonte iTunes non valida")
    try:
        p=urlsplit(value)
        if p.scheme!="https" or p.netloc not in ("music.apple.com","itunes.apple.com"):
            raise ValueError()
        if p.path.rstrip("/").split("/")[-1]!=identifier and parse_qs(p.query).get("i")!=[identifier]:
            raise ValueError()
    except ValueError:
        raise ValueError("Fonte iTunes non valida") from None
    return value

def clean(value):
    return value.strip() if isinstance(value,str) and 0<len(value.strip())<=500 else ""

def album_key(value):
    # Store display suffixes are not necessarily part of the original release name.
    return normalize(re.sub(r"\s+-\s+(?:Single|EP|Album)$","",clean(value),flags=re.I))

def release_year(value):
    try:
        return date.fromisoformat(value[:10]).year if isinstance(value,str) else None
    except ValueError:
        return None

class ITunesProvider:
    def __init__(self, opener=None, pause=3.3):
        self._open=opener or build_opener(NoRedirect()).open
        self._pause=pause
        self._last=0
        self._lock=RLock()

    def _search(self, term, limit=50):
        with self._lock:
            wait=self._pause-(monotonic()-self._last)
            if wait>0:
                sleep(wait)
            self._last=monotonic()
            req=Request("https://itunes.apple.com/search?"+urlencode({"term":term,"country":"IT","media":"music","entity":"song","limit":limit}),
                        headers={"Accept":"application/json","User-Agent":"AudioStudioMusicLibrary/0.1"})
            try:
                with self._open(req, timeout=10) as response:
                    raw=response.read(2_000_001)
                if len(raw)>2_000_000:
                    raise ValueError()
                data=json.loads(raw)
                results=data.get("results")
                if not isinstance(results,list):
                    raise ValueError()
                return results
            except HTTPError as exc:
                raise ITunesUnavailable("Risposta iTunes HTTP "+str(exc.code)+".") from None
            except (URLError,TimeoutError,OSError):
                raise ITunesUnavailable("Catalogo iTunes non raggiungibile o tempo scaduto.") from None
            except (ValueError,TypeError,AttributeError):
                raise ITunesUnavailable("Risposta iTunes non valida.") from None

    def verify(self):
        # Fixed query, no user's library information.
        self._search("music",1)
        return True

    def proposal(self,local):
        artist,title=clean(local.get("artist")),clean(local.get("title"))
        duration=local.get("duration")
        if not artist or not title or type(duration) not in (int,float) or not math.isfinite(duration) or duration<=0:
            return None
        candidates=self._search(artist+" "+title)
        if len(candidates)>=50:
            # A capped list may conceal additional valid editions.
            return None
        matches={}
        for item in candidates:
            if not isinstance(item,dict) or item.get("kind")!="song":
                continue
            if artist_key(artist)!=artist_key(item.get("artistName")):
                continue
            if split_title(title)!=split_title(item.get("trackName")):
                continue
            # Explicit flag prevents accepting a clean/radio cut as the same recording.
            if item.get("trackExplicitness")=="cleaned":
                continue
            ms=item.get("trackTimeMillis")
            if type(ms) not in (int,float) or not math.isfinite(ms) or abs(ms/1000-duration)>5:
                continue
            album=clean(item.get("collectionName"))
            year=release_year(item.get("releaseDate"))
            if local.get("album") and album_key(local["album"])!=album_key(album):
                continue
            if local.get("year") and year and local["year"]!=year:
                continue
            identifier=item.get("trackId")
            if type(identifier) is not int or identifier<=0:
                continue
            try:
                link=track_link(item.get("trackViewUrl"),str(identifier))
            except ValueError:
                continue
            matches[str(identifier)]=(album,year,link)
        if len(matches)!=1:
            return None
        identifier,(album,year,link)=next(iter(matches.items()))
        # No cover, preview, store copy, price, or generic genre assignment.
        # Store release metadata only, in particular avoid replacing curated Trance subgenres.
        values={"album":album,"year":year}
        changes=[{"field":f,"current":local.get(f),"proposed":v}
                 for f,v in values.items() if not local.get(f) and v]
        return {"track_id":local["id"],"provider":"itunes","external_id":identifier,"source_url":link,"changes":changes}
