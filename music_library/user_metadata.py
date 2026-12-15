"""User-owned catalog metadata, independent of audio tags."""
_UNSET = object()

def update(catalog, track_ids, *, favorite=_UNSET, rating=_UNSET, notes=_UNSET):
    if not isinstance(track_ids,(list,tuple)) or not track_ids or len(track_ids)>10000 or not all(isinstance(t,str) and t for t in track_ids):
        raise ValueError("Selezione non valida")
    if favorite is not _UNSET and type(favorite) is not bool:
        raise ValueError("Preferito non valido")
    if rating is not _UNSET and (type(rating) is not int or not 0<=rating<=5):
        raise ValueError("Valutazione non valida")
    if notes is not _UNSET and (not isinstance(notes,str) or len(notes)>65536):
        raise ValueError("Note non valide")
    fields = {k:v for k,v in (("favorite",favorite),("rating",rating),("notes",notes)) if v is not _UNSET}
    if not fields:
        raise ValueError("Nessuna modifica")
    ids = list(dict.fromkeys(track_ids))
    with catalog.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        for track_id in ids:
            if not c.execute("SELECT 1 FROM tracks WHERE id=?",(track_id,)).fetchone():
                raise ValueError("Brano non trovato")
            c.execute("INSERT OR IGNORE INTO user_metadata(track_id) VALUES(?)",(track_id,))
            c.execute("UPDATE user_metadata SET "+",".join(k+"=?" for k in fields)+" WHERE track_id=?",(*fields.values(),track_id))
    return {"updated":len(ids),**fields}
