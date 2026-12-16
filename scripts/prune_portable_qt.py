import json
from pathlib import Path
import sys
import pefile

root = Path(sys.argv[1]).resolve()
qt = root / "_internal" / "PySide6"
if not (qt / "Qt6WebEngineCore.dll").is_file():
    raise SystemExit("Unexpected Qt layout")
# Qt 6.8 GPL-only modules listed in the official licensing documentation.
modules = ("charts","coap","datavisualization","graphs","grpc","httpserver",
           "lottieanimation","mqtt","networkauth","qmlcompiler","quick3d",
           "quicktimeline","virtualkeyboard","waylandcompositor")
qml_dirs = ("qtcharts","qtdatavisualization","qtgraphs","qtquick3d",
            "qtquick/timeline","qtquick/virtualkeyboard")
plugins = ("qtvirtualkeyboardplugin.dll","qmldbg_quick3dprofiler.dll")
def excluded(p):
    rel = p.relative_to(qt).as_posix().lower()
    name = p.name.lower()
    if rel.startswith("qml/") and any(rel.startswith("qml/" + d + "/") for d in qml_dirs):
        return True
    if "/" not in rel and any(name.startswith(prefix + m) for prefix in ("qt6","qt") for m in modules):
        return True
    if rel.startswith("plugins/") and (name in plugins or any(m in name for m in ("virtualkeyboard","quick3dprofiler"))):
        return True
    if rel.startswith("translations/") and any(name.startswith("qt" + m + "_") for m in modules):
        return True
    return False

files = [p for p in qt.rglob("*") if p.is_file()]
removed = {p for p in files if excluded(p)}
if not removed:
    raise SystemExit("Expected GPL-only candidates not found")
removed_names = {p.name.lower() for p in removed if p.suffix.lower() in (".dll",".pyd",".exe")}
# Fail before deleting anything if a retained binary imports a removed module.
for p in root.rglob("*"):
    if p in removed or not p.is_file() or p.suffix.lower() not in (".dll",".pyd",".exe"):
        continue
    pe = pefile.PE(str(p), fast_load=True)
    try:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"], pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"]])
        deps = {entry.dll.decode("ascii").lower() for attr in ("DIRECTORY_ENTRY_IMPORT","DIRECTORY_ENTRY_DELAY_IMPORT") for entry in getattr(pe,attr,[])}
        if deps & removed_names:
            raise SystemExit(f"Retained binary {p.relative_to(root)} requires {sorted(deps & removed_names)}")
    finally:
        pe.close()
records = [{"path":p.relative_to(root).as_posix(),"bytes":p.stat().st_size} for p in sorted(removed)]
for p in removed:
    p.unlink()
for p in sorted(qt.rglob("*"),key=lambda x:len(x.parts),reverse=True):
    if p.is_dir() and not any(p.iterdir()):
        p.rmdir()
Path(sys.argv[2]).write_text(json.dumps(records,indent=2),encoding="utf-8")
print(f"Excluded {len(records)} candidate GPL-only files; native import check passed.")
