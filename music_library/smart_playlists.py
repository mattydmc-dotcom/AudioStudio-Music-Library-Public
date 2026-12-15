import json
from uuid import uuid4
from .query import build_where, query, SORTS
from .playlists import _name

def validate(rules):
    if not isinstance(rules,dict) or set(rules)-{"search","filters","sort","descending"}:
        raise ValueError("Regole non valide")
    search=rules.get("search","")
    filters=rules.get("filters",{})
    sort=rules.get("sort","artist")
    descending=rules.get("descending",False)
    if not isinstance(search,str) or len(search)>1000 or not isinstance(filters,dict) or sort not in SORTS or type(descending) is not bool:
        raise ValueError("Regole non valide")
    for key,value in filters.items():
        values=value if isinstance(value,list) else [value]
        if key in {"artist","album","label","genre","key"} and not all(isinstance(v,str) for v in values):
            raise ValueError("Filtro testuale non valido")
        if key in {"rating","rating_min"} and not all(type(v) is int and 0<=v<=5 for v in values):
            raise ValueError("Valutazione non valida")
        if key=="year" and not all(type(v) is int for v in values):
            raise ValueError("Anno non valido")
        if key in {"favorite","available"} and (type(value) is not int or value not in (0,1)):
            raise ValueError("Flag non valido")
        if key=="rating_min" and type(value) is not int:
            raise ValueError("Valutazione minima non valida")
    build_where(search,filters)
    if "bpm_min" in filters and "bpm_max" in filters and filters["bpm_min"]>filters["bpm_max"]:
        raise ValueError("Intervallo BPM non valido")
    return {"search":search,"filters":filters,"sort":sort,"descending":descending}

def save(catalog,name,rules,identifier=None):
    payload=json.dumps(validate(rules),allow_nan=False,ensure_ascii=False)
    name=_name(name)
    with catalog.connect() as c:
        if identifier is None:
            identifier=uuid4().hex
            c.execute("INSERT INTO smart_playlists VALUES(?,?,?)",(identifier,name,payload))
        elif c.execute("UPDATE smart_playlists SET name=?,rules=? WHERE id=?",(name,payload,identifier)).rowcount!=1:
            raise ValueError("Playlist intelligente non trovata")
    return identifier

def list_playlists(catalog):
    with catalog.connect() as c:
        return [{"id":r["id"],"name":r["name"],"rules":json.loads(r["rules"])} for r in c.execute("SELECT * FROM smart_playlists ORDER BY name COLLATE NOCASE,id")]

def delete(catalog,identifier):
    with catalog.connect() as c:
        if c.execute("DELETE FROM smart_playlists WHERE id=?",(identifier,)).rowcount!=1:
            raise ValueError("Playlist intelligente non trovata")

def items(catalog,identifier,limit=100,offset=0):
    with catalog.connect() as c:
        row=c.execute("SELECT rules FROM smart_playlists WHERE id=?",(identifier,)).fetchone()
        if row is None:
            raise ValueError("Playlist intelligente non trovata")
        rules=validate(json.loads(row[0]))
    return query(catalog,**rules,limit=limit,offset=offset)
