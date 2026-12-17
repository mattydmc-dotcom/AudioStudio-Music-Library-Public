"""Rapid source trial never rebuilds or alters the stable catalog."""
from importlib.metadata import PackageNotFoundError
from contextlib import closing
from pathlib import Path
import sqlite3
import os
import subprocess
import sys
import tempfile
import unittest
from scripts.launch_trial import check_dependencies, ensure_trial_data, portable_paths, TRIAL_NAME

class TrialLaunchTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.prepared=Path(tmp.name).resolve()
        self.portable=self.prepared/"AudioStudioMusicLibrary"
        self.runtime=self.prepared/".portable-build"/"python"/"tools"/"python.exe"
        for path in (self.runtime,self.portable/"portable.flag",self.portable/"AudioStudioMusicLibrary.exe",
                     self.portable/"Engine"/"ffmpeg.exe",self.portable/"Engine"/"ffprobe.exe"):
            path.parent.mkdir(parents=True,exist_ok=True)
            path.touch()

    def test_select_previous_preparation_or_executable_subfolder(self):
        self.assertEqual(portable_paths(self.prepared),(self.prepared,self.runtime,self.portable))
        self.assertEqual(portable_paths(self.portable),(self.prepared,self.runtime,self.portable))
        self.runtime.unlink()
        with self.assertRaisesRegex(ValueError,"Preparazione precedente incompleta"):
            portable_paths(self.prepared)

    def test_catalog_copy_includes_wal_and_is_reused_without_overwriting(self):
        old=self.portable/"music_library"
        (old/"covers").mkdir(parents=True)
        (old/"covers"/"test.jpg").write_bytes(b"fixture")
        database=old/"catalog.sqlite"
        stable=sqlite3.connect(database)
        self.addCleanup(stable.close)
        stable.execute("PRAGMA journal_mode=WAL")
        stable.execute("CREATE TABLE fixture(value TEXT)")
        stable.execute("INSERT INTO fixture VALUES('stable')")
        stable.commit()
        trial,created=ensure_trial_data(self.prepared,self.portable)
        self.assertTrue(created)
        self.assertEqual(trial.name,TRIAL_NAME)
        self.assertEqual((trial/"music_library"/"covers"/"test.jpg").read_bytes(),b"fixture")
        with closing(sqlite3.connect(trial/"music_library"/"catalog.sqlite")) as db, db:
            self.assertEqual(db.execute("SELECT value FROM fixture").fetchone()[0],"stable")
            db.execute("UPDATE fixture SET value='trial'")
        self.assertEqual(stable.execute("SELECT value FROM fixture").fetchone()[0],"stable")
        self.assertEqual(ensure_trial_data(self.prepared,self.portable),(trial,False))
        with closing(sqlite3.connect(trial/"music_library"/"catalog.sqlite")) as db, db:
            self.assertEqual(db.execute("SELECT value FROM fixture").fetchone()[0],"trial")

    def test_refuse_unrecognized_existing_folder(self):
        bad=self.prepared/TRIAL_NAME
        bad.mkdir()
        (bad/"keep.txt").write_text("keep")
        with self.assertRaisesRegex(ValueError,"non riconosciuta"):
            ensure_trial_data(self.prepared,self.portable)
        self.assertEqual((bad/"keep.txt").read_text(),"keep")

    def test_exact_dependencies_no_install(self):
        req=self.prepared/"requirements.txt"
        req.write_text("PySide6==6.8.3\n",encoding="utf-8")
        check_dependencies(req,lambda _: "6.8.3")
        with self.assertRaisesRegex(ValueError,"Preparazione completa necessaria"):
            check_dependencies(req,lambda _: "6.9.0")
        def missing(_):raise PackageNotFoundError("test")
        with self.assertRaisesRegex(ValueError,"mancante"):
            check_dependencies(req,missing)

    @unittest.skipUnless(os.name=="nt" and os.environ.get("CI"),"Windows CI GUI smoke only")
    def test_windows_source_smoke(self):
        source=Path(__file__).resolve().parents[1]
        marker=self.prepared/"source-ready.txt"
        command=[sys.executable,"-I","-c",
                 "import sys; sys.path.insert(0,sys.argv[1]); from scripts.launch_trial import run_source; sys.exit(run_source(sys.argv[2],sys.argv[3],sys.argv[4]))",
                 str(source),str(self.portable),str(self.prepared/"trial"),str(marker)]
        result=subprocess.run(command,cwd=source,timeout=100,capture_output=True,text=True,errors="replace")
        details=result.stdout+result.stderr
        if marker.with_suffix(".log").exists():
            details+="\n"+marker.with_suffix(".log").read_text(encoding="utf-8")
        self.assertEqual(result.returncode,0,details)
        self.assertEqual(marker.read_text(encoding="utf-8").strip(),"LIBRARY_READY")
