"""Read-only public MusicBrainz core metadata, conservative exact recording match."""
import json
from time import monotonic, sleep
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError
from threading import RLock
import ssl
import socket
from uuid import UUID
from .metadata_matching import normalize, split_title

class MusicBrainzUnavailable(RuntimeError):
    """Retryable service/connection failure with a safe diagnostic message."""


class MusicBrainzRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed=urlsplit(newurl)
        if parsed.scheme!="https" or parsed.netloc!="musicbrainz.org":
            return None
        return super().redirect_request(req,fp,code,msg,headers,newurl)


class MusicBrainzProvider:
    def __init__(self, opener=None, pause=1.1):
        self._open = opener or build_opener(MusicBrainzRedirect()).open
        self._pause = pause
        self._last = 0
        self._lock = RLock()

    def _get(self, path, params):
        # Serialize normal lookup and connection tests. Pace actual requests,
        # including retries and the release lookup following the recording search.
        with self._lock:
            wait = self._pause - (monotonic() - self._last)
            if wait > 0:
                sleep(wait)
            self._last = monotonic()
            query = urlencode({**params, "fmt":"json"})
            req = Request("https://musicbrainz.org/ws/2/"+path.rstrip("/")+"/?"+query, headers={
                "User-Agent":"AudioStudioMusicLibrary/0.1 (https://github.com/mattydmc-dotcom/AudioStudio-Music-Library-Public)",
                "Accept":"application/json"})
            try:
                with self._open(req, timeout=12) as res:
                    data = res.read(2_000_001)
            except HTTPError as exc:
                if exc.code in (400,404,422):
                    raise
                if exc.code in (401,403,407):
                    message = "Accesso negato (HTTP "+str(exc.code)+"); verificare rete o proxy."
                elif exc.code in (429,503):
                    message = "Servizio limitato o occupato (HTTP "+str(exc.code)+")."
                elif 300<=exc.code<400:
                    message = "Reindirizzamento non consentito (HTTP "+str(exc.code)+")."
                else:
                    message = "Risposta HTTP "+str(exc.code)+"."
                raise MusicBrainzUnavailable(message) from None
            except (URLError,TimeoutError,ssl.SSLError,OSError) as exc:
                reason=exc.reason if isinstance(exc,URLError) else exc
                if isinstance(reason,ssl.SSLError):
                    message="Connessione TLS non riuscita; verificare certificati e proxy."
                elif isinstance(reason,socket.gaierror):
                    message="Nome del servizio non risolto (DNS)."
                elif isinstance(reason,TimeoutError):
                    message="Tempo di connessione scaduto."
                else:
                    message="Connessione non riuscita ("+type(reason).__name__+")."
                raise MusicBrainzUnavailable(message) from None
            if len(data)>2_000_000:
                raise ValueError("Risposta MusicBrainz troppo grande")
            try:
                result=json.loads(data)
            except (ValueError,UnicodeError):
                raise MusicBrainzUnavailable("Risposta non JSON; possibile pagina di blocco del proxy.") from None
            if not isinstance(result,dict):
                raise ValueError("Risposta MusicBrainz non valida")
            return result

    def verify(self):
        # Fixed public query: no user library information is submitted.
        result=self._get("recording",{"query":"isrc:GBAHT1600302","limit":1})
        if not isinstance(result.get("recordings"),list):
            raise MusicBrainzUnavailable("Risposta del servizio inattesa.")
        return True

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
                "source_url":"https://musicbrainz.org/release/"+identifier,"changes":changes,
                "release_title":release.get("title"),"release_year":year,"release_labels":labels}
