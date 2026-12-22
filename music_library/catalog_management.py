"""Conservative manual catalog maintenance; never writes audio files."""
import json
from pathlib import Path
from .catalog import _path_key, _sha256_file, _assert_file_signature
from .metadata_proposals import FIELDS
from .scanner import EXTENSIONS


def edit_metadata(catalog, ids, changes, missing_only=False):
    if not isinstance(ids,list) or not ids or len(ids)>10000 or not all(isinstance(i,str) and i for i in ids):
        raise ValueError('Selezione non valida')
    if type(missing_only) is not bool or not isinstance(changes,dict) or not changes or not set(changes)<=set(FIELDS):
        raise ValueError('Campi non validi')
    values={}
    for key,value in changes.items():
        if key=='year':
            if type(value) is not int or not 1000<=value<=9999:raise ValueError('Anno non valido')
        elif not isinstance(value,str) or not value.strip() or len(value)>4096:raise ValueError('Valore non valido: '+key)
        else:value=value.strip()
        values[key]=value
    ids=list(dict.fromkeys(ids)); updated=0; fields=0
    with catalog.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        for id in ids:
            row=c.execute('SELECT * FROM tracks WHERE id=?',(id,)).fetchone()
            if not row:raise ValueError('Brano non presente')
            previous={r['field']:json.loads(r['value']) for r in c.execute('SELECT field,value FROM metadata_overrides WHERE track_id=?',(id,))}
            changed=False
            for key,value in values.items():
                current=previous.get(key,row[key])
                if current==value or (missing_only and current is not None and str(current).strip()):continue
                c.execute("""INSERT INTO metadata_overrides(track_id,field,value,provider,external_id,source_url)
                    VALUES(?,?,?,'manual','','') ON CONFLICT(track_id,field) DO UPDATE SET
                    value=excluded.value,provider='manual',external_id='',source_url='',updated_at=CURRENT_TIMESTAMP""",(id,key,json.dumps(value,ensure_ascii=False)))
                fields+=1;changed=True
            updated+=int(changed)
    return {'updated':updated,'fields':fields,'skipped':len(ids)-updated}


def inspect_locations(catalog, mode, offset=0, limit=100):
    if mode not in ('duplicates','missing') or type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=200:
        raise ValueError('Vista non valida')
    where="l.digest IN (SELECT digest FROM locations WHERE digest IS NOT NULL AND digest<>'' GROUP BY digest HAVING COUNT(DISTINCT track_id)>1)" if mode=='duplicates' else 'l.available=0'
    with catalog.connect() as c:
        count=c.execute('SELECT COUNT(*) FROM locations l WHERE '+where).fetchone()[0]
        rows=c.execute("""SELECT l.id,l.track_id,l.path,l.digest,l.available,
            COALESCE(json_extract((SELECT value FROM metadata_overrides WHERE track_id=t.id AND field='title'),'$'),t.title) AS title,
            COALESCE(json_extract((SELECT value FROM metadata_overrides WHERE track_id=t.id AND field='artist'),'$'),t.artist) AS artist
            FROM locations l JOIN tracks t ON t.id=l.track_id WHERE """+where+" ORDER BY l.digest,l.id LIMIT ? OFFSET ?",(limit,offset)).fetchall()
    return {'total':count,'items':[dict(r) for r in rows]}


def check_missing(catalog):
    """Explicit path check; never infer a relocation or delete a catalog row."""
    with catalog.connect() as c:rows=c.execute('SELECT id,path,path_key FROM locations WHERE available=1').fetchall()
    missing=[];errors=0
    for row in rows:
        try:Path(row['path']).stat()
        except (FileNotFoundError,NotADirectoryError):missing.append(row)
        except OSError:errors+=1
    with catalog.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        count=0
        for row in missing:
            # Recheck after waiting for the writer lock.
            try:Path(row['path']).stat()
            except (FileNotFoundError,NotADirectoryError):
                count+=c.execute('UPDATE locations SET available=0 WHERE id=? AND path_key=? AND available=1',(row['id'],row['path_key'])).rowcount
            except OSError:errors+=1
    return {'checked':len(rows),'missing':count,'errors':errors}


