import io
import json
import unittest
from urllib.error import HTTPError
from unittest.mock import patch
from .discogs_provider import DiscogsProvider
from .discogs_credentials import DiscogsSession

class DiscogsTests(unittest.TestCase):
    def test_search(self):
        def opener(request, timeout):
            self.assertEqual(request.host, "api.discogs.com")
            self.assertEqual(request.get_header("Authorization"), "Discogs token=test")
            self.assertEqual(timeout, 15)
            return io.BytesIO(json.dumps({"results":[{"id":123,"title":"Artist - Release","year":"2005"}]}).encode())
        result=DiscogsProvider("test",opener).search("Artist","Track")
        self.assertEqual(result[0]["external_id"],"123")

    def test_release(self):
        data={"title":"Release","artists":[{"name":"Artist"}],"tracklist":[{"type_":"track","title":"Track (Extended Mix)","duration":"8:00"}]}
        provider=DiscogsProvider("test",lambda request,timeout:io.BytesIO(json.dumps(data).encode()))
        self.assertEqual(provider.release(123)["tracks"][0]["artists"],["Artist"])

    def test_rate_limit(self):
        def opener(request,timeout):
            raise HTTPError(request.full_url,429,"Limit",{},None)
        with self.assertRaisesRegex(RuntimeError,"Limite"):
            DiscogsProvider("test",opener).search("Artist","Track")

    def test_session(self):
        session=DiscogsSession()
        self.assertFalse(session.status()["configured"])
        session.configure("test")
        self.assertTrue(session.status()["configured"])
        session.clear()
        with self.assertRaises(RuntimeError):
            session.provider()

    def test_verified_session_survives_restore_and_resets_on_token_change(self):
        session=DiscogsSession()
        self.assertFalse(session.status()["verified"])
        session.configure("test")
        with patch.object(DiscogsProvider,"verify",return_value={"verified":True}):
            self.assertTrue(session.verify()["verified"])
        self.assertTrue(session.restore()["verified"])
        self.assertTrue(session.status()["verified"])
        session.configure("new")
        self.assertFalse(session.status()["verified"])
        with patch.object(DiscogsProvider,"verify",return_value={"verified":True}):
            session.verify()
        with patch.object(DiscogsProvider,"verify",side_effect=RuntimeError("Offline")):
            with self.assertRaises(RuntimeError):
                session.verify()
        self.assertFalse(session.status()["verified"])
        session.clear()
        self.assertFalse(session.status()["verified"])

    def test_search_fallback_on_zero_matches(self):
        calls=[]
        def opener(request,timeout):
            calls.append(request.full_url)
            return io.BytesIO(json.dumps({"results":[] if len(calls)<3 else [{"id":123,"title":"Artist - Release"}]}).encode())
        result=DiscogsProvider("test",opener).search("Artist","Track (Extended Mix)")
        self.assertEqual(result[0]["external_id"],"123")
        self.assertEqual(len(calls),3)
        self.assertNotIn("artist=",calls[-1])

    def test_invalid_id(self):
        with self.assertRaises(ValueError):
            DiscogsProvider("test").release("../identity")
