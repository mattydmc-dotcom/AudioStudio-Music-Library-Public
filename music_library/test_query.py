import tempfile
import unittest
from pathlib import Path
from .catalog import Catalog
from .query import query
from .browse import browse
from .view_model import LibraryViewModel

class QueryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.catalog = Catalog(Path(self.tmp.name)/"catalog.sqlite")
        self.a = self.catalog.add_track("Arrival 100%", "a.mp3", "Alpha")
        self.b = self.catalog.add_track("Beyond", "b.mp3", "Beta")
        with self.catalog.connect() as c:
            c.execute("UPDATE tracks SET genre='Trance',album='Release',year=2026 WHERE id=?", (self.a,))
            c.execute("UPDATE tracks SET genre='House' WHERE id=?", (self.b,))
            c.execute("INSERT INTO imported_details(track_id,bpm,musical_key) VALUES(?,128,'8A')", (self.a,))
            c.execute("UPDATE user_metadata SET rating=5 WHERE track_id=?", (self.a,))

    def test_search_literal(self):
        self.assertEqual(query(self.catalog, "Alpha Arrival")["total"],1)
        self.assertEqual(query(self.catalog, "%")["total"],1)
        self.assertEqual(query(self.catalog, "_")["total"],0)

    def test_filters(self):
        result = query(self.catalog, filters={"genre":["Trance","House"],"bpm_min":120,"bpm_max":130,"key":["8A","9A"],"rating_min":4})
        self.assertEqual([r["id"] for r in result["items"]],[self.a])
        self.catalog.set_available("a.mp3",False)
        self.assertEqual(query(self.catalog,filters={"available":0})["total"],1)
        self.assertEqual({row["id"]: row["available"] for row in query(self.catalog)["items"]}, {self.a: 0, self.b: 1})
        from .query import artist_page
        self.assertEqual({row["id"]: row["available"] for row in artist_page(self.catalog)["items"]}, {self.a: 0, self.b: 1})

    def test_decimal_bpm_bands_include_each_track_once(self):
        samples = (119.5, 120, 128.382, 129, 140.5, 141)
        ids = {}
        for bpm in samples:
            ids[bpm] = self.catalog.add_track(str(bpm), f"decimal-{bpm}.wav", "Decimal")
        with self.catalog.connect() as c:
            for bpm, track_id in ids.items():
                c.execute("UPDATE tracks SET album=? WHERE id=?", (str(bpm), track_id))
                c.execute("INSERT INTO imported_details(track_id,bpm) VALUES(?,?)", (track_id, bpm))
        for low, high, expected in ((60, 120, {119.5}), (120, 129, {120, 128.382}),
                                    (129, 141, {129, 140.5}), (141, 201, {141})):
            with self.subTest(low=low, high=high):
                filters = {"artist": "Decimal", "bpm_min": low, "bpm_before": high}
                self.assertEqual({row["id"] for row in query(self.catalog, filters=filters)["items"]},
                                 {ids[bpm] for bpm in expected})
                self.assertEqual({row["album"] for row in browse(self.catalog, "release", filters=filters)["items"]},
                                 {str(bpm) for bpm in expected})
        inclusive = {"artist": "Decimal", "bpm_min": 120, "bpm_max": 120}
        self.assertEqual([row["id"] for row in query(self.catalog, filters=inclusive)["items"]], [ids[120]])

    def test_sort_and_page(self):
        self.assertEqual(query(self.catalog,sort="title",descending=True,limit=1)["items"][0]["id"],self.b)
        self.assertEqual(query(self.catalog,limit=1,offset=1)["items"][0]["id"],self.b)
        with self.assertRaises(ValueError):
            query(self.catalog,sort="invalid")

    def test_groups(self):
        self.assertEqual(browse(self.catalog,"artist")["total"],2)
        self.assertEqual(browse(self.catalog,"release","Release")["items"][0]["track_count"],1)

    def test_view_state(self):
        model = LibraryViewModel(self.catalog)
        model.set_search("Arrival")
        model.select(self.a)
        for mode in model.MODES:
            model.set_mode(mode)
            self.assertEqual(model.tracks()["total"],1)
            self.assertEqual(model.details()["id"],self.a)


    def test_cursor_traversal(self):
        from .query import artist_page
        for i in range(12):
            self.catalog.add_track("Arrival" if i%2 else "arrival", f"extra{i}.mp3", "Alpha" if i%2 else "alpha")
        with self.catalog.connect() as c:
            expected = [r[0] for r in c.execute("SELECT id FROM tracks ORDER BY artist COLLATE NOCASE,title COLLATE NOCASE,id")]
        actual = []
        cursor = None
        for _ in range(len(expected)+1):
            result = artist_page(self.catalog, cursor, limit=3)
            actual.extend(row["id"] for row in result["items"])
            cursor = result["next_cursor"]
            if cursor is None:
                break
        self.assertEqual(actual, expected)
        self.assertEqual(len(actual), len(set(actual)))
        with self.assertRaises(ValueError):
            artist_page(self.catalog, ["invalid"])
