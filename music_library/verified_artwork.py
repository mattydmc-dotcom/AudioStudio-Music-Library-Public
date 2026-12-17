"""Download only verified release artwork; never alter the source audio file."""
import re
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from .covers import cache_image
from .coverart_provider import CoverArtProvider
from .discogs_artwork import preview
from .metadata_matching import normalize, split_title, duration_seconds
from .metadata_overrides import effective, web_missing
from .musicbrainz_provider import MusicBrainzProvider
from .web_label_matching import merge_label_aliases


def _labels_agree(label, labels):
    if not label:
        return True
    known = normalize(label)
    return any(len(merge_label_aliases([label, item])) == 1
               for item in labels if isinstance(item, str) and normalize(item)) or known in {
                   normalize(item) for item in labels if isinstance(item, str)}


def _discogs_id(url):
    try:
        p = urlsplit(url or "")
        if p.scheme != "https" or p.netloc not in ("www.discogs.com", "discogs.com"):
            return None
        match = re.fullmatch(r"/release/([1-9][0-9]{0,11})(?:-[^/]+)?/?", p.path)
        return match.group(1) if match else None
    except ValueError:
        return None


def _discogs_match(local, release):
    base, version = split_title(local.get("title"))
    album = normalize(local.get("album"))
    # In the absence of an album, only a release named after the track
    # qualifies. A compilation containing the track is not its original art.
    if not base or normalize(release.get("title")) != (album or base):
        return False
    if local.get("year") and release.get("year") != local["year"]:
        return False
    if not _labels_agree(local.get("label"), release.get("labels") or []):
        return False
    artist = normalize(local.get("artist"))
    if not artist or artist not in {normalize(a) for a in release.get("artists", [])}:
        return False
    duration = local.get("duration")
    if type(duration) not in (int, float) or duration <= 0:
        return False
    matches = []
    for track in release.get("tracks", []):
        if split_title(track.get("title")) != (base, version):
            continue
        if artist not in {normalize(a) for a in track.get("artists", [])}:
            continue
        seconds = duration_seconds(track.get("duration"))
        if seconds and abs(duration-seconds) <= 10:
            matches.append(track)
    return len(matches) == 1


class VerifiedArtwork:
    def __init__(self, catalog, cache_dir, musicbrainz=None, archive=None,
                 discogs=None, discogs_preview=None):
        self.catalog = catalog
        self.cache_dir = Path(cache_dir)
        self.musicbrainz = musicbrainz or MusicBrainzProvider()
        self.archive = archive or CoverArtProvider()
        self.discogs = discogs
        self.discogs_preview = discogs_preview or preview

    def _save(self, track_id, local, data, provider, identifier, url, cancelled):
        if not data or cancelled():
            return {"updated": 0}
        target = cache_image(data, self.cache_dir)
        if not target:
            raise ValueError("Immagine copertina non valida")
        # Check identity and artwork inside the same write transaction. The
        # effective data may contain corrections saved by the AI just now.
        import json
        with self.catalog.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT * FROM tracks WHERE id=?", (track_id,)).fetchone()
            if row is None or cancelled():
                return {"updated": 0}
            for field in ("artist", "title", "album", "year", "label", "duration"):
                override = c.execute("SELECT value FROM metadata_overrides WHERE track_id=? AND field=?",
                                     (track_id, field)).fetchone()
                actual = json.loads(override[0]) if override else row[field]
                if actual != local.get(field):
                    return {"updated": 0}
            c.execute("""CREATE TABLE IF NOT EXISTS cover_art_sources(
                track_id TEXT PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
                provider TEXT NOT NULL, external_id TEXT NOT NULL, source_url TEXT NOT NULL, cover TEXT NOT NULL)""")
            result = c.execute("""INSERT INTO imported_details(track_id,cover) VALUES(?,?)
                ON CONFLICT(track_id) DO UPDATE SET cover=excluded.cover
                WHERE imported_details.cover IS NULL OR imported_details.cover=''""", (track_id, target.name))
            if not result.rowcount:
                return {"updated": 0}
            c.execute("""INSERT INTO cover_art_sources(track_id,provider,external_id,source_url,cover) VALUES(?,?,?,?,?)
                ON CONFLICT(track_id) DO UPDATE SET provider=excluded.provider,external_id=excluded.external_id,
                source_url=excluded.source_url,cover=excluded.cover""", (track_id, provider, identifier, url, target.name))
        return {"updated": 1, "provider": provider, "source_url": url}

    def recover(self, track_id, candidate=None, cancelled=lambda: False):
        if cancelled() or not web_missing(self.catalog, track_id)["missing_cover"]:
            return {"updated": 0}
        local = effective(self.catalog, track_id)
        identifier = _discogs_id((candidate or {}).get("url"))
        # Discogs is optional and used only when a catalog release ID is grounded
        # in the AI search, with a preconfigured user session.
        if identifier and self.discogs:
            try:
                provider = self.discogs()
                release = provider.release(identifier) if provider else None
                if release and _discogs_match(local, release) and not cancelled():
                    images = [image for image in release.get("images", []) if image.get("primary") is True]
                    if len(images) == 1:
                        data = self.discogs_preview(images[0]["url"])
                        if data:
                            return self._save(track_id, local, data, "discogs", identifier,
                                              "https://www.discogs.com/release/"+identifier, cancelled)
            except (OSError, RuntimeError, ValueError):
                # The independent public catalog may still be available.
                pass
        if cancelled():
            return {"updated": 0}
        proposal = self.musicbrainz.proposal(local)
        if not proposal or proposal.get("provider") != "musicbrainz":
            return {"updated": 0}
        base, _ = split_title(local["title"])
        if normalize(proposal.get("release_title")) != (normalize(local.get("album")) or base):
            return {"updated": 0}
        if local.get("year") and local["year"] != proposal.get("release_year"):
            return {"updated": 0}
        if not _labels_agree(local.get("label"), proposal.get("release_labels") or []):
            return {"updated": 0}
        # If the AI identified a MusicBrainz release, the structured lookup must
        # resolve to that same edition. Never use a similar but different release.
        identifier = str(UUID(proposal["external_id"]))
        source = urlsplit((candidate or {}).get("url") or "")
        if source.hostname == "musicbrainz.org" and source.path.startswith("/release/"):
            if source.path.rstrip("/").split("/")[-1] != identifier:
                return {"updated": 0}
        if cancelled():
            return {"updated": 0}
        data = self.archive.front(identifier)
        return self._save(track_id, local, data, "coverartarchive", identifier,
                          "https://coverartarchive.org/release/"+identifier+"/front-500", cancelled)
