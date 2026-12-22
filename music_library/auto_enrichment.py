"""Persistent background completion of missing local and independently enabled online metadata."""
import time
import json
from collections import OrderedDict
from uuid import UUID
from urllib.error import HTTPError
from pathlib import Path
from threading import Event, Lock, Thread
from .query import BASE, SORTS, FILTERS
from .metadata_overrides import effective, apply, is_missing
from .analysis import analyze_track
from .musicbrainz_provider import MusicBrainzProvider, MusicBrainzUnavailable
from .itunes_provider import ITunesProvider, ITunesUnavailable
from .coverart_provider import CoverArtProvider, CoverArtUnavailable
from .metadata_matching import normalize
from .web_search_provider import WebSearchSession

STAGES = {
    "cover": "(d.cover IS NULL OR d.cover='')",
    "audio": "("+SORTS["bpm"]+" IS NULL OR "+FILTERS["key"]+" IS NULL)",
    "web": "(TRIM(COALESCE(t.artist,''))<>'' AND TRIM(COALESCE(t.title,''))<>'' AND TRIM(COALESCE(t.label,''))='')",
    "musicbrainz": "(t.artist<>'' AND t.title<>'' AND (t.album='' OR t.label='' OR t.year IS NULL))",
    "coverart": "(t.artist<>'' AND t.title<>'' AND (d.cover IS NULL OR d.cover=''))",
    "itunes": "(t.artist<>'' AND t.title<>'' AND (t.album='' OR t.year IS NULL))",
    "ai": "(TRIM(COALESCE(t.artist,''))<>'' AND TRIM(COALESCE(t.title,''))<>'' AND "
          "(TRIM(COALESCE(t.album,''))='' OR TRIM(COALESCE(t.label,''))='' OR "
          "TRIM(COALESCE(t.genre,''))='' OR t.year IS NULL OR d.cover IS NULL OR d.cover=''))",
}

# Count complete tracks against the effective catalog, including user corrections.
MISSING = "(" + " OR ".join([STAGES["cover"], STAGES["audio"],
    *("TRIM(COALESCE(t."+field+",''))=''" for field in ("artist","title","album","label","genre")),
    "t.year IS NULL"]) + ")"
PREFERRED = (" LEFT JOIN locations l ON l.id=(SELECT id FROM locations "
             "WHERE track_id=t.id AND available=1 ORDER BY id LIMIT 1)")
SCAN_STAGES = ("cover", "audio", "musicbrainz", "coverart", "itunes")
AI_BATCH_LIMIT = 10
# A manual sweep must never wait indefinitely for a failed provider.
# Background mode allows one additional attempt after a cooldown.
NETWORK_STAGES = {
    "musicbrainz": ("_net_retry", "_error", "_network_failures"),
    "itunes": ("_itunes_retry", "_itunes_error", "_itunes_failures"),
    "coverart": ("_coverart_retry", "_coverart_error", "_coverart_failures"),
}

