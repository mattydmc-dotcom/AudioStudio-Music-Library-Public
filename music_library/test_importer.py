import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from .catalog import Catalog
from .importer import import_folder
from .monitor import reconcile_folder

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

    def test_on_added_notifies_only_committed_new_unique_incomplete_track(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            catalog=Catalog(base/"catalog.sqlite")
            tags={"title":"Test","artist":"Artist","album":"","label":"","genre":"Trance","year":2025,
                  "duration":1,"bpm":128,"musical_key":"8A","bitrate":128,"sample_rate":44100,"format":"WAV"}
            def write(path,frames):
                with wave.open(str(path),"wb") as w:
                    w.setparams((1,2,8000,0,"NONE","not compressed"))
                    w.writeframes(b"\x00\x00" * frames)
            events=[]
            def on_added(track,digest):
                with catalog.connect() as c:
                    self.assertTrue(c.execute("SELECT 1 FROM locations WHERE track_id=? AND digest=?",(track,digest)).fetchone())
                events.append((track,digest))
            first=base/"first.wav"
            duplicate=base/"duplicate.wav"
            write(first,8000)
            duplicate.write_bytes(first.read_bytes())
            with patch("music_library.importer.read_metadata",return_value=tags),patch("music_library.importer.cache_cover",return_value=None):
                import_folder(catalog,first,base/"covers",on_added=on_added)
                import_folder(catalog,first,base/"covers",on_added=on_added)
                import_folder(catalog,duplicate,base/"covers",on_added=on_added)
                write(first,16000)
                import_folder(catalog,first,base/"covers",on_added=on_added)
            self.assertEqual(len(events),1)
            self.assertEqual(len(catalog.page()),2)
            complete=base/"complete.wav"
            write(complete,24000)
            complete_tags={**tags,"album":"Release","label":"Records"}
            with patch("music_library.importer.read_metadata",return_value=complete_tags),patch("music_library.importer.cache_cover",return_value=base/"cover.jpg"):
                import_folder(catalog,complete,base/"covers",on_added=on_added)
            self.assertEqual(len(events),1)
            self.assertEqual(len(catalog.page()),3)

if __name__ == "__main__":
    unittest.main()
