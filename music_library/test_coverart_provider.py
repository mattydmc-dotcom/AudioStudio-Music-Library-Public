import io
import unittest
from urllib.error import HTTPError,URLError
from urllib.request import Request
from unittest.mock import Mock
from PIL import Image
from .coverart_provider import CoverArtProvider,CoverArtUnavailable,ArchiveRedirect

MBID="76df3287-6cda-33eb-8e9a-044b5e15ffdd"

class CoverArtProviderTests(unittest.TestCase):
    def test_exact_release_thumbnail(self):
        image=io.BytesIO()
        Image.new("RGB",(20,20),(200,20,20)).save(image,"PNG")
        data=image.getvalue()
        def opener(request,timeout):
            self.assertEqual(request.full_url,"https://coverartarchive.org/release/"+MBID+"/front-500")
            self.assertEqual(timeout,12)
            self.assertIsNone(request.get_header("Authorization"))
            return io.BytesIO(data)
        self.assertEqual(CoverArtProvider(opener,pause=0).front(MBID),data)

    def test_redirect_only_to_matching_archive(self):
        handler=ArchiveRedirect(MBID)
        req=Request("https://coverartarchive.org/release/"+MBID+"/front-500")
        target="http://archive.org/download/mbid-"+MBID+"/cover.jpg"
        redirected=handler.redirect_request(req,None,307,"Redirect",{},target)
        self.assertEqual(redirected.full_url,target.replace("http:","https:"))
        for bad in ["https://example.com/mbid-"+MBID,"https://archive.org/download/unrelated",
                    "https://archive.org.evil.example/mbid-"+MBID,
                    "https://archive.org:444/download/mbid-"+MBID,
                    "https://user:pass@archive.org/mbid-"+MBID]:
            self.assertIsNone(handler.redirect_request(req,None,307,"Redirect",{},bad))

    def test_no_cover_network_and_invalid_response(self):
        def error(code):
            return HTTPError("https://coverartarchive.org",code,"Error",{},None)
        self.assertIsNone(CoverArtProvider(Mock(side_effect=error(404)),pause=0).front(MBID))
        for failure in (error(503),error(307),URLError("offline")):
            with self.assertRaises(CoverArtUnavailable):
                CoverArtProvider(Mock(side_effect=failure),pause=0).front(MBID)
        with self.assertRaises(ValueError):
            CoverArtProvider(lambda *a,**k:io.BytesIO(b"<html>not an image</html>"),pause=0).front(MBID)
