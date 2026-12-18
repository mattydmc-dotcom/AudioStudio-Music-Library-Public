"""Consolidated acceptance fixture for a portable migration to a new music root."""
import shutil
import sqlite3
import tempfile
import unittest
import wave
from contextlib import closing
from pathlib import Path

from PIL import Image

from scripts.launch_trial import ensure_trial_data
from . import playlists, tags
from .catalog import Catalog
from .importer import import_folder
from .view_model import LibraryViewModel


def write_wav(path, sample):
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        stream.writeframes(bytes([sample, 0]) * 8000)


class PortableCatalogMigrationTests(unittest.TestCase):
    def test_trial_snapshot_and_relink_preserve_curation_under_a_new_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prepared = root / "Portable"
            portable = prepared / "AudioStudioMusicLibrary"
            stable = portable / "music_library"
            stable.mkdir(parents=True)
            cover_cache = stable / "covers"
            old_music = root / "Old Music" / "EP"
            old_music.mkdir(parents=True)
            entry = old_music / "Notte È.wav"
            other = old_music / "Secondo.wav"
            write_wav(entry, 1)
            write_wav(other, 2)
            Image.new("RGB", (36, 36), "blue").save(old_music / "cover.jpg")

            db = stable / "catalog.sqlite"
            catalog = Catalog(db)
            self.assertEqual(import_folder(catalog, old_music, cover_cache)["added"], 2)
            ids = {row["title"]: row["id"] for row in catalog.page()}
            track = ids[entry.stem]
            queue = playlists.create(catalog, "Migrazione")
            ordered = [ids[other.stem], track, ids[other.stem]]
            playlists.add(catalog, queue, ordered)
            tags.set_tag(catalog, [track], "revelation", True)
            tags.set_tag(catalog, [track], "timeless", True)

            with closing(sqlite3.connect(db)) as writer:
                self.assertEqual(writer.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
                writer.execute("PRAGMA wal_autocheckpoint=0")
                writer.execute("UPDATE user_metadata SET rating=4,favorite=1,notes=? WHERE track_id=?",
                               ("Nota dal vecchio PC", track))
                writer.commit()
                trial, created = ensure_trial_data(prepared, portable)
                self.assertTrue(created)
            trial_library = trial / "music_library"
            copy = Catalog(trial_library / "catalog.sqlite")
            new_music = root / "New Music" / "EP"
            shutil.copytree(old_music, new_music)
            new_entry = new_music / entry.name
            wrong = root / "Wrong.wav"
            write_wav(wrong, 9)

            for prior, moved in ((entry, new_entry), (other, new_music / other.name)):
                self.assertEqual(copy.set_available(prior, False), 1)
                with self.assertRaises(ValueError):
                    copy.relocate(prior, wrong)
                copy.relocate(prior, moved)
                self.assertEqual(moved.read_bytes(), prior.read_bytes())
            report = import_folder(copy, new_music, trial_library / "covers")
            self.assertEqual((report["added"], report["unchanged"], report["duplicates"], report["errors"]),
                             (0, 2, [], []), report)
            self.assertEqual(playlists.items(copy, queue), ordered)
            self.assertEqual({tag["tag"] for tag in tags.get_tags(copy, track)}, {"revelation", "timeless"})
            model = LibraryViewModel(copy)
            model.select(track)
            detail = model.details()
            self.assertEqual((detail["rating"], detail["favorite"], detail["notes"]),
                             (4, 1, "Nota dal vecchio PC"))
            self.assertEqual((trial_library / "covers" / detail["cover"]).read_bytes(),
                             (cover_cache / detail["cover"]).read_bytes())
            with copy.connect() as c:
                self.assertEqual(c.execute("PRAGMA quick_check").fetchone()[0], "ok")
                self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertEqual(tuple(c.execute("SELECT path,available FROM locations WHERE track_id=?",
                                                 (track,)).fetchone()), (str(new_entry), 1))
            with catalog.connect() as c:
                self.assertEqual(tuple(c.execute("SELECT path,available FROM locations WHERE track_id=?",
                                                 (track,)).fetchone()), (str(entry), 1))
            self.assertEqual(ensure_trial_data(prepared, portable), (trial, False))
