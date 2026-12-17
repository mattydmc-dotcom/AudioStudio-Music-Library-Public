"""Explicit, read-only Discogs searches. Credentials are supplied at runtime."""
import json
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from .metadata_matching import split_title

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

class DiscogsProvider:
    def __init__(self, token, opener=None):
        if not isinstance(token, str) or not token.strip() or any(c in token for c in "\r\n"):
            raise ValueError("Token Discogs non valido")
        self._token = token.strip()
        self._open = opener or build_opener(NoRedirect()).open

    def verify(self):
        data = self._get("/oauth/identity")
        if not isinstance(data.get("username"), str) or not data["username"]:
            raise RuntimeError("Identità Discogs non verificata")
        return {"verified": True}

    def search(self, artist, title, limit=20):
        if not isinstance(limit, int) or not 1 <= limit <= 50:
            raise ValueError("Limite non valido")
        if not artist.strip() and not title.strip():
            raise ValueError("Inserire artista o titolo")
        def lookup(artist_name, track_name):
            params = {"type":"release","track":track_name,"per_page":limit}
            if artist_name:
                params["artist"] = artist_name
            return self._get("/database/search?"+urlencode(params))
        data = lookup(artist.strip(), title.strip())
        if not data.get("results"):
            base, _ = split_title(title)
            if base and base != title.strip().casefold():
                data = lookup(artist.strip(), base)
            if not data.get("results") and base and artist.strip():
                data = lookup("", base)
        results = []
        for item in data.get("results", [])[:limit]:
            if not isinstance(item,dict) or not isinstance(item.get("id"),int):
                continue
            results.append({"provider":"discogs","external_id":str(item["id"]),
                "source_url":"https://www.discogs.com/release/"+str(item["id"]),
                "release_display":item.get("title"),"year":item.get("year"),
                "labels":item.get("label",[]),"genres":item.get("genre",[]),
                "styles":item.get("style",[])})
        return results

    def exact_release_ids(self,artist,title,limit=3):
        """Bounded automatic lookup; no broad fallback or truncated list."""
        if not artist.strip() or not title.strip() or not 1<=limit<=5:
            return []
        base,_=split_title(title)
        if not base:return []
        data=self._get("/database/search?"+urlencode({"type":"release",
            "artist":artist,"track":base,"per_page":limit}))
        page=data.get("pagination") or {}
        results=data.get("results")
        total=page.get("items")
        if (type(total) is not int or not isinstance(results,list)
                or total!=len(results) or total>limit or page.get("pages",0)>1):
            return []
        ids=[]
        for item in results:
            identifier=item.get("id") if isinstance(item,dict) else None
            if type(identifier) is not int or identifier<=0 or len(str(identifier))>12:
                return []
            if str(identifier) not in ids:ids.append(str(identifier))
        return ids

    def _get(self, endpoint):
        request = Request("https://api.discogs.com"+endpoint, headers={
            "Authorization":"Discogs token="+self._token,
            "User-Agent":"AudioStudioMusicLibrary/0.1",
            "Accept":"application/json"})
        try:
            with self._open(request, timeout=15) as response:
                raw = response.read(2_000_001)
            if len(raw)>2_000_000:
                raise ValueError("Risposta Discogs troppo grande")
            data = json.loads(raw)
        except HTTPError as exc:
            if exc.code == 429:
                raise RuntimeError("Limite richieste Discogs raggiunto; riprovare più tardi") from None
            if exc.code in (401,403):
                raise RuntimeError("Accesso Discogs non autorizzato") from None
            raise RuntimeError("Servizio Discogs non disponibile") from None
        if not isinstance(data, dict):
            raise ValueError("Risposta Discogs non valida")
        return data

    def release(self, release_id):
        identifier = str(release_id)
        if not identifier.isascii() or not identifier.isdecimal() or len(identifier)>12 or int(identifier)<1:
            raise ValueError("Identificativo release non valido")
        data = self._get("/releases/"+identifier)
        def names(items):
            return [x["name"] for x in items if isinstance(x,dict) and isinstance(x.get("name"),str)] if isinstance(items,list) else []
        tracks = []
        def visit(items, inherited=None, depth=0):
            if not isinstance(items,list) or depth>4:
                return
            for item in items[:500]:
                if not isinstance(item,dict):
                    continue
                artists = names(item.get("artists")) or inherited or []
                if item.get("type_")=="track" and isinstance(item.get("title"),str):
                    tracks.append({"title":item["title"],"position":item.get("position"),
                                   "duration":item.get("duration"),"artists":artists,
                                   "credits":names(item.get("extraartists"))})
                visit(item.get("sub_tracks"),artists,depth+1)
        artists = names(data.get("artists"))
        visit(data.get("tracklist"),artists)
        images = []
        for image in (data.get("images") or [])[:20]:
            if not isinstance(image,dict):
                continue
            uri = image.get("uri")
            if not isinstance(uri,str):
                continue
            parsed = urlsplit(uri)
            if parsed.scheme != "https" or parsed.netloc != "i.discogs.com":
                continue
            images.append({"url":uri,"primary":image.get("type")=="primary"})
        images.sort(key=lambda image: not image["primary"])
        return {"provider":"discogs","external_id":identifier,
                "source_url":"https://www.discogs.com/release/"+identifier,
                "title":data.get("title"),"year":data.get("year"),
                "artists":artists,"labels":names(data.get("labels")),
                "genres":data.get("genres",[]),"styles":data.get("styles",[]),
                "tracks":tracks,"images":images}
