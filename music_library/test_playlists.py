import tempfile
import unittest
from pathlib import Path
from .catalog import Catalog
from . import playlists as p

class PlaylistTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.catalog=Catalog(self.root/"catalog.sqlite")
        self.a=self.catalog.add_track("A",self.root/"a.wav")
        self.b=self.catalog.add_track("B",self.root/"b.wav")
        self.pid=p.create(self.catalog,"Session")

    def test_order_and_duplicates(self):
        p.add(self.catalog,self.pid,[self.a,self.b,self.a])
        original=p.items(self.catalog,self.pid)
        p.reorder(self.catalog,self.pid,[1,0,2],original)
        self.assertEqual(p.items(self.catalog,self.pid),[self.b,self.a,self.a])
        p.remove(self.catalog,self.pid,[1],[self.b,self.a,self.a])
        self.assertEqual(p.items(self.catalog,self.pid),[self.b,self.a])

    def test_append_after_sparse_legacy_positions(self):
        for positions in ((3,), (0, 2)):
            with self.subTest(positions=positions):
                tracks = [self.a, self.b][:len(positions)]
                with self.catalog.connect() as c:
                    c.execute("DELETE FROM playlist_items WHERE playlist_id=?", (self.pid,))
                    c.executemany("INSERT INTO playlist_items VALUES(?,?,?)",
                                  ((self.pid, position, track) for position, track in zip(positions, tracks)))
                self.assertEqual(p.add(self.catalog, self.pid, [self.a, self.b]), len(tracks) + 2)
                reopened = Catalog(self.root / "catalog.sqlite")
                self.assertEqual(p.items(reopened, self.pid), tracks + [self.a, self.b])
                with reopened.connect() as c:
                    result = c.execute("SELECT position FROM playlist_items WHERE playlist_id=? ORDER BY position",
                                       (self.pid,)).fetchall()
                self.assertEqual([row[0] for row in result], [*positions, positions[-1]+1, positions[-1]+2])

    def test_stale_order(self):
        p.add(self.catalog,self.pid,[self.a,self.b])
        with self.assertRaises(ValueError):
            p.reorder(self.catalog,self.pid,[0],[self.a])
        self.assertEqual(p.items(self.catalog,self.pid),[self.a,self.b])

    def test_offline_and_delete(self):
        p.add(self.catalog,self.pid,[self.a])
        self.catalog.set_available(self.root/"a.wav",False)
        reopened=Catalog(self.root/"catalog.sqlite")
        self.assertEqual(p.items(reopened,self.pid),[self.a])
        p.rename(reopened,self.pid,"New Session")
        self.assertEqual(p.list_playlists(reopened)[0]["name"],"New Session")
        p.delete(reopened,self.pid)
        self.assertEqual(len(reopened.page()),2)

    def test_reserved_names(self):
        for name in ("Preferiti","revelation","TIMELESS"," "):
            with self.assertRaises(ValueError):
                p.create(self.catalog,name)
