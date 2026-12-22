import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from .catalog import Catalog
from .catalog_backup import create, restore
from .catalog_management import edit_metadata
from .metadata_overrides import effective
from .user_metadata import update

class BackupTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        self.covers=self.root/'covers';self.covers.mkdir()
        self.catalog=Catalog(self.root/'catalog.sqlite')
        self.track=self.catalog.add_track('Track',self.root/'audio.wav','Artist','digest')
        edit_metadata(self.catalog,[self.track],{'label':'Label'})
        update(self.catalog,[self.track],rating=5,notes='Notes')
        self.name='a'*64+'.jpg';(self.covers/self.name).write_bytes(b'cover bytes')
        with self.catalog.connect() as c:
            c.execute('INSERT INTO imported_details(track_id,cover) VALUES(?,?)',(self.track,self.name))
            c.execute("INSERT INTO playlists VALUES('p','Playlist')")
            c.execute("INSERT INTO playlist_items VALUES('p',0,?)",(self.track,))
        self.archive=self.root/'backup.asbackup'

    def test_roundtrip_isolated_and_no_overwrite(self):
        self.assertEqual(create(self.catalog,self.covers,self.archive)['covers'],1)
        before=self.archive.read_bytes()
        with self.assertRaises(ValueError):create(self.catalog,self.covers,self.archive)
        self.assertEqual(self.archive.read_bytes(),before)
        edit_metadata(self.catalog,[self.track],{'label':'New label'})
        r=restore(self.archive,self.root);p=Path(r['path']);restored=Catalog(p/'catalog.sqlite')
        self.assertEqual(effective(restored,self.track)['label'],'Label')
        self.assertEqual(effective(self.catalog,self.track)['label'],'New label')
        self.assertEqual((p/'covers'/self.name).read_bytes(),b'cover bytes')
        with restored.connect() as c:
            self.assertEqual(c.execute('SELECT track_id FROM playlist_items').fetchone()[0],self.track)
            self.assertEqual(tuple(c.execute('SELECT rating,notes FROM user_metadata').fetchone()),(5,'Notes'))

    def test_tamper_and_traversal_rejected_without_partial_restore(self):
        create(self.catalog,self.covers,self.archive)
        with zipfile.ZipFile(self.archive) as z:entries={n:z.read(n) for n in z.namelist()}
        for mode in ('tamper','traversal'):
            target=self.root/(mode+'.asbackup');data=dict(entries)
            if mode=='tamper':data['covers/'+self.name]=b'x'*len(data['covers/'+self.name])
            else:
                m=json.loads(data['manifest.json']);m['files']['../outside']=m['files']['covers/'+self.name];data['../outside']=data['covers/'+self.name];data['manifest.json']=json.dumps(m).encode()
            with zipfile.ZipFile(target,'w') as z:
                for name,value in data.items():z.writestr(name,value)
            with self.assertRaises(ValueError):restore(target,self.root)
            self.assertFalse(list(self.root.glob('Music-Library-Ripristino-*')))
            self.assertFalse(list(self.root.glob('.audiostudio-ripristino-*')))

    def test_missing_cover_is_reported(self):
        (self.covers/self.name).unlink()
        self.assertEqual(create(self.catalog,self.covers,self.archive)['missing_covers'],1)
        self.assertEqual(restore(self.archive,self.root)['missing_covers'],1)
