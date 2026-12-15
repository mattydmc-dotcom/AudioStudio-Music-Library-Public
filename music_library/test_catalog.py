from contextlib import closing
import hashlib
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from music_library import catalog as catalog_module
from music_library.catalog import Catalog

class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "catalog.sqlite"
        self.catalog = Catalog(self.path)

    def test_persistence(self):
        identifier = self.catalog.add_track("Arrival", "arrival.wav")
        self.assertEqual(Catalog(self.path).page()[0]["id"], identifier)

    def test_offline_preserves_track(self):
        identifier = self.catalog.add_track("Arrival", "arrival.wav")
        self.catalog.set_available("arrival.wav", False)
        self.assertEqual(self.catalog.page()[0]["id"], identifier)
        with self.catalog.connect() as c:
            self.assertEqual(c.execute("SELECT available FROM locations").fetchone()[0], 0)

    def test_duplicate_path_rolls_back(self):
        self.catalog.add_track("Arrival", "arrival.wav")
        with self.assertRaises(sqlite3.IntegrityError):
            self.catalog.add_track("Duplicate", "arrival.wav")
        self.assertEqual(len(self.catalog.page()), 1)

    def test_pagination(self):
        for title in ("C", "A", "B"):
            self.catalog.add_track(title, title+".wav")
        self.assertEqual(self.catalog.page(1,1)[0]["title"], "B")
        with self.assertRaises(ValueError):
            self.catalog.page(501)

    def test_legacy_database_not_overwritten(self):
        path = Path(self.tmp.name) / "legacy.sqlite"
        with closing(sqlite3.connect(path)) as c, c:
            c.execute("CREATE TABLE legacy(id INTEGER)")
        with self.assertRaises(ValueError):
            Catalog(path)
        with closing(sqlite3.connect(path)) as c, c:
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], 0)

    def test_relocation(self):
        old = Path(self.tmp.name) / "old.wav"
        new = old.with_name("new.wav")
        wrong = old.with_name("wrong.wav")
        payload = b"music" * 300_000  # exercise more than one SHA-256 read
        old.write_bytes(payload)
        wrong.write_bytes(b"other")
        digest = hashlib.sha256(payload).hexdigest()
        identifier = self.catalog.add_track("Arrival", old, digest=digest)
        with self.catalog.connect() as c:
            c.execute("UPDATE user_metadata SET rating=4,favorite=1,notes='Keep' WHERE track_id=?", (identifier,))
            c.execute("INSERT INTO playlists VALUES ('one','Mix')")
            c.execute("INSERT INTO playlist_items VALUES ('one',3,?)", (identifier,))
        self.catalog.set_available(old, False)
        old.rename(new)
        original = self.catalog.relocation_candidates(digest)
        for dest, expected in ((wrong, digest), (wrong, None), (new, "wrong"),
                               (old, digest), (old.parent, None)):
            with self.subTest(dest=dest, expected=expected):
                with self.assertRaises(ValueError):
                    self.catalog.relocate(old, dest, expected)
                self.assertEqual(self.catalog.relocation_candidates(digest), original)
        self.catalog.relocate(old, new)
        self.assertEqual(self.catalog.relocation_candidates(digest),
                         [{"track_id": identifier, "path": str(new), "available": 1}])
        self.assertEqual(new.read_bytes(), payload)
        with self.catalog.connect() as c:
            self.assertEqual(tuple(c.execute("SELECT rating,favorite,notes FROM user_metadata WHERE track_id=?", (identifier,)).fetchone()), (4,1,"Keep"))
            self.assertEqual(tuple(c.execute("SELECT position,track_id FROM playlist_items").fetchone()), (3,identifier))

    def test_windows_path_and_handle_signatures_can_differ(self):
        from types import SimpleNamespace
        target = Path(self.tmp.name) / "descriptor.wav"
        payload = b"unchanged audio"
        target.write_bytes(payload)
        real_fstat = os.fstat
        def alternate_fstat(fd):
            info = real_fstat(fd)
            return SimpleNamespace(
                st_mode=info.st_mode, st_dev=0, st_ino=0,
                st_size=info.st_size, st_mtime_ns=info.st_mtime_ns,
                st_ctime_ns=info.st_ctime_ns,
            )
        with patch.object(catalog_module, "_WINDOWS", True), patch.object(catalog_module.os, "fstat", side_effect=alternate_fstat):
            digest, signature = catalog_module._sha256_file(target)
        self.assertEqual(digest, hashlib.sha256(payload).hexdigest())
        self.assertEqual(signature, catalog_module._file_signature(target.stat()))

    def test_destination_changes_after_hash(self):
        target = Path(self.tmp.name) / "target.wav"
        payload = b"original audio"
        target.write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        self.catalog.add_track("A", "old.wav", digest=digest)
        self.catalog.set_available("old.wav", False)
        hash_file = catalog_module._sha256_file

        def change_after_hash(path):
            result = hash_file(path)
            target.write_bytes(b"replaced")
            return result

        with patch.object(catalog_module, "_sha256_file", side_effect=change_after_hash):
            with self.assertRaisesRegex(ValueError, "cambiato"):
                self.catalog.relocate("old.wav", target)
        self.assertEqual(self.catalog.relocation_candidates(digest)[0]["path"], "old.wav")

    def test_destination_collision_preserves_both_tracks(self):
        destination = Path(self.tmp.name) / "occupied.wav"
        destination.write_bytes(b"same audio")
        digest = hashlib.sha256(destination.read_bytes()).hexdigest()
        self.catalog.add_track("A", "old.wav", digest=digest)
        self.catalog.add_track("B", destination, digest=digest)
        self.catalog.set_available("old.wav", False)
        before = self.catalog.relocation_candidates(digest)
        with self.assertRaises(sqlite3.IntegrityError):
            self.catalog.relocate("old.wav", destination)
        self.assertEqual(self.catalog.relocation_candidates(digest), before)

    def test_windows_drive_paths_match_without_rewriting_display(self):
        original = r"D:\Musica\Arrival.wav"
        identifier = self.catalog.add_track("Arrival", original, digest="recorded")
        self.assertEqual(self.catalog.set_available("d:/MUSICA/./ALBUM/../arrival.wav", False), 1)
        self.assertEqual(self.catalog.relocation_candidates("recorded"),
                         [{"track_id": identifier, "path": original, "available": 0}])
        with self.assertRaises(sqlite3.IntegrityError):
            self.catalog.add_track("Duplicate", "d:/musica/arrival.wav")
        self.catalog.add_track("Different drive", "E:/musica/arrival.wav")
        self.assertEqual(len(self.catalog.page()), 2)

    def test_windows_unc_paths_match(self):
        self.catalog.add_track("Arrival", r"\\Server\Share\Tracks\Arrival.wav")
        self.assertEqual(self.catalog.set_available("//server/share/TRACKS/arrival.wav", False), 1)
        self.assertEqual(self.catalog.set_available("//server/other/tracks/arrival.wav", False), 0)

    @unittest.skipIf(os.name == "nt", "POSIX-only path semantics")
    def test_posix_names_remain_case_sensitive(self):
        self.catalog.add_track("A", "/Music/Arrival.wav")
        self.catalog.add_track("B", "/Music/arrival.wav")
        self.assertEqual(len(self.catalog.page()), 2)

    def _v1_db(self, paths):
        target = Path(self.tmp.name) / "v1.sqlite"
        with closing(sqlite3.connect(target)) as c, c:
            c.execute("CREATE TABLE tracks(id TEXT PRIMARY KEY, title TEXT NOT NULL)")
            c.execute("CREATE TABLE locations(id INTEGER PRIMARY KEY, track_id TEXT NOT NULL REFERENCES tracks(id), path TEXT NOT NULL UNIQUE, digest TEXT, available INTEGER NOT NULL DEFAULT 1)")
            c.execute("CREATE TABLE user_metadata(track_id TEXT PRIMARY KEY REFERENCES tracks(id), rating INTEGER, favorite INTEGER, notes TEXT)")
            for i, path in enumerate(paths):
                track_id = f"id{i}"
                c.execute("INSERT INTO tracks VALUES (?, 'Arrival')", (track_id,))
                c.execute("INSERT INTO locations(track_id,path,digest) VALUES (?, ?, 'recorded')", (track_id, path))
                c.execute("INSERT INTO user_metadata VALUES (?,4,1,'Preserve')", (track_id,))
            c.execute("PRAGMA user_version=1")
        return target

    def test_v1_migration_preserves_track_and_metadata(self):
        original = r"D:\Music\A.wav"
        catalog = Catalog(self._v1_db([original]))
        self.assertEqual(catalog.set_available("d:/music/a.wav", False), 1)
        self.assertEqual(Catalog(catalog.path).relocation_candidates("recorded"),
                         [{"track_id": "id0", "path": original, "available": 0}])
        with catalog.connect() as c:
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], 9)
            self.assertEqual(tuple(c.execute("SELECT * FROM user_metadata").fetchone()), ("id0",4,1,"Preserve"))

    def test_v1_normalized_collision_rolls_back_migration(self):
        target = self._v1_db([r"D:\Music\A.wav", "d:/music/a.wav"])
        with self.assertRaisesRegex(ValueError, "migrazione annullata"):
            Catalog(target)
        with closing(sqlite3.connect(target)) as c, c:
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual(c.execute("SELECT COUNT(*) FROM locations").fetchone()[0], 2)
            self.assertNotIn("path_key", [r[1] for r in c.execute("PRAGMA table_info(locations)")])

    def test_ambiguous_duplicates(self):
        self.catalog.add_track("A", "a.wav", digest="same")
        self.catalog.add_track("B", "b.wav", digest="same")
        self.assertEqual(len(self.catalog.relocation_candidates("same")), 2)

if __name__ == "__main__":
    unittest.main()
