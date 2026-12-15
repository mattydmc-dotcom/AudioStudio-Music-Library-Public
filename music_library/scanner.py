"""Read-only discovery of supported audio files."""
import os
from pathlib import Path

EXTENSIONS = frozenset({'.mp3','.wav','.flac','.m4a','.aac','.ogg','.opus','.aiff','.aif'})

def discover(root, on_error=None):
    root = Path(root)
    if not root.is_dir() or root.is_symlink():
        raise ValueError('Cartella non disponibile o non valida')
    for directory, folders, files in os.walk(root, followlinks=False, onerror=on_error or _raise):
        folders[:] = sorted(f for f in folders if not (Path(directory)/f).is_symlink())
        for name in sorted(files):
            path = Path(directory)/name
            if path.suffix.lower() in EXTENSIONS and not path.is_symlink() and path.is_file():
                yield path

def _raise(error):
    raise error
