import hashlib
import tempfile
import unittest
from pathlib import Path
from .catalog import Catalog
from .catalog_management import edit_metadata, inspect_locations, check_missing, relink
from .metadata_overrides import effective, reset
from .user_metadata import update

class ManagementTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        self.catalog=Catalog(self.root/'catalog.sqlite')
        self.a=self.root/'a.wav';self.a.write_bytes(b'original')
        self.b=self.root/'b.wav';self.b.write_bytes(b'different')
        self.digest=hashlib.sha256(self.a.read_bytes()).hexdigest()
        self.id=self.catalog.add_track('First',self.a,'Artist',self.digest)
        self.other=self.catalog.add_track('Second',self.b,'Other',hashlib.sha256(self.b.read_bytes()).hexdigest())

    def test_batch_missing_manual_overrides_and_rollback(self):
        result=edit_metadata(self.catalog,[self.id,self.other],{'label':'Test Label','artist':'Do not replace'},True)
        self.assertEqual(result,{'updated':2,'fields':2,'skipped':0})
        self.assertEqual(effective(self.catalog,self.id)['artist'],'Artist')
        edit_metadata(self.catalog,[self.id,self.other],{'genre':'Trance','year':2026})
        self.assertEqual(effective(self.catalog,self.other)['year'],2026)
        self.assertEqual(reset(self.catalog,self.id,['label'])['reset'],0)
        with self.assertRaises(ValueError):edit_metadata(self.catalog,[self.id,'missing'],{'label':'Rollback'})
        self.assertEqual(effective(self.catalog,self.id)['label'],'Test Label')
        self.assertEqual(self.a.read_bytes(),b'original')

    def test_exact_duplicates_and_safe_relink(self):
        copy=self.root/'copy.wav';copy.write_bytes(self.a.read_bytes());self.catalog.add_track('Copy',copy,digest=self.digest)
        dup=inspect_locations(self.catalog,'duplicates',0,1)
        self.assertEqual(dup['total'],2);self.assertEqual(len(dup['items']),1)
        self.assertEqual(inspect_locations(self.catalog,'duplicates',1,1)['items'][0]['path'],str(copy))
        update(self.catalog,[self.id],rating=5,favorite=True,notes='Keep me')
        with self.catalog.connect() as c:
            c.execute("INSERT INTO playlists VALUES('p','Keep')")
            c.execute("INSERT INTO playlist_items VALUES('p',0,?)",(self.id,))
        target=self.root/'moved.wav';self.a.rename(target)
        self.assertEqual(check_missing(self.catalog)['missing'],1)
        location=inspect_locations(self.catalog,'missing')['items'][0]
        with self.assertRaises(ValueError):relink(self.catalog,location['id'],self.b)
        with self.assertRaises(ValueError):relink(self.catalog,location['id'],copy)
        self.assertEqual(relink(self.catalog,location['id'],target)['track_id'],self.id)
        self.assertEqual(inspect_locations(self.catalog,'missing')['total'],0)
        with self.catalog.connect() as c:
            self.assertEqual(tuple(c.execute('SELECT rating,favorite,notes FROM user_metadata WHERE track_id=?',(self.id,)).fetchone()),(5,1,'Keep me'))
            self.assertEqual(c.execute("SELECT track_id FROM playlist_items WHERE playlist_id='p'").fetchone()[0],self.id)
        self.assertEqual(target.read_bytes(),b'original')
        self.assertEqual(copy.read_bytes(),b'original')

    def test_explicit_merge_of_untouched_new_location(self):
        target=self.root/'new.wav';self.a.rename(target)
        fresh=self.catalog.add_track('New filename',target,'Artist',self.digest)
        update(self.catalog,[self.id],rating=5)
        check_missing(self.catalog);location=inspect_locations(self.catalog,'missing')['items'][0]
        update(self.catalog,[fresh],rating=3)
        with self.assertRaises(ValueError):relink(self.catalog,location['id'],target,True)
        self.assertEqual(len(self.catalog.page()),3)
        update(self.catalog,[fresh],rating=0)
        with self.assertRaises(ValueError):relink(self.catalog,location['id'],target)
        self.assertEqual(relink(self.catalog,location['id'],target,True)['track_id'],self.id)
        self.assertEqual(len(self.catalog.page()),2)
        self.assertEqual(inspect_locations(self.catalog,'duplicates')['total'],0)
        with self.catalog.connect() as c:self.assertEqual(c.execute('SELECT rating FROM user_metadata WHERE track_id=?',(self.id,)).fetchone()[0],5)
        self.assertEqual(target.read_bytes(),b'original')
