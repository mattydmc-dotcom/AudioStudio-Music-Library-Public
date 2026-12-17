"""Opt-in search and bounded background discovery, with session-only credentials/results."""
import html
from http.client import HTTPException
import ipaddress
import json
import re
from threading import RLock
from time import monotonic
import math
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import Request, build_opener
from .discogs_provider import NoRedirect
from .web_label_matching import suggest_labels
from .metadata_matching import split_title

ENDPOINT = "https://api.search.brave.com/res/v1/web/search"
SERP_ENDPOINT = "https://serpapi.com/search.json"
BACKGROUND_LIMIT = 10
REQUEST_TIMEOUT = 20
TRANSIENT_BACKOFF = 5
MAX_CONSECUTIVE_FAILURES = 2
SPECIALISTS = ("beatport.com","traxsource.com","bandcamp.com","junodownload.com")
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
    # Quote the base song name, not the full mix suffix: release pages often omit it.
    base,version=split_title(t)
    match=re.search(r"\s*[\[(]([^\])]+)[\])]\s*$|\s+-\s+(.+)$",t) if version else None
    base_title=t[:match.start()].strip() if match else t
    mix=(match.group(1) or match.group(2)) if match else ""
    return a.replace('"'," ")+' "'+base_title.replace('"'," ")+'" '+(mix+" " if mix else "")+"label"

def result_rank(item):
    host=urlsplit(item["url"]).hostname or ""
    if any(host==domain or host.endswith("."+domain) for domain in SPECIALISTS):
        path=urlsplit(item["url"]).path.lower()
        return 0 if any(part in path for part in ("/track/","/release/","/album/")) else 1
    # Secondary music-focused index; never outrank the direct store/release page.
    if host=="beatstats.com" or host.endswith(".beatstats.com"):
        return 2
    return 3

class WebSearchTransient(RuntimeError):
    """A temporary network or service fault; the next track can be tried later."""

