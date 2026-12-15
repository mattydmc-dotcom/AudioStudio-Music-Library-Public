"""Conservative availability reconciliation after a complete folder scan."""
from pathlib import Path
import os
from .catalog import _path_key
from .scanner import discover

def reconcile_folder(catalog, root):
    root = Path(root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Cartella non disponibile")
    seen = {_path_key(p) for p in discover(root)}
    if not root.is_dir():
        raise ValueError("Cartella scollegata durante la scansione")
    prefix = _path_key(root).rstrip("/\\") + ("\\" if os.name == "nt" else "/")
    missing = 0
    with catalog.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        for row in c.execute("SELECT path,path_key FROM locations WHERE available=1").fetchall():
            key = row["path_key"]
            if key.startswith(prefix) and key not in seen:
                try:
                    Path(row["path"]).stat()
                except FileNotFoundError:
                    if not root.is_dir():
                        raise ValueError("Cartella scollegata durante la scansione")
                    missing += c.execute("UPDATE locations SET available=0 WHERE path_key=?", (key,)).rowcount
    return missing
