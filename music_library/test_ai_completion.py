import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from .ai_completion import AICompletion
from .catalog import Catalog
from .local_ai_trial import demo_data, prepare_review, prepare_candidates, validate_selection
from .metadata_overrides import effective

class AICompletionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.catalog = Catalog(Path(tmp.name) / "catalog.sqlite")
        local, self.results = demo_data()
        self.track = self.catalog.add_track(local["title"], Path(tmp.name)/"track.mp3",
                                            artist=local["artist"], digest="track")
        self.web = Mock()
        self.web.status.return_value = {"remaining": 50}
        self.web.search.return_value = {"results": self.results, "remaining": 49}
        self.ai = Mock()
        self.ai.status.return_value = {"engine": True, "model": True}
        def review(row, results, missing, cover):
            ctx, src = prepare_review(row, results, missing, cover)
            cs = prepare_candidates(ctx, src)
            return {**validate_selection(json.dumps({"selected_ids": [c["id"] for c in cs]}),ctx,src,cs),
                    "seconds": 1.0, "read_only": True}
        self.ai.review.side_effect = review
        self.service = AICompletion(self.catalog, self.web, self.ai)

    def test_one_search_confirm_only_missing_keep_separate_sources(self):
        report = self.service.find(self.track)
        self.web.search.assert_called_once()
        self.assertEqual(effective(self.catalog,self.track)["label"], "")
        opts = report["proposals"]
        self.assertEqual({o["field"] for o in opts}, {"label","album","year"})
        self.assertEqual(self.service.confirm(self.track,report["review_id"],[p["id"] for p in opts]),{"updated":3})
        row = effective(self.catalog,self.track)
        self.assertEqual(row["label"], "High Contrast Recordings (Be Yourself Music)")
        self.assertEqual(row["year"], 2026)
        self.assertEqual(row["album"], "Another Day Another Riff")
        self.assertEqual(row["genre"], "")
        with self.catalog.connect() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM metadata_overrides").fetchone()[0],3)
            self.assertEqual(c.execute("SELECT label FROM tracks WHERE id=?",(self.track,)).fetchone()[0],"")
        with self.assertRaises(ValueError):
            self.service.confirm(self.track,report["review_id"],[opts[0]["id"]])

    def test_opt_in_only_corroborated_label_is_automatic(self):
        report = self.service.find(self.track,True)
        self.assertEqual([p["field"] for p in report["saved"]],["label"])
        self.assertEqual({p["field"] for p in report["proposals"]},{"album","year"})
        self.assertIsNone(effective(self.catalog,self.track)["year"])
        self.assertEqual(self.service.confirm(self.track,report["review_id"],[p["id"] for p in report["proposals"]]),{"updated":2})

    def test_conflict_requires_one_choice_and_no_auto_save(self):
        self.results[1]["description"] = "Label: Other Records"
        report = self.service.find(self.track,True)
        self.assertEqual(report["saved"],[])
        options = report["conflicts"][0]["options"]
        self.assertEqual(len(options),2)
        with self.assertRaises(ValueError):
            self.service.confirm(self.track,report["review_id"],[p["id"] for p in options])
        with self.assertRaises(ValueError):
            self.service.confirm(self.track,report["review_id"],[999])
        self.assertEqual(self.service.confirm(self.track,report["review_id"],[options[0]["id"]]),{"updated":1})

    def test_concurrent_edit_never_overwritten_and_transaction_rolls_back(self):
        report = self.service.find(self.track)
        with self.catalog.connect() as c:
            c.execute("UPDATE tracks SET year=2025 WHERE id=?",(self.track,))
        with self.assertRaises(ValueError):
            self.service.confirm(self.track,report["review_id"],[p["id"] for p in report["proposals"]])
        row = effective(self.catalog,self.track)
        self.assertEqual(row["year"],2025)
        self.assertEqual(row["label"],"")
        self.assertEqual(row["album"],"")

    def test_existing_values_and_cover_skip_entirely(self):
        with self.catalog.connect() as c:
            c.execute("UPDATE tracks SET label='Keep',album='Keep',genre='Keep',year=2025 WHERE id=?",(self.track,))
            c.execute("INSERT INTO imported_details(track_id,cover) VALUES(?,?)",(self.track,"keep.jpg"))
        self.assertTrue(self.service.find(self.track,True)["complete"])
        self.web.search.assert_not_called()
        self.ai.review.assert_not_called()

    def test_wrong_track_stale_token_and_cover_id_never_applied(self):
        report = self.service.find(self.track)
        opts = report["proposals"]
        for track,token,ids in [(self.track,"wrong",[opts[0]["id"]]),("wrong",report["review_id"],[opts[0]["id"]]),
                                (self.track,report["review_id"],[report["cover_candidate"]["id"]])]:
            with self.assertRaises(ValueError):
                self.service.confirm(track,token,ids)
        self.service.cancel()
        with self.assertRaises(ValueError):
            self.service.confirm(self.track,report["review_id"],[opts[0]["id"]])

    def test_no_model_does_not_consume_quota(self):
        self.ai.status.return_value = {"engine":False,"model":True}
        with self.assertRaises(RuntimeError):
            self.service.find(self.track)
        self.web.search.assert_not_called()

    def test_one_source_never_saves_automatically(self):
        self.results.pop()
        report = self.service.find(self.track,True)
        self.assertEqual(report["saved"],[])
        self.assertEqual(effective(self.catalog,self.track)["label"],"")
        self.assertIn("label",[p["field"] for p in report["proposals"]])

    def test_no_web_results_no_inference_or_save(self):
        self.web.search.return_value = {"results":[],"remaining":49}
        report = self.service.find(self.track,True)
        self.assertTrue(report["no_results"])
        self.assertEqual(report["saved"],[])
        self.ai.review.assert_not_called()
        self.assertEqual(effective(self.catalog,self.track)["label"],"")

    def test_all_fields_keep_individual_source_provenance(self):
        self.results.append({"title":"Dutch Force - Another Day Another Riff",
                             "description":"Genre: Trance","url":"https://www.traxsource.com/title/1234/another-day-another-riff"})
        report = self.service.find(self.track)
        self.assertIn("genre",[p["field"] for p in report["proposals"]])
        self.service.confirm(self.track,report["review_id"],[p["id"] for p in report["proposals"]])
        with self.catalog.connect() as c:
            urls = dict(c.execute("SELECT field,source_url FROM metadata_overrides"))
        self.assertEqual(urls["genre"],self.results[-1]["url"])
        self.assertEqual(urls["label"],self.results[0]["url"])

    def test_auto_album_and_year_then_confirm_remaining_genre(self):
        self.results.append({"title":"Dutch Force - Another Day Another Riff",
                             "description":"Another Day Another Riff (Extended Mix). Release Date: 2026-12-11. Genre: Trance",
                             "url":"https://www.traxsource.com/title/1234/another-day-another-riff"})
        report = self.service.find(self.track,True)
        self.assertEqual({p["field"] for p in report["saved"]},{"label","album","year"})
        self.assertEqual([p["field"] for p in report["proposals"]],["genre"])
        self.assertEqual(effective(self.catalog,self.track)["album"],"Another Day Another Riff")
        self.assertEqual(effective(self.catalog,self.track)["year"],2026)
        self.assertEqual(self.service.confirm(self.track,report["review_id"],
                         [report["proposals"][0]["id"]]),{"updated":1})
        self.assertEqual(effective(self.catalog,self.track)["genre"],"Trance")

    def test_multiple_release_pages_without_matching_mix_do_not_auto_save(self):
        self.results.append({"title":"Dutch Force - Another Day Another Riff",
                             "description":"Release Date: 2026-12-11",
                             "url":"https://www.traxsource.com/title/1234/another-day-another-riff"})
        report = self.service.find(self.track,True)
        self.assertEqual({p["field"] for p in report["saved"]},{"label"})
        self.assertEqual({p["field"] for p in report["proposals"]},{"album","year"})

    def test_conflicting_year_remains_manual_even_with_two_agreeing_domains(self):
        self.results.extend([
            {"title":"Dutch Force - Another Day Another Riff",
             "description":"Another Day Another Riff (Extended Mix). Release Date: 2026-12-11",
             "url":"https://www.traxsource.com/title/1234/another-day-another-riff"},
            {"title":"Dutch Force - Another Day Another Riff (Extended Mix)",
             "description":"Release Date: 2025-12-11",
             "url":"https://www.beatport.com/track/another-day-another-riff/123"}])
        report = self.service.find(self.track,True)
        self.assertNotIn("year",[p["field"] for p in report["saved"]])
        self.assertEqual({p["value"] for c in report["conflicts"] if c["field"]=="year"
                          for p in c["options"]},{"2025","2026"})
        self.assertIsNone(effective(self.catalog,self.track)["year"])

    def test_artwork_is_opt_in_and_does_not_consume_extra_web_quota(self):
        self.service.artwork = Mock()
        self.service.artwork.recover.return_value = {"updated":1,"provider":"coverartarchive"}
        report = self.service.find(self.track)
        self.service.artwork.recover.assert_not_called()
        report = self.service.find(self.track,True)
        self.assertEqual(report["cover_saved"]["provider"],"coverartarchive")
        self.assertIsNone(report["cover_candidate"])
        self.assertEqual(self.web.search.call_count,2)

    def test_artwork_not_attempted_when_release_conflicts(self):
        self.service.artwork = Mock()
        self.results[1]["description"] = "Label: Other Records"
        report = self.service.find(self.track,True)
        self.service.artwork.recover.assert_not_called()
        self.assertIn("release da verificare",report["cover_status"])

    def test_artwork_network_failure_preserves_metadata_report(self):
        self.service.artwork = Mock()
        self.service.artwork.recover.side_effect = RuntimeError("offline")
        report = self.service.find(self.track,True)
        self.assertIn("cover_status",report)
        self.assertEqual([p["field"] for p in report["saved"]],["label"])

    def test_review_cache_keeps_results_across_tracks_without_new_search(self):
        local,_=demo_data()
        other=self.catalog.add_track(local["title"],Path("second.mp3"),artist=local["artist"],digest="second")
        first=self.service.find(self.track)
        second=self.service.find(other)
        self.assertEqual(self.service.pending(self.track)["review_id"],first["review_id"])
        self.assertEqual(self.service.pending(other)["review_id"],second["review_id"])
        self.assertEqual(self.web.search.call_count,2)
        self.service.confirm(self.track,first["review_id"],[p["id"] for p in first["proposals"]])
        self.assertIsNone(self.service.pending(self.track))
        self.assertEqual(self.service.pending(other)["review_id"],second["review_id"])

    def test_cancel_does_not_discard_other_tracks_completed_reviews(self):
        local,_=demo_data()
        other=self.catalog.add_track(local["title"],Path("second.mp3"),artist=local["artist"],digest="second")
        first=self.service.find(self.track)
        self.service.find(other)
        self.service.cancel()
        self.assertIsNone(self.service.pending(other))
        self.assertEqual(self.service.pending(self.track)["review_id"],first["review_id"])
        self.assertEqual(self.service.confirm(self.track,first["review_id"],[p["id"] for p in first["proposals"]]),{"updated":3})
