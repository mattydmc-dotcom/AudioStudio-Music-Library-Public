"""Virtual playlists derived from independent track flags."""
from .query import query

PLAYLISTS = {"revelation":"Revelation","timeless":"Timeless"}

def list_playlists(catalog):
    with catalog.connect() as c:
        counts = dict(c.execute("SELECT tag,COUNT(*) FROM track_tags GROUP BY tag"))
    return [{"id":key,"name":name,"count":counts.get(key,0),"dynamic":True}
            for key,name in PLAYLISTS.items()]

def playlist_tracks(catalog, playlist_id, search="", filters=None, sort=None,
                    descending=True, limit=100, offset=0):
    if playlist_id not in PLAYLISTS:
        raise ValueError("Playlist automatica non valida")
    active = dict(filters or {})
    if playlist_id in active and active[playlist_id] is False:
        return {"total":0,"items":[]}
    active[playlist_id] = True
    return query(catalog,search,active,sort or playlist_id+"_assigned",descending,limit,offset)
