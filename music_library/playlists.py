"""Manual playlists preserve stable track IDs, including offline tracks."""
from uuid import uuid4

def _name(name):
    if not isinstance(name,str) or not name.strip() or len(name.strip())>200:
        raise ValueError("Nome playlist non valido")
    name=name.strip()
    if name.casefold() in {"preferiti","revelation","timeless"}:
        raise ValueError("Nome riservato")
    return name

def create(catalog,name):
    playlist_id=uuid4().hex
    with catalog.connect() as c:
        c.execute("INSERT INTO playlists(id,name) VALUES(?,?)",(playlist_id,_name(name)))
    return playlist_id

def rename(catalog,playlist_id,name):
    with catalog.connect() as c:
        if c.execute("UPDATE playlists SET name=? WHERE id=?",(_name(name),playlist_id)).rowcount!=1:
            raise ValueError("Playlist non trovata")

def delete(catalog,playlist_id):
    with catalog.connect() as c:
        if c.execute("DELETE FROM playlists WHERE id=?",(playlist_id,)).rowcount!=1:
            raise ValueError("Playlist non trovata")

def list_playlists(catalog):
    with catalog.connect() as c:
        return [dict(r) for r in c.execute("SELECT p.id,p.name,COUNT(i.position) AS count FROM playlists p LEFT JOIN playlist_items i ON i.playlist_id=p.id GROUP BY p.id ORDER BY p.name COLLATE NOCASE,p.id")]

def _items(c,playlist_id):
    if not c.execute("SELECT 1 FROM playlists WHERE id=?",(playlist_id,)).fetchone():
        raise ValueError("Playlist non trovata")
    return [r[0] for r in c.execute("SELECT track_id FROM playlist_items WHERE playlist_id=? ORDER BY position",(playlist_id,))]

def _replace(c,playlist_id,ids):
    c.execute("DELETE FROM playlist_items WHERE playlist_id=?",(playlist_id,))
    c.executemany("INSERT INTO playlist_items(playlist_id,position,track_id) VALUES(?,?,?)",((playlist_id,i,t) for i,t in enumerate(ids)))

def add(catalog,playlist_id,track_ids):
    if not isinstance(track_ids,(list,tuple)) or not track_ids or not all(isinstance(t,str) and t for t in track_ids):
        raise ValueError("Selezione non valida")
    with catalog.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute(
            "SELECT COUNT(i.position), COALESCE(MAX(i.position), -1) + 1 "
            "FROM playlists p LEFT JOIN playlist_items i ON i.playlist_id=p.id "
            "WHERE p.id=? GROUP BY p.id",
            (playlist_id,),
        ).fetchone()
        if row is None:
            raise ValueError("Playlist non trovata")
        count, next_position = row
        c.executemany(
            "INSERT INTO playlist_items(playlist_id,position,track_id) VALUES(?,?,?)",
            ((playlist_id, position, track_id) for position, track_id in enumerate(track_ids, next_position)),
        )
        return count + len(track_ids)

def items(catalog,playlist_id):
    with catalog.connect() as c:
        return _items(c,playlist_id)

def reorder(catalog,playlist_id,positions,expected):
    with catalog.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        ids=_items(c,playlist_id)
        if ids!=expected:
            raise ValueError("Playlist modificata: aggiornare la vista")
        if not isinstance(positions,list) or any(type(p) is not int for p in positions) or sorted(positions)!=list(range(len(ids))):
            raise ValueError("Ordine non valido")
        _replace(c,playlist_id,[ids[p] for p in positions])

def remove(catalog,playlist_id,positions,expected):
    with catalog.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        ids=_items(c,playlist_id)
        if ids!=expected:
            raise ValueError("Playlist modificata: aggiornare la vista")
        if not isinstance(positions,list) or any(type(p) is not int or not 0<=p<len(ids) for p in positions):
            raise ValueError("Posizioni non valide")
        removed=set(positions)
        _replace(c,playlist_id,[t for i,t in enumerate(ids) if i not in removed])

def details(catalog,playlist_id):
    from .query import BASE
    with catalog.connect() as c:
        c.execute("BEGIN")
        _items(c,playlist_id)
        return [dict(row) for row in c.execute(
            "SELECT t.*,i.position,COALESCE(m.bpm,json_extract(a.payload,'$.bpm'),d.bpm) AS bpm,"
            "COALESCE(m.camelot,json_extract(a.payload,'$.camelot'),d.musical_key) AS musical_key,"
            "EXISTS(SELECT 1 FROM locations l WHERE l.track_id=t.id AND l.available=1) AS available"
            +BASE+" JOIN playlist_items i ON i.track_id=t.id WHERE i.playlist_id=? ORDER BY i.position",
            (playlist_id,))]
