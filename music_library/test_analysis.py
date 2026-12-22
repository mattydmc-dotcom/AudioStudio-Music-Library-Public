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

    @patch("music_analysis.inspect_audio")
    def test_old_cache_remains_visible_until_explicit_reanalysis(self, inspect):
        from music_analysis import ANALYSIS_VERSION
        from .view_model import LibraryViewModel
        from .corrections import correct
        model = LibraryViewModel(self.catalog)
        model.select(self.track)
        with self.catalog.connect() as c:
            c.execute("INSERT INTO analysis_cache VALUES(?,?,?)",(self.digest,ANALYSIS_VERSION-1,'{"bpm":70,"camelot":"5A"}'))
        self.assertEqual(model.details()['bpm'],70)
        inspect.return_value={"bpm":140,"camelot":"7B"}
        analyze_track(self.catalog,self.track,"ffmpeg","ffprobe")
        self.assertEqual(model.details()['bpm'],140)
        self.assertEqual(model.details()['musical_key'],'7B')
        correct(self.catalog,self.track,bpm=139,camelot='8A')
        self.assertEqual(model.details()['bpm'],139)
        self.assertEqual(model.details()['musical_key'],'8A')
        with self.catalog.connect() as c:
            c.execute("INSERT INTO imported_details(track_id,bpm,musical_key) VALUES(?,?,?)",(self.track,138,'9A'))
        correct(self.catalog,self.track,bpm=None,camelot=None)
        self.assertEqual(model.details()['bpm'],138)
        self.assertEqual(model.details()['musical_key'],'9A')

    def test_unknown_key_is_missing_not_complete(self):
        from music_analysis import ANALYSIS_VERSION
        from .view_model import LibraryViewModel
        model = LibraryViewModel(self.catalog)
        model.select(self.track)
        with self.catalog.connect() as c:
            c.execute("INSERT INTO analysis_cache VALUES(?,?,?)",(self.digest,ANALYSIS_VERSION,'{"bpm":70,"camelot":"—"}'))
        self.assertIsNone(model.details()['musical_key'])
