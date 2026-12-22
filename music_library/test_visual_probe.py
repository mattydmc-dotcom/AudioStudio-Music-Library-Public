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
    def test_beatport_line_breaks_and_date_whitespace(self):
        text="Track\nArtist\nDATA   DI USCITA\n2026 - 12 – 11\nETICHETTA\nExact Label™\nCatalogo\nABC123"
        row=parse_text("beatport",text,"Artist","Track")
        self.assertEqual(row["label"],"Exact Label™")
        self.assertEqual(row["year"],2026)
        self.assertEqual(row["date"],"2026-12-11")
        self.assertEqual(row["catalog"],"ABC123")

    def test_windows_ocr_date_precedes_key(self):
        for key in ("Release Date","Data di uscita"):
            row=parse_text("beatport",f"Track\nArtist\n2026-12-11\n{key}\nLabel Exact Label\nABC123\nCatalog","Artist","Track")
            self.assertEqual(row["year"],2026)
            self.assertEqual(row["label"],"Exact Label")

    def test_no_guess_from_invalid_or_used_date(self):
        for text in ("Track\nArtist\n2026-02-31\nRelease Date\nLabel Exact",
                     "Track\nArtist\nLabel\n2026-12-11\nRelease Date"):
            row=parse_text("beatport",text,"Artist","Track")
            self.assertNotIn("year",row)
        with self.assertRaises(ValueError):
            parse_text("beatport","Track\nArtist\n2026-12-11\nRelease Date\n2025-12-11\nLabel Exact","Artist","Track")

    def test_beatport_split_key_never_taken_as_value(self):
        row=parse_text("beatport","Track\nArtist\nEtichetta\nCatalogo ABC123","Artist","Track")
        self.assertNotIn("label",row)
        with self.assertRaises(ValueError):
            parse_text("beatport","Track\nArtist\nEtichetta Exact\nEtichetta\nOther","Artist","Track")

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
