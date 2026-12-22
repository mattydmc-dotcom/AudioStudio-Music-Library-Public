import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from .catalog import Catalog
from .metadata_overrides import effective
from .visual_metadata import (allowed_url, search_url, locate_boxes, read_pixels, read_automatic_beatport_pixels, read_beatport_review_pixels,
    prepare_proposal, confirm_proposal, public_proposal, beatport_search_url, beatport_release_url, beatport_search_page, screenshot_header_boxes)


SINGLE="Artist: Artist\nTitle: Track\nLabel: Exact Label\nReleased: 18.12.2026\nType: Single\nGenre: Trance"


class VisualMetadataTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.catalog=Catalog(self.root/"catalog.sqlite")
        self.track=self.catalog.add_track("Track",self.root/"test.wav",artist="Artist",digest="fixture")
        self.local=effective(self.catalog,self.track)
        self.image=Image.new("RGB",(400,200),"white")
        self.image.paste((50,80,150),(0,0,180,180))
        self.image.paste((99,155,25),(0,0,40,40))
        self.url=search_url("Artist","Track")

    def test_public_https_search_only_host(self):
        self.assertIn("task=search&search=Artist+Track",self.url)
        self.assertTrue(allowed_url(self.url))
        for url in ("http://elektrobeats.org","https://elektrobeats.org.evil.test",
                    "https://evil@elektrobeats.org","https://elektrobeats.org:8443"):
            self.assertFalse(allowed_url(url))


    def test_beatport_public_navigation_and_scope(self):
        url=beatport_search_url("Artist","Track")
        self.assertEqual(url,"https://www.beatport.com/search?q=Artist+Track")
        self.assertTrue(allowed_url(url,"beatport"))
        self.assertFalse(allowed_url(url))
        self.assertTrue(beatport_release_url("https://www.beatport.com/release/track/123"))
        self.assertFalse(beatport_release_url("https://www.beatport.com/track/track/123"))
        self.assertFalse(beatport_release_url("https://www.beatport.com.evil.test/release/track/123"))
        self.assertTrue(allowed_url("https://geo-media.beatport.com/image.png","beatport",True))
        self.assertFalse(allowed_url("https://geo-media.beatport.com/image.png","beatport"))

    def test_localized_beatport_public_navigation(self):
        for prefix in ("","/it","/fr","/es"):
            self.assertTrue(beatport_search_page("https://www.beatport.com"+prefix+"/search?q=Track"))
            self.assertTrue(beatport_release_url("https://www.beatport.com"+prefix+"/release/track/123"))
        for bad in ("/it/cart","/it/track/track/123","/foo/release/track/123","/it/release/track/123/extra"):
            self.assertFalse(beatport_release_url("https://www.beatport.com"+bad))
        self.assertFalse(beatport_search_page("https://www.beatport.com/it/cart"))

    def test_user_cropped_screenshot_header(self):
        self.assertEqual(screenshot_header_boxes((600,200)),((200,0,600,200),(0,0,200,200)))
        for size in ((200,200),(300,90),(12000,2000)):
            with self.assertRaises(ValueError):
                screenshot_header_boxes(size)

    @patch("music_library.visual_metadata.recognize",return_value="Track\nArtist\nRelease Date 2026-12-11\nLabel Exact LABEL\nCatalog T001")
    def test_beatport_release_pixel_review(self,ocr):
        data,cover=read_pixels(self.image,(182,0,400,180),(0,0,180,180),self.local,"engine","beatport")
        self.assertEqual(data["label"],"Exact LABEL")
        self.assertEqual(data["year"],2026)
        self.assertTrue(data["_mix_unverified"])
        url="https://www.beatport.com/it/release/track/123"
        proposal=prepare_proposal(self.catalog,self.track,data,cover,url,self.local)
        self.assertEqual(public_proposal(proposal)["url"],url)
        self.assertFalse(effective(self.catalog,self.track)["label"])
        self.assertEqual(confirm_proposal(self.catalog,proposal,["label","year"],False,self.root)["updated"],2)
        self.assertEqual(effective(self.catalog,self.track)["label"],"Exact LABEL")

    @unittest.skipUnless(importlib.util.find_spec("tinytag"),"requires existing project dependencies")
    def test_confirm_beatport_cover_and_label(self):
        proposal=prepare_proposal(self.catalog,self.track,{"label":"Exact Label","year":2026},
            self.image.crop((0,0,180,180)),"https://www.beatport.com/release/track/123",self.local)
        self.assertTrue(public_proposal(proposal)["cover"])
        result=confirm_proposal(self.catalog,proposal,["label","year"],True,self.root)
        self.assertEqual(result,{"updated":2,"cover":True})
        with self.catalog.connect() as c:
            row=c.execute("SELECT cover,source_url FROM cover_art_sources WHERE track_id=?",(self.track,)).fetchone()
        self.assertTrue((self.root/row["cover"]).is_file())
        self.assertEqual(row["source_url"],proposal["source_url"])


    @patch("music_library.visual_metadata.recognize",return_value="Track\nArtist\nData di uscita 2026-12-11\nEtichetta Label™")
    def test_beatport_italian_and_reject_wrong_mix(self,ocr):
        for title in ("Track","Track (Extended Mix)"):
            data,_=read_pixels(self.image,(182,0,400,180),(0,0,180,180),
                               {**self.local,"title":title},"engine","beatport")
            self.assertEqual(data["label"],"Label™")
        for changes in ({"title":"Track (Different Remix)"},{"artist":"Another"},{"label":"Other"}):
            with self.assertRaises(ValueError):
                read_pixels(self.image,(182,0,400,180),(0,0,180,180),
                            {**self.local,**changes},"engine","beatport")
        ocr.return_value="Track\nArtist\nEtichetta Label™"
        with self.assertRaises(ValueError):
            read_pixels(self.image,(182,0,400,180),(0,0,180,180),self.local,"engine","beatport")

    @patch("music_library.visual_metadata.recognize",return_value="Track\nArtist\nEtichetta\nExact Label")
    def test_existing_year_not_required_again_and_diagnostics(self,ocr):
        diagnostics=[]
        local={**self.local,"year":2026}
        data,_=read_pixels(self.image,(182,0,400,180),(0,0,180,180),
                          local,"engine","beatport",diagnostics)
        self.assertEqual(data["label"],"Exact Label")
        self.assertNotIn("year",data)
        self.assertEqual(diagnostics,[ocr.return_value])

    @patch("music_library.visual_metadata.recognize",side_effect=[
        "Track\nArtist\nRelease Date unreadable\nLabel Exact Label",
        "Track\nArtist\nRelease Date 2026-12-11\nLabel Exact Label"])
    def test_automatic_compact_retry_preserves_identity_and_fields(self,ocr):
        diagnostics=[]
        result,cover=read_automatic_beatport_pixels(self.image,(182,0,400,180),
                      (0,0,180,180),self.local,"engine",diagnostics)
        self.assertEqual(result["year"],2026)
        self.assertEqual(result["label"],"Exact Label")
        self.assertEqual(cover.size,(180,180))
        self.assertEqual(ocr.call_count,2)
        self.assertEqual(len(diagnostics),3)

    @patch("music_library.visual_metadata.recognize",return_value=
           "Track\nWrong Artist\nRelease Date 2026-12-11\nLabel Exact Label")
    def test_automatic_retry_does_not_override_identity_mismatch(self,ocr):
        with self.assertRaises(ValueError):
            read_automatic_beatport_pixels(self.image,(182,0,400,180),
                     (0,0,180,180),self.local,"engine")
        self.assertEqual(ocr.call_count,2)

    @patch("music_library.visual_metadata.recognize",return_value=
           "Track\nArtist A, Artist C\n2026-12-11\nRelease Date\nLabel Exact Label")
    def test_partial_collaborator_requires_known_album_year_and_manual_review(self,ocr):
        local={**self.local,"artist":"Artist A and Artist B and Artist C","title":"Track (Extended Mix)","album":"Track","year":2026}
        data,_=read_automatic_beatport_pixels(self.image,(182,0,400,180),(0,0,180,180),local,"engine")
        self.assertTrue(data["_artist_unverified"])
        self.assertEqual(data["label"],"Exact Label")
        self.assertEqual(data["artist"],"Artist A, Artist C")
        for changed in ({"year":None},{"year":2025},{"album":None},{"album":"Wrong"},
                        {"artist":"Artist A and Artist D"}):
            with self.assertRaises(ValueError):
                read_automatic_beatport_pixels(self.image,(182,0,400,180),(0,0,180,180),{**local,**changed},"engine")
        with self.assertRaises(ValueError):
            read_pixels(self.image,(182,0,400,180),(0,0,180,180),local,"engine","beatport")

    @patch("music_library.visual_metadata.recognize",side_effect=[
        "Track\nArtist A, Artist C\n2026-12-11\nRelease Date\nLabel Exact Label",
        "Track\nArtist A, Artist B, Artist C\nRelease Date 2026-12-11\nLabel Exact Label"])
    def test_partial_collaborator_second_read_recovers_exact_identity(self,ocr):
        local={**self.local,"artist":"Artist A and Artist B and Artist C","album":"Track","year":2026}
        data,_=read_automatic_beatport_pixels(self.image,(182,0,400,180),(0,0,180,180),local,"engine")
        self.assertFalse(data.get("_artist_unverified"))
        self.assertEqual(ocr.call_count,2)

    @patch("music_library.visual_metadata.recognize",return_value=
           "TracK misspelled\nAnother Artist\n2026-12-11\nRelease Date\nLabel Exact LABEL")
    def test_unverified_header_preserves_label_cover_for_explicit_review(self,ocr):
        data,cover=read_beatport_review_pixels(self.image,(182,0,400,180),(0,0,180,180),self.local,"engine")
        self.assertTrue(data["_visual_unverified"])
        self.assertEqual(data["label"],"Exact LABEL")
        self.assertNotIn("year",data)
        self.assertNotIn("album",data)
        self.assertEqual(cover.size,(180,180))
        proposal=prepare_proposal(self.catalog,self.track,data,cover,
            "https://www.beatport.com/release/track/123",self.local)
        public=public_proposal(proposal)
        self.assertTrue(public["visual_unverified"])
        self.assertEqual(public["changes"],[{"field":"label","value":"Exact LABEL"}])
        self.assertTrue(public["cover"])
        self.assertFalse(effective(self.catalog,self.track)["label"])
        self.assertEqual(confirm_proposal(self.catalog,proposal,["label"],False,self.root)["updated"],1)
        self.assertEqual(effective(self.catalog,self.track)["label"],"Exact LABEL")

    @patch("music_library.visual_metadata.recognize",side_effect=[
        "Wrong title\nArtist\nRelease Date 2026-12-11\nLabel First Label",
        "Wrong title\nArtist\nRelease Date 2026-12-11\nLabel Second Label"])
    def test_uncertain_conflicting_label_not_selected(self,ocr):
        data,cover=read_beatport_review_pixels(self.image,(182,0,400,180),(0,0,180,180),self.local,"engine")
        self.assertTrue(data["_visual_unverified"])
        self.assertNotIn("label",data)
        self.assertIn("Etichette OCR discordanti",data["_review_reason"])
        self.assertIsNotNone(cover)

    @patch("music_library.visual_metadata.recognize",return_value="Track\nArtist\nRelease Date 2026-12-11\nLabel Exact Label")
    def test_certain_header_stays_on_original_path(self,ocr):
        data,_=read_beatport_review_pixels(self.image,(182,0,400,180),(0,0,180,180),self.local,"engine")
        self.assertFalse(data.get("_visual_unverified"))
        self.assertEqual(data["year"],2026)
        self.assertEqual(ocr.call_count,1)

    def test_viewport_geometry_scales_for_high_dpi(self):
        g={"viewport":[400,200],"cover":[0,0,180,180],"text":[182,0,400,180]}
        self.assertEqual(locate_boxes(g,(800,400)),((364,0,800,360),(0,0,360,360)))
        with self.assertRaises(ValueError):
            locate_boxes({**g,"text":[160,0,400,180]},(800,400))

    @patch("music_library.visual_metadata.recognize",return_value=SINGLE)
    def test_read_single_and_preserve_label(self,ocr):
        data,cover=read_pixels(self.image,(182,0,400,180),(0,0,180,180),self.local,"engine")
        self.assertEqual(data["label"],"Exact Label")
        self.assertEqual(cover.size,(180,180))
        self.assertEqual(data["year"],2026)

    @patch("music_library.visual_metadata.recognize",return_value=SINGLE)
    def test_extended_mix_requires_review(self,ocr):
        data,_=read_pixels(self.image,(182,0,400,180),(0,0,180,180),
                          {**self.local,"title":"Track (Extended Mix)"},"engine")
        self.assertTrue(data["_mix_unverified"])
        for bad in ({"title":"Track (Different Remix)"},{"artist":"Someone else"},{"label":"Other Label"}):
            with self.assertRaises(ValueError):
                read_pixels(self.image,(182,0,400,180),(0,0,180,180),{**self.local,**bad},"engine")

    @patch("music_library.visual_metadata.recognize",return_value=SINGLE.replace("Single","Compilation"))
    def test_no_compilation_match(self,ocr):
        with self.assertRaises(ValueError):
            read_pixels(self.image,(182,0,400,180),(0,0,180,180),self.local,"engine")

    def test_review_only_and_save_selected_missing_fields(self):
        proposal=prepare_proposal(self.catalog,self.track,{"label":"Literal Label","year":2026},None,self.url,self.local)
        self.assertTrue(public_proposal(proposal)["changes"])
        self.assertFalse(effective(self.catalog,self.track)["label"])
        result=confirm_proposal(self.catalog,proposal,["label"],False,self.root)
        self.assertEqual(result["updated"],1)
        self.assertEqual(effective(self.catalog,self.track)["label"],"Literal Label")
        self.assertIsNone(effective(self.catalog,self.track)["year"])
        with self.assertRaises(ValueError):
            confirm_proposal(self.catalog,proposal,["year"],False,self.root)

    def test_existing_fields_never_proposed_and_changed_identity_rejected(self):
        with self.catalog.connect() as c:
            c.execute("UPDATE tracks SET label='Manual' WHERE id=?",(self.track,))
        local=effective(self.catalog,self.track)
        proposal=prepare_proposal(self.catalog,self.track,{"label":"Other", "year":2026},None,self.url,local)
        self.assertEqual([x["field"] for x in proposal["changes"]],["year"])
        with self.catalog.connect() as c:
            c.execute("UPDATE tracks SET title='Different' WHERE id=?",(self.track,))
        with self.assertRaises(ValueError):
            confirm_proposal(self.catalog,proposal,["year"],False,self.root)
