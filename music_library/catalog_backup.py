"""Local, verified backup and non-destructive restore into a separate folder."""
from contextlib import closing
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
from time import monotonic
from uuid import uuid4
import zipfile
from .catalog import VERSION

COVER=re.compile(r'[0-9a-f]{64}\.jpg\Z')
DB_LIMIT=16*1024**3
COVER_LIMIT=1024**2
MANIFEST_LIMIT=32*1024**2
TOTAL_LIMIT=32*1024**3


def _limit(name):
    if name=='catalog.sqlite':return DB_LIMIT
    if name.startswith('covers/') and COVER.fullmatch(name[7:]):return COVER_LIMIT
    raise ValueError('Voce del backup non valida')


def _copy_hash(src,dst,limit):
    sha=hashlib.sha256();size=0
    for data in iter(lambda:src.read(1024**2),b''):
        size+=len(data)
        if size>limit:raise ValueError('Elemento del backup troppo grande')
        sha.update(data);dst.write(data)
    return {'size':size,'sha256':sha.hexdigest()}


def _validate_db(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as c:
        c.execute('PRAGMA trusted_schema=OFF')
        if c.execute('PRAGMA user_version').fetchone()[0]!=VERSION:raise ValueError('Versione catalogo non compatibile')
        if c.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:raise ValueError('Catalogo danneggiato')
        if c.execute('PRAGMA foreign_key_check').fetchone():raise ValueError('Relazioni del catalogo non valide')
        tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'tracks','locations','user_metadata','playlists','playlist_items','metadata_overrides','imported_details'}<=tables:raise ValueError('Catalogo non riconosciuto')
        if c.execute("SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view') OR sql LIKE 'CREATE VIRTUAL TABLE%'").fetchone():raise ValueError('Struttura catalogo non supportata')
        return c.execute('SELECT COUNT(*) FROM tracks').fetchone()[0]


def create(catalog, cache_dir, destination):
    destination=Path(destination)
    if destination.exists():raise ValueError('Il backup esiste già: scegli un nuovo nome')
    root=Path(cache_dir).resolve();missing=0
    with tempfile.TemporaryDirectory(prefix='audiostudio-backup-') as tmp:
        snapshot=Path(tmp)/'catalog.sqlite'
        with closing(sqlite3.connect(catalog.path.resolve().as_uri()+'?mode=ro',uri=True,timeout=5)) as src, closing(sqlite3.connect(snapshot)) as dst:
            deadline=monotonic()+120
            def progress(status,remaining,total):
                if remaining and monotonic()>deadline:raise RuntimeError('Backup occupato: riprovare al termine delle analisi')
            src.backup(dst,pages=256,progress=progress,sleep=.1)
        tracks=_validate_db(snapshot)
        with closing(sqlite3.connect(snapshot)) as c,c:
            covers=[r[0] for r in c.execute("SELECT DISTINCT cover FROM imported_details WHERE cover IS NOT NULL AND cover<>''")]
            sources={}
            for name in covers:
                path=(root/name).resolve()
                if not path.is_relative_to(root) or not COVER.fullmatch(path.name) or path.parent!=root or not path.is_file() or path.stat().st_size>COVER_LIMIT:
                    missing+=1;continue
                sources['covers/'+path.name]=path
                # The restored copy must be portable even if the old DB used absolute paths.
                c.execute('UPDATE imported_details SET cover=? WHERE cover=?',(path.name,name))
        manifest={'format':'AudioStudio Music Library Backup','version':1,'catalog_version':VERSION,'tracks':tracks,'missing_covers':missing,'files':{}}
        created=False
        try:
            with destination.open('xb') as output:
                created=True
                with zipfile.ZipFile(output,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=3,allowZip64=True) as z:
                    for name,path in [('catalog.sqlite',snapshot),*sources.items()]:
                        with path.open('rb') as src,z.open(name,'w',force_zip64=True) as dst:
                            manifest['files'][name]=_copy_hash(src,dst,_limit(name))
                    if sum(v['size'] for v in manifest['files'].values())>TOTAL_LIMIT:raise ValueError('Backup troppo grande')
                    raw=json.dumps(manifest,ensure_ascii=False).encode('utf-8')
                    if len(raw)>MANIFEST_LIMIT:raise ValueError('Manifest troppo grande')
                    z.writestr('manifest.json',raw)
            with zipfile.ZipFile(destination) as z:
                if z.testzip():raise ValueError('Verifica ZIP non riuscita')
        except BaseException:
            if created:destination.unlink(missing_ok=True)
            raise
    return {'path':str(destination),'tracks':tracks,'covers':len(sources),'missing_covers':missing}


def restore(archive, parent):
    """Extract only known names into a fresh recovery folder; never touch active data."""
    parent=Path(parent).resolve(strict=True)
    if not parent.is_dir():raise ValueError('Cartella destinazione non valida')
    with zipfile.ZipFile(archive) as z:
        names=z.namelist()
        if len(names)!=len(set(names)) or 'manifest.json' not in names or z.getinfo('manifest.json').file_size>MANIFEST_LIMIT:
            raise ValueError('Archivio non valido')
        manifest=json.loads(z.read('manifest.json'))
        if manifest.get('format')!='AudioStudio Music Library Backup' or manifest.get('version')!=1 or manifest.get('catalog_version')!=VERSION:
            raise ValueError('Formato backup non compatibile')
        entries=manifest.get('files')
        if not isinstance(entries,dict) or 'catalog.sqlite' not in entries or set(names)!=set(entries)|{'manifest.json'}:raise ValueError('Contenuto backup non valido')
        total=0
        for name,value in entries.items():
            limit=_limit(name)
            if not isinstance(value,dict) or type(value.get('size')) is not int or not 0<=value['size']<=limit or not isinstance(value.get('sha256'),str) or not re.fullmatch('[0-9a-f]{64}',value['sha256']) or z.getinfo(name).file_size!=value['size']:
                raise ValueError('Dimensione o impronta backup non valida')
            total+=value['size']
        if total>TOTAL_LIMIT or total>shutil.disk_usage(parent).free:raise ValueError('Spazio insufficiente per il ripristino')
        stage=Path(tempfile.mkdtemp(prefix='.audiostudio-ripristino-',dir=parent))
        try:
            library=stage/'music_library';(library/'covers').mkdir(parents=True)
            for name,value in entries.items():
                # _limit already rejected every other path, including traversal.
                with z.open(name) as src,(library/name).open('xb') as dst:
                    actual=_copy_hash(src,dst,value['size'])
                if actual!=value:raise ValueError('Impronta non corrispondente: backup danneggiato')
            tracks=_validate_db(library/'catalog.sqlite')
            if tracks!=manifest.get('tracks'):raise ValueError('Conteggio catalogo non corrispondente')
            final=parent/('Music-Library-Ripristino-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid4().hex[:8])
            stage.rename(final)
        finally:
            if stage.exists():shutil.rmtree(stage)
    return {'path':str(final/'music_library'),'tracks':tracks,'covers':len(entries)-1,'missing_covers':manifest.get('missing_covers',0)}
