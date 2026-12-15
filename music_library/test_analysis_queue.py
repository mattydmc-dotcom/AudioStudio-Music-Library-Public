import unittest
from threading import Event
from unittest.mock import patch
from .analysis_queue import AnalysisQueue

class AnalysisQueueTests(unittest.TestCase):
    def test_duplicates_and_errors(self):
        queue = AnalysisQueue(None,"ffmpeg","ffprobe")
        with patch("music_library.analysis_queue.analyze_track",side_effect=[{},ValueError("fixture"),{}]) as analyze:
            queue.start(["a","a","b","c"])
            queue._thread.join(5)
            self.assertFalse(queue._thread.is_alive())
            state=queue.snapshot()
            self.assertEqual(analyze.call_count,3)
            self.assertEqual(state["completed"],3)
            self.assertEqual(state["failed"],1)
            self.assertEqual(state["percent"],100)
            self.assertEqual(state["status"],"finished")

    def test_cancel_and_reject_overlap(self):
        entered, release = Event(), Event()
        def analyze(*args):
            entered.set()
            if not release.wait(5):
                raise RuntimeError("timeout")
        queue=AnalysisQueue(None,"ffmpeg","ffprobe")
        with patch("music_library.analysis_queue.analyze_track",side_effect=analyze):
            queue.start(["a","b"])
            try:
                self.assertTrue(entered.wait(5))
                with self.assertRaises(RuntimeError):
                    queue.start(["c"])
                queue.cancel()
            finally:
                release.set()
                queue._thread.join(5)
            self.assertFalse(queue._thread.is_alive())
            state=queue.snapshot()
            self.assertEqual(state["status"],"cancelled")
            self.assertEqual(state["completed"],1)
            self.assertEqual(state["percent"],50)
            self.assertIsNone(state["current"])

if __name__=="__main__":
    unittest.main()
