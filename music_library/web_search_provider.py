"""Opt-in web discovery: no scraping, no credentials on disk, no background calls."""
import html
import ipaddress
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import Request, build_opener
from .discogs_provider import NoRedirect

ENDPOINT = "https://api.search.brave.com/res/v1/web/search"
SESSION_LIMIT = 50

def source_url(value):
    """Only public HTTPS links, never executable/local schemes or embedded credentials."""
    if not isinstance(value, str) or not 1 <= len(value) <= 2048 or any(ord(c)<33 or ord(c)==127 for c in value) or "\\" in value:
        raise ValueError("Indirizzo della fonte non valido")
    try:
        p = urlsplit(value)
        host = p.hostname
        if p.scheme != "https" or not host or p.username or p.password or p.port not in (None, 443) or "." not in host:
            raise ValueError()
        if host.lower().endswith((".local", ".localhost", ".internal")):
            raise ValueError()
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address is not None and not address.is_global:
            raise ValueError()
        return urlunsplit((p.scheme, p.netloc, p.path, p.query, ""))
    except ValueError:
        raise ValueError("Usa un indirizzo HTTPS valido della fonte") from None

def plain(value, limit):
    if not isinstance(value, str):
        return ""
    return " ".join(html.unescape(re.sub(r"<[^>]*>", "", value)).split())[:limit]

def search_query(artist, title):
    a = " ".join(str(artist or "").split())[:180]
    t = " ".join(str(title or "").split())[:220]
    if not a or not t:
        raise ValueError("Occorrono artista e titolo per la ricerca web")
    return a + " " + t + " music release label"

class WebSearchSession:
    def __init__(self, opener=None):
        self._token = ""
        self._remaining = SESSION_LIMIT
        self._open = opener or build_opener(NoRedirect()).open

    def status(self):
        return {"configured": bool(self._token), "remaining": self._remaining, "limit": SESSION_LIMIT}

    def configure(self, token):
        if not isinstance(token, str):
            raise ValueError("Chiave API non valida")
        token = token.strip()
        if len(token)>512 or any(not 33<=ord(c)<=126 for c in token):
            raise ValueError("Chiave API non valida")
        self._token = token  # empty disconnects without resetting the session quota
        return self.status()

    def search(self, artist, title):
        if not self._token:
            raise RuntimeError("Configura la chiave Brave oppure usa la ricerca nel browser")
        if self._remaining <= 0:
            raise RuntimeError("Limite sperimentale di 50 richieste per sessione raggiunto")
        query = search_query(artist, title)
        request = Request(ENDPOINT+"?"+urlencode({"q":query, "count":10, "text_decorations":"false", "safesearch":"moderate"}),
                          headers={"X-Subscription-Token":self._token, "Accept":"application/json",
                                   "User-Agent":"AudioStudioMusicLibrary/0.1"})
        # Count even failed attempts; never retry implicitly.
        self._remaining -= 1
        try:
            with self._open(request, timeout=12) as response:
                raw=response.read(1_000_001)
            if len(raw)>1_000_000:
                raise ValueError()
            data=json.loads(raw)
            items=data.get("web",{}).get("results",[])
            if not isinstance(items,list):
                raise ValueError()
        except HTTPError as exc:
            if exc.code in (401,403):
                raise RuntimeError("Chiave Brave non autorizzata") from None
            if exc.code==429:
                raise RuntimeError("Limite richieste Brave raggiunto") from None
            if exc.code==402:
                raise RuntimeError("Credito Brave insufficiente") from None
            raise RuntimeError("Ricerca web non disponibile (HTTP "+str(exc.code)+")") from None
        except (URLError, TimeoutError, OSError):
            raise RuntimeError("Ricerca web non raggiungibile o tempo scaduto") from None
        except (ValueError, AttributeError, TypeError):
            raise RuntimeError("Risposta della ricerca web non valida") from None
        results=[]
        seen=set()
        for item in items[:10]:
            if not isinstance(item,dict):
                continue
            try:
                url=source_url(item.get("url"))
            except ValueError:
                continue
            title=plain(item.get("title"),250)
            if not title or url in seen:
                continue
            seen.add(url)
            results.append({"title":title,"description":plain(item.get("description"),600),"url":url})
        return {"results":results, **self.status()}
