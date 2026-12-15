import tempfile
import unittest
from pathlib import Path
from .catalog import Catalog
from .user_metadata import update
from .query import query

class UserMetadataTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.catalog=Catalog(self.root/"catalog.sqlite")
        self.a=self.catalog.add_track("A",self.root/"a.wav")
        self.b=self.catalog.add_track("B",self.root/"b.wav")

    def test_persistence(self):
        update(self.catalog,[self.a],favorite=True,rating=5,notes="Test")
        update(self.catalog,[self.a],rating=3)
        reopened=Catalog(self.root/"catalog.sqlite")
        row=query(reopened,filters={"favorite":1,"rating":3})["items"][0]
        self.assertEqual(row["id"],self.a)
        with reopened.connect() as c:
            self.assertEqual(c.execute("SELECT notes FROM user_metadata WHERE track_id=?",(self.a,)).fetchone()[0],"Test")

    def test_bulk_rollback(self):
        with self.assertRaises(ValueError):
            update(self.catalog,[self.a,"missing"],favorite=True)
        self.assertEqual(query(self.catalog,filters={"favorite":1})["total"],0)
        update(self.catalog,[self.a,self.b],rating=4)
        self.assertEqual(query(self.catalog,filters={"rating":4})["total"],2)

    def test_validation(self):
        for value in (-1,6,True,2.5):
            with self.assertRaises(ValueError):
                update(self.catalog,[self.a],rating=value)
