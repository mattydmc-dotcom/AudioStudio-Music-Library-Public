"""Private source-mode trial, using the owner's previously prepared local runtime."""
import argparse
from contextlib import contextmanager, closing
from importlib.metadata import PackageNotFoundError, version
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
from time import monotonic

SOURCE = Path(__file__).resolve().parents[1]
TRIAL_NAME = "Dati-Collaudo-Music-Library"
MARKER = "collaudo.flag"


def portable_paths(prepared):
    prepared = Path(prepared).resolve()
    # Accept both the source preparation folder and its executable subfolder.
    if prepared.name.casefold() == "audiostudiomusiclibrary" and (prepared / "portable.flag").is_file():
        prepared = prepared.parent
    runtime = prepared / ".portable-build" / "python" / "tools" / "python.exe"
    portable = prepared / "AudioStudioMusicLibrary"
    for path in (runtime, portable/"portable.flag", portable/"AudioStudioMusicLibrary.exe",
                 portable/"Engine"/"ffmpeg.exe", portable/"Engine"/"ffprobe.exe"):
        if not path.is_file():
            raise ValueError("Preparazione precedente incompleta: manca "+str(path))
    return prepared, runtime, portable


def check_dependencies(requirements, installed=version):
    """Refuse unexpected versions instead of downloading or modifying the runtime."""
    for line in requirements.read_text(encoding="utf-8").splitlines():
        spec = line.strip()
        if not spec or spec.startswith("#"):
            continue
        if spec.count("==") != 1:
            raise ValueError("Dipendenza non fissata: "+spec)
        package, wanted = spec.split("==")
        try:
            actual = installed(package)
        except PackageNotFoundError:
            actual = "mancante"
        if actual != wanted:
            raise ValueError(f"{package}: richiesto {wanted}, trovato {actual}. Preparazione completa necessaria.")


def backup_db(source, destination):
    # SQLite backup includes committed writes in a WAL consistently, unlike a raw copy.
    with closing(sqlite3.connect(source.resolve().as_uri()+"?mode=ro", uri=True, timeout=5)) as src:
        with closing(sqlite3.connect(destination, timeout=5)) as dst:
            deadline=monotonic()+15
            def check_progress(status,remaining,total):
                if monotonic()>deadline and remaining:
                    raise RuntimeError("Copia catalogo troppo lenta. Chiudi Music Library e riprova.")
            src.backup(dst,pages=128,progress=check_progress,sleep=.1)


def ensure_trial_data(prepared, portable):
    trial = prepared / TRIAL_NAME
    if trial.exists():
        if trial.is_symlink() or not (trial / MARKER).is_file():
            raise ValueError("Cartella collaudo esistente non riconosciuta: "+str(trial))
        return trial, False
    # Stage a fresh copy; failed copying never leaves a half-initialized user catalog.
    with tempfile.TemporaryDirectory(prefix=".collaudo-", dir=prepared) as temporary:
        stage = Path(temporary)/"data"
        library = stage/"music_library"
        library.mkdir(parents=True)
        old = portable/"music_library"
        database = old/"catalog.sqlite"
        if database.is_file():
            backup_db(database, library/"catalog.sqlite")
        covers = old/"covers"
        if covers.is_dir() and not covers.is_symlink():
            destination = library/"covers"
            destination.mkdir()
            for item in covers.iterdir():
                if item.is_file() and not item.is_symlink():
                    shutil.copy2(item, destination/item.name)
        (stage/MARKER).write_text("AudioStudio Music Library source trial\n", encoding="utf-8")
        stage.rename(trial)
    return trial, True


@contextmanager
def trial_lock(prepared):
    """Prevent two source-mode launches sharing the same trial database."""
    import msvcrt
    with (prepared/".portable-build"/"music-library-trial.lock").open("a+b") as lock:
        if lock.seek(0, os.SEEK_END)==0:
            lock.write(b"0");lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            raise RuntimeError("Il collaudo rapido è già aperto. Chiudilo prima di riavviare.") from None
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)


def run_source(engine_root, data_root, smoke=None):
    """Import current sources, while using engines from the prepared portable."""
    sys.path.insert(0,str(SOURCE))
    sys.path.insert(0,str(SOURCE/"web_desktop"))
    import app_paths
    app_paths.ROOT=Path(engine_root)
    app_paths.DATA=Path(data_root)
    app_paths.TRIAL_MODE=True
    # Separate Qt application identity from the stable portable.
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.setApplicationName("AudioStudioMusicLibraryCollaudo")
    from web_desktop import qt_desktop
    sys.argv=[str(SOURCE/"web_desktop"/"qt_desktop.py")]
    if smoke is not None:
        sys.argv+=["--library-smoke-test",str(smoke)]
    return qt_desktop.main()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prepared",type=Path)
    args=parser.parse_args()
    if os.name!="nt" or sys.maxsize<=2**32:
        raise ValueError("Windows x64 necessario")
    prepared,runtime,portable=portable_paths(args.prepared)
    if Path(sys.executable).resolve()!=runtime.resolve():
        raise ValueError("Avvia con il Python della preparazione precedente.")
    if sys.version_info[:2]!=(3,12):
        raise ValueError("Python 3.12 necessario.")
    check_dependencies(SOURCE/"requirements.txt")
    with trial_lock(prepared):
        trial,created=ensure_trial_data(prepared,portable)
        print("Catalogo di collaudo:", trial, flush=True)
        print("Prima copia dal catalogo stabile." if created else "Riutilizzo del precedente catalogo di collaudo.",flush=True)
        print("Motori e modello AI:", portable/"Engine", flush=True)
        print("Avvio diretto del nuovo sorgente, senza ricompilazione.",flush=True)
        return run_source(portable,trial)


if __name__=="__main__":
    try:
        sys.exit(main())
    except (ValueError,RuntimeError,OSError,sqlite3.Error) as exc:
        print("Collaudo rapido non avviato:",exc,file=sys.stderr,flush=True)
        sys.exit(1)
