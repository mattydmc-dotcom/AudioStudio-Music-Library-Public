"""Generate a text-only distribution inventory; this is not license clearance."""
import argparse
import hashlib
import importlib.metadata as md
import json
from pathlib import Path
import re
import shutil

# Environment packages are not necessarily part of the frozen application.
RUNTIME = ("PySide6", "PySide6-Essentials", "PySide6-Addons", "shiboken6",
           "tinytag", "numpy", "Pillow")
BUILD = ("pyinstaller", "pyinstaller-hooks-contrib")

def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def inventory(root):
    return [{"path": p.relative_to(root).as_posix(), "bytes": p.stat().st_size,
             "sha256": sha256(p)}
            for p in sorted(root.rglob("*")) if p.is_file()]

def native_family(path):
    """Classify by bundle layout, not by a verified software bill of materials."""
    path = path.lower()
    name = path.rsplit("/", 1)[-1]
    if path == "audiostudiomusiclibrary.exe":
        return "application"
    if name.startswith(("api-ms-win-", "ucrtbase", "vcruntime", "msvcp")):
        return "windows-runtime"
    if path.startswith("engine/"):
        return "external-ffmpeg"
    if path.startswith("_internal/pyside6/"):
        if name.startswith(("avcodec-", "avformat-", "avutil-", "swscale-", "swresample-", "avfilter-", "avdevice-")):
            return "qt-multimedia-ffmpeg"
        return "qt-pyside"
    if path.startswith("_internal/shiboken6/"):
        return "shiboken"
    if path.startswith(("_internal/numpy/", "_internal/numpy.libs/")):
        return "numpy"
    if path.startswith(("_internal/pil/", "_internal/pillow.libs/")):
        return "pillow"
    if name.startswith(("libcrypto", "libssl")):
        return "openssl-candidate"
    if name.startswith("libffi"):
        return "libffi-candidate"
    if name.startswith("sqlite"):
        return "sqlite-candidate"
    if name.startswith("python") or name.endswith(".pyd"):
        return "python-runtime-candidate"
    return "unclassified"

def native_report(bundle, manifest):
    """Record actual PE imports (including delay imports) and version resource, if present."""
    import pefile

    records = []
    for item in manifest:
        path = item["path"]
        if Path(path).suffix.lower() not in (".dll", ".exe", ".pyd"):
            continue
        pe = pefile.PE(str(bundle / path), fast_load=True)
        try:
            pe.parse_data_directories(directories=[
                pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"],
                pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"],
            ])
            def imports(attr):
                return sorted({e.dll.decode("ascii", errors="replace").lower()
                               for e in getattr(pe, attr, [])})
            version = None
            fixed = getattr(pe, "VS_FIXEDFILEINFO", [])
            if fixed:
                ms, ls = fixed[0].FileVersionMS, fixed[0].FileVersionLS
                version = ".".join(str(v) for v in (ms >> 16, ms & 65535, ls >> 16, ls & 65535))
            records.append({**item, "family_hint": native_family(path),
                            "file_version": version, "imports": imports("DIRECTORY_ENTRY_IMPORT"),
                            "delay_imports": imports("DIRECTORY_ENTRY_DELAY_IMPORT")})
        finally:
            pe.close()

    counts = {}
    for item in records:
        family = item["family_hint"]
        counts[family] = counts.get(family, 0) + 1
    return {"status": "NOT CLEARED", "classification": "layout hints, not verified attribution",
            "family_counts": counts, "files": records}

def native_provenance(native, output, runtime_root=None):
    """Match the frozen native files to exact bytes in the build environment.

    File matches identify the immediate provider, not the upstream source or license.
    No machine-specific absolute paths are exported.
    """
    import sys

    runtime_root = Path(runtime_root or sys.base_prefix)
    wanted = {(item["bytes"], item["sha256"]) for item in native["files"]}
    sizes = {size for size, digest in wanted}
    sources = {}
    seen = set()

    def register(path, provider, version, relative):
        if path.suffix.lower() not in (".dll", ".exe", ".pyd") or not path.is_file():
            return
        identity = (provider, relative)
        if identity in seen:
            return
        seen.add(identity)
        size = path.stat().st_size
        if size not in sizes:
            return
        key = (size, sha256(path))
        if key in wanted:
            sources.setdefault(key, []).append({"provider": provider, "version": version,
                                                "relative_path": relative})

    for name in (*RUNTIME, *BUILD):
        dist = md.distribution(name)
        for entry in dist.files or []:
            # Package metadata paths are relative to the installed distribution.
            register(Path(dist.locate_file(entry)), name, dist.version, entry.as_posix())

    python_version = sys.version.split()[0]
    for folder in (runtime_root, runtime_root / "DLLs"):
        if folder.is_dir():
            for path in folder.glob("*"):
                register(path, "CPython installation", python_version,
                         path.relative_to(runtime_root).as_posix())

    notices = []
    for path in (runtime_root / "LICENSE.txt", runtime_root / "LICENSE",
                 runtime_root / "LICENSE.rst"):
        if path.is_file():
            dest = output / "notices" / "CPython" / path.name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
            notices.append({"path": dest.relative_to(output).as_posix(), "sha256": sha256(dest)})

    records = []
    for item in native["files"]:
        matches = sources.get((item["bytes"], item["sha256"]), [])
        if matches:
            status = "exact-installed-file-match"
        elif item["family_hint"] == "external-ffmpeg":
            status = "external-engine-asset-recorded-separately"
        elif item["family_hint"] == "application":
            status = "generated-application"
        else:
            status = "unmatched-needs-review"
        records.append({"path": item["path"], "sha256": item["sha256"],
                        "family_hint": item["family_hint"], "status": status, "matches": matches})
    counts = {}
    for item in records:
        status = item["status"]
        counts[status] = counts.get(status, 0) + 1
    return {"status": "NOT CLEARED", "python_version": python_version,
            "python_notices": notices, "counts": counts, "files": records}

