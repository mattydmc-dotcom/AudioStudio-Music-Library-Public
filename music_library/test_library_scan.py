"""Manual sweep shares the background worker and never scans completed tracks."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from .auto_enrichment import AutoEnrichment
from .catalog import Catalog
from .metadata_overrides import effective
from .musicbrainz_provider import MusicBrainzUnavailable
from .itunes_provider import ITunesUnavailable
from .coverart_provider import CoverArtUnavailable


class ScanTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.catalog=Catalog(self.root/"library.sqlite")
        self.provider=Mock()
        self.provider.proposal.return_value=None
        self.auto=AutoEnrichment(self.catalog,self.root/"covers",
                                 "ffmpeg","ffprobe",self.provider,autostart=False)
        self.addCleanup(self.auto.close)

    def track(self, name, missing=None, unavailable=False):
        tid=self.catalog.add_track(name,self.root/(name+".wav"),artist="Artist",digest=name)
        with self.catalog.connect() as c:
            c.execute("UPDATE tracks SET album='Release',label=?,genre='Trance',year=2026 WHERE id=?",
                      ("" if missing=="label" else "Known Records",tid))
            c.execute("INSERT INTO imported_details(track_id,bpm,musical_key,cover) VALUES(?,?,?,?)",
                      (tid,None if missing=="bpm" else 128,"8A",None if missing=="cover" else "keep.jpg"))
            if unavailable:
                c.execute("UPDATE locations SET available=0 WHERE track_id=?",(tid,))
        return tid

    def test_complete_tracks_skipped_and_only_missing_label_written(self):
        complete=self.track("Complete")
        partial=self.track("Partial","label")
        self.track("Offline","cover",True)
        self.auto.configure(online=True)
        self.provider.proposal.return_value={"track_id":partial,"provider":"musicbrainz",
            "external_id":"12345678-1234-1234-1234-123456789012",
            "changes":[{"field":"label","current":"","proposed":"Found Records"}]}
        state=self.auto.scan_start()
        self.assertEqual((state["total"],state["skipped"],state["targets"],state["unavailable"],state["pending"]),(3,1,1,1,1))
        with patch.object(self.auto,"_cover") as cover,patch("music_library.auto_enrichment.analyze_track") as audio:
            self.auto.run_once()
            cover.assert_not_called();audio.assert_not_called()
        self.provider.proposal.assert_called_once()
        self.assertEqual(self.provider.proposal.call_args.args[0]["id"],partial)
        state=self.auto.scan_status()
        self.assertEqual((state["completed"],state["pending"],state["unresolved"]),(1,0,0))
        self.assertFalse(state["active"])
        self.assertEqual(effective(self.catalog,complete)["label"],"Known Records")
        self.assertEqual(effective(self.catalog,partial)["label"],"Found Records")
        self.assertEqual(self.auto.scan_start()["targets"],0)

    def test_pause_resume_then_retry_only_unresolved(self):
        tid=self.track("Partial","cover")
        self.auto.scan_start()
        self.auto.configure(paused=True)
        self.assertFalse(self.auto.run_once())
        self.assertTrue(self.auto.scan_status()["paused"])
        self.auto.configure(paused=False)
        with patch.object(self.auto,"_cover",return_value=False) as cover:
            self.auto.run_once()
            state=self.auto.scan_status()
            self.assertEqual((state["pending"],state["completed"],state["unresolved"]),(0,0,1))
            self.assertEqual(state["review"],[{"id":tid,"artist":"Artist","title":"Partial","missing":["cover"]}])
            self.assertTrue(self.auto.scan_start()["active"])
            self.auto.run_once()
            self.assertEqual(cover.call_count,2)
        self.provider.proposal.assert_not_called()

    def test_failed_source_is_deferred_not_completed_and_web_is_not_started(self):
        self.track("Partial","label")
        self.auto.configure(online=True)
        self.auto.web_session.configure("test","serpapi")
        self.provider.proposal.side_effect=MusicBrainzUnavailable("HTTP 503")
        self.auto.scan_start()
        self.auto.run_once()
        state=self.auto.scan_status()
        self.assertFalse(state["active"])
        self.assertEqual((state["pending"],state["completed"],state["unresolved"]),(0,0,1))
        self.assertEqual(state["deferred_sources"],{"musicbrainz":"HTTP 503"})
        self.assertEqual(state["retry_seconds"],0)
        self.assertFalse(self.auto.run_once())
        self.provider.proposal.assert_called_once()
        with self.catalog.connect() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM enrichment_attempts WHERE stage='musicbrainz'").fetchone()[0],0)
        self.assertEqual(self.auto.web_session.status()["remaining"],50)
        self.assertEqual(self.auto.web_session.status()["background_remaining"],0)

    def test_two_failed_sources_do_not_block_remaining_local_work(self):
        for name in ("Cover1","Cover2","Cover3"):
            self.track(name,"cover")
        partial=self.track("MissingFields","label")
        with self.catalog.connect() as c:
            c.execute("UPDATE tracks SET album='' WHERE id=?",(partial,))
        self.auto.configure(online=True,itunes=True,coverart=True)
        self.provider.proposal.side_effect=MusicBrainzUnavailable("HTTP 503")
        self.auto.itunes_provider=Mock()
        self.auto.itunes_provider.proposal.side_effect=ITunesUnavailable("HTTP 429")
        self.auto.scan_start()
        with patch.object(self.auto,"_cover",return_value=False) as cover,patch.object(self.auto,"_online_cover",side_effect=CoverArtUnavailable("Identificazione MusicBrainz: HTTP 503")) as remote_cover:
            self.auto.run_once()
            state=self.auto.scan_status()
            self.assertTrue(state["active"])
            self.assertEqual(set(state["deferred_sources"]),{"musicbrainz","itunes","coverart"})
            for _ in range(5):
                self.auto.run_once()
            state=self.auto.scan_status()
            self.assertFalse(state["active"])
            self.assertEqual((state["pending"],state["completed"],state["unresolved"]),(0,0,4))
            self.assertEqual(cover.call_count,3)
            remote_cover.assert_called_once()
        self.provider.proposal.assert_called_once()
        self.auto.itunes_provider.proposal.assert_called_once()
        self.provider.proposal.side_effect=None
        self.auto.itunes_provider.proposal.side_effect=None
        state=self.auto.scan_start()
        self.assertEqual(state["deferred_sources"],{})
        self.assertTrue(state["active"])

    def test_background_suspends_after_second_consecutive_failure(self):
        self.track("Partial","label")
        self.auto.configure(online=True)
        self.provider.proposal.side_effect=MusicBrainzUnavailable("HTTP 503")
        self.auto.run_once()
        self.assertGreater(self.auto.snapshot()["retry_seconds"],0)
        self.assertEqual(self.auto.snapshot()["suspended_sources"],{})
        with self.auto._lock:
            self.auto._net_retry=0
        self.auto.run_once()
        self.assertEqual(self.auto.snapshot()["suspended_sources"],{"musicbrainz":"HTTP 503"})
        self.assertEqual(self.auto.snapshot()["retry_seconds"],0)
        self.assertFalse(self.auto.run_once())
        self.assertEqual(self.provider.proposal.call_count,2)
        self.provider.proposal.side_effect=None
        self.auto.configure(retry=True)
        self.assertEqual(self.auto.snapshot()["suspended_sources"],{})
        self.auto.run_once()
        self.assertEqual(self.provider.proposal.call_count,3)

    def test_verify_reopens_suspended_source(self):
        self.track("Partial","label")
        self.auto.configure(online=True)
        self.provider.verify.side_effect=MusicBrainzUnavailable("HTTP 503")
        self.assertFalse(self.auto.verify_online()["verified"])
        self.assertEqual(self.auto.snapshot()["suspended_sources"],{"musicbrainz":"HTTP 503"})
        self.assertFalse(self.auto.run_once())
        self.provider.verify.side_effect=None
        self.assertTrue(self.auto.verify_online()["verified"])
        self.assertEqual(self.auto.snapshot()["suspended_sources"],{})
        self.assertTrue(self.auto.run_once())
        self.provider.proposal.assert_called_once()

    def test_disabled_source_or_missing_genre_remains_for_review(self):
        tid=self.track("Partial","label")
        with self.catalog.connect() as c:
            c.execute("UPDATE tracks SET genre='' WHERE id=?",(tid,))
        state=self.auto.scan_start()
        self.assertFalse(state["active"])
        self.assertEqual(state["review"][0]["missing"],["label","genre"])
        self.assertEqual(state["unresolved"],1)
        self.provider.proposal.assert_not_called()

    def test_new_import_not_counted_in_original_sweep(self):
        self.track("Partial","cover")
        self.auto.scan_start()
        self.track("New","cover")
        with patch.object(self.auto,"_cover",return_value=False):
            self.auto.run_once()
        state=self.auto.scan_status()
        self.assertEqual(state["targets"],1)
        self.assertFalse(state["active"])

    def test_file_change_during_sweep_not_counted_as_completed(self):
        tid=self.track("Partial","cover")
        self.auto.scan_start()
        with self.catalog.connect() as c:
            c.execute("UPDATE locations SET digest='changed' WHERE track_id=?",(tid,))
        state=self.auto.scan_status()
        self.assertEqual((state["pending"],state["changed"],state["completed"]),(0,1,0))

if __name__=="__main__":
    unittest.main()
