"""Export ordered catalog playlists without modifying source audio."""
from pathlib import Path
import os
from .query import BASE, build_where, SORTS
from .smart_playlists import validate
import json

def export(catalog,kind,identifier,destination,relative=False):
    if type(relative) is not bool:
        raise ValueError("Modalità percorso non valida")
    destination=Path(destination)
    if destination.suffix.lower()!=".m3u8":
        raise ValueError("Estensione M3U8 richiesta")
    with catalog.connect() as c:
        c.execute("BEGIN")
        if kind=="manual":
            if not c.execute("SELECT 1 FROM playlists WHERE id=?",(identifier,)).fetchone():
                raise ValueError("Playlist non trovata")
            suffix=" JOIN playlist_items i ON i.track_id=t.id WHERE i.playlist_id=? ORDER BY i.position"
            args=[identifier]
        elif kind in ("revelation","timeless","favorites","smart"):
            if kind=="smart":
                row=c.execute("SELECT rules FROM smart_playlists WHERE id=?",(identifier,)).fetchone()
                if row is None:
                    raise ValueError("Playlist non trovata")
                rules=validate(json.loads(row[0]))
            else:
                rules={"search":"","filters":{kind:True} if kind!="favorites" else {"favorite":1},"sort":kind+"_assigned" if kind!="favorites" else "artist","descending":kind!="favorites"}
            where,args=build_where(rules["search"],rules["filters"])
            suffix=where+" ORDER BY "+SORTS[rules["sort"]]+(" DESC" if rules["descending"] else " ASC")+",t.id"
        else:
            raise ValueError("Tipo playlist non valido")
        rows=c.execute("SELECT t.title,t.artist,t.duration,(SELECT l.path FROM locations l WHERE l.track_id=t.id AND l.available=1 ORDER BY l.id LIMIT 1) AS path"+BASE+suffix,args).fetchall()
    lines=["#EXTM3U"]
    skipped=0
    for row in rows:
        path=row["path"]
        if not path or not Path(path).is_file() or any(ch in path for ch in "\r\n"):
            skipped+=1
            continue
        path=str(Path(path).absolute())
        if relative:
            try:
                path=os.path.relpath(path,destination.absolute().parent)
            except ValueError:
                pass
        if path.startswith("#"):
            path="./"+path
        label=(row["artist"]+" - "+row["title"]).replace("\r"," ").replace("\n"," ")
        lines.extend(["#EXTINF:"+str(int(row["duration"]) if row["duration"] is not None else -1)+","+label,path])
    with destination.open("x",encoding="utf-8",newline="\n") as out:
        out.write("\n".join(lines)+"\n")
    return {"exported":(len(lines)-1)//2,"skipped":skipped}
