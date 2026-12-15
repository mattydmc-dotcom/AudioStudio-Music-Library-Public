"""Independent user flags, never written into audio files."""
TAGS = frozenset(("revelation", "timeless"))

def set_tag(catalog, track_ids, tag, enabled):
    if tag not in TAGS or type(enabled) is not bool:
        raise ValueError("Tag non valido")
    if not isinstance(track_ids,(list,tuple)) or not track_ids or len(track_ids)>10000 or not all(isinstance(t,str) and t for t in track_ids):
        raise ValueError("Selezione non valida")
    ids = list(dict.fromkeys(track_ids))
    with catalog.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        for track_id in ids:
            if not c.execute("SELECT 1 FROM tracks WHERE id=?", (track_id,)).fetchone():
                raise ValueError("Brano non trovato")
            if enabled:
                c.execute("INSERT OR IGNORE INTO track_tags(track_id,tag) VALUES(?,?)",(track_id,tag))
            else:
                c.execute("DELETE FROM track_tags WHERE track_id=? AND tag=?",(track_id,tag))
    return {"tracks":len(ids),"tag":tag,"enabled":enabled}

def get_tags(catalog, track_id):
    with catalog.connect() as c:
        return [dict(r) for r in c.execute("SELECT tag,assigned_at FROM track_tags WHERE track_id=? ORDER BY tag",(track_id,))]
