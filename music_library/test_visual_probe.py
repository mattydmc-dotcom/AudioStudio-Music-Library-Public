import unittest
from PIL import Image
from .visual_probe import parse_text,crop

class VisualProbeTests(unittest.TestCase):
    def test_elektrobeats_exact_fields(self):
        text="Artist: Artist A, Artist B\nTitle: Track\nLabel: AbC Records\nReleased: 18.12.2026\nGenre: Trance, Uplifting Trance"
        result=parse_text("elektrobeats",text,"Artist A & Artist B","Track")
        self.assertEqual(result["label"],"AbC Records")
        self.assertEqual(result["year"],2026)
        self.assertEqual(result["genre"],"Trance, Uplifting Trance")
    def test_beatport_italian_header(self):
        text="A release\nArtist\nData di uscita 2026-12-11\nEtichetta Label™\nCatalogo ABC123"
        self.assertEqual(parse_text("beatport",text,"Artist","A release")["label"],"Label™")
    def test_mismatch_and_multiple_releases_rejected(self):
        text="Artist: A\nTitle: Track (Club Remix)\nLabel: A"
        with self.assertRaises(ValueError):
            parse_text("elektrobeats",text,"A","Track (Original Mix)")
        with self.assertRaises(ValueError):
            parse_text("elektrobeats",text+"\nArtist: B","A","Track (Club Remix)")
    def test_invalid_date_not_guessed(self):
        result=parse_text("elektrobeats","Artist: A\nTitle: T\nReleased: 31.02.2026","A","T")
        self.assertNotIn("year",result)
    def test_square_crop_is_bounded(self):
        image=Image.new("RGB",(300,300))
        self.assertEqual(crop(image,(10,10,210,210),True).size,(200,200))
        with self.assertRaises(ValueError):
            crop(image,(10,10,210,100),True)
        with self.assertRaises(ValueError):
            crop(image,(10,10,310,310),True)