class WebSearchSession:
    def __init__(self, opener=None, clock=monotonic):
        self._token=""
        self._provider="brave"
        self._remaining=SESSION_LIMIT
        self._generation=0
        self._lock=RLock()
        self._open=opener or build_opener(NoRedirect()).open
        self._background_remaining=0
        self._background_inflight=False
        self._auto_label=False
        self._auto_label_count=0
        self._retry_at=0
        self._clock=clock
        self._consecutive_failures=0
        self._failed=0
        self._last_failed=""
        self._seen=set()
        self._pending={}
        self._background_error=""
        self._searched=0
        self._no_match=0

    def status(self):
        with self._lock:
            return {"configured":bool(self._token),"provider":self._provider,"remaining":self._remaining,"limit":SESSION_LIMIT,
                    "background_remaining":self._background_remaining,"background_limit":BACKGROUND_LIMIT,
                    "background_error":self._background_error,"pending_count":len(self._pending),
                    "background_inflight":self._background_inflight,"background_failed":self._failed,
                    "auto_label":self._auto_label,"auto_label_count":self._auto_label_count,
                    "background_last_failed":self._last_failed,
                    "background_retry_seconds":max(0,math.ceil(self._retry_at-self._clock())),
                    "searched":self._searched,"no_match":self._no_match}

    def configure(self,token,provider="brave"):
        if not isinstance(token,str) or provider not in ("brave","serpapi"):
            raise ValueError("Chiave o servizio API non valido")
        token=token.strip()
        if len(token)>512 or any(not 33<=ord(c)<=126 for c in token):
            raise ValueError("Chiave API non valida")
        with self._lock:
            self._token=token  # quota survives key changes; no disk storage.
            self._provider=provider
            self._generation+=1
            self._background_remaining=0
            self._background_inflight=False
            self._auto_label=False
            self._auto_label_count=0
            self._retry_at=0
            self._consecutive_failures=self._failed=0
            self._last_failed=""
            self._seen.clear()
            self._pending.clear()
            self._background_error=""
            self._searched=self._no_match=0
        return self.status()

    def background_start(self,limit=BACKGROUND_LIMIT,auto_label=False):
        if type(limit) is not int or not 1<=limit<=BACKGROUND_LIMIT or type(auto_label) is not bool:
            raise ValueError("Limite test web non valido")
        with self._lock:
            if not self._token:
                raise RuntimeError("Configura una chiave per la ricerca web automatica")
            if self._remaining<=0:
                raise RuntimeError("Limite di ricerca per la sessione raggiunto")
            if self._background_remaining or self._background_inflight:
                raise ValueError("Il test web è già in corso")
            self._background_remaining=min(limit,self._remaining)
            self._auto_label=auto_label
            self._background_error=""
            self._last_failed=""
            self._retry_at=0
            self._consecutive_failures=0
        return self.status()

    def background_stop(self):
        with self._lock:
            self._background_remaining=0
            self._auto_label=False
            self._retry_at=0
        return self.status()

    def background_active(self):
        with self._lock:
            return bool(self._token and self._background_remaining and self._remaining and not self._background_inflight and self._clock()>=self._retry_at)

    def background_seen(self):
        with self._lock:
            return list(self._seen)

    def pending_list(self):
        with self._lock:
            return [{"track_id":track_id,"artist":row["artist"],"title":row["title"],"count":len(row["results"]),
                     "labels":row.get("labels",[]),"auto_applied":row.get("auto_applied","")}
                    for track_id,row in self._pending.items()]

    def pending(self,track_id,artist,title):
        with self._lock:
            row=self._pending.get(track_id)
            if row and row["artist"]==artist and row["title"]==title:
                return {"results":[dict(item) for item in row["results"]],"labels":row.get("labels",[]),"auto_applied":row.get("auto_applied",""),**self.status()}
            return {"results":[],**self.status()}

    def automatic_label(self,track_id,artist,title,album):
        with self._lock:
            row=self._pending.get(track_id)
            if not self._auto_label or not row or not row.get("auto_label_allowed") or row.get("auto_applied") or row["artist"]!=artist or row["title"]!=title or row.get("album","")!=album:
                return None
            labels=row.get("labels",[])
            return labels[0] if len(labels)==1 and labels[0]["auto_eligible"] else None

    def mark_label_applied(self,track_id,label):
        with self._lock:
            row=self._pending.get(track_id)
            if row and not row.get("auto_applied"):
                row["auto_applied"]=label
                self._auto_label_count+=1

    def dismiss(self,track_id):
        with self._lock:
            self._pending.pop(track_id,None)
        return self.status()

    def _reserve(self,query):
        # Caller holds the lock; no retries, even on failed network requests.
        if not self._token:
            raise RuntimeError("Configura la chiave API oppure usa la ricerca nel browser")
        if self._remaining<=0:
            raise RuntimeError("Limite sperimentale di 50 richieste per sessione raggiunto")
        provider=self._provider
        if provider=="brave":
            params={"q":query,"count":10,"text_decorations":"false","safesearch":"moderate"}
            endpoint=ENDPOINT
            headers={"X-Subscription-Token":self._token}
        else:
            params={"engine":"google","q":query,"gl":"it","hl":"it","num":10,"api_key":self._token}
            endpoint=SERP_ENDPOINT
            headers={}
        req=Request(endpoint+"?"+urlencode(params),headers={**headers,"Accept":"application/json","User-Agent":"AudioStudioMusicLibrary/0.1"})
        self._remaining-=1
        return provider,req,self._generation

    def _fetch(self,provider,request):
        try:
            with self._open(request,timeout=REQUEST_TIMEOUT) as response:
                raw=response.read(2_000_001)
            if len(raw)>2_000_000:
                raise ValueError()
            data=json.loads(raw)
            if not isinstance(data,dict):
                raise ValueError()
            if provider=="serpapi":
                # Error strings may include request details; never expose or store them.
                if data.get("error"):
                    raise RuntimeError("SerpApi non disponibile, verifica chiave e quota")
                items=data.get("organic_results",[])
                url_key,description_key="link","snippet"
            else:
                items=data.get("web",{}).get("results",[])
                url_key,description_key="url","description"
            if not isinstance(items,list):
                raise ValueError()
        except HTTPError as exc:
            if exc.code in (401,403):
                raise RuntimeError("Chiave API non autorizzata") from None
            if exc.code==429:
                raise RuntimeError("Limite richieste del servizio raggiunto") from None
            if exc.code==402:
                raise RuntimeError("Credito API insufficiente") from None
            if exc.code==408 or 500<=exc.code<=599:
                raise WebSearchTransient("Servizio web temporaneamente non disponibile (HTTP "+str(exc.code)+")") from None
            raise RuntimeError("Ricerca web non disponibile (HTTP "+str(exc.code)+")") from None
        except (URLError,TimeoutError,OSError,HTTPException):
            raise WebSearchTransient("Ricerca web non raggiungibile o tempo scaduto") from None
        except (ValueError,AttributeError,TypeError):
            raise RuntimeError("Risposta della ricerca web non valida") from None
        except RuntimeError:
            raise
        except Exception:
            raise RuntimeError("Errore imprevisto del servizio web") from None
        results=[]
        seen=set()
        for item in items[:10]:
            if not isinstance(item,dict):
                continue
            try:
                url=source_url(item.get(url_key))
            except ValueError:
                continue
            title=plain(item.get("title"),250)
            if not title or url in seen:
                continue
            seen.add(url)
            result={"title":title,"description":plain(item.get(description_key),600),"url":url}
            # Some Google organic results include explicit extensions, retain only labeled facts.
            if provider=="serpapi" and isinstance(item.get("rich_snippet"),dict):
                extra=[]
                for section in ("top","bottom"):
                    obj=item["rich_snippet"].get(section,{})
                    if not isinstance(obj,dict):continue
                    ext=obj.get("extensions",[])
                    if isinstance(ext,list):
                        extra.extend(plain(x,180) for x in ext[:10] if isinstance(x,str) and re.search(r"\b(?:record\s+label|label|etichetta)\b",x,re.I))
                    detected=obj.get("detected_extensions",{})
                    if isinstance(detected,dict):
                        for k in ("label","record_label"):
                            if isinstance(detected.get(k),str):extra.append("Label: "+plain(detected[k],90))
                if extra:result["label_text"]=extra[:10]
            results.append(result)
        return sorted(results,key=result_rank)

    def search(self,artist,title,album=""):
        query=search_query(artist,title)
        with self._lock:
            provider,request,generation=self._reserve(query)
            if self._remaining==0:self._background_remaining=0
        results,labels=suggest_labels(self._fetch(provider,request),artist,title,album)
        with self._lock:
            if generation!=self._generation:
                raise RuntimeError("Configurazione web cambiata durante la ricerca")
            return {"results":results,"labels":labels,**self.status()}

    def background_search(self,track_id,artist,title,album=""):
        query=search_query(artist,title)
        with self._lock:
            if not self.background_active() or track_id in self._seen:
                return None
            provider,request,generation=self._reserve(query)
            self._background_remaining=max(0,min(self._background_remaining-1,self._remaining))
            self._seen.add(track_id)
            self._background_inflight=True
            auto_label_allowed=self._auto_label
        try:
            results,labels=suggest_labels(self._fetch(provider,request),artist,title,album)
        except RuntimeError as exc:
            with self._lock:
                if generation==self._generation:
                    self._background_inflight=False
                    self._failed+=1
                    self._last_failed=artist+" — "+title
                    self._background_error=str(exc)
                    self._consecutive_failures+=1
                    # Failed requests count against quota and are never silently retried.
                    # Continue on the next track after an isolated temporary failure.
                    if isinstance(exc,WebSearchTransient) and self._consecutive_failures<MAX_CONSECUTIVE_FAILURES and self._background_remaining:
                        self._retry_at=self._clock()+TRANSIENT_BACKOFF
                    else:
                        self._background_remaining=0
                        self._retry_at=0
            return None
        with self._lock:
            if generation!=self._generation:
                return None
            self._background_inflight=False
            self._consecutive_failures=0
            self._retry_at=0
            self._searched+=1
            if results:
                self._pending[track_id]={"artist":artist,"title":title,"album":album,"results":results,"labels":labels,"auto_label_allowed":auto_label_allowed}
            else:
                self._no_match+=1
        return bool(results)
