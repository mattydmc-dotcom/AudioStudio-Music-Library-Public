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
            self.assertEqual(timeout,20)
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

    def test_serpapi_test_batch_priority_and_session_only(self):
        calls=[]
        def opener(request,timeout):
            calls.append(request)
            self.assertEqual(request.host,"serpapi.com")
            self.assertEqual(timeout,20)
            q=parse_qs(urlsplit(request.full_url).query)
            self.assertEqual(q["engine"],["google"])
            self.assertEqual(q["api_key"],["private-key"])
            self.assertIn("Extended Mix",q["q"][0])
            return io.BytesIO(json.dumps({"organic_results":[
                {"title":"General","link":"https://example.com/release","snippet":"Release"},
                {"title":"Artist","link":"https://www.beatport.com/artist/artist/1","snippet":"Artist"},
                {"title":"Track","link":"https://www.beatport.com/track/track/1","snippet":"Label"},
                {"title":"Unsafe","link":"file:///x"}
            ]}).encode())
        s=WebSearchSession(opener)
        s.configure("private-key","serpapi")
        self.assertFalse(s.background_active())
        with self.assertRaises(ValueError):
            s.background_start(11)
        s.background_start(2)
        self.assertTrue(s.background_search("a","Artist","Track (Extended Mix)"))
        self.assertIsNone(s.background_search("a","Artist","Track (Extended Mix)"))
        self.assertTrue(s.background_search("b","Artist","Track (Extended Mix)"))
        self.assertFalse(s.background_active())
        self.assertIsNone(s.background_search("c","Artist","Track (Extended Mix)"))
        self.assertEqual(len(calls),2)
        self.assertEqual(s.status()["pending_count"],2)
        result=s.pending("a","Artist","Track (Extended Mix)")
        self.assertEqual([x["title"] for x in result["results"]],["Track","Artist","General"])
        self.assertEqual(s.pending("a","Wrong Artist","Track (Extended Mix)")["results"],[])
        self.assertNotIn("private-key",str(result))
        s.dismiss("a")
        self.assertEqual(s.status()["pending_count"],1)
        s.configure("","serpapi")
        self.assertEqual(s.status()["pending_count"],0)
        self.assertEqual(s.status()["remaining"],48)

    def test_failed_background_stops_without_retry(self):
        calls=[]
        def opener(request,timeout):
            calls.append(1)
            raise HTTPError(request.full_url,429,"Limit",{},None)
        s=WebSearchSession(opener)
        s.configure("secret","serpapi")
        s.background_start()
        self.assertIsNone(s.background_search("a","Artist","Track"))
        self.assertFalse(s.background_active())
        self.assertIsNone(s.background_search("b","Artist","Track"))
        self.assertEqual(len(calls),1)
        self.assertEqual(s.status()["remaining"],49)
        self.assertIn("Limite",s.status()["background_error"])
        self.assertNotIn("secret",str(s.status()))

    def test_timeout_skips_one_track_and_resumes_after_backoff(self):
        ticks=[0.0]
        calls=[]
        def opener(request,timeout):
            calls.append(request)
            if len(calls)==1:raise TimeoutError("network timeout")
            return io.BytesIO(json.dumps({"organic_results":[{"title":"Track","link":"https://beatstats.com/track/1","snippet":"Label"}]}).encode())
        s=WebSearchSession(opener,clock=lambda:ticks[0])
        s.configure("private","serpapi")
        s.background_start(3)
        self.assertIsNone(s.background_search("a","Artist","First"))
        self.assertEqual(s.status()["background_remaining"],2)
        self.assertEqual(s.status()["background_failed"],1)
        self.assertEqual(s.status()["background_retry_seconds"],5)
        self.assertFalse(s.background_active())
        self.assertIsNone(s.background_search("b","Artist","Second"))
        self.assertEqual(len(calls),1)
        ticks[0]=5.0
        self.assertTrue(s.background_active())
        self.assertIsNone(s.background_search("a","Artist","First"))
        self.assertTrue(s.background_search("b","Artist","Second"))
        self.assertTrue(s.background_search("c","Artist","Third"))
        self.assertFalse(s.background_active())
        self.assertEqual(len(calls),3)
        self.assertEqual(s.status()["remaining"],47)
        self.assertEqual(s.status()["pending_count"],2)
        self.assertEqual(s.status()["background_failed"],1)
        self.assertEqual(s.status()["searched"],2)

    def test_two_consecutive_network_errors_stop_batch(self):
        ticks=[0.0]
        calls=[]
        def opener(request,timeout):
            calls.append(request)
            raise HTTPError(request.full_url,503,"Busy",{},None)
        s=WebSearchSession(opener,clock=lambda:ticks[0])
        s.configure("private","serpapi")
        s.background_start(5)
        s.background_search("a","Artist","First")
        self.assertEqual(s.status()["background_remaining"],4)
        ticks[0]=5.0
        s.background_search("b","Artist","Second")
        self.assertEqual(s.status()["background_remaining"],0)
        self.assertEqual(s.status()["background_failed"],2)
        self.assertEqual(s.status()["remaining"],48)
        self.assertFalse(s.background_active())
        self.assertEqual(len(calls),2)

    def test_last_inflight_request_is_not_reported_as_idle(self):
        def opener(request,timeout):
            self.assertTrue(s.status()["background_inflight"])
            self.assertEqual(s.status()["background_remaining"],0)
            with self.assertRaises(ValueError):
                s.background_start(1)
            return io.BytesIO(b'{"organic_results":[]}')
        s=WebSearchSession(opener)
        s.configure("private","serpapi")
        s.background_start(1)
        self.assertFalse(s.background_search("a","Artist","First"))
        self.assertFalse(s.status()["background_inflight"])
        self.assertEqual(s.status()["no_match"],1)

    def test_urls(self):
        for url in ("file:///x","http://example.com","https://localhost/a","https://192.168.1.1","https://example.com:123","https://example.com/\n"):
            with self.subTest(url=url),self.assertRaises(ValueError):
                source_url(url)
        self.assertEqual(source_url("https://label.example.com/release"),"https://label.example.com/release")

    def test_label_suggestions_require_batch_opt_in(self):
        data={"organic_results":[
            {"title":"Track (Extended Mix) by Artist","link":"https://www.beatport.com/track/track/1","snippet":"Release: Target EP · Genre: Trance","rich_snippet":{"top":{"extensions":["Label: Example Records"]}}},
            {"title":"Track (Extended Mix) by Artist","link":"https://www.traxsource.com/track/track/1","snippet":"Album: Target EP · Label. Example Records. BPM 128"}]}
        session=WebSearchSession(lambda *a,**kw:io.BytesIO(json.dumps(data).encode()))
        session.configure("test","serpapi")
        session.background_start(1)
        self.assertTrue(session.background_search("one","Artist","Track (Extended Mix)","Target EP"))
        self.assertIsNone(session.automatic_label("one","Artist","Track (Extended Mix)","Target EP"))
        session.background_start(1,auto_label=True)
        self.assertIsNone(session.automatic_label("one","Artist","Track (Extended Mix)","Target EP"))
        self.assertTrue(session.background_search("two","Artist","Track (Extended Mix)","Target EP"))
        self.assertEqual(session.automatic_label("two","Artist","Track (Extended Mix)","Target EP")["label"],"Example Records")
        session.mark_label_applied("two","Example Records")
        self.assertEqual(session.status()["auto_label_count"],1)
        self.assertIsNone(session.automatic_label("two","Artist","Track (Extended Mix)","Target EP"))
        self.assertEqual(session.pending("two","Artist","Track (Extended Mix)")["auto_applied"],"Example Records")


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
