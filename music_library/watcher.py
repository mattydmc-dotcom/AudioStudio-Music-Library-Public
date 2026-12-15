"""Periodic catalog refresh, independent of the graphical interface."""
from threading import Event, Thread, Lock
from pathlib import Path
from .importer import import_folder
from .monitor import reconcile_folder

class FolderWatcher:
    def __init__(self, catalog, roots, cache_dir, interval=60, callback=None):
        if interval < 1:
            raise ValueError("Intervallo minimo: un secondo")
        self.catalog = catalog
        self.roots = tuple(Path(p).absolute() for p in roots)
        self.cache_dir = cache_dir
        self.interval = interval
        self.callback = callback
        self._stop = Event()
        self._lock = Lock()
        self._thread = None

    def start(self):
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop.clear()
            self._thread = Thread(target=self._run, daemon=True)
            self._thread.start()
            return True

    def stop(self):
        self._stop.set()

    def _run(self):
        while not self._stop.is_set():
            for root in self.roots:
                if self._stop.is_set():
                    break
                try:
                    report = import_folder(self.catalog, root, self.cache_dir)
                    if not report["errors"] and not self._stop.is_set():
                        report["missing"] = reconcile_folder(self.catalog, root)
                except Exception as exc:
                    report = {"errors": [{"path": str(root), "error": str(exc)}]}
                if self.callback:
                    self.callback(root, report)
            self._stop.wait(self.interval)