def package_report(name, kind, output):
    dist = md.distribution(name)
    meta = dist.metadata
    result = {"name": meta["Name"], "version": dist.version, "role": kind,
              "license_expression": meta.get("License-Expression"),
              "license": meta.get("License"),
              "license_classifiers": [c for c in meta.get_all("Classifier", [])
                                      if c.startswith("License ::")],
              "project_urls": meta.get_all("Project-URL", []), "license_files": []}
    target = output / "notices" / re.sub(r"[^a-zA-Z0-9._-]", "_", name)
    for entry in dist.files or []:
        parts = entry.parts
        if not any(p.endswith(".dist-info") for p in parts):
            continue
        if not (any(p.lower() == "licenses" for p in parts) or
                entry.name.lower().startswith(("license", "copying", "notice", "copyright"))):
            continue
        src = Path(dist.locate_file(entry))
        if not src.is_file():
            continue
        # Preserve nested names without copying arbitrary wheel contents.
        rel = Path(*parts[1:])
        if rel.is_absolute() or ".." in rel.parts:
            raise ValueError(f"Unsafe license path: {entry}")
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        result["license_files"].append(dest.relative_to(output).as_posix())
    return result

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    bundle, output = args.bundle.resolve(), args.output.resolve()
    if not bundle.is_dir() or not (bundle / "AudioStudioMusicLibrary.exe").is_file():
        parser.error("Expected a complete Windows preview bundle")
    if bundle == output or bundle in output.parents or output in bundle.parents:
        parser.error("Audit output must be separate from bundle")
    output.mkdir(parents=True, exist_ok=True)
    records = [package_report(n, k, output) for k, names in
               (("runtime candidate", RUNTIME), ("build tool", BUILD)) for n in names]
    (output / "packages.json").write_text(json.dumps(records, indent=2, ensure_ascii=False), encoding="utf-8")
    manifest = inventory(bundle)
    (output / "runtime-manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    native = native_report(bundle, manifest)
    (output / "native-components.json").write_text(json.dumps(native, indent=2), encoding="utf-8")
    provenance = native_provenance(native, output)
    (output / "native-provenance.json").write_text(json.dumps(provenance, indent=2), encoding="utf-8")
    (output / "REVIEW.md").write_text(
        "# Distribution review: NOT CLEARED\n\n"
        "This is an inventory of wheel metadata, available notices and frozen files. "
        "It does not establish licensing compliance. No executable is included.\n\n"
        "- TinyTag: MIT; preserve upstream copyright and license in the distribution.\n"
        "- Qt/PySide: identify included modules, Qt WebEngine/Chromium and multimedia dependencies; "
        "verify exact corresponding source, notices and LGPL/GPL obligations.\n"
        "- External FFmpeg/FFprobe: bundled in Engine when present; review the exact asset, "
        "configuration, corresponding source and build scripts before redistribution.\n"
        "- Review NumPy, Pillow and bundled native libraries, Python and Jost notices.\n"
        "- Inspect native-components.json for hashed PE files, version resources and direct/delay imports. "
        "The family hints do not prove source or license attribution. Qt Multimedia FFmpeg and "
        "the separate Engine FFmpeg must be reviewed independently.\n"
        "- Inspect native-provenance.json for byte-identical build-environment providers; unmatched binaries "
        "remain open review items. CPython notices, when present, are copied without modification. "
        "A provider match is not proof of complete corresponding source.\n"
        "- No new license is granted for AudioStudio original code.\n\n"
        "References: https://pypi.org/project/tinytag/2.1.2/\n"
        "https://doc.qt.io/qt-6.8/licensing.html\n"
        "https://ffmpeg.org/legal.html\n",
        encoding="utf-8")
    print(f"Text-only audit generated: {len(records)} distributions, {len(native['files'])} native binaries")

if __name__ == "__main__":
    main()
