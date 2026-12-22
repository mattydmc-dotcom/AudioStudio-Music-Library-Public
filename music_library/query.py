"""Read-only catalog queries for the approved library views."""
import math
from music_analysis import ANALYSIS_VERSION
SORTS = {"title":"t.title COLLATE NOCASE","artist":"t.artist COLLATE NOCASE","album":"t.album COLLATE NOCASE","label":"t.label COLLATE NOCASE","genre":"t.genre COLLATE NOCASE","year":"t.year","bpm":"COALESCE(m.bpm,d.bpm,json_extract(a.payload,'$.bpm'))","key":"COALESCE(m.camelot,NULLIF(d.musical_key,''),NULLIF(NULLIF(json_extract(a.payload,'$.camelot'),'—'),''))","rating":"u.rating","duration":"t.duration"}
FILTERS = {"artist":"t.artist","album":"t.album","label":"t.label","genre":"t.genre","year":"t.year","key":"COALESCE(m.camelot,NULLIF(d.musical_key,''),NULLIF(NULLIF(json_extract(a.payload,'$.camelot'),'—'),''))","rating":"u.rating","favorite":"u.favorite"}
BASE = " FROM (SELECT raw.id,COALESCE(json_extract((SELECT o.value FROM metadata_overrides o WHERE o.track_id=raw.id AND o.field='title'),'$'),raw.title) AS title,COALESCE(json_extract((SELECT o.value FROM metadata_overrides o WHERE o.track_id=raw.id AND o.field='artist'),'$'),raw.artist) AS artist,COALESCE(json_extract((SELECT o.value FROM metadata_overrides o WHERE o.track_id=raw.id AND o.field='album'),'$'),raw.album) AS album,COALESCE(json_extract((SELECT o.value FROM metadata_overrides o WHERE o.track_id=raw.id AND o.field='label'),'$'),raw.label) AS label,COALESCE(json_extract((SELECT o.value FROM metadata_overrides o WHERE o.track_id=raw.id AND o.field='genre'),'$'),raw.genre) AS genre,COALESCE(json_extract((SELECT o.value FROM metadata_overrides o WHERE o.track_id=raw.id AND o.field='year'),'$'),raw.year) AS year,raw.duration FROM tracks raw) t LEFT JOIN imported_details d ON d.track_id=t.id LEFT JOIN user_metadata u ON u.track_id=t.id LEFT JOIN analysis_corrections m ON m.track_id=t.id LEFT JOIN analysis_cache a ON a.digest=(SELECT l.digest FROM locations l WHERE l.track_id=t.id ORDER BY l.available DESC,l.id LIMIT 1) AND a.version=(SELECT MAX(ac.version) FROM analysis_cache ac WHERE ac.digest=a.digest AND ac.version<="+str(int(ANALYSIS_VERSION))+")"

SORTS.update({tag+"_assigned": "(SELECT tt.assigned_at FROM track_tags tt WHERE tt.track_id=t.id AND tt.tag='"+tag+"')" for tag in ("revelation","timeless")})

def build_where(search='', filters=None):
    conditions, args = [], []
    for word in search.split():
        pattern = "%" + word.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
        columns = ("t.title","t.artist","t.album","t.label","t.genre")
        conditions.append("(" + " OR ".join(col+" LIKE ? ESCAPE '!'" for col in columns) + ")")
        args.extend([pattern]*len(columns))
    for key,value in (filters or {}).items():
        if key in FILTERS:
            if isinstance(value, (list, tuple)):
                if not value or len(value)>100:
                    raise ValueError("Selezione filtro non valida")
                conditions.append(FILTERS[key]+" IN ("+",".join("?" for _ in value)+")")
                args.extend(value)
                continue
            conditions.append(FILTERS[key]+" = ?")
        elif key in ("bpm_min", "bpm_max", "bpm_before"):
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value <= 0:
                raise ValueError("BPM non valido")
            op = {"bpm_min": ">=", "bpm_max": "<=", "bpm_before": "<"}[key]
            conditions.append(SORTS["bpm"] + " " + op + " ?")
        elif key in ("revelation","timeless"):
            if type(value) is not bool:
                raise ValueError("Flag non valido")
            conditions.append(("EXISTS" if value else "NOT EXISTS")+" (SELECT 1 FROM track_tags tt WHERE tt.track_id=t.id AND tt.tag=?)")
            args.append(key)
            continue
        elif key == "available":
            if value not in (0,1):
                raise ValueError("Disponibilità non valida")
            conditions.append("EXISTS (SELECT 1 FROM locations l WHERE l.track_id=t.id AND l.available=1) = ?")
        elif key == "rating_min":
            conditions.append("u.rating >= ?")
        else:
            raise ValueError("Filtro non supportato")
        args.append(value)
    where = " WHERE "+" AND ".join(conditions) if conditions else ""
    return where, args


