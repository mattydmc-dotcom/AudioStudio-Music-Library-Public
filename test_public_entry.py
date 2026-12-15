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

if __name__ == "__main__":
    unittest.main()
