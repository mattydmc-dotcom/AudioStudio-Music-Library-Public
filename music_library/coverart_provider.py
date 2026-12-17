"""Cover Art Archive: exact release front thumbnail, locally cached only by caller."""
from threading import RLock
from time import monotonic,sleep
from urllib.error import HTTPError,URLError
from urllib.parse import urlsplit,urlunsplit
from urllib.request import Request,build_opener,HTTPRedirectHandler
from uuid import UUID

MAX_BYTES=5_000_000

class CoverArtUnavailable(RuntimeError):
    pass

class ArchiveRedirect(HTTPRedirectHandler):
    """Allow only documented archive infrastructure and upgrade HTTP redirects."""
    def __init__(self,mbid):
        self.mbid=mbid

    def redirect_request(self,req,fp,code,msg,headers,newurl):
        try:
            p=urlsplit(newurl)
            host=p.hostname or ""
            archive=host=="archive.org" or host.endswith(".archive.org")
            if p.scheme not in ("http","https") or p.username or p.password or p.port not in (None,443,80):
                return None
            if archive:
                if ("mbid-"+self.mbid) not in p.path.lower():
                    return None
            elif host!="coverartarchive.org" or not p.path.startswith("/release/"+self.mbid+"/"):
                return None
            if p.port not in (None,80,443):
                return None
            secure=urlunsplit(("https",host,p.path,p.query,""))
            return super().redirect_request(req,fp,code,msg,headers,secure)
        except ValueError:
            return None

class CoverArtProvider:
    def __init__(self,opener=None,pause=1.1):
        self._opener=opener
        self._pause=pause
        self._lock=RLock()
        self._last=0

    def front(self,release_id):
        mbid=str(UUID(str(release_id)))
        with self._lock:
            wait=self._pause-(monotonic()-self._last)
            if wait>0:
                sleep(wait)
            self._last=monotonic()
            req=Request("https://coverartarchive.org/release/"+mbid+"/front-500",
                        headers={"User-Agent":"AudioStudioMusicLibrary/0.1 (https://github.com/mattydmc-dotcom/AudioStudio-Music-Library-Public)","Accept":"image/jpeg,image/png"})
            opening=self._opener or build_opener(ArchiveRedirect(mbid)).open
            try:
                with opening(req,timeout=12) as res:
                    data=res.read(MAX_BYTES+1)
            except HTTPError as exc:
                if exc.code==404:
                    return None
                if 300<=exc.code<400:
                    raise CoverArtUnavailable("Reindirizzamento copertina non consentito.") from None
                raise CoverArtUnavailable("Cover Art Archive HTTP "+str(exc.code)+".") from None
            except (URLError,TimeoutError,OSError):
                raise CoverArtUnavailable("Cover Art Archive non raggiungibile o tempo scaduto.") from None
        if not data or len(data)>MAX_BYTES:
            raise ValueError("Copertina vuota o troppo grande")
        if not (data.startswith(b"\xff\xd8\xff") or data.startswith(b"\x89PNG\r\n\x1a\n")):
            raise ValueError("Risposta copertina non è un'immagine JPEG/PNG")
        return data

    def verify(self):
        # Documented public release, no artist/title from the user's catalog.
        self.front("76df3287-6cda-33eb-8e9a-044b5e15ffdd")
        return True
