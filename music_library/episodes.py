"""Local episode archive. The existing Mobile FREPI001 wire format is unchanged."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import struct
import tempfile
from uuid import uuid4
import zlib
from .catalog import _sha256_file, _assert_file_signature
from .mobile_package import MIMES

MAGIC=b'FREPI001'
MAX_MANIFEST=1024**2
MAX_COVER=12*1024**2
KINDS={'fragmentation','dj','radio'}


def _require(condition,message='Pacchetto Fragmentation non valido o danneggiato'):
    if not condition:raise ValueError(message)


def _mime(name):return MIMES.get(Path(name).suffix.lower())

def _seconds(t):return f'{t//3600:02d}:{t//60%60:02d}:{t%60:02d}'

def _duration(value):return type(value) in (int,float) and math.isfinite(value) and value>0

def _chapter_list(chapters,duration):
    _require(isinstance(chapters,list) and len(chapters)<=1000,'Tracklist non valida')
    last=-1;result=[]
    for c in chapters:
        _require(isinstance(c,dict),'Tracklist non valida')
        t=c.get('t');name=c.get('name')
        _require(type(t) is int and t<=9007199254740991 and last<t<duration and isinstance(name,str) and name.strip() and len(name)<=1000 and c.get('label')==_seconds(t),'Timestamp o titolo non valido')
        last=t;result.append({'t':t,'label':_seconds(t),'name':name})
    return result


def parse_chapters(raw,duration):
    _require(isinstance(raw,str) and len(raw)<=MAX_MANIFEST,'Tracklist troppo grande')
    rows=[]
    for number,line in enumerate(raw.lstrip('\ufeff').splitlines(),1):
        line=line.strip()
        if not line or re.match(r'^(timestamp|time|start|inizio)[;,\t]',line,re.I):continue
        m=re.fullmatch(r'"?(\d{1,3}):([0-5]\d):([0-5]\d)"?(?:\s*[;,\t]\s*|\s+)(.+)',line)
        _require(m,'Timestamp non valido alla riga '+str(number))
        t=int(m[1])*3600+int(m[2])*60+int(m[3]);name=m[4].strip().strip('"').replace('""','"').strip()
        rows.append({'t':t,'label':_seconds(t),'name':name})
    return _chapter_list(sorted(rows,key=lambda v:v['t']),duration)


def _check_png(data):
    _require(57<=len(data)<=MAX_COVER and data[:8]==b'\x89PNG\r\n\x1a\n','Grafica PNG non valida')
    offset=8;header=image=end=False
    while offset+12<=len(data):
        size=struct.unpack_from('>I',data,offset)[0];kind=data[offset+4:offset+8];start=offset+8;stop=start+size
        _require(stop+4<=len(data) and re.fullmatch(b'[A-Za-z]{4}',kind),'Grafica PNG danneggiata')
        _require(zlib.crc32(data[offset+4:stop])&0xffffffff==struct.unpack_from('>I',data,stop)[0],'Grafica PNG danneggiata')
        if not header:
            _require(kind==b'IHDR' and size==13,'Grafica PNG non valida')
            width,height=struct.unpack_from('>II',data,start);_require(width>0 and height>0 and width*height<=40_000_000,'Grafica PNG troppo grande')
            header=True
        else:_require(kind!=b'IHDR')
        if kind==b'IDAT' and size:image=True
        offset=stop+4
        if kind==b'IEND':
            _require(size==0 and image and offset==len(data),'Grafica PNG incompleta');end=True;break
    _require(header and image and end,'Grafica PNG incompleta')


def _manifest(stream):
    size=os.fstat(stream.fileno()).st_size
    _require(size>=20 and stream.read(8)==MAGIC)
    stream.seek(-12,os.SEEK_END);length,magic=struct.unpack('<I8s',stream.read(12));end=size-12-length
    _require(magic==MAGIC and 0<length<=MAX_MANIFEST and end>=8)
    stream.seek(end);m=json.loads(stream.read(length).decode('utf-8'));_require(isinstance(m,dict))
    ep=m.get('episode');duration=m.get('duration')
    _require(type(m.get('version')) is int and m.get('version')==1 and isinstance(ep,str) and re.fullmatch(r'[0-9]{3,6}',ep) and int(ep)>0 and str(int(ep)).zfill(3)==ep and m.get('title')=='Episode '+ep and m.get('artist')=='Fragmentation' and _duration(duration))
    a=m.get('audio');c=m.get('cover');_require(isinstance(a,dict) and isinstance(c,dict))
    name=a.get('name');_require(isinstance(name,str) and 0<len(name)<=512 and _mime(name) and _mime(name)==a.get('mime') and a.get('offset')==8 and type(a.get('size')) is int and a['size']>0)
    _require(c.get('mime')=='image/png' and c.get('offset')==8+a['size'] and type(c.get('size')) is int and 57<=c['size']<=MAX_COVER and c['offset']+c['size']==end)
    chapters=_chapter_list(m.get('chapters'),duration)
    stream.seek(c['offset']);cover=stream.read(c['size']);_check_png(cover)
    return m,chapters,cover


def _ensure(c):
    c.execute("""CREATE TABLE IF NOT EXISTS episodes(id TEXT PRIMARY KEY,kind TEXT NOT NULL,number TEXT,title TEXT NOT NULL,artist TEXT NOT NULL,duration REAL NOT NULL,chapters TEXT NOT NULL,audio_path TEXT NOT NULL,audio_name TEXT NOT NULL,digest TEXT NOT NULL,cover BLOB, UNIQUE(kind,number))""")


def _write_audio(stream,size,folder,suffix):
    # Content-addressed new files; never overwrite a previously imported set.
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder,prefix='.episode-',delete=False) as out:
        temp=Path(out.name)
        try:
            sha=hashlib.sha256();remaining=size
            while remaining:
                chunk=stream.read(min(remaining,1024**2));_require(chunk,'Audio incompleto');out.write(chunk);sha.update(chunk);remaining-=len(chunk)
            digest=sha.hexdigest();out.flush()
        except BaseException:
            out.close();temp.unlink(missing_ok=True);raise
    try:
        target=folder/(digest+suffix)
        if target.exists():
            _require(target.is_file() and not target.is_symlink() and _sha256_file(target)[0]==digest,'Audio archivio modificato: non verrà sovrascritto')
        else:os.replace(temp,target)
        return target.resolve(),digest
    finally:temp.unlink(missing_ok=True)


def import_fragmentation(catalog, package, folder):
    package=Path(package);_require(package.is_file() and package.suffix.lower()=='.frepisode','Seleziona un pacchetto .frepisode')
    with package.open('rb') as stream:
        before=os.fstat(stream.fileno());m,chapters,cover=_manifest(stream)
        stream.seek(8);audio,digest=_write_audio(stream,m['audio']['size'],folder,Path(m['audio']['name']).suffix.lower())
        after=os.fstat(stream.fileno());_require((before.st_size,before.st_mtime_ns)==(after.st_size,after.st_mtime_ns),'Pacchetto cambiato durante l’importazione')
    with catalog.connect() as c:
        c.execute('BEGIN IMMEDIATE');_ensure(c)
        old=c.execute("SELECT id,chapters FROM episodes WHERE kind='fragmentation' AND number=?",(m['episode'],)).fetchone()
        id=old['id'] if old else uuid4().hex
        if old:
            links={(v['t'],v['name']):v.get('track_id') for v in json.loads(old['chapters'])}
            for v in chapters:
                if links.get((v['t'],v['name'])):v['track_id']=links[v['t'],v['name']]
        c.execute("""INSERT INTO episodes VALUES(?,'fragmentation',?,?,?,?,?,?,?,?,?) ON CONFLICT(kind,number) DO UPDATE SET title=excluded.title,artist=excluded.artist,duration=excluded.duration,chapters=excluded.chapters,audio_path=excluded.audio_path,audio_name=excluded.audio_name,digest=excluded.digest,cover=excluded.cover""",(id,m['episode'],m['title'],m['artist'],m['duration'],json.dumps(chapters,ensure_ascii=False),str(audio),m['audio']['name'],digest,cover))
    return {'id':id,'updated':bool(old),'number':m['episode'],'chapters':len(chapters)}


def add_set(catalog,kind,path,title,artist,duration,raw):
    _require(kind in ('dj','radio'),'Tipo archivio non valido')
    _require(isinstance(title,str) and title.strip() and len(title)<=512 and isinstance(artist,str) and len(artist)<=512 and _duration(duration),'Titolo o durata non validi')
    path=Path(path).resolve(strict=True);_require(_mime(path.name),'Formato audio non supportato')
    digest,signature=_sha256_file(path);chapters=parse_chapters(raw,duration)
    with catalog.connect() as c:
        c.execute('BEGIN IMMEDIATE');_ensure(c);_assert_file_signature(path,signature)
        # Same file and title can be reopened for updating without duplication.
        old=c.execute('SELECT id,chapters FROM episodes WHERE kind=? AND digest=? AND title=?',(kind,digest,title.strip())).fetchone();id=old['id'] if old else uuid4().hex
        if old:
            links={(v['t'],v['name']):v.get('track_id') for v in json.loads(old['chapters'])}
            for v in chapters:
                if links.get((v['t'],v['name'])):v['track_id']=links[v['t'],v['name']]
        c.execute("""INSERT INTO episodes VALUES(?,?,NULL,?,?,?,?,?,?,?,NULL) ON CONFLICT(id) DO UPDATE SET artist=excluded.artist,duration=excluded.duration,chapters=excluded.chapters,audio_path=excluded.audio_path,audio_name=excluded.audio_name""",(id,kind,title.strip(),artist.strip(),duration,json.dumps(chapters,ensure_ascii=False),str(path),path.name,digest))
    return {'id':id,'updated':bool(old),'chapters':len(chapters)}


def update_set(catalog,id,title,artist,raw):
    _require(isinstance(title,str) and title.strip() and len(title)<=512 and isinstance(artist,str) and len(artist)<=512,'Titolo non valido')
    with catalog.connect() as c:
        c.execute('BEGIN IMMEDIATE');_ensure(c);r=c.execute("SELECT * FROM episodes WHERE id=? AND kind IN ('dj','radio')",(id,)).fetchone();_require(r is not None,'Set non presente')
        chapters=parse_chapters(raw,r['duration']);links={(v['t'],v['name']):v.get('track_id') for v in json.loads(r['chapters'])}
        for v in chapters:
            if links.get((v['t'],v['name'])):v['track_id']=links[v['t'],v['name']]
        _require(not c.execute('SELECT 1 FROM episodes WHERE id<>? AND kind=? AND digest=? AND title=?',(id,r['kind'],r['digest'],title.strip())).fetchone(),'Esiste già un set con questo titolo e audio')
        c.execute('UPDATE episodes SET title=?,artist=?,chapters=? WHERE id=?',(title.strip(),artist.strip(),json.dumps(chapters,ensure_ascii=False),id))
    return True


def remove(catalog,id):
    """Remove only the archive entry; never delete audio or the original package."""
    with catalog.connect() as c:
        c.execute('BEGIN IMMEDIATE');_ensure(c);_require(c.execute('DELETE FROM episodes WHERE id=?',(id,)).rowcount==1,'Episodio non presente')
    return True


def list_episodes(catalog,kind):
    _require(kind in KINDS,'Archivio non valido')
    with catalog.connect() as c:
        _ensure(c);rows=c.execute('SELECT id,kind,number,title,artist,duration,audio_path FROM episodes WHERE kind=? ORDER BY CAST(number AS INTEGER) DESC,title COLLATE NOCASE,id',(kind,)).fetchall()
    return [dict(r,available=Path(r['audio_path']).is_file()) for r in rows]


def details(catalog,id,include_cover=False):
    with catalog.connect() as c:
        _ensure(c);r=c.execute('SELECT * FROM episodes WHERE id=?',(id,)).fetchone();_require(r is not None,'Episodio non presente')
        result=dict(r);cover=result.pop('cover');chapters=json.loads(result['chapters'])
        for v in chapters:
            track=v.get('track_id')
            if track:
                linked=c.execute("""SELECT COALESCE(json_extract((SELECT value FROM metadata_overrides WHERE track_id=t.id AND field='title'),'$'),t.title) AS title,
                    COALESCE(json_extract((SELECT value FROM metadata_overrides WHERE track_id=t.id AND field='artist'),'$'),t.artist) AS artist FROM tracks t WHERE t.id=?""",(track,)).fetchone()
                if linked:v['linked_title']=linked['title'];v['linked_artist']=linked['artist']
                else:v.pop('track_id',None)
        result['chapters']=chapters
    result['available']=Path(result['audio_path']).is_file();result['has_cover']=bool(cover)
    if include_cover:result['cover']=cover
    return result


def link_track(catalog,id,t,track_id):
    _require(type(t) is int and (track_id is None or isinstance(track_id,str)),'Associazione non valida')
    with catalog.connect() as c:
        c.execute('BEGIN IMMEDIATE');_ensure(c);r=c.execute('SELECT chapters FROM episodes WHERE id=?',(id,)).fetchone();_require(r is not None,'Episodio non presente')
        if track_id is not None:_require(c.execute('SELECT 1 FROM tracks WHERE id=?',(track_id,)).fetchone(),'Brano non presente')
        chapters=json.loads(r[0]);item=next((v for v in chapters if v['t']==t),None);_require(item is not None,'Timestamp non presente')
        if track_id:item['track_id']=track_id
        else:item.pop('track_id',None)
        c.execute('UPDATE episodes SET chapters=? WHERE id=?',(json.dumps(chapters,ensure_ascii=False),id))
    return True


def export_fragmentation(catalog,id,destination):
    e=details(catalog,id,True);_require(e['kind']=='fragmentation','Solo gli episodi Fragmentation usano .frepisode')
    destination=Path(destination);source=Path(e['audio_path']);_require(destination.suffix.lower()=='.frepisode' and destination.resolve()!=source.resolve(),'Destinazione non valida')
    cover=e['cover'];_check_png(cover);chapters=_chapter_list(e['chapters'],e['duration']);tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent,prefix='.frepisode-',delete=False) as out,source.open('rb') as audio:
            tmp=Path(out.name);before=os.fstat(audio.fileno());out.write(MAGIC);sha=hashlib.sha256()
            for chunk in iter(lambda:audio.read(1024**2),b''):out.write(chunk);sha.update(chunk)
            size=out.tell()-8;after=os.fstat(audio.fileno());_require(size==before.st_size and size>0 and before.st_mtime_ns==after.st_mtime_ns and sha.hexdigest()==e['digest'],'Audio modificato: reimporta l’episodio')
            m={'version':1,'episode':e['number'],'title':e['title'],'artist':e['artist'],'duration':e['duration'],'chapters':chapters,'audio':{'name':e['audio_name'],'mime':_mime(e['audio_name']),'offset':8,'size':size},'cover':{'mime':'image/png','offset':8+size,'size':len(cover)}}
            raw=json.dumps(m,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode();_require(len(raw)<=MAX_MANIFEST,'Tracklist troppo grande');out.write(cover);out.write(raw);out.write(struct.pack('<I',len(raw)));out.write(MAGIC)
        os.replace(tmp,destination)
    finally:
        if tmp:tmp.unlink(missing_ok=True)
    return {'path':str(destination),'number':e['number'],'chapters':len(chapters)}
