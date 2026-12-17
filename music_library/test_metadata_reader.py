"""Regression fixtures created from scratch; no external audio or engine needed."""
import io
import struct
import tempfile
import unittest
import wave
from pathlib import Path
from PIL import Image
from .metadata import read_metadata
from .covers import cache_cover

def id3_size(value):
    return bytes((value >> shift) & 127 for shift in (21,14,7,0))

def id3_frame(name, data):
    return name.encode("ascii") + struct.pack(">I", len(data)) + b"\0\0" + data

def id3_tag(cover):
    fields = {"TIT2":"Rivelazione", "TPE1":"Artista", "TALB":"Album",
              "TPUB":"Etichetta", "TCON":"Trance", "TYER":"2026",
              "TBPM":"128.5", "TKEY":"F#m"}
    frames = b"".join(id3_frame(k,b"\x00"+v.encode("latin-1")) for k,v in fields.items())
    frames += id3_frame("APIC",b"\x00image/png\x00\x03\x00"+cover)
    return b"ID3\x03\x00\x00"+id3_size(len(frames))+frames

def adts_frame(payload):
    length = 7+len(payload)
    return bytes((0xff,0xf1,0x50,0x80 | (length>>11), (length>>3)&255,
                  ((length&7)<<5)|0x1f, 0xfc))+payload

class MetadataReaderTest(unittest.TestCase):
    def test_wave_id3_tags_cover_and_units(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); path=root/"tagged.wav"
            with wave.open(str(path),"wb") as w:
                w.setparams((1,2,8000,0,"NONE","not compressed"))
                w.writeframes(b"\0\0"*8000)
            img=io.BytesIO(); Image.new("RGB",(32,32),"teal").save(img,"PNG")
            tag=id3_tag(img.getvalue())
            chunk=b"id3 "+struct.pack("<I",len(tag))+tag+(b"\0" if len(tag)%2 else b"")
            data=path.read_bytes()+chunk
            path.write_bytes(data[:4]+struct.pack("<I",len(data)-8)+data[8:])
            before=path.read_bytes()
            row=read_metadata(path)
            self.assertEqual((row["title"],row["artist"],row["album"],row["label"],row["genre"],row["year"]),
                             ("Rivelazione","Artista","Album","Etichetta","Trance",2026))
            self.assertEqual((row["bpm"],row["musical_key"],row["sample_rate"],row["bitrate"]),
                             (128.5,"F#m",8000,128000))
            self.assertAlmostEqual(row["duration"],1)
            cover=cache_cover(path, root/"cache")
            self.assertIsNotNone(cover)
            with Image.open(cover) as thumb:
                self.assertEqual(thumb.size,(32,32))
            self.assertEqual(path.read_bytes(),before)
    def test_aac_adts_with_no_external_engine_and_invalid_frame(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); path=root/"audio.aac"
            img=io.BytesIO(); Image.new("RGB",(16,16),"red").save(img,"PNG")
            frames=adts_frame(b"\0"*100)*3
            path.write_bytes(id3_tag(img.getvalue())+frames)
            row=read_metadata(path)
            self.assertEqual(row["title"],"Rivelazione")
            self.assertEqual(row["sample_rate"],44100)
            self.assertAlmostEqual(row["duration"],3072/44100)
            self.assertAlmostEqual(row["bitrate"],len(frames)*8/row["duration"])
            self.assertIsNotNone(cache_cover(path,root/"cache"))
            path.write_bytes(frames[:-2])
            with self.assertRaises(ValueError):
                read_metadata(path)
    def test_release_organizer_cover_name(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); path=root/"01-artist-track.wav"
            with wave.open(str(path),"wb") as w:
                w.setparams((1,2,8000,0,"NONE","not compressed"))
                w.writeframes(b"\0\0"*8000)
            Image.new("RGB",(20,20),"blue").save(root/"00-artist-release-promo-2026-web.jpg")
            self.assertIsNotNone(cache_cover(path,root/"cache"))
            Image.new("RGB",(20,20),"red").save(root/"00-other-release.jpg")
            self.assertIsNone(cache_cover(path,root/"cache"))

    def test_folder_cover_and_bad_audio(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); path=root/"test.wav"
            with wave.open(str(path),"wb") as w:
                w.setparams((1,2,8000,0,"NONE","not compressed"))
                w.writeframes(b"\0\0"*8000)
            Image.new("RGB",(20,20),"blue").save(root/"cover.png")
            self.assertIsNotNone(cache_cover(path,root/"cache"))
            path.write_bytes(b"not audio")
            with self.assertRaises(Exception):
                read_metadata(path)

if __name__ == "__main__":
    unittest.main()
