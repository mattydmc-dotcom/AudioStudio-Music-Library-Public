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
    (output / "runtime-manifest.json").write_text(json.dumps(inventory(bundle), indent=2), encoding="utf-8")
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
        "- No new license is granted for AudioStudio original code.\n\n"
        "References: https://pypi.org/project/tinytag/2.1.2/\n"
        "https://doc.qt.io/qt-6.8/licensing.html\n"
        "https://ffmpeg.org/legal.html\n",
        encoding="utf-8")
    print(f"Text-only audit generated: {len(records)} distributions")

if __name__ == "__main__":
    main()
