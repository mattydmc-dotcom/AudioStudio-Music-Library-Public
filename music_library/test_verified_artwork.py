import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock
from PIL import Image

from .catalog import Catalog
from .metadata_overrides import web_missing
from .verified_artwork import VerifiedArtwork

MBID = "76df3287-6cda-33eb-8e9a-044b5e15ffdd"


class VerifiedArtworkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.catalog = Catalog(self.root / "catalog.sqlite")
        self.track = self.catalog.add_track("Track (Extended Mix)", self.root / "track.mp3",
                                            artist="Artist", digest="recording")
        with self.catalog.connect() as c:
            c.execute("UPDATE tracks SET album='Track', year=2025, duration=360 WHERE id=?",(self.track,))
        self.mb, self.archive = Mock(), Mock()
        self.mb.proposal.return_value = {"provider":"musicbrainz", "external_id":MBID,
                                         "release_title":"Track","release_year":2025}
        data = io.BytesIO()
        Image.new("RGB",(32,32),"red").save(data,"JPEG")
        self.data = data.getvalue()
        self.archive.front.return_value = self.data
        self.service = VerifiedArtwork(self.catalog,self.root/"covers",self.mb,self.archive)

    def test_verified_cover_and_provenance(self):
        result = self.service.recover(self.track)
        self.assertEqual(result["updated"],1)
        self.assertFalse(web_missing(self.catalog,self.track)["missing_cover"])
        self.archive.front.assert_called_once_with(MBID)
        with self.catalog.connect() as c:
            row = c.execute("SELECT provider,external_id,cover FROM cover_art_sources WHERE track_id=?",
                            (self.track,)).fetchone()
            self.assertEqual((row[0],row[1]),("coverartarchive",MBID))
            self.assertTrue((self.root/"covers"/row[2]).is_file())
        self.assertEqual(self.service.recover(self.track)["updated"],0)
        self.archive.front.assert_called_once()

    def test_wrong_edition_or_year_never_downloaded(self):
        self.mb.proposal.return_value["release_year"] = 2024
        self.assertEqual(self.service.recover(self.track)["updated"],0)
        self.mb.proposal.return_value["release_year"] = 2025
        self.mb.proposal.return_value["release_title"] = "Compilation"
        self.assertEqual(self.service.recover(self.track)["updated"],0)
        self.archive.front.assert_not_called()

    def test_manual_cover_during_download_not_replaced(self):
        def download(_):
            with self.catalog.connect() as c:
                c.execute("INSERT INTO imported_details(track_id,cover) VALUES(?,?)",(self.track,"manual.jpg"))
            return self.data
        self.archive.front.side_effect = download
        self.assertEqual(self.service.recover(self.track)["updated"],0)
        with self.catalog.connect() as c:
            self.assertEqual(c.execute("SELECT cover FROM imported_details WHERE track_id=?",(self.track,)).fetchone()[0],"manual.jpg")
            self.assertEqual(c.execute("SELECT COUNT(*) FROM cover_art_sources").fetchone()[0],0)

    def test_discogs_exact_release_and_primary_image(self):
        discogs = Mock()
        discogs.release.return_value = {"title":"Track","year":2025,"artists":["Artist"],
            "tracks":[{"title":"Track (Extended Mix)","artists":["Artist"],"duration":"6:00"}],
            "images":[{"primary":True,"url":"https://i.discogs.com/fixture.jpg"}]}
        image = Mock(return_value=self.data)
        service = VerifiedArtwork(self.catalog,self.root/"covers",self.mb,self.archive,
                                  discogs=lambda:discogs,discogs_preview=image)
        result = service.recover(self.track,{"url":"https://www.discogs.com/release/123-Artist-Track"})
        self.assertEqual(result["provider"],"discogs")
        discogs.release.assert_called_once_with("123")
        image.assert_called_once()
        self.mb.proposal.assert_not_called()

    def test_discogs_wrong_mix_never_downloaded(self):
        discogs = Mock()
        discogs.release.return_value = {"title":"Track","year":2025,"artists":["Artist"],
            "tracks":[{"title":"Track (Radio Edit)","artists":["Artist"],"duration":"6:00"}],
            "images":[{"primary":True,"url":"https://i.discogs.com/fixture.jpg"}]}
        self.mb.proposal.return_value = None
        image = Mock(return_value=self.data)
        service = VerifiedArtwork(self.catalog,self.root/"covers",self.mb,self.archive,
                                  discogs=lambda:discogs,discogs_preview=image)
        self.assertEqual(service.recover(self.track,{"url":"https://www.discogs.com/release/123"})["updated"],0)
        image.assert_not_called()

    def test_cancel_after_download_prevents_writing(self):
        cancelled = Mock(side_effect=[False,False,False,True])
        self.assertEqual(self.service.recover(self.track,cancelled=cancelled)["updated"],0)
        self.assertTrue(web_missing(self.catalog,self.track)["missing_cover"])

    def test_direct_catalog_reuses_exact_discogs_release_without_extra_lookup(self):
        self.mb.proposal.return_value=None
        discogs=Mock()
        discogs.exact_release_ids.return_value=["123"]
        discogs.release.return_value={"title":"Track","year":2025,"artists":["Artist"],
            "labels":["Example Records"],
            "tracks":[{"title":"Track (Extended Mix)","artists":["Artist"],"duration":"6:00"}],
            "images":[{"primary":True,"url":"https://i.discogs.com/fixture.jpg"}]}
        image=Mock(return_value=self.data)
        service=VerifiedArtwork(self.catalog,self.root/"covers",self.mb,self.archive,
                                 discogs=lambda:discogs,discogs_preview=image)
        from .metadata_overrides import effective
        match,notes=service.resolve(effective(self.catalog,self.track),[])
        self.assertEqual(notes,[])
        self.assertEqual([x["provider"] for x in match],["discogs"])
        self.assertEqual(match[0]["labels"],["Example Records"])
        self.assertEqual(service.recover_resolved(self.track,match)["provider"],"discogs")
        discogs.release.assert_called_once_with("123")
        discogs.exact_release_ids.assert_called_once()

    def test_direct_match_rejects_wrong_year_and_multiple_discogs_editions(self):
        self.mb.proposal.return_value["release_year"]=2024
        discogs=Mock()
        discogs.exact_release_ids.return_value=["123","456"]
        discogs.release.return_value={"title":"Track","year":2025,"artists":["Artist"],
            "labels":["Example Records"],"tracks":[{"title":"Track (Extended Mix)","artists":["Artist"],"duration":"6:00"}]}
        service=VerifiedArtwork(self.catalog,self.root/"covers",self.mb,self.archive,discogs=lambda:discogs)
        from .metadata_overrides import effective
        match,notes=service.resolve(effective(self.catalog,self.track),[])
        self.assertEqual(match,[])
        self.assertTrue(notes)
        self.assertEqual(service.recover_resolved(self.track,match)["updated"],0)
        self.archive.front.assert_not_called()

    def test_direct_cover_rechecks_recording_identity(self):
        from .metadata_overrides import effective
        match,_=self.service.resolve(effective(self.catalog,self.track),[])
        with self.catalog.connect() as c:
            c.execute("UPDATE tracks SET title='Other' WHERE id=?",(self.track,))
        self.assertEqual(self.service.recover_resolved(self.track,match)["updated"],0)
        self.archive.front.assert_not_called()

    def test_direct_discogs_search_rejects_truncated_result_set(self):
        from .discogs_provider import DiscogsProvider
        provider=DiscogsProvider("fixture")
        provider._get=Mock(return_value={"pagination":{"items":4,"pages":2},"results":[{"id":1},{"id":2},{"id":3}]})
        self.assertEqual(provider.exact_release_ids("Artist","Track (Extended Mix)"),[])
        provider._get.return_value={"pagination":{"items":1,"pages":1},"results":[{"id":123}]}
        self.assertEqual(provider.exact_release_ids("Artist","Track (Extended Mix)"),["123"])
        self.assertNotIn("Extended",provider._get.call_args.args[0])
