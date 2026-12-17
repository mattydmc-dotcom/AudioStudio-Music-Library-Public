"""Persistent background completion of missing local and independently enabled online metadata."""
import time
from urllib.error import HTTPError
from pathlib import Path
from threading import Event, Lock, Thread
from .query import BASE, SORTS, FILTERS
from .metadata_overrides import effective, apply
from .analysis import analyze_track
from .musicbrainz_provider import MusicBrainzProvider, MusicBrainzUnavailable
from .itunes_provider import ITunesProvider, ITunesUnavailable

STAGES = {
    "cover": "(d.cover IS NULL OR d.cover='')",
    "audio": "("+SORTS["bpm"]+" IS NULL OR "+FILTERS["key"]+" IS NULL)",
    "musicbrainz": "(t.artist<>'' AND t.title<>'' AND (t.album='' OR t.label='' OR t.year IS NULL))",
    "itunes": "(t.artist<>'' AND t.title<>'' AND (t.album='' OR t.year IS NULL))",
}

class AutoEnrichment:
    def __init__(self, catalog, cache_dir, ffmpeg=None, ffprobe=None, provider=None, autostart=True, itunes_provider=None):
        self.catalog, self.cache_dir = catalog, Path(cache_dir)
        self.ffmpeg, self.ffprobe = ffmpeg, ffprobe
        self.provider = provider or MusicBrainzProvider()
        self.itunes_provider = itunes_provider or ITunesProvider()
        self._stop, self._wake = Event(), Event()
        self._lock = Lock()
        self._current, self._revision, self._error = None, 0, ""
        self._net_retry = 0
        self._network_failures = 0
        self._track_error = ""
        self._itunes_retry=0
        self._itunes_error=""
        self._itunes_failures=0
        with catalog.connect() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS enrichment_attempts(
                track_id TEXT NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
                digest TEXT NOT NULL, stage TEXT NOT NULL, outcome TEXT NOT NULL,
                PRIMARY KEY(track_id,digest,stage))""")
            c.execute("""CREATE TABLE IF NOT EXISTS enrichment_settings(
                id INTEGER PRIMARY KEY CHECK(id=1), paused INTEGER NOT NULL, online INTEGER NOT NULL)""")
            if "itunes" not in {row[1] for row in c.execute("PRAGMA table_info(enrichment_settings)")}:
                c.execute("ALTER TABLE enrichment_settings ADD COLUMN itunes INTEGER NOT NULL DEFAULT 0")
            c.execute("INSERT OR IGNORE INTO enrichment_settings(id,paused,online,itunes) VALUES(1,0,0,0)")
        self._thread = Thread(target=self._run, name="library-auto-completion", daemon=True) if autostart else None
        if self._thread:
            self._thread.start()

    def settings(self):
        with self.catalog.connect() as c:
            row = c.execute("SELECT paused,online,itunes FROM enrichment_settings WHERE id=1").fetchone()
        return {"paused":bool(row[0]),"online":bool(row[1]),"itunes":bool(row[2])}

    def configure(self, paused=None, online=None, retry=False, itunes=None):
        if any(value is not None and type(value) is not bool for value in (paused,online,itunes)) or type(retry) is not bool:
            raise ValueError("Impostazione non valida")
        with self.catalog.connect() as c:
            c.execute("UPDATE enrichment_settings SET paused=COALESCE(?,paused),online=COALESCE(?,online),itunes=COALESCE(?,itunes) WHERE id=1",(paused,online,itunes))
            if retry:
                c.execute("DELETE FROM enrichment_attempts")
        if retry or online is True:
            # Explicit retry may also clear a previous connection backoff.
            with self._lock:
                self._net_retry=0
                self._error=""
                self._track_error=""
        if retry or itunes is True:
            with self._lock:
                self._itunes_retry=0
                self._itunes_error=""
        self._wake.set()
        return self.snapshot()

    def _active(self, stage):
        settings = self.settings()
        return not self._stop.is_set() and not settings["paused"] and (stage!="musicbrainz" or settings["online"]) and (stage!="itunes" or settings["itunes"])

    def _pick(self, stage):
        sql = ("SELECT t.id,t.title,l.path,l.digest"+BASE+
               " JOIN locations l ON l.id=(SELECT id FROM locations WHERE track_id=t.id AND available=1 ORDER BY id LIMIT 1)"
               " WHERE l.digest IS NOT NULL AND "+STAGES[stage]+
               " AND NOT EXISTS (SELECT 1 FROM enrichment_attempts e WHERE e.track_id=t.id AND e.digest=l.digest AND e.stage=?)"+
               " ORDER BY l.id LIMIT 1")
        with self.catalog.connect() as c:
            row=c.execute(sql,(stage,)).fetchone()
        return dict(row) if row else None

    def snapshot(self):
        settings = self.settings()
        with self.catalog.connect() as c:
            counts = {r[0]:r[1] for r in c.execute("SELECT outcome,COUNT(*) FROM enrichment_attempts GROUP BY outcome")}
            stages={}
            for stage,outcome,count in c.execute("SELECT stage,outcome,COUNT(*) FROM enrichment_attempts GROUP BY stage,outcome"):
                stages.setdefault(stage,{})[outcome]=count
        with self._lock:
            return {**settings,"current":self._current,"revision":self._revision,"message":self._error,
                    "counts":counts,"stages":stages,"network_failures":self._network_failures,
                    "retry_seconds":max(0,int(self._net_retry-time.monotonic()+.999)),
                    "itunes_retry_seconds":max(0,int(self._itunes_retry-time.monotonic()+.999)),
                    "itunes_message":self._itunes_error,"itunes_failures":self._itunes_failures,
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

    def _online(self, row, stage):
        local = effective(self.catalog,row["id"])
        provider=self.itunes_provider if stage=="itunes" else self.provider
        proposal = provider.proposal(local)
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
        return bool(apply(self.catalog,proposal,[change["field"] for change in proposal["changes"]])["updated"])

    def verify_online(self, source="musicbrainz"):
        if source=="itunes":
            try:
                self.itunes_provider.verify()
            except ITunesUnavailable as exc:
                with self._lock:
                    self._itunes_failures+=1
                    self._itunes_error=str(exc)
                    self._itunes_retry=time.monotonic()+120
                return {"verified":False,"message":str(exc)}
            with self._lock:
                self._itunes_error=""
                self._itunes_retry=0
            self._wake.set()
            return {"verified":True,"message":"Connessione catalogo iTunes verificata."}
        if source!="musicbrainz":
            raise ValueError("Fonte non valida")
        try:
            self.provider.verify()
        except (MusicBrainzUnavailable,HTTPError,ValueError) as exc:
            message=str(exc) if isinstance(exc,MusicBrainzUnavailable) else "Risposta MusicBrainz non valida."
            with self._lock:
                self._network_failures+=1
                self._error=message
                self._net_retry=time.monotonic()+120
            return {"verified":False,"message":message}
        with self._lock:
            self._error=""
            self._net_retry=0
        self._wake.set()
        return {"verified":True,"message":"Connessione MusicBrainz verificata."}

    def run_once(self):
        worked=False
        for stage in STAGES:
            if not self._active(stage) or (stage=="audio" and not (self.ffmpeg and self.ffprobe)) or (stage=="musicbrainz" and time.monotonic()<self._net_retry) or (stage=="itunes" and time.monotonic()<self._itunes_retry):
                continue
            row=self._pick(stage)
            if not row:
                continue
            worked=True
            with self._lock:
                self._current={"stage":stage,"title":row["title"]}
            try:
                if stage=="cover":
                    updated=self._cover(row)
                elif stage=="audio":
                    result=analyze_track(self.catalog,row["id"],self.ffmpeg,self.ffprobe)
                    updated=bool(result.get("bpm") or result.get("camelot"))
                else:
                    updated=self._online(row,stage)
                if updated is not None:
                    self._mark(row,stage,"updated" if updated else "no_match")
                if stage=="musicbrainz":
                    with self._lock:
                        self._error=""
                elif stage=="itunes":
                    with self._lock:
                        self._itunes_error=""
            except ITunesUnavailable as exc:
                # Independent backoff: no failure is attributed to the track.
                with self._lock:
                    self._itunes_failures+=1
                    self._itunes_retry=time.monotonic()+120
                    self._itunes_error=str(exc)
            except MusicBrainzUnavailable as exc:
                # A genuine network failure pauses online requests, not local work.
                with self._lock:
                    self._network_failures+=1
                    self._net_retry=time.monotonic()+120
                    self._error=str(exc)
            except Exception as exc:
                # A bad query, malformed record, or local update failure MUST NOT
                # block all following tracks in the queue.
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
