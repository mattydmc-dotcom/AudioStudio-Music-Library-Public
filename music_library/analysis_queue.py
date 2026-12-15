"""Single-worker analysis queue, independent of Qt."""
from threading import Lock, Event, Thread
from .analysis import analyze_track

class AnalysisQueue:
    def __init__(self, catalog, ffmpeg, ffprobe):
        self.catalog, self.ffmpeg, self.ffprobe = catalog, ffmpeg, ffprobe
        self._lock = Lock()
        self._cancel = Event()
        self._thread = None
        self._state = {"status":"idle","total":0,"completed":0,"failed":0,"current":None,"errors":[],"errors_omitted":0}

    def snapshot(self):
        with self._lock:
            state = dict(self._state)
            state["errors"] = [dict(e) for e in state["errors"]]
            state["percent"] = round(100*state["completed"]/state["total"],1) if state["total"] else 0
            return state

    def start(self, track_ids):
        ids = list(dict.fromkeys(track_ids))
        if not ids or any(not isinstance(i,str) or not i for i in ids):
            raise ValueError("Selezione brani non valida")
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise RuntimeError("Analisi già in corso")
            self._cancel.clear()
            self._state = {"status":"running","total":len(ids),"completed":0,"failed":0,"current":None,"errors":[],"errors_omitted":0}
            self._thread = Thread(target=self._run,args=(ids,),daemon=True)
            self._thread.start()

    def cancel(self):
        self._cancel.set()

    def _run(self, ids):
        try:
            for track_id in ids:
                if self._cancel.is_set():
                    break
                with self._lock:
                    self._state["current"] = track_id
                try:
                    analyze_track(self.catalog,track_id,self.ffmpeg,self.ffprobe)
                except Exception as exc:
                    with self._lock:
                        self._state["failed"] += 1
                        if len(self._state["errors"]) < 100:
                            self._state["errors"].append({"track_id":track_id,"message":str(exc)[:2048]})
                        else:
                            self._state["errors_omitted"] += 1
                finally:
                    with self._lock:
                        self._state["completed"] += 1
        finally:
            with self._lock:
                self._state["current"] = None
                self._state["status"] = "cancelled" if self._state["completed"] < len(ids) else "finished"