def count_base(filters=None):
    """Keep only joins needed by validated filter predicates."""
    keys = set(filters or {})
    core = BASE.split(" LEFT JOIN imported_details", 1)[0]
    if keys & {"key", "bpm_min", "bpm_max", "bpm_before"}:
        return BASE
    if keys & {"rating", "rating_min", "favorite"}:
        return core + " LEFT JOIN user_metadata u ON u.track_id=t.id"
    return core


def query(catalog, search="", filters=None, sort="artist", descending=False, limit=100, offset=0):
    if sort not in SORTS or not isinstance(limit,int) or not 1<=limit<=500 or not isinstance(offset,int) or offset<0:
        raise ValueError("Parametri di ricerca non validi")
    where, args = build_where(search, filters)
    order = SORTS[sort]+(" DESC" if descending else " ASC")+", t.id ASC"
    with catalog.connect() as c:
        c.execute("BEGIN")
        total = c.execute("SELECT COUNT(*)"+count_base(filters)+where,args).fetchone()[0]
        # Page IDs first; hydrate only the bounded result set.
        page_ids = c.execute("SELECT t.id"+BASE+where+" ORDER BY "+order+" LIMIT ? OFFSET ?",[*args,limit,offset]).fetchall()
        ids = [row[0] for row in page_ids]
        rows = []
        if ids:
            hydrated = c.execute("SELECT t.*,COALESCE(m.bpm,d.bpm,json_extract(a.payload,'$.bpm')) AS bpm,COALESCE(m.camelot,NULLIF(d.musical_key,''),NULLIF(NULLIF(json_extract(a.payload,'$.camelot'),'—'),'')) AS musical_key,d.cover,u.rating,u.favorite,EXISTS(SELECT 1 FROM track_tags tt WHERE tt.track_id=t.id AND tt.tag='revelation') AS revelation,EXISTS(SELECT 1 FROM track_tags tt WHERE tt.track_id=t.id AND tt.tag='timeless') AS timeless,EXISTS(SELECT 1 FROM locations l WHERE l.track_id=t.id AND l.available=1) AS available"+BASE+" WHERE t.id IN ("+",".join("?" for _ in ids)+")",ids).fetchall()
            by_id = {row["id"]:row for row in hydrated}
            rows = [by_id[track_id] for track_id in ids]
    return {"total":total,"items":[dict(row) for row in rows]}


def artist_page(catalog, after=None, limit=100):
    """Fast sequential traversal of the unfiltered artist/title catalog."""
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError("Dimensione pagina non valida")
    if after is not None and (not isinstance(after,(tuple,list)) or len(after)!=3 or not all(isinstance(v,str) for v in after)):
        raise ValueError("Cursore non valido")
    where = "" if after is None else " WHERE (t.artist COLLATE NOCASE,t.title COLLATE NOCASE,t.id) > (?,?,?)"
    args = [] if after is None else list(after)
    with catalog.connect() as c:
        rows = c.execute("SELECT t.*,COALESCE(m.bpm,d.bpm,json_extract(a.payload,'$.bpm')) AS bpm,COALESCE(m.camelot,NULLIF(d.musical_key,''),NULLIF(NULLIF(json_extract(a.payload,'$.camelot'),'—'),'')) AS musical_key,d.cover,u.rating,u.favorite,EXISTS(SELECT 1 FROM track_tags tt WHERE tt.track_id=t.id AND tt.tag='revelation') AS revelation,EXISTS(SELECT 1 FROM track_tags tt WHERE tt.track_id=t.id AND tt.tag='timeless') AS timeless,EXISTS(SELECT 1 FROM locations l WHERE l.track_id=t.id AND l.available=1) AS available"+BASE+where+" ORDER BY t.artist COLLATE NOCASE,t.title COLLATE NOCASE,t.id LIMIT ?",[*args,limit+1]).fetchall()
    items = [dict(row) for row in rows[:limit]]
    cursor = None
    if len(rows)>limit:
        last = items[-1]
        cursor = [last["artist"],last["title"],last["id"]]
    return {"items":items,"next_cursor":cursor}
