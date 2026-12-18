import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from .catalog import Catalog
from .metadata_overrides import effective
from .visual_metadata import (allowed_url, search_url, locate_boxes, read_pixels,
    prepare_proposal, confirm_proposal, public_proposal)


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
