"""One real search and a grounded, session-only AI review. No audio file writes."""
from copy import deepcopy
from collections import OrderedDict
from threading import Lock, Event
from uuid import uuid4

from .metadata_overrides import WEB_FIELDS, apply, effective, is_missing, web_missing
from .metadata_matching import normalize
from .web_label_matching import merge_label_aliases, alias_keys
from .local_ai_trial import split_review_sources, empty_review


def _merge_verified(report, matches, fields):
    """Structured catalog facts outrank a snippet, not a conflicting value."""
    all_options=report["proposals"]+[p for c in report["conflicts"] for p in c["options"]]+report.get("unselected_candidates",[])
    next_id=max((p.get("id",0) for p in all_options+[report.get("cover_candidate") or {}]),default=0)+1
    for field in fields:
        direct=[]
        for match in matches:
            if field=="label":
                labels=merge_label_aliases([x for x in match.get("labels",[]) if isinstance(x,str) and x.strip()])
                value=labels[0] if len(labels)==1 else ""
            elif field=="year":
                year=match.get("year")
                value=str(year) if type(year) is int and 1900<=year<=2100 else ""
            elif field=="album":
                value=match.get("album")
            else:
                continue
            if not isinstance(value,str) or not value.strip() or len(value)>200:
                continue
            direct.append({"id":next_id,"field":field,"value":value,"evidence":"Scheda catalogo verificata",
                "url":match["url"],"source_title":match["album"],"verified_catalog":True,
                "support_count":1,"domains":[match["provider"]]})
            next_id+=1
        if not direct:continue
        options=direct+[p for p in all_options if p["field"]==field]
        unique={}
        mapping,_=alias_keys([p["value"] for p in options]) if field=="label" else ({},{})
        for p in options:
            key=normalize(p["value"])
            unique.setdefault(mapping.get(key,key),p)
        unique=list(unique.values())
        report["proposals"]=[p for p in report["proposals"] if p["field"]!=field]
        report["conflicts"]=[c for c in report["conflicts"] if c["field"]!=field]
        report["unselected_candidates"]=[p for p in report.get("unselected_candidates",[]) if p["field"]!=field]
        report["no_evidence"]=[f for f in report.get("no_evidence",[]) if f!=field]
        if len(unique)==1:report["proposals"].append(unique[0])
        else:report["conflicts"].append({"field":field,"options":unique})


