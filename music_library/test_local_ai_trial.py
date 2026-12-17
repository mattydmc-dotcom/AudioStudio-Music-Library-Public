import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from .local_ai_trial import LocalAITrial, prepare_review, validate_review, demo_data

class LocalAITrialTests(unittest.TestCase):
    def setUp(self):
        self.local,self.results=demo_data()
        self.context,self.sources=prepare_review(self.local,self.results,["label","year","genre"],True)

    def test_evidence_and_cover_page_only(self):
        raw=json.dumps({"fields":[
            {"field":"label","value":"High Contrast Recordings (Be Yourself Music)","source":1,
             "evidence":"Label. High Contrast Recordings (Be Yourself Music)."},
            {"field":"year","value":"2026","source":1,"evidence":"Release Date. 2026-12-11."},
            {"field":"bpm","value":"140","source":1,"evidence":"140"},
            {"field":"genre","value":"Trance","source":1,"evidence":"Genre: Trance"}],
            "cover_source":1})
        r=validate_review(raw,self.context,self.sources)
        self.assertEqual([x["field"] for x in r["proposals"]],["label","year"])
        self.assertEqual(r["rejected"],2)
        self.assertEqual(r["cover_candidate"]["url"],self.results[0]["url"])
        self.assertNotIn("image_url",r["cover_candidate"])
        self.assertNotIn("url",self.context["sources"][0])

    def test_invalid_source_conflict_and_no_model_generated_url(self):
        self.results[1]["description"]="Label: Different Records"
        self.context,self.sources=prepare_review(self.local,self.results,["label","year","genre"],True)
        raw=json.dumps({"fields":[
            {"field":"label","value":"High Contrast Recordings (Be Yourself Music)","source":1,"evidence":"Label. High Contrast Recordings (Be Yourself Music)."},
            {"field":"label","value":"Different Records","source":2,"evidence":"Label: Different Records"},
            {"field":"year","value":"2026","source":99,"evidence":"2026"}],
            "cover_source":2})
        r=validate_review(raw,self.context,self.sources)
        self.assertEqual(r["rejected"],1)
        self.assertEqual(r["conflicts"][0]["field"],"label")
        self.assertEqual(len(r["conflicts"][0]["options"]),2)
        self.assertIsNone(r["cover_candidate"])
        self.assertEqual(r["proposals"],[])

    def test_equivalent_label_alias_is_not_incongruence(self):
        raw=json.dumps({"fields":[
            {"field":"label","value":"High Contrast Recordings (Be Yourself Music)","source":1,
             "evidence":"Label. High Contrast Recordings (Be Yourself Music)."},
            {"field":"label","value":"HIGH CONTRAST RECORDINGS","source":2,"evidence":"Label: HIGH CONTRAST RECORDINGS"}],
            "cover_source":1})
        r=validate_review(raw,self.context,self.sources)
        self.assertEqual(len(r["proposals"]),1)
        self.assertEqual(r["proposals"][0]["value"],"High Contrast Recordings (Be Yourself Music)")
        self.assertEqual(r["conflicts"],[])

    def test_wrong_version_and_unknown_evidence_rejected(self):
        context,sources=prepare_review(self.local,[{"title":"Dutch Force Another Day Another Riff (Radio Edit)",
             "description":"Label: Example Records","url":"https://www.beatport.com/track/track/1"}],["label"],True)
        r=validate_review(json.dumps({"fields":[{"field":"label","value":"Example Records","source":1,
                          "evidence":"Label: Example Records"}],"cover_source":1}),context,sources)
        self.assertEqual(r["proposals"],[])
        self.assertIsNone(r["cover_candidate"])

    def test_optional_without_model_never_starts_process(self):
        with tempfile.TemporaryDirectory() as root:
            trial=LocalAITrial(Path(root))
            self.assertEqual(trial.status(),{"engine":False,"model":False})
            with patch("music_library.local_ai_trial.subprocess.Popen") as popen:
                with self.assertRaisesRegex(RuntimeError,"AI non configurata"):
                    trial.review(self.local,self.results,["label"],True)
                popen.assert_not_called()

    def test_invalid_model_hash_fails_without_executing_engine(self):
        with tempfile.TemporaryDirectory() as root:
            trial=LocalAITrial(Path(root))
            trial.folder.mkdir(parents=True)
            (trial.folder/"llama-server.exe").write_bytes(b"fixture")
            from .local_ai_trial import MODEL_FILE
            (trial.folder/MODEL_FILE).write_bytes(b"invalid model")
            with patch("music_library.local_ai_trial.subprocess.Popen") as popen:
                with self.assertRaisesRegex(ValueError,"SHA-256"):
                    trial.review(self.local,self.results,["label"],True)
                popen.assert_not_called()

    def test_loopback_json_transport(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread
        from .local_ai_trial import _http_json
        seen=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                seen.append((self.path,self.headers.get("Authorization"),json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                data=b'{"ok":true}'
                self.send_response(200)
                self.send_header("Content-Length",str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        with HTTPServer(("127.0.0.1",0),Handler) as server:
            thread=Thread(target=server.handle_request,daemon=True)
            thread.start()
            self.assertEqual(_http_json(server.server_port,"local-test","/v1/chat/completions",{"model":"test"},timeout=2),{"ok":True})
            thread.join(2)
        self.assertEqual(seen,[("/v1/chat/completions","Bearer local-test",{"model":"test"})])

    def test_review_is_read_only_with_mock_inference(self):
        with tempfile.TemporaryDirectory() as root:
            trial=LocalAITrial(Path(root))
            with patch.object(trial,"_infer",return_value={"proposals":[],"conflicts":[],"cover_candidate":None,"rejected":0,"source_count":2}):
                report=trial.review(self.local,self.results,["label"],True)
            self.assertTrue(report["read_only"])
            self.assertIn("seconds",report)
