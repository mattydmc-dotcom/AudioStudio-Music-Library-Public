import io
import json
import unittest
from unittest.mock import Mock, patch
from pathlib import Path
from urllib.error import HTTPError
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

    def test_verified_status_survives_restore_of_same_credentials_only(self):
        with patch("music_library.discogs_credentials.CredentialStore") as store_type:
            store = store_type.return_value
            store.path = Mock(spec=Path)
            store.load.return_value = "test"
            session = DiscogsSession("unused")
            self.assertFalse(session.restore()["verified"])
            with patch.object(DiscogsProvider, "verify", return_value={"verified": True}) as verify:
                self.assertTrue(session.verify()["verified"])
                self.assertTrue(session.restore()["verified"])
                self.assertTrue(session.status()["verified"])
                self.assertEqual(verify.call_count, 1)
                store.load.return_value = "replacement"
                self.assertFalse(session.restore()["verified"])
                self.assertTrue(session.verify()["verified"])
                self.assertFalse(session.configure("third")["verified"])
                self.assertFalse(session.clear()["verified"])

    def test_failed_verify_clears_previous_connection_state(self):
        session = DiscogsSession()
        session.configure("test")
        with patch.object(DiscogsProvider, "verify", return_value={"verified": True}):
            self.assertTrue(session.verify()["verified"])
        with patch.object(DiscogsProvider, "verify", side_effect=RuntimeError("test failure")):
            with self.assertRaises(RuntimeError):
                session.verify()
        self.assertFalse(session.status()["verified"])

    def test_invalid_id(self):
        with self.assertRaises(ValueError):
            DiscogsProvider("test").release("../identity")
