import io
import json
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError,URLError
from urllib.parse import parse_qs,urlsplit
from .itunes_provider import ITunesProvider,ITunesUnavailable

class ITunesTests(unittest.TestCase):
    def setUp(self):
        self.local={"id":"track","artist":"Artist & Other","title":"Track (Extended Mix)","duration":330.0,"album":"","year":None}
        self.match={"kind":"song","artistName":"Artist and Other","trackName":"Track (Extended Mix)","trackTimeMillis":331000,
            "trackId":123,"collectionName":"Track - Single","releaseDate":"2026-01-02T00:00:00Z",
            "trackViewUrl":"https://music.apple.com/it/album/track/432?i=123","artworkUrl100":"https://example.com/image.jpg",
            "primaryGenreName":"Dance"}
    def provider(self,results):
        def opener(request,timeout):
            self.assertEqual(request.host,"itunes.apple.com")
            self.assertEqual(timeout,10)
            params=parse_qs(urlsplit(request.full_url).query)
            self.assertEqual(params["country"],["IT"])
            self.assertEqual(params["entity"],["song"])
            self.assertIn("Extended Mix",params["term"][0])
            return io.BytesIO(json.dumps({"results":results}).encode())
        return ITunesProvider(opener,pause=0)

    def test_exact_recording_and_factual_missing_fields(self):
        proposal=self.provider([self.match]).proposal(self.local)
        self.assertEqual(proposal["provider"],"itunes")
        self.assertEqual(proposal["source_url"],self.match["trackViewUrl"])
        self.assertEqual(proposal["changes"],[{"field":"album","current":"","proposed":"Track - Single"},{"field":"year","current":None,"proposed":2026}])
        self.assertNotIn("artworkUrl100",str(proposal))
        self.assertNotIn("genre",str(proposal))
        self.assertIsNone(self.provider([self.match]).proposal({**self.local,"year":2024}))
        self.assertIsNone(self.provider([self.match]).proposal({**self.local,"album":"Another album"}))

    def test_ambiguity_mix_duration_and_untrusted_url(self):
        for changed in (
            [{**self.match,"trackName":"Track (Radio Edit)"}],
            [{**self.match,"trackTimeMillis":310000}],
            [{**self.match,"artistName":"Other Artist"}],
            [{**self.match,"trackViewUrl":"https://example.com/album?i=123"}],
            [self.match,{**self.match,"trackId":124,"trackViewUrl":"https://music.apple.com/it/album/track/432?i=124"}],
            [self.match]*50,
        ):
            with self.subTest(changed=changed[:1]):
                self.assertIsNone(self.provider(changed).proposal(self.local))
    def test_network_and_invalid_response(self):
        for payload in (HTTPError("https://itunes.apple.com",429,"Limit",{},None),URLError("offline")):
            with self.assertRaises(ITunesUnavailable):
                ITunesProvider(Mock(side_effect=payload),pause=0).verify()
        with self.assertRaises(ITunesUnavailable):
            ITunesProvider(lambda *a,**kw:io.BytesIO(b"<html>blocked</html>"),pause=0).verify()
