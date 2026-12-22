import hashlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
import wave
import zipfile
from PIL import Image
from .catalog import Catalog
from .catalog_backup import create, restore
from .episodes import MAGIC, import_fragmentation, export_fragmentation, list_episodes, details, link_track, add_set, parse_chapters, update_set, remove


def fixture(episode='001', label='Artist – Track', samples=8000):
    audio=io.BytesIO()
    with wave.open(audio,'wb') as w:w.setparams((1,2,8000,0,'NONE','not compressed'));w.writeframes(b'\x00\x00'*samples)
    audio=audio.getvalue();png=io.BytesIO();Image.new('RGB',(16,16),(50,70,80)).save(png,'PNG');png=png.getvalue()
    m={'version':1,'episode':episode,'title':'Episode '+episode,'artist':'Fragmentation','duration':samples/8000,'chapters':[{'t':0,'label':'00:00:00','name':label}], 'audio':{'name':'episode.wav','mime':'audio/wav','offset':8,'size':len(audio)},'cover':{'mime':'image/png','offset':8+len(audio),'size':len(png)}}
    raw=json.dumps(m,ensure_ascii=False).encode();return MAGIC+audio+png+raw+struct.pack('<I',len(raw))+MAGIC,audio,png


class EpisodeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name);self.catalog=Catalog(self.root/'catalog.sqlite');self.folder=self.root/'episode_audio';self.original=self.root/'original.frepisode'

    def test_roundtrip_reimport_links_and_backup(self):
        package,audio,png=fixture();self.original.write_bytes(package)
        first=import_fragmentation(self.catalog,self.original,self.folder);id=first['id'];self.assertFalse(first['updated'])
        song=self.catalog.add_track('Track',self.root/'song.mp3','Artist')
        link_track(self.catalog,id,0,song)
        self.assertEqual(details(self.catalog,id)['chapters'][0]['track_id'],song)
        result=import_fragmentation(self.catalog,self.original,self.folder);self.assertEqual(result['id'],id);self.assertTrue(result['updated']);self.assertEqual(len(list_episodes(self.catalog,'fragmentation')),1);self.assertEqual(len(list(self.folder.iterdir())),1)
        self.assertEqual(details(self.catalog,id)['chapters'][0]['track_id'],song)
        self.assertEqual(details(self.catalog,id,True)['cover'],png)
        target=self.root/'mobile.frepisode';export_fragmentation(self.catalog,id,target)
        self.assertEqual(self.original.read_bytes(),package)
        new=Catalog(self.root/'other.sqlite');reimport=import_fragmentation(new,target,self.root/'other_audio');d=details(new,reimport['id'],True)
        self.assertEqual(Path(d['audio_path']).read_bytes(),audio);self.assertEqual(d['cover'],png);self.assertNotIn('track_id',d['chapters'][0])
        archive=self.root/'backup.asbackup';create(self.catalog,self.root/'covers',archive);restored=restore(archive,self.root);rd=details(Catalog(Path(restored['path'])/'catalog.sqlite'),id,True);self.assertEqual(rd['cover'],png);self.assertEqual(rd['chapters'][0]['track_id'],song)
        updated,_,_=fixture(label='New track',samples=16000);self.original.write_bytes(updated);self.assertEqual(import_fragmentation(self.catalog,self.original,self.folder)['id'],id);self.assertNotIn('track_id',details(self.catalog,id)['chapters'][0]);self.assertEqual(len(list_episodes(self.catalog,'fragmentation')),1)

    def test_bad_package_and_changed_audio_reject(self):
        package,audio,png=fixture();bad=bytearray(package);bad[8+len(audio)+30]^=1;self.original.write_bytes(bad)
        with self.assertRaises(ValueError):import_fragmentation(self.catalog,self.original,self.folder)
        self.assertEqual(list_episodes(self.catalog,'fragmentation'),[])
        self.original.write_bytes(package);id=import_fragmentation(self.catalog,self.original,self.folder)['id'];path=Path(details(self.catalog,id)['audio_path']);path.write_bytes(b'changed')
        target=self.root/'mobile.frepisode';target.write_bytes(b'previous')
        with self.assertRaises(ValueError):export_fragmentation(self.catalog,id,target)
        self.assertEqual(target.read_bytes(),b'previous')

    def test_generic_archives_and_timestamp_validation(self):
        _,audio,_=fixture(samples=16000);path=self.root/'set.wav';path.write_bytes(audio)
        id=add_set(self.catalog,'dj',path,'Set','DJ',2,'00:00:01 B\n00:00:00 A')['id']
        self.assertEqual([c['name'] for c in details(self.catalog,id)['chapters']],['A','B'])
        self.assertEqual(add_set(self.catalog,'dj',path,'Set','DJ',2,'00:00:00 A')['id'],id)
        self.assertEqual(len(list_episodes(self.catalog,'dj')),1)
        self.assertEqual(len(list_episodes(self.catalog,'radio')),0)
        add_set(self.catalog,'radio',path,'Radio','DJ',2,'')
        self.assertEqual(len(list_episodes(self.catalog,'radio')),1)
        for raw in ('00:00:02 A','00:00:00 A\n00:00:00 B','non valido'):
            with self.assertRaises(ValueError):parse_chapters(raw,2)
        update_set(self.catalog,id,'Renamed set','DJ','00:00:00 C')
        self.assertEqual(details(self.catalog,id)['title'],'Renamed set')
        self.assertEqual(details(self.catalog,id)['chapters'][0]['name'],'C')
        remove(self.catalog,id)
        self.assertEqual(list_episodes(self.catalog,'dj'),[])
        self.assertEqual(path.read_bytes(),audio)
