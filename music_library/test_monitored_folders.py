import tempfile
import unittest
import wave
from pathlib import Path
from .catalog import Catalog
from .monitored_folders import MonitoredFolders


class MonitoredFolderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve(strict=True)
        self.root = self.base / "music"
        self.root.mkdir()
        self.catalog = Catalog(self.base / "catalog.sqlite")

    def service(self):
        service = MonitoredFolders(self.catalog, self.base / "covers", interval=3600)
        self.addCleanup(service.close)
        return service

    def track(self, name):
        path = self.root / name
        with wave.open(str(path), "wb") as w:
            w.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            w.writeframes(b"\0\0" * 8000)
        return path

    def test_persistence_import_delete_restore_and_unmonitor(self):
        a = self.track("a.wav")
        monitor = self.service()
        monitor.import_path(self.root)
        monitor.close()
        monitor = self.service()
        self.assertEqual(monitor.roots(), [str(self.root)])
        b = self.track("b.wav")
        monitor.scan_once()
        self.assertEqual(monitor.status()["revision"], 1)
        self.assertEqual(len(self.catalog.page()), 2)
        original = a.read_bytes()
        a.unlink()
        monitor.scan_once()
        with self.catalog.connect() as c:
            self.assertEqual(c.execute("SELECT available FROM locations WHERE path=?", (str(a),)).fetchone()[0], 0)
        a.write_bytes(original)
        monitor.scan_once()
        self.assertEqual(monitor.status()["revision"], 3)
        with self.catalog.connect() as c:
            self.assertEqual(c.execute("SELECT available FROM locations WHERE path=?", (str(a),)).fetchone()[0], 1)
        monitor.remove(str(self.root))
        self.track("c.wav")
        monitor.scan_once()
        self.assertEqual(len(self.catalog.page()), 2)
        self.assertTrue(b.exists())

    def test_individual_file_and_disconnected_root(self):
        a = self.track("a.wav")
        monitor = self.service()
        monitor.import_path(a)
        self.assertEqual(monitor.roots(), [])
        monitor.import_path(self.root)
        self.root.rename(self.base / "disconnected")
        monitor.scan_once()
        self.assertIn("non disponibile", monitor.status()["folders"][0]["status"])
        with self.catalog.connect() as c:
            self.assertEqual(c.execute("SELECT available FROM locations").fetchone()[0], 1)
        self.assertEqual(monitor.status()["revision"], 0)

if __name__ == "__main__":
    unittest.main()
