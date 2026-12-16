import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from .catalog import Catalog
from .importer import import_folder
from .monitor import reconcile_folder
from .monitored_folders import MonitoredFolders
from . import playlists, tags
from PIL import Image

class ImportTests(unittest.TestCase):
    def test_import_rescan_update_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "audio"
            root.mkdir()
            path = root / "Track.WAV"
            def write(frames):
                with wave.open(str(path), "wb") as w:
                    w.setparams((1,2,8000,0,"NONE","not compressed"))
                    w.writeframes(b"\0\0" * frames)
            write(8000)
            catalog = Catalog(base / "catalog.sqlite")
            cache = base / "covers"
            first = import_folder(catalog,root,cache)
            self.assertEqual(first["errors"], [])
            self.assertEqual(first["added"],1)
            identifier = catalog.page()[0]["id"]
            with catalog.connect() as c:
                c.execute("UPDATE user_metadata SET rating=5,favorite=1 WHERE track_id=?",(identifier,))
            with patch("music_library.importer._sha256_file",side_effect=AssertionError("unexpected hashing")):
                second = import_folder(catalog,root,cache)
            self.assertEqual(second["errors"],[])
            self.assertEqual(second["unchanged"],1)
            write(16000)
            third = import_folder(catalog,root,cache)
            self.assertEqual(third["errors"],[])
            self.assertEqual(third["updated"],1)
            self.assertEqual(catalog.page()[0]["id"],identifier)
            path.unlink()
            self.assertEqual(reconcile_folder(catalog,root),1)
            with catalog.connect() as c:
                self.assertEqual(tuple(c.execute("SELECT rating,favorite FROM user_metadata WHERE track_id=?",(identifier,)).fetchone()),(5,1))
                self.assertEqual(c.execute("SELECT available FROM locations").fetchone()[0],0)
            root.rmdir()
            with self.assertRaises((ValueError,OSError)):
                reconcile_folder(catalog,root)

    def test_explicit_rescan_fills_only_missing_art_without_touching_curation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "release"
            root.mkdir()
            audio = root / "Track.wav"
            with wave.open(str(audio), "wb") as w:
                w.setparams((1,2,8000,0,"NONE","not compressed"))
                w.writeframes(b"\0\0" * 8000)
            original = audio.read_bytes()
            catalog = Catalog(base / "catalog.sqlite")
            monitor = MonitoredFolders(catalog, base / "covers")
            self.addCleanup(monitor.close)
            self.assertEqual(monitor.import_path(root)["added"], 1)
            track = catalog.page()[0]["id"]
            selection = playlists.create(catalog, "Set")
            playlists.add(catalog, selection, [track, track])
            tags.set_tag(catalog, [track], "revelation", True)
            with catalog.connect() as c:
                c.execute("UPDATE user_metadata SET rating=4 WHERE track_id=?", (track,))
            Image.new("RGB", (800, 600), "blue").save(root / "00-Test_Artist-Test_EP-Promo-2026-WEB.JPG")
            second = root / "00-Other_Artist-Other_EP-Promo-2026-WEB.jpg"
            Image.new("RGB", (800, 600), "orange").save(second)
            self.assertEqual(monitor.import_path(root)["covers_refreshed"], 0)
            second.unlink()
            with patch("music_library.importer._sha256_file", side_effect=AssertionError("unexpected hashing")):
                report = monitor.import_path(root)
            self.assertEqual((report["added"], report["updated"], report["unchanged"], report["covers_refreshed"]),
                             (0, 0, 1, 1), report)
            with catalog.connect() as c:
                cover = c.execute("SELECT cover FROM imported_details WHERE track_id=?", (track,)).fetchone()[0]
                self.assertEqual(c.execute("SELECT rating FROM user_metadata WHERE track_id=?", (track,)).fetchone()[0], 4)
                self.assertEqual([tuple(r) for r in c.execute("SELECT position,track_id FROM playlist_items ORDER BY position")],
                                 [(0, track), (1, track)])
            with Image.open(base / "covers" / cover) as image:
                self.assertEqual(image.size, (512, 384))
            self.assertEqual([x["tag"] for x in tags.get_tags(catalog, track)], ["revelation"])
            Image.new("RGB", (10, 10), "green").save(root / "cover.jpg")
            self.assertEqual(import_folder(catalog, root, base / "covers", force=True)["covers_refreshed"], 0)
            with catalog.connect() as c:
                self.assertEqual(c.execute("SELECT cover FROM imported_details WHERE track_id=?", (track,)).fetchone()[0], cover)
            self.assertEqual(audio.read_bytes(), original)
            monitor.close()

    def test_explicit_file_does_not_import_siblings(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name in ("one.wav", "two.wav"):
                with wave.open(str(base / name), "wb") as w:
                    w.setparams((1,2,8000,0,"NONE","not compressed"))
                    w.writeframes(b"\x00\x00" * 8000)
            catalog = Catalog(base / "catalog.sqlite")
            original = (base / "one.wav").read_bytes()
            report = import_folder(catalog, base / "one.wav", base / "covers")
            self.assertEqual(report["errors"], [])
            self.assertEqual(report["added"], 1)
            self.assertEqual(len(catalog.page()), 1)
            self.assertEqual((base / "one.wav").read_bytes(), original)
            self.assertEqual(import_folder(catalog, base / "one.wav", base / "covers")["unchanged"], 1)
            invalid = base / "invalid.txt"
            invalid.write_text("not audio")
            with self.assertRaises(ValueError):
                import_folder(catalog, invalid, base / "covers")

if __name__ == "__main__":
    unittest.main()
