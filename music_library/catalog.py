"""Isolated Music Library catalog foundation; no audio file writes."""
import hashlib
import ntpath
import os
import sqlite3
import stat
from pathlib import Path
from contextlib import contextmanager
from uuid import uuid4

VERSION = 9
_WINDOWS = os.name == "nt"

def _path_key(path):
    """Match ordinary Windows path spellings; keep the original path for display."""
    value = str(path)
    windows = value.replace("/", "\\")
    drive, tail = ntpath.splitdrive(windows)
    if windows.startswith(("\\\\?\\", "\\\\.\\")):
        return "device:" + value
    if os.name == "nt" or (drive and (tail.startswith("\\") or drive.startswith("\\\\"))):
        return "win:" + ntpath.normcase(ntpath.normpath(windows))
    return "posix:" + value


def _file_signature(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _sha256_file(path):
    try:
        # Windows stat(path) and fstat(handle) can describe the same file with
        # different device/inode/timestamp representations. Never compare the
        # two representations as though they were interchangeable.
        path_info = path.stat()
        if not stat.S_ISREG(path_info.st_mode):
            raise ValueError("La destinazione non è un file regolare")
        path_signature = _file_signature(path_info)
        with path.open("rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise ValueError("La destinazione non è un file regolare")
            handle_signature = _file_signature(before)
            _assert_file_signature(path, path_signature)
            if before.st_size != path_info.st_size or (not _WINDOWS and handle_signature != path_signature):
                raise ValueError("Il file è cambiato durante il controllo SHA-256")
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
            if handle_signature != _file_signature(os.fstat(stream.fileno())):
                raise ValueError("Il file è cambiato durante il controllo SHA-256")
            if _WINDOWS:
                # Compare two handle-based snapshots to verify path identity
                # without mixing the Windows stat and fstat representations.
                with path.open("rb") as current:
                    if handle_signature != _file_signature(os.fstat(current.fileno())):
                        raise ValueError("Il file è cambiato durante il controllo SHA-256")
            _assert_file_signature(path, path_signature)
        _assert_file_signature(path, path_signature)
    except OSError as exc:
        raise ValueError("Impossibile leggere il file di destinazione") from exc
    # The importer caches path.stat signatures, not handle-based signatures.
    return digest.hexdigest(), path_signature


def _assert_file_signature(path, signature):
    try:
        current = _file_signature(path.stat())
    except OSError as exc:
        raise ValueError("Il file di destinazione non è più disponibile") from exc
    if current != signature:
        raise ValueError("Il file è cambiato durante il controllo SHA-256")


SCHEMA = (
    "CREATE TABLE tracks(id TEXT PRIMARY KEY, title TEXT NOT NULL, artist TEXT NOT NULL DEFAULT '', album TEXT NOT NULL DEFAULT '', label TEXT NOT NULL DEFAULT '', genre TEXT NOT NULL DEFAULT '', year INTEGER, duration REAL CHECK(duration >= 0))",
    "CREATE TABLE locations(id INTEGER PRIMARY KEY, track_id TEXT NOT NULL REFERENCES tracks(id) ON DELETE CASCADE, path TEXT NOT NULL UNIQUE, path_key TEXT NOT NULL, digest TEXT, available INTEGER NOT NULL DEFAULT 1 CHECK(available IN (0,1)))",
    "CREATE TABLE user_metadata(track_id TEXT PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE, rating INTEGER NOT NULL DEFAULT 0 CHECK(rating BETWEEN 0 AND 5), favorite INTEGER NOT NULL DEFAULT 0 CHECK(favorite IN (0,1)), notes TEXT NOT NULL DEFAULT '')",
    "CREATE TABLE playlists(id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE)",
    "CREATE TABLE playlist_items(playlist_id TEXT NOT NULL REFERENCES playlists(id) ON DELETE CASCADE, position INTEGER NOT NULL CHECK(position >= 0), track_id TEXT NOT NULL REFERENCES tracks(id) ON DELETE RESTRICT, PRIMARY KEY(playlist_id,position))",
    "CREATE INDEX tracks_artist_title ON tracks(artist COLLATE NOCASE,title COLLATE NOCASE,id)",
    "CREATE INDEX locations_digest ON locations(digest)",
    "CREATE UNIQUE INDEX locations_path_key ON locations(path_key)",
    "CREATE INDEX locations_track ON locations(track_id)",
    "CREATE INDEX playlist_items_track ON playlist_items(track_id)"
)

class Catalog:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            version = c.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone():
                    raise ValueError("Database non riconosciuto: migrazione esplicita necessaria")
                for statement in SCHEMA:
                    c.execute(statement)
                self._migrate_v2(c)
            elif version == 1:
                self._migrate_v1(c)
                self._migrate_v2(c)
            elif version == 2:
                self._migrate_v2(c)
            elif version not in (3, 4, 5, 6, 7, 8, VERSION):
                raise ValueError("Versione catalogo non supportata")
            if version < 4:
                c.execute("CREATE TABLE IF NOT EXISTS analysis_cache(digest TEXT NOT NULL, version INTEGER NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(digest,version))")
                c.execute("CREATE TABLE IF NOT EXISTS analysis_corrections(track_id TEXT PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,bpm REAL,camelot TEXT)")
                c.execute("PRAGMA user_version=4")
            if version < 5:
                c.execute("""CREATE TABLE IF NOT EXISTS metadata_overrides(
                    track_id TEXT NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
                    field TEXT NOT NULL, value TEXT NOT NULL, provider TEXT NOT NULL,
                    external_id TEXT NOT NULL, source_url TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(track_id,field))""")
                c.execute("PRAGMA user_version=5")
            if version < 6:
                c.execute("CREATE TABLE track_tags(track_id TEXT NOT NULL REFERENCES tracks(id) ON DELETE CASCADE, tag TEXT NOT NULL, assigned_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(track_id,tag))")
                c.execute("CREATE INDEX track_tags_lookup ON track_tags(tag,assigned_at,track_id)")
                c.execute("PRAGMA user_version=6")
            if version < 7:
                c.execute("CREATE TABLE collections(id TEXT PRIMARY KEY,name TEXT NOT NULL UNIQUE COLLATE NOCASE)")
                c.execute("CREATE TABLE collection_playlists(collection_id TEXT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,playlist_id TEXT NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,PRIMARY KEY(collection_id,playlist_id))")
                c.execute("PRAGMA user_version=7")
            if version < 8:
                c.execute("CREATE TABLE smart_playlists(id TEXT PRIMARY KEY,name TEXT NOT NULL UNIQUE COLLATE NOCASE,rules TEXT NOT NULL)")
                c.execute("PRAGMA user_version=8")
            if version < 9:
                c.execute("CREATE INDEX locations_preferred ON locations(track_id,available DESC,id,digest)")
                c.execute("PRAGMA user_version=9")

    @staticmethod
    def _migrate_v1(c):
        # The enclosing transaction rolls everything back on a normalized collision.
        c.execute("ALTER TABLE locations ADD COLUMN path_key TEXT NOT NULL DEFAULT ''")
        rows = c.execute("SELECT id,path FROM locations").fetchall()
        c.executemany("UPDATE locations SET path_key=? WHERE id=?",
                      ((_path_key(row["path"]), row["id"]) for row in rows))
        try:
            c.execute("CREATE UNIQUE INDEX locations_path_key ON locations(path_key)")
        except sqlite3.IntegrityError as exc:
            raise ValueError("Percorsi Windows equivalenti già presenti: migrazione annullata") from exc
        c.execute("PRAGMA user_version=2")

    @staticmethod
    def _migrate_v2(c):
        c.execute("CREATE TABLE IF NOT EXISTS imported_details(track_id TEXT PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,bpm REAL,musical_key TEXT,bitrate REAL,sample_rate REAL,format TEXT,cover TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS scan_signatures(path_key TEXT PRIMARY KEY, digest TEXT NOT NULL, signature TEXT NOT NULL)")
        c.execute("PRAGMA user_version=3")

    @contextmanager
    def connect(self):
        c = sqlite3.connect(self.path, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        try:
            with c:
                yield c
        finally:
            c.close()

    def add_track(self, title, path, artist="", digest=None):
        track_id = uuid4().hex
        with self.connect() as c:
            c.execute("INSERT INTO tracks(id,title,artist) VALUES(?,?,?)", (track_id,title,artist))
            c.execute("INSERT INTO locations(track_id,path,path_key,digest) VALUES(?,?,?,?)", (track_id,str(path),_path_key(path),digest))
            c.execute("INSERT INTO user_metadata(track_id) VALUES(?)", (track_id,))
        return track_id

    def set_available(self, path, available):
        with self.connect() as c:
            return c.execute("UPDATE locations SET available=? WHERE path_key=?", (int(bool(available)),_path_key(path))).rowcount

    def page(self, limit=100, offset=0):
        if not isinstance(limit,int) or not isinstance(offset,int) or not 1<=limit<=500 or offset<0:
            raise ValueError("Paginazione non valida")
        with self.connect() as c:
            return [dict(r) for r in c.execute("SELECT * FROM tracks ORDER BY artist COLLATE NOCASE,title COLLATE NOCASE,id LIMIT ? OFFSET ?", (limit,offset))]

    def relocation_candidates(self, digest):
        if not digest:
            return []
        with self.connect() as c:
            return [dict(r) for r in c.execute("SELECT track_id,path,available FROM locations WHERE digest=? ORDER BY path", (digest,))]

    def relocate(self, old_path, new_path, verified_digest=None):
        """Relink a confirmed move only after hashing the actual destination."""
        destination = Path(new_path)
        digest, signature = _sha256_file(destination)
        if verified_digest is not None and digest != verified_digest.lower():
            raise ValueError("Il file di destinazione non corrisponde al digest atteso")
        with self.connect() as c:
            c.execute("BEGIN IMMEDIATE")
            _assert_file_signature(destination, signature)
            result = c.execute(
                "UPDATE locations SET path=?,path_key=?,available=1 "
                "WHERE path_key=? AND digest=? COLLATE NOCASE AND available=0",
                (str(new_path), _path_key(new_path), _path_key(old_path), digest),
            )
            if result.rowcount != 1:
                raise ValueError("Posizione non disponibile o digest non corrispondente")
