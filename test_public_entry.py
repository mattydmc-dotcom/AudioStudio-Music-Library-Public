import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).parent

class PublicEntryTests(unittest.TestCase):
    def test_api_contract(self):
        backend = ast.parse((ROOT / "web_desktop/qt_backend.py").read_text(encoding="utf-8"))
        methods = {n.name for n in ast.walk(backend) if isinstance(n, ast.FunctionDef)}
        channel = (ROOT / "web_desktop/qt_channel.py").read_text(encoding="utf-8")
        exported = set(re.search(r'METHODS = frozenset\("""(.*?)"""\.split\(\)\)', channel, re.S).group(1).split())
        self.assertTrue(exported <= methods, exported - methods)
        ui = (ROOT / "web_desktop/music_library_live.js").read_text(encoding="utf-8")
        used = set(re.findall(r"\bapi\.(\w+)", ui))
        self.assertTrue(used <= exported, used - exported)
        self.assertFalse(any(x in exported for x in ("gain_apply", "release_apply", "convert_file")))

    def test_empty_mock_and_independent_entry(self):
        html = (ROOT / "web_desktop/music_library.html").read_text(encoding="utf-8")
        self.assertNotIn("data:image/png;base64", html)
        self.assertNotIn("No Sudden Movements", html)
        launcher = (ROOT / "web_desktop/qt_desktop.py").read_text(encoding="utf-8")
        self.assertNotIn("design_02", launcher)
        self.assertNotIn("library_preview", launcher)
        self.assertIn('web_desktop" / "music_library.html"', launcher)

class EngineAssetTests(unittest.TestCase):
    def setUp(self):
        from scripts.prepare_portable import resolve_engine_asset, LATEST_ASSET
        self.resolve = resolve_engine_asset
        self.latest = LATEST_ASSET
        self.tag = "autobuild-2026-12-16-13-58"
        self.name = "ffmpeg-N-130073-g2a475454f8-win64-lgpl-shared.zip"

    def asset(self, name, digest="sha256:" + "a" * 64):
        return {"name": name, "digest": digest, "state": "uploaded"}

    def test_prefers_dated_release_with_full_asset_listing(self):
        calls = []
        def get(path):
            calls.append(path)
            if path == "/releases?per_page=6":
                return [{"tag_name": "latest", "id": 1}, {"tag_name": self.tag, "id": 20, "assets": []}]
            if path == "/releases/20/assets?per_page=100&page=1":
                return [self.asset(self.name), self.asset("ffmpeg-N-130073-g2a475454f8-win64-gpl-shared.zip")]
            self.fail(path)
        result = self.resolve(get)
        self.assertEqual(result["name"], self.name)
        self.assertEqual(result["release_tag"], self.tag)
        self.assertEqual(result["browser_download_url"], "https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/" + self.tag + "/" + self.name)
        self.assertEqual(len(calls), 2)

    def test_latest_fallback_and_digest_validation(self):
        def get(path):
            if path == "/releases?per_page=6":
                return [{"tag_name": self.tag, "assets": [self.asset(self.name, "")]}]
            if path == "/releases/tags/latest":
                return {"tag_name":"latest", "assets":[self.asset(self.latest)]}
            self.fail(path)
        self.assertEqual(self.resolve(get)["name"], self.latest)

    def test_rejects_wrong_variant_and_ambiguous_or_unverified_asset(self):
        wrong = self.asset("ffmpeg-N-130073-g2a475454f8-winarm64-lgpl-shared.zip")
        bad_digest = self.asset(self.name, "sha256:" + "z" * 64)
        def get(path):
            if path == "/releases?per_page=6":
                return [{"tag_name": self.tag, "assets": [wrong, bad_digest]}]
            if path == "/releases/tags/latest":
                return {"tag_name":"latest", "assets":[self.asset(self.latest), self.asset(self.latest)]}
            self.fail(path)
        with self.assertRaisesRegex(RuntimeError, "SHA-256"):
            self.resolve(get)

if __name__ == "__main__":
    unittest.main()
