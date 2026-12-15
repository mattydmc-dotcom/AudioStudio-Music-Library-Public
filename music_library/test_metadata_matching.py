import unittest
from .metadata_matching import rank_tracks, split_title, duration_seconds

class MatchingTests(unittest.TestCase):
    def test_versions(self):
        release={"artists":["Pulser"],"tracks":[
            {"title":"My Religion (Extended Mix)","duration":"8:00"},
            {"title":"My Religion (Original Mix)","duration":"8:00"},
            {"title":"My Religion","duration":"8:00"}]}
        ranked=rank_tracks("My Religion (Original Mix)","Pulser",480,release)
        self.assertEqual(ranked[0]["score"],100)
        self.assertEqual(ranked[0]["track"]["title"],"My Religion (Original Mix)")
        self.assertTrue(ranked[-1]["version_conflict"])
        self.assertLessEqual(ranked[-1]["score"],49)
        self.assertTrue(all(x["requires_confirmation"] for x in ranked))

    def test_suffix(self):
        self.assertEqual(split_title("Arrival - Extended Mix"),("arrival","extended mix"))
        self.assertEqual(split_title("Arrival (Part Two)"),("arrival part two",""))

    def test_duration(self):
        self.assertEqual(duration_seconds("1:02:03"),3723)
        self.assertIsNone(duration_seconds("3:99"))
        self.assertIsNone(duration_seconds(None))

    def test_unrelated(self):
        self.assertEqual(rank_tracks("Arrival","Artist",400,{"tracks":[{"title":"Completely Different"}]}),[])
