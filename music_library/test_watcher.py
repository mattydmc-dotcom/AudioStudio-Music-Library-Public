import unittest
from threading import Event
from unittest.mock import patch
from .watcher import FolderWatcher

class WatcherTests(unittest.TestCase):
    def test_lifecycle(self):
        received = Event()
        reports = []
        def callback(root, report):
            reports.append(report)
            received.set()
        with patch("music_library.watcher.import_folder", return_value={"errors":[]}) as importer, patch("music_library.watcher.reconcile_folder", return_value=2):
            watcher = FolderWatcher(None, ["audio"], "cache", interval=60, callback=callback)
            try:
                self.assertTrue(watcher.start())
                self.assertTrue(received.wait(5))
                self.assertFalse(watcher.start())
                self.assertEqual(reports[0]["missing"],2)
            finally:
                watcher.stop()
                watcher._thread.join(5)
            self.assertFalse(watcher._thread.is_alive())
            self.assertEqual(importer.call_count,1)

    def test_unavailable_root(self):
        received = Event()
        reports = []
        def callback(root, report):
            reports.append(report)
            received.set()
        with patch("music_library.watcher.import_folder", side_effect=FileNotFoundError("offline")), patch("music_library.watcher.reconcile_folder") as reconcile:
            watcher = FolderWatcher(None, ["audio"], "cache", callback=callback)
            try:
                watcher.start()
                self.assertTrue(received.wait(5))
                self.assertTrue(reports[0]["errors"])
                reconcile.assert_not_called()
            finally:
                watcher.stop()
                watcher._thread.join(5)
