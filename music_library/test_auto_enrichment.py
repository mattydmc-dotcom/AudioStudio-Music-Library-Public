import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from .catalog import Catalog
from .auto_enrichment import AutoEnrichment
from .metadata_overrides import effective
from .query import query

class AutoEnrichmentTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.catalog=Catalog(self.root/"catalog.sqlite")
        self.track=self.catalog.add_track("Track",self.root/"test.wav",artist="Artist",digest="fixture")
        self.provider=Mock()
        self.provider.proposal.return_value={"track_id":self.track,"provider":"musicbrainz",
            "external_id":"12345678-1234-1234-1234-123456789012",
            "changes":[{"field":"label","current":"","proposed":"Label"}]}
        self.auto=AutoEnrichment(self.catalog,self.root/"covers","ffmpeg","ffprobe",self.provider,autostart=False)

    @patch.object(AutoEnrichment,"_cover",return_value=False)
    @patch("music_library.auto_enrichment.analyze_track",return_value={"bpm":128,"camelot":"8A"})
    def test_auto_runs_once_and_online_requires_opt_in(self,analyze,cover):
        self.assertTrue(self.auto.run_once())
        self.provider.proposal.assert_not_called()
        self.assertFalse(self.auto.run_once())
        self.assertEqual(analyze.call_count,1)
        self.assertEqual(cover.call_count,1)
        self.auto.configure(online=True)
        self.assertTrue(self.auto.run_once())
        self.assertEqual(effective(self.catalog,self.track)["label"],"Label")
        self.assertFalse(self.auto.run_once())
        self.assertEqual(self.provider.proposal.call_count,1)

    @patch.object(AutoEnrichment,"_cover",return_value=False)
    @patch("music_library.auto_enrichment.analyze_track",return_value={"bpm":128,"camelot":"8A"})
    def test_future_imports_and_pause(self,analyze,cover):
        self.auto.configure(paused=True)
        self.assertFalse(self.auto.run_once())
        self.auto.configure(paused=False)
        self.auto.run_once()
        self.catalog.add_track("New",self.root/"new.wav",artist="Artist",digest="new")
        self.assertTrue(self.auto.run_once())
        self.assertEqual(analyze.call_count,2)

    def test_local_bpm_precedes_analysis(self):
        from music_analysis import ANALYSIS_VERSION
        with self.catalog.connect() as c:
            c.execute("INSERT INTO imported_details(track_id,bpm,musical_key) VALUES(?,130,'9A')",(self.track,))
            c.execute("INSERT INTO analysis_cache VALUES(?,?,?)",("fixture",ANALYSIS_VERSION,'{"bpm":126,"camelot":"8A"}'))
        row=query(self.catalog)["items"][0]
        self.assertEqual((row["bpm"],row["musical_key"]),(130,"9A"))

class MusicBrainzTests(unittest.TestCase):
    def test_unambiguous_release_only(self):
        from .musicbrainz_provider import MusicBrainzProvider
        provider=MusicBrainzProvider(pause=0)
        release={"id":"12345678-1234-1234-1234-123456789012","title":"Album"}
        recording={"title":"Track (Extended Mix)","length":300000,"artist-credit":[{"name":"Artist"}],"releases":[release]}
        local={"id":"track","title":"Track (Extended Mix)","artist":"Artist","duration":300.0,"album":"Album","year":2024,"label":""}
        with patch.object(provider,"_get",side_effect=[{"count":1,"recordings":[recording]},
                 {**release,"date":"2020","label-info":[{"label":{"name":"Label"}}]}]):
            proposal=provider.proposal(local)
        self.assertEqual(proposal["changes"],[{"field":"label","current":"","proposed":"Label"}])
        with patch.object(provider,"_get",return_value={"count":1,"recordings":[{**recording,"title":"Track (Radio Edit)"}]}):
            self.assertIsNone(provider.proposal(local))
        with patch.object(provider,"_get",return_value={"count":1,"recordings":[{**recording,"releases":[release,{**release,"id":"22345678-1234-1234-1234-123456789012"}]}]}):
            self.assertIsNone(provider.proposal(local))
