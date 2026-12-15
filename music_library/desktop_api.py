"""Presentation-neutral desktop API; no changes to existing desktop modules."""
from collections import OrderedDict
from threading import RLock
from .catalog import Catalog
from .view_model import LibraryViewModel
from .query import artist_page

class LibraryDesktopAPI:
    def __init__(self, database):
        self.model = LibraryViewModel(Catalog(database))
        self._artwork_cache = OrderedDict()
        self._artwork_bytes = 0
        self._artwork_lock = RLock()

    def tracks(self, search="", filters=None, sort="artist", descending=False, limit=100, offset=0):
        self.model.set_search(search)
        self.model.set_filters(filters or {})
        self.model.set_sort(sort, descending)
        self.model.offset = offset
        return self.model.tracks(limit)

    def groups(self, section, search="", limit=100, offset=0, filters=None):
        from .browse import browse
        return browse(self.model.catalog, section, search, limit, offset, filters)

    def select(self, track_id):
        self.model.select(track_id)
        return self.model.details()

    def set_mode(self, mode):
        self.model.set_mode(mode)
        return {"mode": self.model.mode, "selected_id": self.model.selected_id}

    def next_page(self, cursor=None, limit=100):
        return artist_page(self.model.catalog, cursor, limit)

    def artwork(self, track_id, cache_dir):
        import base64
        from pathlib import Path
        with self.model.catalog.connect() as c:
            row = c.execute("SELECT cover FROM imported_details WHERE track_id=?", (track_id,)).fetchone()
        if not row or not row[0]:
            return None
        root = Path(cache_dir).resolve()
        path = Path(row[0])
        if not path.is_absolute():
            path = root / path
        path = path.resolve()
        if not path.is_relative_to(root) or path.suffix.lower() not in (".jpg", ".jpeg"):
            return None
        try:
            stat = path.stat()
            key = (str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
            with self._artwork_lock:
                if key in self._artwork_cache:
                    self._artwork_cache.move_to_end(key)
                    return self._artwork_cache[key]
            with path.open("rb") as f:
                data = f.read(1024*1024+1)
            if len(data)>1024*1024 or not data.startswith(b"\xff\xd8"):
                return None
            result = "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
            after = path.stat()
            if (after.st_size, after.st_mtime_ns, after.st_ctime_ns) != key[1:]:
                return None
            with self._artwork_lock:
                previous = self._artwork_cache.pop(key, "")
                self._artwork_bytes += len(result) - len(previous)
                self._artwork_cache[key] = result
                while self._artwork_bytes > 16 * 1024 * 1024 or len(self._artwork_cache) > 256:
                    _, evicted = self._artwork_cache.popitem(last=False)
                    self._artwork_bytes -= len(evicted)
            return result
        except OSError:
            return None
