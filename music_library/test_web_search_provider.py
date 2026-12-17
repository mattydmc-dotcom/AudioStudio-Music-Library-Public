import io
import json
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs,urlsplit
from PIL import Image
from .catalog import Catalog
from .covers import import_missing_cover
from .metadata_overrides import apply_web_missing, effective, web_missing, reset
from .web_search_provider import WebSearchSession, source_url

class WebSearchTests(unittest.TestCase):
    def test_explicit_query_and_sanitized_results(self):
        calls=[]
        def opener(request,timeout):
            calls.append(request)
            self.assertEqual(request.host,"api.search.brave.com")
            self.assertEqual(request.get_header("X-subscription-token"),"test-key")
            self.assertEqual(timeout,12)
            self.assertIn("Extended Mix",parse_qs(urlsplit(request.full_url).query)["q"][0])
            self.assertNotIn("test-key",request.full_url)
            return io.BytesIO(json.dumps({"web":{"results":[
                {"title":"<b>Track</b>","description":"Music &amp; label","url":"https://example.com/release#track"},
                {"title":"unsafe","url":"javascript:alert(1)"},
                {"title":"local","url":"https://127.0.0.1/test"},
                {"title":"auth","url":"https://name:secret@example.com/release"}
            ]}}).encode())
        session=WebSearchSession(opener)
        self.assertFalse(session.status()["configured"])
        with self.assertRaises(RuntimeError):
            session.search("Artist","Track")
        self.assertEqual(len(calls),0)
        session.configure("test-key")
        response=session.search("Artist","Track (Extended Mix)")
        self.assertEqual(response["results"],[{"title":"Track","description":"Music & label","url":"https://example.com/release"}])
        self.assertEqual(response["remaining"],49)
        session.configure("")
        self.assertEqual(session.status()["remaining"],49)

    def test_failed_calls_count_without_fallback(self):
        calls=[]
        def opener(request,timeout):
            calls.append(1)
            raise HTTPError(request.full_url,429,"Limit",{},None)
        s=WebSearchSession(opener)
        s.configure("key")
        with self.assertRaisesRegex(RuntimeError,"Limite"):
            s.search("Artist","Track")
        self.assertEqual(len(calls),1)
        self.assertEqual(s.status()["remaining"],49)
        s._remaining=0
        with self.assertRaisesRegex(RuntimeError,"50"):
            s.search("Artist","Track")
        self.assertEqual(len(calls),1)

    def test_urls(self):
        for url in ("file:///x","http://example.com","https://localhost/a","https://192.168.1.1","https://example.com:123","https://example.com/\n"):
            with self.subTest(url=url),self.assertRaises(ValueError):
                source_url(url)
        self.assertEqual(source_url("https://label.example.com/release"),"https://label.example.com/release")

class WebCompletionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.catalog=Catalog(self.root/"catalog.sqlite")
        self.track=self.catalog.add_track("Track (Extended)","test.wav","Artist")

    def test_confirm_only_missing(self):
        self.assertIn("label",web_missing(self.catalog,self.track)["missing"])
        apply_web_missing(self.catalog,self.track,{"label":"Label","year":"2026"},"https://example.com/release")
        self.assertEqual(effective(self.catalog,self.track)["year"],2026)
        self.assertEqual(effective(self.catalog,self.track)["label"],"Label")
        with self.assertRaises(ValueError):
            apply_web_missing(self.catalog,self.track,{"label":"Different","genre":"Trance"},"https://example.com/other")
        self.assertFalse(effective(self.catalog,self.track)["genre"])
        with self.catalog.connect() as c:
            original=c.execute("SELECT label,year FROM tracks WHERE id=?",(self.track,)).fetchone()
            proof=c.execute("SELECT provider,source_url FROM metadata_overrides WHERE track_id=? AND field='label'",(self.track,)).fetchone()
        self.assertFalse(original[0])
        self.assertIsNone(original[1])
        self.assertEqual(tuple(proof),("web","https://example.com/release"))
        reset(self.catalog,self.track,["label"])
        self.assertFalse(effective(self.catalog,self.track)["label"])

    def test_confirm_cover_only_missing(self):
        pic=self.root/"cover.png"
        Image.new("RGB",(20,20),(200,30,30)).save(pic)
        self.assertTrue(web_missing(self.catalog,self.track)["missing_cover"])
        self.assertEqual(import_missing_cover(self.catalog,self.track,pic,self.root/"cache")["updated"],1)
        self.assertFalse(web_missing(self.catalog,self.track)["missing_cover"])
        self.assertEqual(len(list((self.root/"cache").glob("*.jpg"))),1)
        with self.assertRaisesRegex(ValueError,"già"):
            import_missing_cover(self.catalog,self.track,pic,self.root/"cache")
