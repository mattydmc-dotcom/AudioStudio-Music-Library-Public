"""Explicitly confirmed metadata, separate from extracted tags."""
import json
from uuid import UUID
from hashlib import sha256
from .metadata_proposals import FIELDS

def apply(catalog, proposal, fields):
    provider = proposal.get("provider")
    identifier = str(proposal["external_id"])
    if provider == "discogs":
        if not identifier.isascii() or not identifier.isdecimal() or len(identifier)>12:
            raise ValueError("Release non valida")
        source_url = "https://www.discogs.com/release/"+identifier
    elif provider == "musicbrainz":
        identifier = str(UUID(identifier))
        source_url = "https://musicbrainz.org/release/"+identifier
    elif provider == "itunes":
        from .itunes_provider import track_link
        if not identifier.isascii() or not identifier.isdecimal() or len(identifier)>20 or int(identifier)<=0:
            raise ValueError("Identificativo iTunes non valido")
        source_url=track_link(proposal.get("source_url"),identifier)
    elif provider == "web":
        from .web_search_provider import source_url as validate_url
        source_url = validate_url(proposal.get("source_url"))
        identifier = sha256(source_url.encode("utf-8")).hexdigest()
    else:
        raise ValueError("Fonte non supportata")
    chosen = set(fields)
    changes = {x["field"]: x for x in proposal["changes"]}
    if not chosen <= set(FIELDS) or not chosen <= changes.keys():
        raise ValueError("Campi non validi")
    with catalog.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("""CREATE TABLE IF NOT EXISTS metadata_overrides(
            track_id TEXT NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
            field TEXT NOT NULL, value TEXT NOT NULL, provider TEXT NOT NULL,
            external_id TEXT NOT NULL, source_url TEXT NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(track_id,field))""")
        row = c.execute("SELECT * FROM tracks WHERE id=?", (proposal["track_id"],)).fetchone()
        if row is None:
            raise ValueError("Brano non presente")
        identity=proposal.get("identity",{})
        if not isinstance(identity,dict) or not set(identity)<={"artist","title","album","duration","year","label"}:
            raise ValueError("Identità del brano non valida")
        for field,expected in identity.items():
            previous=c.execute("SELECT value FROM metadata_overrides WHERE track_id=? AND field=?",(proposal["track_id"],field)).fetchone()
            current=json.loads(previous[0]) if previous else row[field]
            if current!=expected:
                raise ValueError("Identità del brano cambiata durante la ricerca")
        for field in sorted(chosen):
            change = changes[field]
            previous = c.execute("SELECT value FROM metadata_overrides WHERE track_id=? AND field=?", (proposal["track_id"],field)).fetchone()
            current = json.loads(previous[0]) if previous else row[field]
            if current != change["current"]:
                raise ValueError("Metadati cambiati: ripetere il confronto")
            if provider == "web" and (field not in WEB_FIELDS or not is_missing(current)):
                raise ValueError("La ricerca web può completare solo dati mancanti")
            if provider == "itunes" and (field not in {"album","year"} or not is_missing(current)):
                raise ValueError("iTunes può completare solo release e anno mancanti")
            if proposal.get("identity") and not is_missing(current):
                raise ValueError("Il completamento automatico non sostituisce dati esistenti")
            value = change["proposed"]
            if field == "year":
                if type(value) is not int or not 1000 <= value <= 9999:
                    raise ValueError("Anno non valido")
            elif not isinstance(value,str) or not value.strip() or len(value)>4096:
                raise ValueError("Valore non valido")
            field_url, field_identifier = source_url, identifier
            if provider == "web" and "source_url" in change:
                field_url = validate_url(change["source_url"])
                field_identifier = sha256(field_url.encode("utf-8")).hexdigest()
            c.execute("""INSERT INTO metadata_overrides(track_id,field,value,provider,external_id,source_url)
                VALUES(?,?,?,?,?,?) ON CONFLICT(track_id,field) DO UPDATE SET
                value=excluded.value,provider=excluded.provider,external_id=excluded.external_id,
                source_url=excluded.source_url,updated_at=CURRENT_TIMESTAMP""",
                (proposal["track_id"],field,json.dumps(value,ensure_ascii=False),provider,field_identifier,field_url))
    return {"updated":len(chosen)}


def effective(catalog, track_id):
    with catalog.connect() as c:
        row = c.execute("SELECT * FROM tracks WHERE id=?", (track_id,)).fetchone()
        if row is None:
            raise ValueError("Brano non presente")
        result = dict(row)
        exists = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='metadata_overrides'").fetchone()
        if exists:
            for item in c.execute("SELECT field,value FROM metadata_overrides WHERE track_id=?", (track_id,)):
                if item["field"] in FIELDS:
                    result[item["field"]] = json.loads(item["value"])
        return result

def reset(catalog, track_id, fields):
    chosen = set(fields)
    if not chosen <= set(FIELDS):
        raise ValueError("Campi non validi")
    with catalog.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        if not c.execute("SELECT 1 FROM tracks WHERE id=?", (track_id,)).fetchone():
            raise ValueError("Brano non presente")
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='metadata_overrides'").fetchone():
            return {"reset":0}
        count = 0
        for field in chosen:
            count += c.execute("DELETE FROM metadata_overrides WHERE track_id=? AND field=? AND provider<>'manual'", (track_id,field)).rowcount
        return {"reset":count}

WEB_FIELDS = ("album", "label", "genre", "year")

def is_missing(value):
    return value is None or value == "" or (isinstance(value,str) and not value.strip())

def web_missing(catalog, track_id):
    row=effective(catalog,track_id)
    with catalog.connect() as c:
        cover=c.execute("SELECT cover FROM imported_details WHERE track_id=?",(track_id,)).fetchone()
    return {"artist":row["artist"], "title":row["title"], "missing_cover":not (cover and cover[0]),
            "missing":[field for field in WEB_FIELDS if is_missing(row.get(field))]}

def apply_web_missing(catalog, track_id, changes, url):
    """Explicit human confirmation; preserve every existing value and the original file."""
    if not isinstance(changes,dict) or not changes or not set(changes)<=set(WEB_FIELDS):
        raise ValueError("Seleziona dati mancanti validi")
    row=effective(catalog,track_id)
    proposal={"provider":"web", "external_id":"web", "source_url":url, "track_id":track_id, "changes":[]}
    for field,value in changes.items():
        if not is_missing(row.get(field)):
            raise ValueError("Il campo "+field+" è già presente")
        if field=="year":
            if not isinstance(value,str) or not value.isascii() or not value.isdecimal() or len(value)!=4:
                raise ValueError("Anno non valido")
            value=int(value)
        elif not isinstance(value,str):
            raise ValueError("Valore non valido")
        else:
            value=value.strip()
        proposal["changes"].append({"field":field,"current":row.get(field),"proposed":value})
    return apply(catalog,proposal,list(changes))

