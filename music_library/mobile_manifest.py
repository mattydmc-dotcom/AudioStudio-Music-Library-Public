"""Transport-independent, read-only snapshot for future mobile integration."""
from .query import BASE, SORTS, build_where
from .smart_playlists import validate
import json

MANIFEST_VERSION = 1

def snapshot(catalog):
    with catalog.connect() as c:
        c.execute("BEGIN")
        tracks=[dict(r) for r in c.execute(
            "SELECT t.*, "+SORTS["bpm"]+" AS bpm,"+SORTS["key"]+" AS camelot,"
            "COALESCE(u.rating,0) AS rating,COALESCE(u.favorite,0) AS favorite,"
            "EXISTS(SELECT 1 FROM locations l WHERE l.track_id=t.id AND l.available=1) AS available"
            +BASE+" ORDER BY t.id")]
        tags={}
        for r in c.execute("SELECT track_id,tag FROM track_tags ORDER BY tag"):
            tags.setdefault(r["track_id"],[]).append(r["tag"])
        for track in tracks:
            track["tags"]=tags.get(track["id"],[])
        playlists=[]
        for r in c.execute("SELECT id,name FROM playlists ORDER BY id"):
            playlists.append({"id":r["id"],"name":r["name"],"kind":"manual","track_ids":[x[0] for x in c.execute("SELECT track_id FROM playlist_items WHERE playlist_id=? ORDER BY position",(r["id"],))]})
        for tag in ("revelation","timeless"):
            playlists.append({"id":tag,"name":tag.title(),"kind":"automatic","track_ids":[x[0] for x in c.execute("SELECT track_id FROM track_tags WHERE tag=? ORDER BY assigned_at DESC,track_id",(tag,))]})
        playlists.append({"id":"favorites","name":"Preferiti","kind":"automatic","track_ids":[x[0] for x in c.execute("SELECT t.id"+BASE+" WHERE u.favorite=1 ORDER BY t.artist COLLATE NOCASE,t.id")]})
        for r in c.execute("SELECT id,name,rules FROM smart_playlists ORDER BY id"):
            rules=validate(json.loads(r["rules"]))
            where,args=build_where(rules["search"],rules["filters"])
            order=SORTS[rules["sort"]]+(" DESC" if rules["descending"] else " ASC")+",t.id"
            ids=[x[0] for x in c.execute("SELECT t.id"+BASE+where+" ORDER BY "+order,args)]
            playlists.append({"id":r["id"],"name":r["name"],"kind":"smart","track_ids":ids})
        collections=[{"id":r["id"],"name":r["name"],"playlist_ids":[x[0] for x in c.execute("SELECT playlist_id FROM collection_playlists WHERE collection_id=? ORDER BY playlist_id",(r["id"],))]} for r in c.execute("SELECT id,name FROM collections ORDER BY id")]
    return {"version":MANIFEST_VERSION,"tracks":tracks,"playlists":playlists,"collections":collections}
