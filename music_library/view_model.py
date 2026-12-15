"""Shared catalog state; independent of Qt and presentation."""
from .query import query, BASE, SORTS, FILTERS
from .browse import browse

class LibraryViewModel:
    MODES = ("precision", "immersive", "hybrid")

    def __init__(self, catalog):
        self.catalog = catalog
        self.mode = "hybrid"
        self.search = ""
        self.filters = {}
        self.sort = "artist"
        self.descending = False
        self.selected_id = None
        self.offset = 0

    def set_mode(self, mode):
        if mode not in self.MODES:
            raise ValueError("Vista non supportata")
        self.mode = mode

    def set_search(self, search):
        self.search = str(search)
        self.offset = 0

    def set_filters(self, filters):
        self.filters = dict(filters)
        self.offset = 0

    def set_sort(self, sort, descending=False):
        self.sort = sort
        self.descending = bool(descending)
        self.offset = 0

    def tracks(self, limit=100):
        return query(self.catalog, self.search, self.filters, self.sort,
                     self.descending, limit, self.offset)

    def groups(self, section, limit=100, offset=0):
        return browse(self.catalog, section, self.search, limit, offset, self.filters)

    def select(self, track_id):
        if track_id is not None:
            with self.catalog.connect() as c:
                if not c.execute("SELECT 1 FROM tracks WHERE id=?", (track_id,)).fetchone():
                    raise ValueError("Brano non presente")
        self.selected_id = track_id

    def details(self):
        if self.selected_id is None:
            return None
        with self.catalog.connect() as c:
            row = c.execute("SELECT t.*,"+SORTS["bpm"]+" AS bpm,"+FILTERS["key"]+" AS musical_key,d.cover,d.bitrate,d.sample_rate,d.format,u.rating,u.favorite,u.notes,json_extract(a.payload,'$.wave') AS waveform"+BASE+" WHERE t.id=?", (self.selected_id,)).fetchone()
            return dict(row) if row else None