class AutoEnrichment:
    def __init__(self, catalog, cache_dir, ffmpeg=None, ffprobe=None, provider=None, autostart=True, itunes_provider=None, coverart_provider=None, web_session=None, ai_completion=None):
        self.catalog, self.cache_dir = catalog, Path(cache_dir)
        self.ffmpeg, self.ffprobe = ffmpeg, ffprobe
        self.provider = provider or MusicBrainzProvider()
        self.itunes_provider = itunes_provider or ITunesProvider()
        self.coverart_provider=coverart_provider or CoverArtProvider()
        self.web_session=web_session or WebSearchSession()
        self.ai_completion=ai_completion
        self._scan_ai_enabled=False
        self._scan_ai_limit=0
        self._scan_ai_processed=0
        self._scan_ai_review=[]
        self._scan_ai_deferred=""
        self._import_ai_enabled=False
        self._import_ai_generation=0
        self._import_ai_queue=OrderedDict()
        self._import_ai_left=0
        self._import_ai_processed=0
        self._import_ai_deferred=""
        self._import_ai_review=OrderedDict()
        self._stop, self._wake = Event(), Event()
        self._lock = Lock()
        self._scan_lock = Lock()
        self._scan = None
        self._manual_running = False
        self._suspended = {}
        self._failure_streak = {stage:0 for stage in NETWORK_STAGES}
        self._current, self._revision, self._error = None, 0, ""
        self._net_retry = 0
        self._network_failures = 0
        self._track_error = ""
        self._itunes_retry=0
        self._itunes_error=""
        self._itunes_failures=0
        self._coverart_retry=0
        self._coverart_error=""
        self._coverart_failures=0
        self._mb_cache=OrderedDict()
        with catalog.connect() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS enrichment_attempts(
                track_id TEXT NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
                digest TEXT NOT NULL, stage TEXT NOT NULL, outcome TEXT NOT NULL,
                PRIMARY KEY(track_id,digest,stage))""")
            c.execute("""CREATE TABLE IF NOT EXISTS enrichment_scan_targets(
                track_id TEXT PRIMARY KEY, digest TEXT NOT NULL)""")
            c.execute("""CREATE TABLE IF NOT EXISTS enrichment_settings(
                id INTEGER PRIMARY KEY CHECK(id=1), paused INTEGER NOT NULL, online INTEGER NOT NULL)""")
            if "itunes" not in {row[1] for row in c.execute("PRAGMA table_info(enrichment_settings)")}:
                c.execute("ALTER TABLE enrichment_settings ADD COLUMN itunes INTEGER NOT NULL DEFAULT 0")
            if "coverart" not in {row[1] for row in c.execute("PRAGMA table_info(enrichment_settings)")}:
                c.execute("ALTER TABLE enrichment_settings ADD COLUMN coverart INTEGER NOT NULL DEFAULT 0")
            c.execute("INSERT OR IGNORE INTO enrichment_settings(id,paused,online,itunes,coverart) VALUES(1,0,0,0,0)")
            c.execute("""CREATE TABLE IF NOT EXISTS cover_art_sources(
                track_id TEXT PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
                provider TEXT NOT NULL, external_id TEXT NOT NULL, source_url TEXT NOT NULL, cover TEXT NOT NULL)""")
        self._thread = Thread(target=self._run, name="library-auto-completion", daemon=True) if autostart else None
        if self._thread:
            self._thread.start()

    def enqueue_import(self,track_id,digest):
        """Session-only queue; the importer invokes this after committing a new track."""
        with self._lock:
            if not self._import_ai_enabled or self._stop.is_set():
                return False
            self._import_ai_queue.setdefault(track_id,digest)
        self._wake.set()
        return True

    def dismiss_import_ai_review(self,track_id):
        with self._lock:
            self._import_ai_review.pop(track_id,None)

    def configure_import_ai(self,enabled):
        """Explicitly authorize another bounded batch, or disable and clear the queue."""
        if type(enabled) is not bool:
            raise ValueError("Impostazione AI importazione non valida")
        if enabled:
            status=self.web_session.status()
            if not status["configured"] or status["remaining"]<=0:
                raise RuntimeError("Configura la ricerca web e verifica i crediti.")
            if status.get("background_remaining") or status.get("background_inflight"):
                raise RuntimeError("Interrompi prima la ricerca web di prova.")
            ai_state=self.ai_completion.ai.status() if self.ai_completion else {}
            if not ai_state.get("engine") or not ai_state.get("model"):
                raise RuntimeError("Configura prima motore e modello AI locali.")
            with self._lock:
                if not self._import_ai_enabled or self._import_ai_deferred or not self._import_ai_left:
                    self._import_ai_generation+=1
                    self._import_ai_left=min(AI_BATCH_LIMIT,status["remaining"])
                    self._import_ai_processed=0
                    self._import_ai_deferred=""
                    self._import_ai_enabled=True
        else:
            with self._lock:
                self._import_ai_generation+=1
                self._import_ai_enabled=False
                self._import_ai_queue.clear()
                self._import_ai_left=0
                self._import_ai_deferred=""
        self._wake.set()
        return self.snapshot()

    def settings(self):
        with self.catalog.connect() as c:
            row = c.execute("SELECT paused,online,itunes,coverart FROM enrichment_settings WHERE id=1").fetchone()
        return {"paused":bool(row[0]),"online":bool(row[1]),"itunes":bool(row[2]),"coverart":bool(row[3])}

    def configure(self, paused=None, online=None, retry=False, itunes=None, coverart=None):
        if any(value is not None and type(value) is not bool for value in (paused,online,itunes,coverart)) or type(retry) is not bool:
            raise ValueError("Impostazione non valida")
        with self.catalog.connect() as c:
            c.execute("UPDATE enrichment_settings SET paused=COALESCE(?,paused),online=COALESCE(?,online),itunes=COALESCE(?,itunes),coverart=COALESCE(?,coverart) WHERE id=1",(paused,online,itunes,coverart))
            if retry:
                c.execute("DELETE FROM enrichment_attempts")
        with self._lock:
            for stage,enabled in (("musicbrainz",online),("itunes",itunes),("coverart",coverart)):
                if retry or enabled is True:
                    self._reset_source_locked(stage)
            if retry or online is True:
                self._track_error=""
            if retry or coverart is True or online is True:
                self._mb_cache.clear()
            # Cover Art Archive depends on MusicBrainz for release identity.
            if online is True:
                if self._suspended.get("coverart","").startswith("Identificazione MusicBrainz"):
                    self._reset_source_locked("coverart")
        self._wake.set()
        return self.snapshot()

    def _reset_source_locked(self, stage):
        retry,error,_=NETWORK_STAGES[stage]
        setattr(self,retry,0)
        setattr(self,error,"")
        self._failure_streak[stage]=0
        self._suspended.pop(stage,None)

    def _source_failure(self, stage, message, explicit=False):
        with self._lock:
            retry,error,total=NETWORK_STAGES[stage]
            setattr(self,total,getattr(self,total)+1)
            setattr(self,error,message)
            self._failure_streak[stage]+=1
            if (self._manual_running or explicit or self._failure_streak[stage]>=2):
                self._suspended[stage]=message
                setattr(self,retry,0)
            else:
                setattr(self,retry,time.monotonic()+120)

    def _source_success(self, stage):
        with self._lock:
            self._reset_source_locked(stage)

    def _scan_stages(self, settings):
        with self._lock:
            use_ai=self._scan_ai_enabled
        return [stage for stage in SCAN_STAGES + (("ai",) if use_ai else ()) if
                (stage!="audio" or self.ffmpeg and self.ffprobe) and
                (stage!="musicbrainz" or settings["online"]) and
                (stage!="itunes" or settings["itunes"]) and
                (stage!="coverart" or settings["coverart"])]

    def _scan_totals(self, c, track_ids=None):
        scope = ' WHERE t.id IN (SELECT value FROM json_each(?))' if track_ids is not None else ''
        params = (json.dumps(track_ids),) if track_ids is not None else ()
        row=c.execute("SELECT COUNT(*) AS total, COALESCE(SUM("+MISSING+"),0) AS incomplete,"
                      " COALESCE(SUM("+MISSING+" AND l.digest IS NULL),0) AS unavailable"
                      +BASE+PREFERRED+scope, params).fetchone()
        return {"total":row["total"], "skipped":row["total"]-row["incomplete"],
                "targets":row["incomplete"]-row["unavailable"], "unavailable":row["unavailable"]}

    def scan_start(self, use_ai=False, ai_limit=AI_BATCH_LIMIT, track_ids=None):
        """Retry only missing fields, through the existing single completion worker."""
        if type(use_ai) is not bool or type(ai_limit) is not int or not 1<=ai_limit<=AI_BATCH_LIMIT:
            raise ValueError("Limite analisi AI non valido")
        if track_ids is not None:
            if not isinstance(track_ids, list) or not track_ids or any(not isinstance(i, str) or not i for i in track_ids):
                raise ValueError("Selezione dei brani non valida")
            track_ids = list(dict.fromkeys(track_ids))
        scope = " AND t.id IN (SELECT value FROM json_each(?))" if track_ids is not None else ""
        params = (json.dumps(track_ids),) if track_ids is not None else ()
        with self._scan_lock:
            if self._scan is not None and self._scan.get("active"):
                existing=self._scan_status_locked()
                if existing["active"]:
                    return existing
            if use_ai:
                status=self.web_session.status()
                if not status["configured"] or status["remaining"]<=0:
                    raise RuntimeError("Configura la ricerca web e verifica i crediti prima di avviare l'AI.")
                if status.get("background_remaining") or status.get("background_inflight"):
                    raise RuntimeError("Interrompi prima la ricerca web di prova.")
                ai_state=self.ai_completion.ai.status() if self.ai_completion else {}
                if not ai_state.get("engine") or not ai_state.get("model"):
                    raise RuntimeError("Configura prima motore e modello AI locali.")
                ai_limit=min(ai_limit,status["remaining"])
            with self._lock:
                self._scan_ai_enabled=use_ai
                self._scan_ai_limit=ai_limit if use_ai else 0
                self._scan_ai_processed=0
                self._scan_ai_review=[]
                self._scan_ai_deferred=""
            # Keep AI attempts across repeated batches to avoid spending credits twice.
            stages=[stage for stage in self._scan_stages(self.settings()) if stage!="ai"]
            with self.catalog.connect() as c:
                c.execute("BEGIN IMMEDIATE")
                totals=self._scan_totals(c,track_ids)
                c.execute("DELETE FROM enrichment_scan_targets")
                c.execute("INSERT INTO enrichment_scan_targets SELECT t.id,l.digest"+
                          BASE+PREFERRED+" WHERE l.digest IS NOT NULL AND "+MISSING+scope,params)
                for stage in stages:
                    # Only retry this stage if its field(s) are currently missing.
                    c.execute("DELETE FROM enrichment_attempts WHERE stage=? AND EXISTS ("
                              "SELECT 1"+BASE+PREFERRED+
                              " JOIN enrichment_scan_targets q ON q.track_id=t.id AND q.digest=l.digest"
                              " WHERE t.id=enrichment_attempts.track_id AND l.digest=enrichment_attempts.digest AND "+
                              STAGES[stage]+")",(stage,))
                c.execute("UPDATE enrichment_settings SET paused=0 WHERE id=1")
            with self._lock:
                for stage in NETWORK_STAGES:
                    self._reset_source_locked(stage)
                self._track_error=""
                self._mb_cache.clear()
                self._manual_running=True
            self._scan={**totals,"active":True,"scope":"selection" if track_ids is not None else "library"}
            self._wake.set()
            return self._scan_status_locked()

    def scan_status(self):
        with self._scan_lock:
            return self._scan_status_locked()

    def _scan_status_locked(self):
        settings=self.settings()
        enabled=self._scan_stages(settings)
        with self._lock:
            deferred={stage:message for stage,message in self._suspended.items() if stage in enabled}
            if "ai" in enabled and self._scan_ai_deferred:
                deferred["ai"]=self._scan_ai_deferred
        stages=[stage for stage in enabled if stage not in deferred]
        if self._scan is None:
            with self.catalog.connect() as c:
                totals=self._scan_totals(c)
            return {**totals,"started":False,"active":False,"paused":settings["paused"],
                    "ai_limit":0,"ai_processed":0,"ai_review":[],"stages":enabled,"deferred_sources":deferred,"pending":0,"completed":0,"unresolved":0,"changed":0,"errors":0,"review":[]}
        if self._scan["active"]:
            # Deferred sources are not reported as successfully completed. Their
            # still-missing fields move to review once other usable stages finish.
            predicates=[]
            for stage in stages:
                predicates.append("("+STAGES[stage]+" AND NOT EXISTS (SELECT 1 FROM enrichment_attempts e "
                                  "WHERE e.track_id=t.id AND e.digest=l.digest AND e.stage='"+stage+"'))")
            pending="("+" OR ".join(predicates)+")" if predicates else "0"
            with self.catalog.connect() as c:
                row=c.execute("SELECT COUNT(*) AS present,"
                              " COALESCE(SUM(NOT "+MISSING+"),0) AS complete,"
                              " COALESCE(SUM("+pending+"),0) AS pending,"
                              " COALESCE(SUM("+MISSING+" AND EXISTS (SELECT 1 FROM enrichment_attempts e "
                              "WHERE e.track_id=t.id AND e.digest=l.digest AND e.outcome='error'"
                              " AND e.stage IN ("+",".join("'"+stage+"'" for stage in enabled)+"))),0) AS errors"
                              +BASE+PREFERRED+
                              " JOIN enrichment_scan_targets q ON q.track_id=t.id AND q.digest=l.digest").fetchone()
                missing_fields={"artist":"t.artist","title":"t.title","album":"t.album","label":"t.label",
                                "genre":"t.genre","year":"t.year","cover":"d.cover",
                                "bpm":SORTS["bpm"],"key":FILTERS["key"]}
                review=c.execute("SELECT t.id,t.artist,t.title,"+
                                 ",".join(expr+" AS missing_"+field for field,expr in missing_fields.items())
                                 +BASE+PREFERRED+
                                 " JOIN enrichment_scan_targets q ON q.track_id=t.id AND q.digest=l.digest"
                                 " WHERE "+MISSING+" AND NOT "+pending+" ORDER BY t.artist,t.title LIMIT 25").fetchall()
                review=[{"id":r["id"],"artist":r["artist"],"title":r["title"],
                         "missing":[field for field in missing_fields if is_missing(r["missing_"+field])]} for r in review]
            count=self._scan["targets"]
            with self._lock:
                ai_inflight=bool(self._current and self._current["stage"]=="ai")
            self._scan.update(completed=row["complete"],pending=row["pending"],
                              unresolved=row["present"]-row["complete"]-row["pending"],
                              changed=count-row["present"],errors=row["errors"],
                              active=bool(row["pending"]) or ai_inflight,review=review,deferred_sources=deferred)
        with self._lock:
            if not self._scan["active"]:
                self._manual_running=False
            current=self._current
            ai_info={"ai_limit":self._scan_ai_limit,"ai_processed":self._scan_ai_processed,
                     "ai_review":list(self._scan_ai_review)}
            retry=max(0,int(max(self._net_retry if settings["online"] else 0,
                                self._itunes_retry if settings["itunes"] else 0,
                                self._coverart_retry if settings["coverart"] else 0)-time.monotonic()+.999))
        return {**self._scan,**ai_info,"started":True,"paused":settings["paused"],"stages":enabled,
                "current":current if self._scan["active"] else None,
                "retry_seconds":retry if self._scan["active"] else 0}

    def _active(self, stage):
        settings = self.settings()
        with self._lock:
            suspended=stage in self._suspended
            if stage=="web" and self._manual_running:
                return False
            if stage=="ai_import":
                return (self._import_ai_enabled and self._import_ai_left>0 and self._import_ai_queue
                        and not self._import_ai_deferred and not self._manual_running
                        and not self._stop.is_set() and not settings["paused"])
            if stage=="ai":
                return (self._manual_running and self._scan_ai_enabled and not self._scan_ai_deferred
                        and not self._stop.is_set() and not settings["paused"])
        return not suspended and not self._stop.is_set() and not settings["paused"] and (stage!="musicbrainz" or settings["online"]) and (stage!="itunes" or settings["itunes"]) and (stage!="coverart" or settings["coverart"]) and (stage!="web" or self.web_session.background_active())

    def _pick(self, stage):
        seen=self.web_session.background_seen() if stage=="web" else []
        with self._lock:
            manual=self._manual_running
        sql = ("SELECT t.id,t.title,l.path,l.digest"+BASE+
               " JOIN locations l ON l.id=(SELECT id FROM locations WHERE track_id=t.id AND available=1 ORDER BY id LIMIT 1)"
               " WHERE l.digest IS NOT NULL AND "+STAGES[stage]+
               (" AND EXISTS (SELECT 1 FROM enrichment_attempts e WHERE e.track_id=t.id AND e.digest=l.digest AND e.stage='cover')" if stage=="coverart" else "")+
               " AND NOT EXISTS (SELECT 1 FROM enrichment_attempts e WHERE e.track_id=t.id AND e.digest=l.digest AND e.stage=?)"+
               (" AND EXISTS (SELECT 1 FROM enrichment_scan_targets q WHERE q.track_id=t.id AND q.digest=l.digest)" if manual or stage=="ai" else "")+
               (" AND t.id NOT IN ("+",".join("?" for _ in seen)+")" if seen else "")+
               " ORDER BY l.id LIMIT 1")
        with self.catalog.connect() as c:
            row=c.execute(sql,(stage,*seen)).fetchone()
        return dict(row) if row else None

    def snapshot(self):
        settings = self.settings()
        with self.catalog.connect() as c:
            counts = {r[0]:r[1] for r in c.execute("SELECT outcome,COUNT(*) FROM enrichment_attempts GROUP BY outcome")}
            stages={}
            for stage,outcome,count in c.execute("SELECT stage,outcome,COUNT(*) FROM enrichment_attempts GROUP BY stage,outcome"):
                stages.setdefault(stage,{})[outcome]=count
        web=self.web_session.status()
        with self._lock:
            import_state={"enabled":self._import_ai_enabled,"queued":len(self._import_ai_queue),
                          "remaining":self._import_ai_left,"processed":self._import_ai_processed,
                          "deferred":self._import_ai_deferred,"review":list(self._import_ai_review.values())}
            return {**settings,"import_ai":import_state,"web":web,"current":self._current,"revision":self._revision,"message":self._error,
                    "counts":counts,"stages":stages,"suspended_sources":dict(self._suspended),"network_failures":self._network_failures,
                    "retry_seconds":max(0,int(self._net_retry-time.monotonic()+.999)),
                    "itunes_retry_seconds":max(0,int(self._itunes_retry-time.monotonic()+.999)),
                    "itunes_message":self._itunes_error,"itunes_failures":self._itunes_failures,
                    "coverart_retry_seconds":max(0,int(self._coverart_retry-time.monotonic()+.999)),
                    "coverart_message":self._coverart_error,"coverart_failures":self._coverart_failures,
                    "track_error":self._track_error,"audio_available":bool(self.ffmpeg and self.ffprobe)}

    def _mark(self, row, stage, outcome):
        with self.catalog.connect() as c:
            c.execute("INSERT OR REPLACE INTO enrichment_attempts VALUES(?,?,?,?)",(row["id"],row["digest"],stage,outcome))
        if outcome=="updated":
            with self._lock:
                self._revision+=1

    def _cover(self, row):
        from .covers import cache_cover
        path = Path(row["path"])
        if not path.is_file():
            raise ValueError("File non disponibile")
        cover = cache_cover(path,self.cache_dir)
        if not cover:
            return False
        with self.catalog.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            if not c.execute("SELECT 1 FROM locations WHERE track_id=? AND digest=? AND path=? AND available=1",
                             (row["id"],row["digest"],row["path"])).fetchone():
                raise ValueError("File aggiornato durante la scansione")
            c.execute("""INSERT INTO imported_details(track_id,cover) VALUES(?,?)
                 ON CONFLICT(track_id) DO UPDATE SET cover=excluded.cover
                 WHERE imported_details.cover IS NULL OR imported_details.cover=''""",(row["id"],cover.name))
        return True

    @staticmethod
    def _match_key(row,local):
        return (row["id"],row["digest"])+tuple(local.get(f) for f in ("artist","title","album","year","label","duration"))

    def _remember_match(self,row,local,proposal):
        key=self._match_key(row,local)
        with self._lock:
            self._mb_cache[key]=proposal
            self._mb_cache.move_to_end(key)
            while len(self._mb_cache)>128:
                self._mb_cache.popitem(last=False)

    def _mb_proposal(self,row,local):
        key=self._match_key(row,local)
        with self._lock:
            if key in self._mb_cache:
                self._mb_cache.move_to_end(key)
                return self._mb_cache[key]
        proposal=self.provider.proposal(local)
        self._remember_match(row,local,proposal)
        return proposal

    def _online_cover(self,row):
        from .covers import cache_image
        local=effective(self.catalog,row["id"])
        # If another stage already matched this exact recording, reuse that release.
        key=self._match_key(row,local)
        with self._lock:
            pending=key not in self._mb_cache and time.monotonic()<self._net_retry
            unavailable=self._suspended.get("musicbrainz") if key not in self._mb_cache else None
            retry=self._net_retry
        if unavailable:
            raise CoverArtUnavailable("Identificazione MusicBrainz: "+unavailable)
        if pending:
            with self._lock:
                self._coverart_retry=retry
                self._coverart_error="Identificazione MusicBrainz in attesa di rete."
            return None
        try:
            proposal=self._mb_proposal(row,local)
        except MusicBrainzUnavailable as exc:
            raise CoverArtUnavailable("Identificazione MusicBrainz: "+str(exc)) from None
        if not self._active("coverart"):
            return None
        if not proposal or proposal.get("provider")!="musicbrainz":
            return False
        # The metadata match must also agree with the known release edition/year.
        title=proposal.get("release_title")
        year=proposal.get("release_year")
        if not title or (local.get("album") and normalize(local["album"])!=normalize(title)):
            return False
        if local.get("year") and (not year or local["year"]!=year):
            return False
        mbid=str(UUID(proposal["external_id"]))
        data=self.coverart_provider.front(mbid)
        if not self._active("coverart"):
            return None
        if not data:
            return False
        cover=cache_image(data,self.cache_dir)
        if not cover:
            raise ValueError("Immagine copertina non valida")
        # Never change audio files, or a cover added while the network request was running.
        with self.catalog.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            if not c.execute("SELECT 1 FROM locations WHERE track_id=? AND digest=? AND path=? AND available=1",
                             (row["id"],row["digest"],row["path"])).fetchone():
                return None
            actual=c.execute("SELECT t.artist,t.title,t.album,t.year,t.duration,d.cover"+BASE+" WHERE t.id=?",(row["id"],)).fetchone()
            if actual is None or any(actual[f]!=local.get(f) for f in ("artist","title","album","year","duration")):
                return None
            if actual["cover"]:
                return False
            result=c.execute("""INSERT INTO imported_details(track_id,cover) VALUES(?,?)
                 ON CONFLICT(track_id) DO UPDATE SET cover=excluded.cover
                 WHERE imported_details.cover IS NULL OR imported_details.cover=''""",(row["id"],cover.name))
            if not result.rowcount:
                return False
            c.execute("""INSERT INTO cover_art_sources(track_id,provider,external_id,source_url,cover) VALUES(?,?,?,?,?)
                ON CONFLICT(track_id) DO UPDATE SET provider=excluded.provider,external_id=excluded.external_id,source_url=excluded.source_url,cover=excluded.cover""",
                (row["id"],"coverartarchive",mbid,"https://coverartarchive.org/release/"+mbid+"/front-500",cover.name))
        return True

    def _online(self, row, stage):
        local = effective(self.catalog,row["id"])
        proposal=self.itunes_provider.proposal(local) if stage=="itunes" else self._mb_proposal(row,local)
        if not self._active(stage):
            return None
        if not proposal or not proposal["changes"]:
            return False
        # The source file and all previous field values must still match.
        with self.catalog.connect() as c:
            valid = c.execute("SELECT 1 FROM locations WHERE track_id=? AND digest=? AND path=? AND available=1",
                              (row["id"],row["digest"],row["path"])).fetchone()
        if not valid:
            return None
        proposal["identity"]={f:local.get(f) for f in ("artist","title","album","duration")}
        updated=bool(apply(self.catalog,proposal,[change["field"] for change in proposal["changes"]])["updated"])
        if updated and stage=="musicbrainz":
            after={**local,**{change["field"]:change["proposed"] for change in proposal["changes"]}}
            # Keep the release match, but do not reuse already-applied field changes.
            self._remember_match(row,after,{**proposal,"changes":[]})
        return updated

    def verify_online(self, source="musicbrainz"):
        providers={"musicbrainz":self.provider,"itunes":self.itunes_provider,"coverart":self.coverart_provider}
        names={"musicbrainz":"MusicBrainz","itunes":"catalogo iTunes","coverart":"Cover Art Archive"}
        if source not in providers:
            raise ValueError("Fonte non valida")
        try:
            providers[source].verify()
        except (MusicBrainzUnavailable,ITunesUnavailable,CoverArtUnavailable,HTTPError,ValueError) as exc:
            message=str(exc) if isinstance(exc,(MusicBrainzUnavailable,ITunesUnavailable,CoverArtUnavailable)) else "Risposta "+names[source]+" non valida."
            self._source_failure(source,message,explicit=True)
            return {"verified":False,"message":message}
        self._source_success(source)
        if source=="musicbrainz":
            with self._lock:
                if self._suspended.get("coverart","").startswith("Identificazione MusicBrainz"):
                    self._reset_source_locked("coverart")
        self._wake.set()
        return {"verified":True,"message":"Connessione "+names[source]+" verificata."}

    def _run_ai_track(self,row):
        status=self.web_session.status()
        if not status["configured"] or status["remaining"]<=0:
            with self._lock:
                self._scan_ai_deferred="Ricerca web non configurata o crediti esauriti."
            return None
        if status.get("background_remaining") or status.get("background_inflight"):
            with self._lock:
                self._scan_ai_deferred="Ricerca web di prova in corso; riprova al termine."
            return None
        with self._lock:
            if self._scan_ai_processed>=self._scan_ai_limit:
                self._scan_ai_deferred="Limite richieste AI della scansione raggiunto."
                return None
        def stopped():
            if self._stop.is_set():return True
            with self.catalog.connect() as c:
                return not c.execute("SELECT 1 FROM locations WHERE track_id=? AND digest=? AND path=? AND available=1",
                                     (row["id"],row["digest"],row["path"])).fetchone()
        try:
            report=self.ai_completion.find(row["id"],True,stopped=stopped)
        except (RuntimeError, ValueError, OSError):
            with self._lock:
                self._scan_ai_deferred="AI locale o ricerca web non disponibile; riprova dopo la verifica."
            return None
        if stopped():return None
        with self._lock:
            if not report.get("complete"):
                self._scan_ai_processed+=1
            if report.get("proposals") or report.get("conflicts"):
                self._scan_ai_review.append({"id":row["id"],"title":row["title"],
                                             "conflicts":len(report.get("conflicts",[])),
                                             "proposals":len(report.get("proposals",[]))})
            if self._scan_ai_processed>=self._scan_ai_limit:
                self._scan_ai_deferred="Limite richieste AI della scansione raggiunto."
        return bool(report.get("saved") or report.get("cover_saved"))

    def _pick_import_ai(self):
        # Recheck effective metadata and digest immediately before spending credits.
        while self._active("ai_import"):
            with self._lock:
                if not self._import_ai_queue:
                    return None
                track_id,digest=next(iter(self._import_ai_queue.items()))
                generation=self._import_ai_generation
            sql=("SELECT t.id,t.title,l.path,l.digest"+BASE+
                 " JOIN locations l ON l.track_id=t.id AND l.available=1 AND l.digest=?"
                 " WHERE t.id=? AND "+STAGES["ai"]+
                 " AND NOT EXISTS (SELECT 1 FROM enrichment_attempts e WHERE e.track_id=t.id AND e.digest=l.digest AND e.stage='ai')"
                 " ORDER BY l.id LIMIT 1")
            with self.catalog.connect() as c:
                row=c.execute(sql,(digest,track_id)).fetchone()
            with self._lock:
                if generation!=self._import_ai_generation:
                    return None
                if row:
                    return {**dict(row),"generation":generation}
                self._import_ai_queue.pop(track_id,None)
        return None

    def _run_import_ai(self,row):
        status=self.web_session.status()
        generation=row["generation"]
        with self._lock:
            if generation!=self._import_ai_generation or not self._import_ai_enabled or not self._import_ai_left:
                return None
            if not status["configured"] or status["remaining"]<=0:
                self._import_ai_deferred="Ricerca web non configurata o crediti esauriti."
                return None
            if status.get("background_remaining") or status.get("background_inflight"):
                self._import_ai_deferred="Ricerca web di prova in corso."
                return None

        def stopped():
            with self._lock:
                if generation!=self._import_ai_generation or self._stop.is_set():
                    return True
            with self.catalog.connect() as c:
                return not c.execute("SELECT 1 FROM locations WHERE track_id=? AND digest=? AND path=? AND available=1",
                                     (row["id"],row["digest"],row["path"])).fetchone()

        # Do not repeat a manual AI review already available in this session.
        try:
            report=self.ai_completion.pending(row["id"])
            if not report:
                with self._lock:
                    if generation!=self._import_ai_generation or not self._import_ai_left:
                        return None
                    # Reserve before network access. Even a failed request cannot
                    # start an unlimited retry loop or exceed the authorized cap.
                    self._import_ai_left-=1
                    self._import_ai_processed+=1
                report=self.ai_completion.find(row["id"],True,stopped=stopped)
        except (RuntimeError, ValueError, OSError):
            with self._lock:
                if generation==self._import_ai_generation:
                    self._import_ai_deferred="AI locale o ricerca web non disponibile; autorizza un nuovo lotto dopo la verifica."
            return None
        if stopped():
            with self._lock:
                if generation==self._import_ai_generation:
                    self._import_ai_queue.pop(row["id"],None)
            return None
        with self._lock:
            if generation!=self._import_ai_generation:return None
            self._import_ai_queue.pop(row["id"],None)
            if report.get("proposals") or report.get("conflicts"):
                self._import_ai_review[row["id"]]={"id":row["id"],"title":row["title"],
                    "proposals":len(report.get("proposals",[])),"conflicts":len(report.get("conflicts",[]))}
                while len(self._import_ai_review)>50:
                    self._import_ai_review.popitem(last=False)
            if not self._import_ai_left:
                self._import_ai_deferred="Limite del lotto raggiunto; autorizza altre richieste."
        return bool(report.get("saved") or report.get("cover_saved"))

    def run_once(self):
        worked=False
        for stage in (*STAGES,"ai_import"):
            # Exhaust local and already-enabled catalog work before spending AI web credits.
            if stage in ("ai","ai_import") and worked:
                continue
            if not self._active(stage) or (stage=="audio" and not (self.ffmpeg and self.ffprobe)) or (stage=="musicbrainz" and time.monotonic()<self._net_retry) or (stage=="itunes" and time.monotonic()<self._itunes_retry) or (stage=="coverart" and time.monotonic()<self._coverart_retry):
                continue
            row=self._pick_import_ai() if stage=="ai_import" else self._pick(stage)
            if not row:
                if stage=="web":
                    # No more eligible missing-label tracks; end the explicit test.
                    self.web_session.background_stop()
                continue
            worked=True
            with self._lock:
                self._current={"stage":stage,"title":row["title"]}
            try:
                if stage=="cover":
                    updated=self._cover(row)
                elif stage=="audio":
                    result=analyze_track(self.catalog,row["id"],self.ffmpeg,self.ffprobe)
                    updated=bool(result.get("bpm") or result.get("camelot") not in (None,"","—"))
                elif stage=="web":
                    local=effective(self.catalog,row["id"])
                    found=self.web_session.background_search(row["id"],local["artist"],local["title"],local.get("album") or "")
                    if found and is_missing(local.get("label")) and not self.settings()["paused"] and not self._stop.is_set():
                        suggestion=self.web_session.automatic_label(row["id"],local["artist"],local["title"],local.get("album") or "")
                        if suggestion:
                            with self.catalog.connect() as c:
                                valid=c.execute("SELECT 1 FROM locations WHERE track_id=? AND digest=? AND path=? AND available=1",(row["id"],row["digest"],row["path"])).fetchone()
                            if valid and not self.settings()["paused"]:
                                proposal={"track_id":row["id"],"provider":"web","external_id":"web","source_url":suggestion["sources"][0]["url"],
                                          "identity":{f:local.get(f) for f in ("artist","title","album","duration")},
                                          "changes":[{"field":"label","current":local.get("label"),"proposed":suggestion["label"]}]}
                                try:
                                    if apply(self.catalog,proposal,["label"])["updated"]:
                                        self.web_session.mark_label_applied(row["id"],suggestion["label"])
                                        with self._lock:self._revision+=1
                                except ValueError:
                                    # Existing edit or changed track: keep the suggestion for manual review.
                                    pass
                    updated=None  # web attempts are session-local; only confirmed metadata persists
                elif stage=="coverart":
                    updated=self._online_cover(row)
                elif stage=="ai":
                    updated=self._run_ai_track(row)
                elif stage=="ai_import":
                    updated=self._run_import_ai(row)
                else:
                    updated=self._online(row,stage)
                if updated is not None:
                    self._mark(row,"ai" if stage=="ai_import" else stage,"updated" if updated else "no_match")
                if stage in NETWORK_STAGES and updated is not None:
                    self._source_success(stage)
            except (ITunesUnavailable,CoverArtUnavailable,MusicBrainzUnavailable) as exc:
                # A connectivity problem is never a per-track no-match. Keep
                # attempts retryable, but suspend the failing source for this
                # manual sweep (or after two consecutive background failures).
                self._source_failure(stage,str(exc))
            except Exception as exc:
                # A bad query, malformed record, or local update failure MUST NOT
                # block all following tracks in the queue.
                if stage=="web":
                    self.web_session.background_stop()
                elif stage=="ai":
                    with self._lock:self._scan_ai_deferred="Errore AI; riprova dopo la verifica."
                elif stage=="ai_import":
                    with self._lock:self._import_ai_deferred="Errore AI importazione; riprova dopo la verifica."
                else:
                    self._mark(row,stage,"error")
                with self._lock:
                    self._track_error="Errore "+stage+": "+row["title"]+" ("+type(exc).__name__+")."
            finally:
                with self._lock:
                    self._current=None
        return worked

    def _run(self):
        while not self._stop.is_set():
            try:
                worked=self.run_once()
                # Finalize the sweep even if its progress window was closed.
                with self._lock:
                    manual=self._manual_running
                if manual and not worked:
                    self.scan_status()
            except Exception:
                worked=False
                with self._lock:
                    self._error="Completamento sospeso temporaneamente; riprovo."
            self._wake.wait(0.1 if worked else 5)
            self._wake.clear()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def close(self):
        self.stop()
        if self._thread:
            self._thread.join(timeout=3)

