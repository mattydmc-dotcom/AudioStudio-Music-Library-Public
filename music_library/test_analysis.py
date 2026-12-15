import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from .catalog import Catalog
from .analysis import analyze_track

class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.catalog = Catalog(root / "catalog.sqlite")
        self.audio = root / "track.wav"
        self.audio.write_bytes(b"fixture")
        self.digest = hashlib.sha256(b"fixture").hexdigest()
        self.track = self.catalog.add_track("Track", self.audio, digest=self.digest)

    @patch("music_analysis.inspect_audio")
    def test_cache(self, inspect):
        inspect.return_value = {"bpm":128,"camelot":"8A","wave":[0.1,0.2]}
        first = analyze_track(self.catalog,self.track,"ffmpeg","ffprobe")
        second = analyze_track(self.catalog,self.track,"ffmpeg","ffprobe")
        self.assertEqual(first,second)
        self.assertEqual(inspect.call_count,1)
        with self.catalog.connect() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM imported_details").fetchone()[0],0)

    @patch("music_analysis.inspect_audio")
    def test_changed_file(self, inspect):
        self.audio.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            analyze_track(self.catalog,self.track,"ffmpeg","ffprobe")
        inspect.assert_not_called()

    @patch("music_analysis.inspect_audio")
    def test_offline(self, inspect):
        self.catalog.set_available(self.audio,False)
        with self.assertRaises(ValueError):
            analyze_track(self.catalog,self.track,"ffmpeg","ffprobe")
        inspect.assert_not_called()
