import tempfile
import unittest
from pathlib import Path
from .catalog import Catalog
from .corrections import correct, scale_bpm

class CorrectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.catalog = Catalog(Path(temp.name)/"catalog.sqlite")
        self.track = self.catalog.add_track("Track",Path(temp.name)/"track.wav")

    def test_independent_updates(self):
        correct(self.catalog,self.track,camelot="8A")
        self.assertEqual(correct(self.catalog,self.track,bpm=128),{"bpm":128,"camelot":"8A"})
        self.assertEqual(scale_bpm(self.catalog,self.track,128,0.5),{"bpm":64,"camelot":"8A"})
        self.assertEqual(correct(self.catalog,self.track,camelot="9B"),{"bpm":64,"camelot":"9B"})
        self.assertEqual(correct(self.catalog,self.track,bpm=None),{"bpm":None,"camelot":"9B"})
        self.assertEqual(correct(self.catalog,self.track,camelot=None),{"bpm":None,"camelot":None})

    def test_validation(self):
        for bpm in (0,-1,float("inf"),float("nan"),True):
            with self.assertRaises(ValueError):
                correct(self.catalog,self.track,bpm=bpm)
        for key in ("0A","13B","8C"):
            with self.assertRaises(ValueError):
                correct(self.catalog,self.track,camelot=key)
        with self.assertRaises(ValueError):
            scale_bpm(self.catalog,self.track,128,3)

    def test_unrestricted_positive_bpm(self):
        for bpm in (0.5, 19, 150.25, 401, 1000):
            self.assertEqual(correct(self.catalog,self.track,bpm=bpm)["bpm"],bpm)
