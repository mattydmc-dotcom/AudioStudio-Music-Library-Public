"""One real search and a grounded, session-only AI review. No audio file writes."""
from copy import deepcopy
from collections import OrderedDict
from threading import Lock, Event
from uuid import uuid4

from .metadata_overrides import WEB_FIELDS, apply, effective, is_missing, web_missing


class AICompletion:
    def __init__(self, catalog, web, ai, artwork=None):
        self.catalog, self.web, self.ai = catalog, web, ai
        self.artwork = artwork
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
            "identity": {f: row[f] for f in ("artist", "title", "album", "duration")},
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
            if not response["results"]:
                return {"no_results": True, "saved": [], "remaining": response["remaining"]}
            report = self.ai.review(row, response["results"], fields, missing["missing_cover"])
            if cancelled():
                raise RuntimeError("Analisi interrotta")
            saved = []
            if auto_label and not report.get("ai_error") and not report.get("rejected"):
                # Label aliases have their own stricter matcher. Other fields
                # require independent source domains and a unique AI-selected value.
                safe = [p for p in report["proposals"]
                        if p["field"] in fields
                        and (p.get("corroborated") is True if p["field"] == "label"
                             else len(set(p.get("domains", []))) >= 2
                             and p.get("support_count", 0) >= 2
                             and bool(p.get("exact_domains")))
                        and not any(c["field"] == p["field"] for c in report["conflicts"])]
                if safe:
                    self._apply(track_id, row, safe)
                    saved = safe
                    # The expected identity must include our own successful album write,
                    # but must not adopt unrelated concurrent edits from the catalog.
                    row = dict(row)
                    for p in safe:
                        if p["field"] == "album":
                            row["album"] = p["value"]
                    report["proposals"] = [p for p in report["proposals"] if p not in safe]
            if auto_label and missing["missing_cover"] and self.artwork and not report.get("ai_error") and not report.get("rejected"):
                if any(c["field"] in ("album", "year", "label") for c in report["conflicts"]):
                    report["cover_status"] = "Copertina non modificata: release da verificare."
                else:
                    try:
                        artwork = self.artwork.recover(track_id, report.get("cover_candidate"), cancelled)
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
