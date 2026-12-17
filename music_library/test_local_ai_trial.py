import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from .local_ai_trial import LocalAITrial, prepare_review, validate_review, demo_data, prepare_candidates, selection_payload, validate_selection

class LocalAITrialTests(unittest.TestCase):
    def setUp(self):
        self.local,self.results=demo_data()
        self.results[0]["url"]="https://artist.bandcamp.com/album/fixture"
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
             "description":"Label: Example Records","url":"https://www.traxsource.com/track/123/fixture"}],["label"],True)
        r=validate_review(json.dumps({"fields":[{"field":"label","value":"Example Records","source":1,
                          "evidence":"Label: Example Records"}],"cover_source":1}),context,sources)
        self.assertEqual(r["proposals"],[])
        self.assertIsNone(r["cover_candidate"])

    def test_grounded_candidates_from_demo(self):
        context,sources=prepare_review(self.local,self.results,["label","album","genre","year"],True)
        candidates=prepare_candidates(context,sources)
        values={x["field"]:x["value"] for x in candidates}
        self.assertEqual(values["label"],"High Contrast Recordings (Be Yourself Music)")
        self.assertEqual(values["album"],"Another Day Another Riff")
        self.assertEqual(values["year"],"2026")
        self.assertIn("cover",values)
        self.assertNotIn("genre",values)
        self.assertEqual(len(candidates),4)
        label=next(c for c in candidates if c["field"]=="label")
        self.assertEqual(label["support_count"],2)
        self.assertTrue(label["corroborated"])
        data,schema=selection_payload(context,candidates)
        self.assertNotIn("https://",json.dumps(data))
        self.assertEqual(schema["properties"]["selected_ids"]["items"]["enum"],[1,2,3,4])
        report=validate_selection('{"selected_ids":[1,2,3,4]}',context,sources,candidates)
        self.assertEqual(report["selected_count"],4)
        self.assertEqual(len(report["proposals"]),3)
        self.assertEqual(report["no_evidence"],["genre"])
        self.assertEqual(report["rejected"],0)
        self.assertIsNotNone(report["cover_candidate"])

    def test_unknown_ids_abstention_and_conflicts_are_distinct(self):
        context,sources=prepare_review(self.local,self.results,["label","album","year","genre"],True)
        candidates=prepare_candidates(context,sources)
        report=validate_selection('{"selected_ids":[99,"1",true,1,1]}',context,sources,candidates)
        self.assertEqual(report["selected_count"],1)
        self.assertEqual(report["rejected"],3)
        self.assertEqual(len(report["proposals"]),1)
        self.assertEqual(len(report["unselected_candidates"]),3)
        self.assertEqual(report["conflicts"],[])
        self.results[1]["description"]="Label: Different Records"
        context,sources=prepare_review(self.local,self.results,["label"],False)
        candidates=prepare_candidates(context,sources)
        self.assertEqual(len(candidates),2)
        report=validate_selection('{"selected_ids":[1]}',context,sources,candidates)
        self.assertEqual(report["proposals"],[])
        self.assertEqual(len(report["conflicts"][0]["options"]),2)

    def test_candidates_never_include_known_fields_or_wrong_mix(self):
        context,sources=prepare_review(self.local,[{"title":"Dutch Force Another Day Another Riff (Radio Edit)",
             "description":"Label: Example Records. Genre: Trance. Release Date: 2026-12-11",
             "url":"https://www.traxsource.com/track/123/fixture"}],["label","bpm"],True)
        self.assertEqual(prepare_candidates(context,sources),[])
        context,sources=prepare_review(self.local,self.results,["year"],False)
        self.assertEqual([x["field"] for x in prepare_candidates(context,sources)],["year"])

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


    def test_track_page_with_wrong_mix_only_in_snippet_is_excluded(self):
        results=[{"title":"Dutch Force - Another Day Another Riff",
                  "description":"Radio Edit. Genre: Trance. Release Date: 2025-01-01",
                  "url":"https://www.traxsource.com/track/123/fixture"}]
        context,sources=prepare_review(self.local,results,["year","genre"],False)
        self.assertEqual(prepare_candidates(context,sources),[])

    def test_beatport_only_is_a_link_and_never_reaches_inference(self):
        local,results=demo_data()
        with tempfile.TemporaryDirectory() as root:
            trial=LocalAITrial(Path(root))
            with patch.object(trial,"_infer") as infer:
                report=trial.review(local,results[:1],["label"],True)
                infer.assert_not_called()
            self.assertEqual(report["manual_sources"],[results[0]["url"]])
            self.assertEqual(report["proposals"],[])
            self.assertEqual(report["source_count"],0)
