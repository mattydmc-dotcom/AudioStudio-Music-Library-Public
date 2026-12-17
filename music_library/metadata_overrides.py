"""Explicitly confirmed metadata, separate from extracted tags."""
import json
from uuid import UUID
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
        for field in sorted(chosen):
            change = changes[field]
            previous = c.execute("SELECT value FROM metadata_overrides WHERE track_id=? AND field=?", (proposal["track_id"],field)).fetchone()
            current = json.loads(previous[0]) if previous else row[field]
            if current != change["current"]:
                raise ValueError("Metadati cambiati: ripetere il confronto")
            value = change["proposed"]
            if field == "year":
                if type(value) is not int or not 1000 <= value <= 9999:
                    raise ValueError("Anno non valido")
            elif not isinstance(value,str) or not value.strip() or len(value)>4096:
                raise ValueError("Valore non valido")
            c.execute("""INSERT INTO metadata_overrides(track_id,field,value,provider,external_id,source_url)
                VALUES(?,?,?,?,?,?) ON CONFLICT(track_id,field) DO UPDATE SET
                value=excluded.value,provider=excluded.provider,external_id=excluded.external_id,
                source_url=excluded.source_url,updated_at=CURRENT_TIMESTAMP""",
                (proposal["track_id"],field,json.dumps(value,ensure_ascii=False),provider,identifier,source_url))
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
            count += c.execute("DELETE FROM metadata_overrides WHERE track_id=? AND field=?", (track_id,field)).rowcount
        return {"reset":count}
