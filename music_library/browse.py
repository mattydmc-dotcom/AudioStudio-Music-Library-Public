"""Read-only grouped catalog navigation."""
from .query import BASE, build_where

GROUPS = {"artist": ("t.artist",), "release": ("t.artist","t.album"), "label": ("t.label",), "genre": ("t.genre",), "year": ("t.year",)}

def browse(catalog, section, search="", limit=100, offset=0, filters=None):
    if section not in GROUPS or type(limit) is not int or not 1<=limit<=500 or type(offset) is not int or offset<0:
        raise ValueError("Parametri non validi")
    columns = GROUPS[section]
    fields = ",".join(columns)
    where, args = build_where(search, filters)
    grouped = BASE+where+" GROUP BY "+fields
    with catalog.connect() as c:
        c.execute("BEGIN")
        total = c.execute("SELECT COUNT(*) FROM (SELECT "+fields+grouped+")",args).fetchone()[0]
        extra = ",COALESCE(MIN(CASE WHEN EXISTS (SELECT 1 FROM imported_details art WHERE art.track_id=t.id AND art.cover IS NOT NULL AND art.cover<>\'\') THEN t.id END),MIN(t.id)) AS representative_id" if section == "release" else ""
        rows = c.execute("SELECT "+fields+",COUNT(*) AS track_count"+extra+grouped+" ORDER BY "+",".join(col+" COLLATE NOCASE" for col in columns)+","+fields+" LIMIT ? OFFSET ?",[*args,limit,offset]).fetchall()
    return {"total":total,"items":[dict(row) for row in rows]}
