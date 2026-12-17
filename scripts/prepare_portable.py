"""Build the portable preview on the owner's Windows PC; no public binary upload."""
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from urllib.error import HTTPError, URLError
import zipfile

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / ".portable-build"
TARGET = ROOT / "AudioStudioMusicLibrary"
ARCHIVE = ROOT / "AudioStudio-Music-Library-Portable.zip"

def run(*args, **kwargs):
    print(">", " ".join(map(str, args)), flush=True)
    subprocess.run([str(x) for x in args], check=True, cwd=ROOT, **kwargs)

def py(*args):
    run(sys.executable, *args)

# The upstream moved from BtbN/FFmpeg-Builds to its own organization.
UPSTREAM = "FFmpeg-Builds/FFmpeg-Builds"
API = "https://api.github.com/repos/" + UPSTREAM
DATED_TAG = re.compile(r"autobuild-\d{4}-\d{2}-\d{2}-\d{2}-\d{2}")
DATED_ASSET = re.compile(r"ffmpeg-N-\d+-g[0-9a-f]{7,40}-win64-lgpl-shared\.zip")
LATEST_ASSET = "ffmpeg-master-latest-win64-lgpl-shared.zip"

def api_json(path):
    headers = {"Accept": "application/vnd.github+json",
               "User-Agent": "AudioStudioMusicLibrary-builder", "X-GitHub-Api-Version": "2022-11-28"}
    token = os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(API + path, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as response:
            return json.load(response)
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise RuntimeError(f"GitHub FFmpeg: HTTP {exc.code}. Verificare connessione e limite richieste.") from None
    except (URLError, TimeoutError, ValueError):
        raise RuntimeError("GitHub FFmpeg: risposta non disponibile o non valida.") from None

def matching_engine_asset(assets, tag):
    if not isinstance(assets, list):
        return None
    matches = []
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = asset.get("name")
        if not isinstance(name, str):
            continue
        expected = name == LATEST_ASSET if tag == "latest" else bool(DATED_ASSET.fullmatch(name))
        digest = asset.get("digest")
        if expected and asset.get("state") == "uploaded" and isinstance(digest, str) and re.fullmatch(r"sha256:[0-9a-fA-F]{64}", digest):
            matches.append(asset)
    if len(matches) != 1:
        return None
    return {**matches[0], "release_tag": tag,
            "browser_download_url": "https://github.com/" + UPSTREAM + "/releases/download/" + tag + "/" + matches[0]["name"]}

def resolve_engine_asset(get_json=api_json):
    """Prefer a dated build, not the rolling alias that can temporarily lack files."""
    def from_release(release):
        if not isinstance(release, dict) or release.get("draft"):
            return None
        tag = release.get("tag_name")
        if not isinstance(tag, str) or not (tag == "latest" or DATED_TAG.fullmatch(tag)):
            return None
        asset = matching_engine_asset(release.get("assets"), tag)
        if asset:
            return asset
        # Release responses may omit assets; inspect the full paginated asset endpoint.
        identifier = release.get("id")
        if type(identifier) is not int or identifier <= 0:
            return None
        entries = []
        for page in range(1, 4):
            chunk = get_json(f"/releases/{identifier}/assets?per_page=100&page={page}")
            if not isinstance(chunk, list):
                break
            entries.extend(chunk)
            if len(chunk) < 100:
                return matching_engine_asset(entries, tag)
        return None

    releases = get_json("/releases?per_page=6")
    if isinstance(releases, list):
        for release in releases[:6]:
            if isinstance(release, dict) and isinstance(release.get("tag_name"), str) and DATED_TAG.fullmatch(release["tag_name"]):
                asset = from_release(release)
                if asset:
                    return asset
    asset = from_release(get_json("/releases/tags/latest"))
    if asset:
        return asset
    raise RuntimeError("FFmpeg: nessun archivio Windows x64 LGPL condiviso con SHA-256 verificabile nelle release recenti.")

def engine_bundle(bundle, work, asset):
    digest = asset["digest"]
    print("Download FFmpeg:", asset["release_tag"], asset["name"], flush=True)
    archive = work / "engine.zip"
    # Never send authorization headers to the redirected binary download.
    with urllib.request.urlopen(asset["browser_download_url"], timeout=180) as src, archive.open("wb") as dst:
        shutil.copyfileobj(src, dst)
    with archive.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest().lower() != digest[7:].lower():
            raise RuntimeError("FFmpeg checksum mismatch")
    unpacked = work / "engine"
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:
            raise RuntimeError("Corrupt engine ZIP")
        z.extractall(unpacked)
    exes = list(unpacked.rglob("ffmpeg.exe"))
    if len(exes) != 1:
        raise RuntimeError("Unexpected FFmpeg archive structure")
    engine = bundle / "Engine"
    shutil.copytree(exes[0].parent, engine)
    config = subprocess.check_output([str(engine / "ffmpeg.exe"), "-buildconf"], stderr=subprocess.STDOUT, text=True, errors="replace")
    if "--enable-gpl" in config or "--enable-nonfree" in config:
        raise RuntimeError("Unexpected FFmpeg configuration")
    (engine / "upstream-asset.json").write_text(json.dumps(asset, indent=2), encoding="utf-8")
    (engine / "buildconf.txt").write_text(config, encoding="utf-8")
    notices = engine / "UpstreamNotices"
    notices.mkdir()
    for i, file in enumerate(sorted(unpacked.rglob("*"))):
        if file.is_file() and file.name.lower().startswith(("license", "copying", "notice", "readme", "copyright")):
            shutil.copyfile(file, notices / (str(i) + "-" + file.name))
    wav = work / "engine-test.wav"
    run(engine / "ffmpeg.exe", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", wav)
    run(engine / "ffprobe.exe", "-v", "error", "-show_format", "-of", "json", wav)
    return wav

def smoke(bundle, marker):
    run(bundle / "AudioStudioMusicLibrary.exe", "--library-smoke-test", marker, timeout=100)
    if not marker.is_file() or marker.read_text(encoding="utf-8").strip() != "LIBRARY_READY":
        raise RuntimeError("Portable smoke test failed")

def main():
    if os.name != "nt" or sys.maxsize <= 2**32:
        raise SystemExit("Windows x64 required")
    if TARGET.exists() or ARCHIVE.exists():
        raise SystemExit("Existing portable output found. Move it to another folder before preparing a new copy.")
    WORK.mkdir(exist_ok=True)
    os.environ["PYINSTALLER_CONFIG_DIR"] = str(WORK / "pyinstaller-cache")
    os.environ["PYTHONNOUSERSITE"] = "1"
    with tempfile.TemporaryDirectory(prefix="session-", dir=WORK) as tmp:
        work = Path(tmp)
        py("-m", "unittest", "discover", "-s", "music_library", "-t", ".", "-v")
        py("-m", "unittest", "test_public_entry", "-v")
        print("Ricerca motore FFmpeg Windows x64 LGPL...", flush=True)
        asset = resolve_engine_asset()
        print("Motore individuato:", asset["release_tag"], asset["name"], flush=True)
        py("-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed",
           "--name", "AudioStudioMusicLibrary", "--paths", str(ROOT), "--paths", str(ROOT / "web_desktop"),
           "--collect-submodules", "music_library", "--distpath", str(work / "dist"),
           "--workpath", str(work / "build"), "--specpath", str(work),
           "--add-data", str(ROOT / "web_desktop" / "music_library.html") + ";web_desktop",
           "--add-data", str(ROOT / "web_desktop" / "music_library_live.js") + ";web_desktop",
           "--add-data", str(ROOT / "web_desktop" / "assets") + ";web_desktop/assets", str(ROOT / "web_desktop" / "qt_desktop.py"))
        bundle = work / "dist" / "AudioStudioMusicLibrary"
        (bundle / "portable.flag").touch()
        wav = engine_bundle(bundle, work, asset)
        py(str(ROOT / "scripts" / "prune_portable_qt.py"), str(bundle), str(work / "qt-exclusions.json"))
        smoke(bundle, work / "ready.txt")
        audit = work / "audit"
        py(str(ROOT / "scripts" / "distribution_audit.py"), str(bundle), str(audit))
        shutil.copyfile(work / "qt-exclusions.json", audit / "qt-exclusions.json")
        license_dir = audit / "licenses"
        shutil.copytree(ROOT / "third_party" / "licenses", license_dir)
        shutil.copyfile(ROOT / "web_desktop" / "assets" / "OFL-Jost.txt", license_dir / "OFL-Jost.txt")
        shutil.copytree(bundle / "Engine" / "UpstreamNotices", audit / "ffmpeg-notices")
        shutil.copytree(audit, bundle / "Licenses")
        zip_path = Path(shutil.make_archive(str(work / "portable"), "zip", str(bundle.parent), bundle.name))
        with zipfile.ZipFile(zip_path) as z:
            if z.testzip() is not None:
                raise RuntimeError("ZIP verification failed")
            z.extractall(work / "extracted")
        extracted = work / "extracted" / bundle.name
        smoke(extracted, work / "extracted-ready.txt")
        run(extracted / "Engine" / "ffmpeg.exe", "-v", "error", "-i", wav, "-f", "null", "-")
        run(extracted / "Engine" / "ffprobe.exe", "-v", "error", "-show_format", "-of", "json", wav)
        shutil.move(str(bundle), str(TARGET))
        shutil.move(str(zip_path), str(ARCHIVE))
    print("Portable created and verified:", ARCHIVE, flush=True)

if __name__ == "__main__":
    main()
