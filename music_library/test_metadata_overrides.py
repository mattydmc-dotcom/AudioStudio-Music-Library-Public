import tempfile
import unittest
from pathlib import Path
from .catalog import Catalog
from .metadata_proposals import compare
from .metadata_overrides import apply, effective, reset
from .query import query
from .browse import browse

class MetadataOverridesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.catalog = Catalog(Path(self.tmp.name)/"catalog.sqlite")
        self.id = self.catalog.add_track("Arrival","arrival.wav","Original Artist")
        self.release = {"external_id":"123","source_url":"https://www.discogs.com/release/123","title":"New Release","year":2005,"labels":["Label"],"styles":["Trance"]}
        self.track = {"title":"Arrival (Extended Mix)","artists":["New Artist"]}

    def proposal(self):
        return compare(effective(self.catalog,self.id),self.release,self.track)

    def test_selective_apply_and_reset(self):
        apply(self.catalog,self.proposal(),["title","artist"])
        self.assertEqual(effective(self.catalog,self.id)["artist"],"New Artist")
        self.assertEqual(effective(self.catalog,self.id)["album"],"")
        self.assertEqual(query(self.catalog,search="Extended")["total"],1)
        self.assertEqual(query(self.catalog,filters={"artist":"New Artist"})["total"],1)
        self.assertEqual(browse(self.catalog,"artist")["items"][0]["artist"],"New Artist")
        reset(self.catalog,self.id,["artist"])
        self.assertEqual(effective(self.catalog,self.id)["artist"],"Original Artist")
        self.assertEqual(effective(self.catalog,self.id)["title"],"Arrival (Extended Mix)")

    def test_stale_proposal_rolls_back(self):
        old = self.proposal()
        apply(self.catalog,old,["title"])
        with self.assertRaises(ValueError):
            apply(self.catalog,old,["artist","title"])
        self.assertEqual(effective(self.catalog,self.id)["artist"],"Original Artist")

    def test_original_tags_preserved(self):
        apply(self.catalog,self.proposal(),["year","title"])
        with self.catalog.connect() as c:
            row=c.execute("SELECT title,year FROM tracks WHERE id=?",(self.id,)).fetchone()
            self.assertEqual(tuple(row),("Arrival",None))
        self.assertEqual(effective(self.catalog,self.id)["year"],2005)
