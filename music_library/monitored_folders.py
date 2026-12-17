"""Persistent, opt-in-by-folder-import monitoring for the desktop catalog."""
from pathlib import Path
from threading import Event, Lock, Thread
from .catalog import _path_key
from .importer import import_folder
from .monitor import reconcile_folder


class MonitoredFolders:
    def __init__(self, catalog, cache_dir, interval=60, on_added=None):
        if interval < 1:
            raise ValueError("Intervallo minimo: un secondo")
        self.catalog, self.cache_dir, self.interval = catalog, cache_dir, interval
        self.on_added = on_added
        self._stop, self._scan_lock, self._state_lock = Event(), Lock(), Lock()
        self._revision = 0
        self._reports = {}
        with catalog.connect() as c:
            c.execute("CREATE TABLE IF NOT EXISTS monitored_folders(path_key TEXT PRIMARY KEY, path TEXT NOT NULL)")
        self._thread = Thread(target=self._run, name="music-library-monitor", daemon=True)
        self._thread.start()

    def roots(self):
        with self.catalog.connect() as c:
            return [r[0] for r in c.execute("SELECT path FROM monitored_folders ORDER BY path")]

    def import_path(self, path):
        with self._scan_lock:
            if self._stop.is_set():
                raise RuntimeError("Monitoraggio in chiusura")
            path = Path(path)
            report = import_folder(self.catalog, path, self.cache_dir, cancelled=self._stop.is_set, on_added=self.on_added)
            if path.is_dir() and not path.is_symlink() and not self._stop.is_set():
                root = str(path.resolve(strict=True))
                with self.catalog.connect() as c:
                    c.execute("INSERT OR REPLACE INTO monitored_folders VALUES(?,?)", (_path_key(root), root))
                with self._state_lock:
                    self._reports[root] = "Errori di importazione" if report["errors"] else "Monitorata"
            return report

    def remove(self, root):
        # Serialize with scans: after removal returns there can be no new scan of that root.
        with self._scan_lock:
            with self.catalog.connect() as c:
                c.execute("DELETE FROM monitored_folders WHERE path_key=?", (_path_key(root),))
            with self._state_lock:
                self._reports.pop(root, None)
        return self.status()

    def status(self):
        roots = self.roots()
        with self._state_lock:
            return {"revision": self._revision, "folders": [
                {"path": root, "status": self._reports.get(root, "In attesa di scansione")} for root in roots
            ]}

    def scan_once(self):
        for root in self.roots():
            if self._stop.is_set():
                break
            with self._scan_lock:
                if self._stop.is_set() or root not in self.roots():
                    continue
                changed = False
                try:
                    path = Path(root)
                    if not path.is_dir() or path.is_symlink():
                        raise ValueError("Cartella non disponibile")
                    changed = True  # A traversal error can follow a partial import.
                    report = import_folder(self.catalog, path, self.cache_dir, cancelled=self._stop.is_set, on_added=self.on_added)
                    changed = any(report.get(k, 0) for k in ("added", "updated", "restored"))
                    if not report["errors"] and not self._stop.is_set():
                        changed = bool(reconcile_folder(self.catalog, path)) or changed
                    status = "Errori di scansione" if report["errors"] else "Monitorata"
                except Exception:
                    status = "Cartella non disponibile o scansione incompleta"
                    # A partial scan may already have imported tracks.
                with self._state_lock:
                    self._reports[root] = status
                    if changed:
                        self._revision += 1

    def _run(self):
        while not self._stop.wait(self.interval):
            self.scan_once()

    def stop(self):
        self._stop.set()

    def close(self):
        self.stop()
        self._thread.join(timeout=3)
