import tempfile
import io
from urllib.error import HTTPError, URLError
import socket
from .musicbrainz_provider import MusicBrainzProvider, MusicBrainzUnavailable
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

    @patch.object(AutoEnrichment,"_cover",return_value=False)
    @patch("music_library.auto_enrichment.analyze_track",return_value={"bpm":128,"camelot":"8A"})
    def test_malformed_track_does_not_block_next(self,analyze,cover):
        other=self.catalog.add_track("Next",self.root/"next.wav",artist="Artist",digest="next")
        self.provider.proposal.side_effect=[ValueError("Invalid recording"),None]
        self.auto.configure(online=True)
        self.auto.run_once()
        self.auto.run_once()
        self.assertEqual(self.provider.proposal.call_count,2)
        self.assertEqual(self.auto.snapshot()["stages"]["musicbrainz"],{"error":1,"no_match":1})

    @patch.object(AutoEnrichment,"_cover",return_value=False)
    @patch("music_library.auto_enrichment.analyze_track",return_value={"bpm":128,"camelot":"8A"})
    def test_network_failure_pauses_only_online_and_retry_resumes(self,analyze,cover):
        self.provider.proposal.side_effect=[MusicBrainzUnavailable("HTTP 503"),None]
        self.auto.configure(online=True)
        self.auto.run_once()
        state=self.auto.snapshot()
        self.assertEqual(state["network_failures"],1)
        self.assertGreater(state["retry_seconds"],0)
        self.assertEqual(state["message"],"HTTP 503")
        self.catalog.add_track("Next",self.root/"next.wav",artist="Artist",digest="next")
        self.auto.run_once()
        self.assertEqual(self.provider.proposal.call_count,1)
        self.assertEqual(analyze.call_count,2)
        self.auto.configure(retry=True)
        self.auto.run_once()
        self.assertEqual(self.provider.proposal.call_count,2)

    @patch.object(AutoEnrichment,"_cover",return_value=False)
    @patch("music_library.auto_enrichment.analyze_track",return_value={"bpm":128,"camelot":"8A"})
    def test_independent_itunes_opt_in_and_musicbrainz_failure(self,analyze,cover):
        itunes=Mock()
        itunes.proposal.return_value={"track_id":self.track,"provider":"itunes","external_id":"123",
            "source_url":"https://music.apple.com/it/album/track/456?i=123",
            "changes":[{"field":"album","current":"","proposed":"Release"},{"field":"year","current":None,"proposed":2026}]}
        self.auto.itunes_provider=itunes
        self.auto.run_once()
        itunes.proposal.assert_not_called()
        self.provider.proposal.side_effect=MusicBrainzUnavailable("HTTP 503")
        self.auto.configure(online=True,itunes=True)
        self.auto.run_once()
        self.assertEqual(effective(self.catalog,self.track)["album"],"Release")
        self.assertEqual(effective(self.catalog,self.track)["year"],2026)
        self.assertGreater(self.auto.snapshot()["retry_seconds"],0)
        self.assertEqual(self.auto.snapshot()["itunes_retry_seconds"],0)
        self.assertEqual(self.auto.snapshot()["stages"]["itunes"],{"updated":1})
        self.assertTrue(self.auto.settings()["itunes"])
        self.auto.run_once()
        self.assertEqual(itunes.proposal.call_count,1)

    @patch.object(AutoEnrichment,"_cover",return_value=False)
    @patch("music_library.auto_enrichment.analyze_track",return_value={"bpm":128,"camelot":"8A"})
    def test_itunes_network_failure_does_not_block_musicbrainz(self,analyze,cover):
        from .itunes_provider import ITunesUnavailable
        self.auto.itunes_provider=Mock()
        self.auto.itunes_provider.proposal.side_effect=ITunesUnavailable("HTTP 429")
        self.auto.configure(online=True,itunes=True)
        self.auto.run_once()
        state=self.auto.snapshot()
        self.assertEqual(effective(self.catalog,self.track)["label"],"Label")
        self.assertGreater(state["itunes_retry_seconds"],0)
        self.assertEqual(state["retry_seconds"],0)
        self.assertEqual(state["itunes_failures"],1)
        self.assertNotIn("itunes",state["stages"])

    def _cover_proposal(self,year=2026):
        return {"track_id":self.track,"provider":"musicbrainz","external_id":"12345678-1234-1234-1234-123456789012",
                "release_title":"Release","release_year":year,
                "changes":[{"field":"label","current":"","proposed":"Label"}]}

    @staticmethod
    def _image():
        from PIL import Image
        output=io.BytesIO()
        Image.new("RGB",(20,20),(20,30,40)).save(output,"PNG")
        return output.getvalue()

    @patch.object(AutoEnrichment,"_cover",return_value=False)
    @patch("music_library.auto_enrichment.analyze_track",return_value={"bpm":128,"camelot":"8A"})
    def test_online_cover_opt_in_reuses_metadata_match(self,analyze,cover):
        self.provider.proposal.return_value=self._cover_proposal()
        self.auto.coverart_provider=Mock()
        self.auto.coverart_provider.front.return_value=self._image()
        self.auto.run_once()
        self.auto.coverart_provider.front.assert_not_called()
        self.auto.configure(online=True,coverart=True)
        self.auto.run_once()
        self.assertEqual(self.provider.proposal.call_count,1)
        self.assertEqual(self.auto.coverart_provider.front.call_count,1)
        self.assertEqual(self.auto.snapshot()["stages"]["coverart"],{"updated":1})
        with self.catalog.connect() as c:
            source=c.execute("SELECT provider,external_id,cover FROM cover_art_sources WHERE track_id=?",(self.track,)).fetchone()
            saved=c.execute("SELECT cover FROM imported_details WHERE track_id=?",(self.track,)).fetchone()[0]
        self.assertEqual(source["provider"],"coverartarchive")
        self.assertEqual(saved,source["cover"])
        self.assertTrue((self.root/"covers"/saved).is_file())
        self.auto.run_once()
        self.assertEqual(self.auto.coverart_provider.front.call_count,1)

    @patch.object(AutoEnrichment,"_cover",return_value=False)
    @patch("music_library.auto_enrichment.analyze_track",return_value={"bpm":128,"camelot":"8A"})
    def test_online_cover_rejects_different_year(self,analyze,cover):
        with self.catalog.connect() as c:
            c.execute("UPDATE tracks SET year=2025 WHERE id=?",(self.track,))
        self.provider.proposal.return_value=self._cover_proposal()
        self.auto.coverart_provider=Mock()
        self.auto.configure(coverart=True)
        self.auto.run_once()
        self.auto.coverart_provider.front.assert_not_called()
        self.assertEqual(self.auto.snapshot()["stages"]["coverart"],{"no_match":1})

    @patch.object(AutoEnrichment,"_cover",return_value=False)
    @patch("music_library.auto_enrichment.analyze_track",return_value={"bpm":128,"camelot":"8A"})
    def test_cover_service_error_independent(self,analyze,cover):
        from .coverart_provider import CoverArtUnavailable
        self.provider.proposal.return_value=self._cover_proposal()
        self.auto.coverart_provider=Mock()
        self.auto.coverart_provider.front.side_effect=CoverArtUnavailable("HTTP 503")
        self.auto.configure(online=True,coverart=True)
        self.auto.run_once()
        state=self.auto.snapshot()
        self.assertEqual(effective(self.catalog,self.track)["label"],"Label")
        self.assertGreater(state["coverart_retry_seconds"],0)
        self.assertEqual(state["retry_seconds"],0)
        self.assertNotIn("coverart",state["stages"])

    @patch.object(AutoEnrichment,"_cover",return_value=False)
    @patch("music_library.auto_enrichment.analyze_track",return_value={"bpm":128,"camelot":"8A"})
    def test_online_cover_does_not_replace_manual_cover(self,analyze,cover):
        self.provider.proposal.return_value=self._cover_proposal()
        self.auto.coverart_provider=Mock()
        def assign_during_download(*args):
            with self.catalog.connect() as c:
                c.execute("INSERT INTO imported_details(track_id,cover) VALUES(?,?) ON CONFLICT(track_id) DO UPDATE SET cover=excluded.cover",(self.track,"manual.jpg"))
            return self._image()
        self.auto.coverart_provider.front.side_effect=assign_during_download
        self.auto.configure(coverart=True)
        self.auto.run_once()
        with self.catalog.connect() as c:
            self.assertEqual(c.execute("SELECT cover FROM imported_details WHERE track_id=?",(self.track,)).fetchone()[0],"manual.jpg")
            self.assertFalse(c.execute("SELECT 1 FROM cover_art_sources WHERE track_id=?",(self.track,)).fetchone())

    @patch.object(AutoEnrichment,"_cover",return_value=False)
    @patch("music_library.auto_enrichment.analyze_track",return_value={"bpm":128,"camelot":"8A"})
    def test_web_discovery_opt_in_before_musicbrainz_never_updates_tags(self,analyze,cover):
        from .web_search_provider import WebSearchSession
        import json
        order=[]
        def opener(request,timeout):
            order.append("web")
            return io.BytesIO(json.dumps({"organic_results":[{"title":"Track","link":"https://www.beatport.com/track/track/123","snippet":"Label"}]}).encode())
        self.auto.web_session=WebSearchSession(opener)
        self.auto.web_session.configure("test","serpapi")
        self.auto.run_once()
        self.assertEqual(order,[])
        self.auto.web_session.background_start(1)
        def mb(local):
            order.append("musicbrainz")
            return None
        self.provider.proposal.side_effect=mb
        self.auto.configure(online=True)
        self.auto.run_once()
        self.assertEqual(order,["web","musicbrainz"])
        self.assertEqual(self.auto.snapshot()["web"]["pending_count"],1)
        self.assertFalse(effective(self.catalog,self.track)["label"])
        self.assertNotIn("web",self.auto.snapshot()["stages"])
        self.auto.run_once()
        self.assertEqual(order,["web","musicbrainz"])

    @patch.object(AutoEnrichment,"_cover",return_value=False)
    @patch("music_library.auto_enrichment.analyze_track",return_value={"bpm":128,"camelot":"8A"})
    def test_web_auto_label_only_missing_and_with_explicit_opt_in(self,analyze,cover):
        from .web_search_provider import WebSearchSession
        import json
        self.auto.web_session=WebSearchSession(lambda *a,**kw:io.BytesIO(json.dumps({"organic_results":[
            {"title":"Track by Artist","link":"https://www.traxsource.com/track/1/track","snippet":"Label: Example Records"},
            {"title":"Track by Artist","link":"https://www.beatstats.com/track/track/1","snippet":"Label: Example Records · BPM 128"}]}).encode()))
        self.auto.web_session.configure("test","serpapi")
        self.auto.web_session.background_start(1,auto_label=True)
        self.assertTrue(self.auto.run_once())
        self.assertEqual(effective(self.catalog,self.track)["label"],"Example Records")
        self.assertEqual(self.auto.web_session.status()["auto_label_count"],1)
        with self.catalog.connect() as c:
            rows=c.execute("SELECT field,provider,source_url FROM metadata_overrides WHERE track_id=?",(self.track,)).fetchall()
            self.assertEqual([tuple(row) for row in rows],[("label","web","https://www.traxsource.com/track/1/track")])
        self.assertFalse(self.auto.web_session.automatic_label(self.track,"Artist","Track",""))
        # Start a new session: known label remains untouched and is not counted again.
        self.auto.web_session.configure("new-key","serpapi")
        self.auto.web_session.background_start(1,auto_label=True)
        self.auto.run_once()
        self.assertEqual(effective(self.catalog,self.track)["label"],"Example Records")
        self.assertEqual(self.auto.web_session.status()["auto_label_count"],0)

    @patch.object(AutoEnrichment,"_cover",return_value=False)
    @patch("music_library.auto_enrichment.analyze_track",return_value={"bpm":128,"camelot":"8A"})
    def test_web_batch_only_uses_requests_for_missing_labels_and_finishes(self,analyze,cover):
        from .web_search_provider import WebSearchSession
        import json
        with self.catalog.connect() as c:
            c.execute("UPDATE tracks SET label='Known Records' WHERE id=?",(self.track,))
        other=self.catalog.add_track("Next",self.root/"next.wav",artist="Artist",digest="next")
        calls=[]
        def opener(request,timeout):
            calls.append(request)
            return io.BytesIO(json.dumps({"organic_results":[{"title":"Next by Artist [Example Records]","link":"https://www.beatport.com/track/next/1"}]}).encode())
        self.auto.web_session=WebSearchSession(opener)
        self.auto.web_session.configure("test","serpapi")
        self.auto.web_session.background_start(10)
        self.auto.run_once()
        self.auto.run_once()
        self.assertEqual(len(calls),1)
        self.assertEqual(self.auto.web_session.pending_list()[0]["track_id"],other)
        self.assertEqual(self.auto.web_session.status()["background_remaining"],0)
        self.assertEqual(effective(self.catalog,self.track)["label"],"Known Records")

    def test_local_bpm_precedes_analysis(self):
        from music_analysis import ANALYSIS_VERSION
        with self.catalog.connect() as c:
            c.execute("INSERT INTO imported_details(track_id,bpm,musical_key) VALUES(?,130,'9A')",(self.track,))
            c.execute("INSERT INTO analysis_cache VALUES(?,?,?)",("fixture",ANALYSIS_VERSION,'{"bpm":126,"camelot":"8A"}'))
        row=query(self.catalog)["items"][0]
        self.assertEqual((row["bpm"],row["musical_key"]),(130,"9A"))

class MusicBrainzTests(unittest.TestCase):
    def test_canonical_endpoint_and_diagnostics(self):
        def opener(request,timeout):
            self.assertTrue(request.full_url.startswith("https://musicbrainz.org/ws/2/recording/?"))
            return io.BytesIO(b'{"recordings":[]}')
        self.assertTrue(MusicBrainzProvider(opener,pause=0).verify())
        for error,expected in [(HTTPError("https://musicbrainz.org",403,"Forbidden",{},None),"HTTP 403"),
                               (HTTPError("https://musicbrainz.org",503,"Busy",{},None),"HTTP 503"),
                               (URLError(socket.gaierror("DNS failed")),"DNS")]:
            with self.subTest(expected=expected):
                provider=MusicBrainzProvider(Mock(side_effect=error),pause=0)
                with self.assertRaisesRegex(MusicBrainzUnavailable,expected):
                    provider.verify()
        with self.assertRaisesRegex(MusicBrainzUnavailable,"non JSON"):
            MusicBrainzProvider(lambda *a,**kw:io.BytesIO(b"<html>blocked</html>"),pause=0).verify()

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
