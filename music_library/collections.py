from uuid import uuid4

def _name(name):
    if not isinstance(name,str) or not name.strip() or len(name.strip())>200:
        raise ValueError("Nome raccolta non valido")
    return name.strip()

def create(catalog,name):
    identifier=uuid4().hex
    with catalog.connect() as c:
        c.execute("INSERT INTO collections(id,name) VALUES(?,?)",(identifier,_name(name)))
    return identifier

def rename(catalog,identifier,name):
    with catalog.connect() as c:
        if c.execute("UPDATE collections SET name=? WHERE id=?",(_name(name),identifier)).rowcount!=1:
            raise ValueError("Raccolta non trovata")

def delete(catalog,identifier):
    with catalog.connect() as c:
        if c.execute("DELETE FROM collections WHERE id=?",(identifier,)).rowcount!=1:
            raise ValueError("Raccolta non trovata")

def list_collections(catalog):
    with catalog.connect() as c:
        return [dict(r) for r in c.execute("SELECT c.id,c.name,COUNT(p.playlist_id) AS count FROM collections c LEFT JOIN collection_playlists p ON p.collection_id=c.id GROUP BY c.id ORDER BY c.name COLLATE NOCASE,c.id")]

def assign(catalog,identifier,playlist_id,enabled=True):
    if type(enabled) is not bool:
        raise ValueError("Stato non valido")
    with catalog.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        if not c.execute("SELECT 1 FROM collections WHERE id=?",(identifier,)).fetchone() or not c.execute("SELECT 1 FROM playlists WHERE id=?",(playlist_id,)).fetchone():
            raise ValueError("Raccolta o playlist non trovata")
        if enabled:
            c.execute("INSERT OR IGNORE INTO collection_playlists VALUES(?,?)",(identifier,playlist_id))
        else:
            c.execute("DELETE FROM collection_playlists WHERE collection_id=? AND playlist_id=?",(identifier,playlist_id))

def items(catalog,identifier):
    with catalog.connect() as c:
        return [dict(r) for r in c.execute("SELECT p.id,p.name,(SELECT COUNT(*) FROM playlist_items i WHERE i.playlist_id=p.id) AS count FROM playlists p JOIN collection_playlists cp ON cp.playlist_id=p.id WHERE cp.collection_id=? ORDER BY p.name COLLATE NOCASE,p.id",(identifier,))]
