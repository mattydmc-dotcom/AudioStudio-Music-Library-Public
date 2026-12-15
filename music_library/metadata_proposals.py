"""Read-only comparison of local metadata and a selected Discogs candidate."""
FIELDS = ("title", "artist", "album", "label", "genre", "year")

def compare(local, release, track):
    def join_names(values):
        return ", ".join(x.strip() for x in values if isinstance(x,str) and x.strip()) if isinstance(values,list) else ""
    year = release.get("year")
    try:
        year = int(year)
        if not 1000 <= year <= 9999:
            year = None
    except (TypeError, ValueError):
        year = None
    proposed = {
        "title": track.get("title"),
        "artist": join_names(track.get("artists") or release.get("artists")),
        "album": release.get("title"),
        "label": join_names(release.get("labels")),
        "genre": join_names(release.get("styles") or release.get("genres")),
        "year": year,
    }
    changes = []
    for field in FIELDS:
        value = proposed[field]
        if field != "year":
            if not isinstance(value,str):
                continue
            value = value.strip()
        if value is None or value == "" or value == local.get(field):
            continue
        changes.append({"field":field,"current":local.get(field),"proposed":value,"selected":False})
    return {"track_id":local["id"],"provider":"discogs",
            "external_id":release["external_id"],"source_url":release["source_url"],
            "changes":changes,"requires_confirmation":True}