def _merge_untouched_duplicate(c, keeper, duplicate):
    """Only merge an uncurated duplicate. Conflicts are left for manual handling."""
    keep,other=keeper['track_id'],duplicate['track_id']
    if keep==other or c.execute('SELECT COUNT(*) FROM locations WHERE track_id=?',(other,)).fetchone()[0]!=1:
        raise ValueError('Posizione duplicata con altri percorsi: fusione non consentita')
    user=c.execute('SELECT rating,favorite,notes FROM user_metadata WHERE track_id=?',(other,)).fetchone()
    if user and (user['rating'] or user['favorite'] or user['notes']):raise ValueError('Il duplicato contiene dati personali: fusioni automatiche non consentite')
    for table in ('playlist_items','metadata_overrides','track_tags','analysis_corrections','cover_art_sources'):
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone() and c.execute('SELECT 1 FROM '+table+' WHERE track_id=?',(other,)).fetchone():
            raise ValueError('Il duplicato contiene dati o associazioni da preservare: fusione annullata')
    if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='episodes'").fetchone():
        if c.execute("SELECT 1 FROM episodes e,json_each(e.chapters) ch WHERE json_extract(ch.value,'$.track_id')=? LIMIT 1",(other,)).fetchone():
            raise ValueError('Il duplicato è associato a un episodio: fusione annullata')
    original=c.execute('SELECT * FROM tracks WHERE id=?',(keep,)).fetchone();incoming=c.execute('SELECT * FROM tracks WHERE id=?',(other,)).fetchone()
    # The original title is deliberately retained (a renamed untagged file may
    # have a different filename-derived title). Check every other field.
    for field in ('artist','album','label','genre','year','duration'):
        a,b=original[field],incoming[field]
        if a not in (None,'') and b not in (None,'') and a!=b:raise ValueError('Metadati diversi: fusione annullata')
        if a in (None,'') and b not in (None,''):c.execute('UPDATE tracks SET '+field+'=? WHERE id=?',(b,keep))
    a=c.execute('SELECT * FROM imported_details WHERE track_id=?',(keep,)).fetchone();b=c.execute('SELECT * FROM imported_details WHERE track_id=?',(other,)).fetchone()
    if b:
        c.execute('INSERT OR IGNORE INTO imported_details(track_id) VALUES(?)',(keep,))
        for field in ('bpm','musical_key','bitrate','sample_rate','format','cover'):
            x,y=a[field] if a else None,b[field]
            if x not in (None,'') and y not in (None,'') and x!=y:raise ValueError('Dati audio o copertine diversi: fusione annullata')
            if x in (None,'') and y not in (None,''):c.execute('UPDATE imported_details SET '+field+'=? WHERE track_id=?',(y,keep))
    # Only the redundant catalog record is deleted. The caller has already
    # verified its physical file, and will update the original location.
    c.execute('DELETE FROM locations WHERE id=?',(duplicate['id'],))
    c.execute('DELETE FROM tracks WHERE id=?',(other,))


def relink(catalog, location_id, destination, merge_duplicate=False):
    if type(location_id) is not int or location_id<=0 or type(merge_duplicate) is not bool:raise ValueError('Posizione non valida')
    path=Path(destination)
    if path.is_symlink() or path.suffix.lower() not in EXTENSIONS:raise ValueError('Seleziona un file audio regolare')
    path=path.resolve(strict=True)
    digest,signature=_sha256_file(path)
    key=_path_key(path)
    with catalog.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        old=c.execute('SELECT * FROM locations WHERE id=?',(location_id,)).fetchone()
        if not old or old['digest']!=digest:raise ValueError('Il file non è identico all’originale (SHA-256 diverso)')
        if key!=old['path_key']:
            try:Path(old['path']).stat()
            except (FileNotFoundError,NotADirectoryError):pass
            except OSError:raise ValueError('Impossibile verificare il percorso originale')
            else:raise ValueError('Il file originale è ancora presente: nessun percorso modificato')
        duplicate=c.execute('SELECT * FROM locations WHERE path_key=? AND id<>?',(key,location_id)).fetchone()
        _assert_file_signature(path,signature)
        if duplicate:
            if not merge_duplicate or duplicate['digest']!=digest:raise ValueError('Destinazione già catalogata: nessun dato modificato. Puoi confermare la fusione se il duplicato è privo di dati personali e conflitti.')
            _merge_untouched_duplicate(c,old,duplicate)
        c.execute('UPDATE locations SET path=?,path_key=?,available=1 WHERE id=?',(str(path),key,location_id))
        c.execute('DELETE FROM scan_signatures WHERE path_key IN (?,?)',(old['path_key'],key))
        c.execute('INSERT INTO scan_signatures VALUES(?,?,?)',(key,digest,json.dumps(signature)))
    return {'track_id':old['track_id'],'path':str(path)}
