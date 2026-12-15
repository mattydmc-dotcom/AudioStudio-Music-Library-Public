import hashlib
import json
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from .catalog import Catalog
from .mobile_package import export, MAGIC

class MobilePackageTest(unittest.TestCase):
    def test_roundtrip_selection_and_atomic_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            catalog=Catalog(root/"catalog.sqlite")
            audio=root/"track.wav"
            with wave.open(str(audio),"wb") as w:
                w.setparams((1,2,8000,0,"NONE","not compressed"))
                w.writeframes(b"\x00\x00"*800)
            original=audio.read_bytes()
            tid=catalog.add_track("Brano",""+str(audio),"Artista",hashlib.sha256(original).hexdigest())
            missing=catalog.add_track("Missing",root/"missing.mp3")
            with catalog.connect() as c:
                c.execute("INSERT INTO playlists VALUES(?,?)",("playlist1","Test playlist"))
                c.execute("INSERT INTO playlist_items VALUES(?,?,?)",("playlist1",0,tid))
                c.execute("INSERT INTO playlist_items VALUES(?,?,?)",("playlist1",1,missing))
                c.execute("UPDATE user_metadata SET favorite=1 WHERE track_id=?",(tid,))
            dest=root/"export.aslibrary"
            result=export(catalog,dest)
            self.assertEqual(result,{"exported":1,"skipped":1,"playlists":2})
            data=dest.read_bytes()
            self.assertEqual(data[:8],MAGIC)
            self.assertEqual(data[-8:],MAGIC)
            length=struct.unpack("<I",data[-12:-8])[0]
            m=json.loads(data[-12-length:-12])
            t=m["tracks"][0]
            self.assertEqual(t["id"],tid)
            self.assertEqual(data[t["offset"]:t["offset"]+t["size"]],original)
            self.assertEqual(m["playlists"][0]["track_ids"],[tid])
            self.assertEqual(export(catalog,dest,[tid])["skipped"],0)
            successful=dest.read_bytes()
            audio.write_bytes(b"modified")
            with self.assertRaises(ValueError):
                export(catalog,dest)
            self.assertEqual(dest.read_bytes(),successful)
            self.assertEqual(list(root.glob(".aslibrary-*")),[])
            self.assertEqual(audio.read_bytes(),b"modified")

if __name__=="__main__":
    unittest.main()