class AICompletion:
    def __init__(self, catalog, web, ai, artwork=None, catalog_verification=False):
        self.catalog, self.web, self.ai = catalog, web, ai
        self.artwork = artwork
        self.catalog_verification = catalog_verification
        self._lock = Lock()
        self._cancel = Event()
        self._pending_lock = Lock()
        self._pending = OrderedDict()
        self._active_track = None
        self._last_track = None

    def cancel(self):
        self._cancel.set()
        self.ai.cancel()
        with self._pending_lock:
            track_id = self._active_track or self._last_track
            if track_id:
                self._pending.pop(track_id, None)

    def pending(self, track_id):
        with self._pending_lock:
            entry = self._pending.get(track_id)
            return deepcopy(entry[3]) if entry else None

    def _apply(self, track_id, row, options):
        changes = []
        for option in options:
            field = option["field"]
            if field not in WEB_FIELDS or not is_missing(row.get(field)):
                raise ValueError("Solo metadati mancanti verificati")
            value = option["value"]
            if field == "year":
                if not value.isascii() or not value.isdecimal() or len(value) != 4 or not 1900 <= int(value) <= 2100:
                    raise ValueError("Anno non valido")
                value = int(value)
            changes.append({"field": field, "current": row.get(field), "proposed": value,
                            "source_url": option["url"]})
        if not changes:
            return {"updated": 0}
        return apply(self.catalog, {"provider": "web", "external_id": "web",
            "source_url": options[0]["url"], "track_id": track_id,
            "identity": {f: row[f] for f in ("artist", "title", "album", "duration", "year", "label")},
            "changes": changes}, [c["field"] for c in changes])

    def find(self, track_id, auto_label=False, stopped=None):
        if type(auto_label) is not bool:
            raise ValueError("Autorizzazione non valida")
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("Analisi AI già in corso")
        try:
            self._cancel.clear()
            with self._pending_lock:
                self._pending.pop(track_id, None)
                self._active_track = track_id
            def cancelled():
                return self._cancel.is_set() or bool(stopped and stopped())
            if cancelled():
                raise RuntimeError("Analisi interrotta")
            row = effective(self.catalog, track_id)
            missing = web_missing(self.catalog, track_id)
            fields = [f for f in WEB_FIELDS if is_missing(row.get(f))]
            if not fields and not missing["missing_cover"]:
                return {"complete": True, "saved": [], "remaining": self.web.status()["remaining"]}
            state = self.ai.status()
            if not state["engine"] or not state["model"]:
                raise RuntimeError("Configura prima il motore e il modello AI locali")
            response = self.web.search(row["artist"], row["title"], row.get("album") or "")
            if cancelled():
                raise RuntimeError("Analisi interrotta")
            results,manual=split_review_sources(response["results"])
            matches,notes=[],[]
            if auto_label and self.artwork and self.catalog_verification:
                matches,notes=self.artwork.resolve(row,response["results"],cancelled,missing["missing_cover"])
            if cancelled():
                raise RuntimeError("Analisi interrotta")
            if not response["results"] and not matches:
                return {"no_results":True,"saved":[],"remaining":response["remaining"]}
            try:
                report=self.ai.review(row,results,fields,missing["missing_cover"]) if results else empty_review(fields)
            except (RuntimeError,ValueError,OSError) as exc:
                if cancelled() or not matches:raise
                report={**empty_review(fields),"ai_error":str(exc)}
            report["manual_sources"]=manual
            if notes:report["catalog_notes"]=notes
            if matches:_merge_verified(report,matches,fields)
            if cancelled():
                raise RuntimeError("Analisi interrotta")
            saved = []
            if auto_label:
                # Label aliases have their own stricter matcher. Other fields
                # require independent source domains and a unique AI-selected value.
                safe = [p for p in report["proposals"]
                        if p["field"] in fields
                        and (p.get("verified_catalog") is True or
                             (not report.get("ai_error") and not report.get("rejected") and
                              (p.get("corroborated") is True if p["field"] == "label"
                               else len(set(p.get("domains", []))) >= 2
                               and p.get("support_count", 0) >= 2
                               and bool(p.get("exact_domains")))))
                        and not any(c["field"] == p["field"] for c in report["conflicts"])]
                if safe:
                    self._apply(track_id, row, safe)
                    saved = safe
                    # The expected identity must include our own successful album write,
                    # but must not adopt unrelated concurrent edits from the catalog.
                    row = dict(row)
                    for p in safe:
                        row[p["field"]]=int(p["value"]) if p["field"]=="year" else p["value"]
                    report["proposals"] = [p for p in report["proposals"] if p not in safe]
            if auto_label and missing["missing_cover"] and self.artwork and (self.catalog_verification or
                    (not report.get("ai_error") and not report.get("rejected"))):
                if any(c["field"] in ("album", "year", "label") for c in report["conflicts"]):
                    report["cover_status"] = "Copertina non modificata: release da verificare."
                else:
                    try:
                        if self.catalog_verification:
                            artwork=self.artwork.recover_resolved(track_id,matches,cancelled)
                        else:
                            artwork=self.artwork.recover(track_id,report.get("cover_candidate"),cancelled)
                        if artwork.get("updated"):
                            report["cover_saved"] = artwork
                            report["cover_candidate"] = None
                        else:
                            report["cover_status"] = "Nessuna copertina verificata disponibile."
                    except (OSError, RuntimeError, ValueError):
                        report["cover_status"] = "Copertina non recuperata: catalogo o immagine non disponibili."
            # Source links and candidate values never come back from the UI.
            # Only IDs stored in the backend for this exact review can be applied.
            options = report["proposals"] + [p for conflict in report["conflicts"] for p in conflict["options"]]
            review_id = uuid4().hex
            result = {**report, "review_id": review_id, "saved": saved,
                      "remaining": response["remaining"], "read_only": False}
            if not cancelled():
                with self._pending_lock:
                    if not self._cancel.is_set():
                        self._pending[track_id] = (review_id, row, {p["id"]: p for p in options}, deepcopy(result))
                        self._last_track = track_id
                    while len(self._pending)>50:
                        self._pending.popitem(last=False)
            return deepcopy(result)
        finally:
            with self._pending_lock:
                self._active_track = None
            self._lock.release()

    def confirm(self, track_id, review_id, ids):
        with self._lock:
            with self._pending_lock:
                entry = self._pending.get(track_id)
            if not entry or entry[0] != review_id:
                raise ValueError("Risultati scaduti: ripeti la ricerca")
            _, row, candidates, _ = entry
            if not isinstance(ids, list) or not ids or any(type(i) is not int or i not in candidates for i in ids):
                raise ValueError("Selezione non valida")
            options = [candidates[i] for i in ids]
            if len({p["field"] for p in options}) != len(options):
                raise ValueError("Scegli una sola opzione per ogni campo")
            result = self._apply(track_id, row, options)
            with self._pending_lock:
                self._pending.pop(track_id, None)
            return result
