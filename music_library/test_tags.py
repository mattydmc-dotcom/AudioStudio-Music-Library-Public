import tempfile
import unittest
from pathlib import Path
from .catalog import Catalog
from .tags import set_tag, get_tags
from .query import query

class TagTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.catalog = Catalog(root/"catalog.sqlite")
        self.a = self.catalog.add_track("Arrival",root/"a.wav")
        self.b = self.catalog.add_track("Beyond",root/"b.wav")

    def test_combined_flags(self):
        set_tag(self.catalog,[self.a,self.b],"revelation",True)
        set_tag(self.catalog,[self.a],"timeless",True)
        self.assertEqual(query(self.catalog,filters={"revelation":True,"timeless":True})["total"],1)
        self.assertEqual(query(self.catalog,filters={"revelation":True,"timeless":False})["items"][0]["id"],self.b)
        set_tag(self.catalog,[self.a],"revelation",False)
        self.assertEqual([x["tag"] for x in get_tags(self.catalog,self.a)],["timeless"])
        self.assertEqual(query(self.catalog)["total"],2)

    def test_atomic_rollback(self):
        with self.assertRaises(ValueError):
            set_tag(self.catalog,[self.a,"missing"],"revelation",True)
        self.assertEqual(get_tags(self.catalog,self.a),[])

    def test_idempotent(self):
        set_tag(self.catalog,[self.a,self.a],"timeless",True)
        before = get_tags(self.catalog,self.a)
        set_tag(self.catalog,[self.a],"timeless",True)
        self.assertEqual(get_tags(self.catalog,self.a),before)
