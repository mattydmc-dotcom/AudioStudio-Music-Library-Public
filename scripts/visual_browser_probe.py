"""Standalone, user-initiated read-only Beatport browser diagnostic.

No Music Library bridge, database, nested event loop or persistent browser profile.
The only catalogue data read comes from rendered pixels. The self-test uses
synthetic HTML and never makes a network request.
"""
import argparse
import base64
import io
import json
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic

SOURCE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(SOURCE), str(SOURCE / "web_desktop")]

from PIL import Image
from PySide6.QtCore import QTimer, QUrl
from PySide6.QtWidgets import QApplication, QWidget, QLabel, QVBoxLayout
from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEngineSettings, QWebEngineLoadingInfo
from PySide6.QtWebEngineWidgets import QWebEngineView
from qt_visual_lookup import LookupPage, beatport_link_script, BEATPORT_GEOMETRY, _snapshot
from music_library.visual_metadata import (beatport_search_url, beatport_search_page,
     beatport_release_url, locate_boxes, read_automatic_beatport_pixels, ocr_engine)


def fixture():
    image = Image.new("RGB", (240,240), "#336699")
    image.paste("#cc9933", (0,0,80,80))
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return f"""<html><body style="background:#252525;color:white;font:18px Arial">
      <main id="main-content" style="display:flex;gap:14px;padding:24px">
      <img width="240" height="240" src="data:image/png;base64,{encoded}">
      <div style="line-height:30px"><h1 style="font: bold 28px/42px Arial;margin:0">Track</h1>
      <div>Artist</div><div>Release Date 2026-12-11</div><div>Label Exact Label</div>
      <div>Catalog AB123</div></div></main></body></html>"""


class Probe(QWidget):
    def __init__(self, app, output, local, engine, offline=False, integrated=False):
        super().__init__()
        self.app, self.output, self.local, self.engine, self.offline = app,output,local,engine,offline
        self.integrated = integrated
        self.done = False
        self.phase = "fixture" if offline else "search"
        self.started = monotonic()
        self.pending = False
        self.pool = None
        self.visited=[]
        self.failures=[]
        self.setWindowTitle("AudioStudio — Consultazione visuale Beatport" if integrated else "AudioStudio — Prova navigazione indipendente")
        self.resize(1320,820)
        self.status = QLabel("Avvio del browser indipendente…")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("padding:8px;font-size:15px")
        self.setStyleSheet("QWidget{background:#20383e;color:#edf4f5}")
        self.view = QWebEngineView(self)
        layout = QVBoxLayout(self)
        layout.addWidget(self.status)
        layout.addWidget(self.view,1)
        if not offline:
            # Use normal browser rendering in an isolated, off-the-record
            # profile. The previous application-level static-resource filter
            # also blocked fetch/XHR required by the visible search page.
            # Do not inspect network replies or call site endpoints directly.
            # Keep the top-level navigation restriction, default Chromium
            # security, no shared cookies, and cancel downloads.
            self.profile = QWebEngineProfile(app)
            self.profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
            self.profile.downloadRequested.connect(lambda d:d.cancel())
            self.page = LookupPage(self.profile,self.view,"beatport")
            self.view.setPage(self.page)
            settings = self.page.settings()
            settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows,False)
            settings.setAttribute(QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture,True)
            # Normal web-app storage remains enabled only in this ephemeral
            # profile; no persisted login or browser settings are reused.
        else:
            self.page = self.view.page()
        self.page.loadingChanged.connect(self.loading_changed)
        self.view.loadFinished.connect(self.loaded)
        self.page.renderProcessTerminated.connect(self.renderer_stopped)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(self.timed_out)
        self.poll = QTimer(self)
        self.poll.setInterval(400)
        self.poll.timeout.connect(self.check)
        self.log("Processo indipendente pronto; nessuna modifica al catalogo")
        if not offline:
            self.log("Rendering standard; profilo temporaneo, navigazione limitata, download disabilitati")

    def log(self,message):
        line=f"{monotonic()-self.started:.1f}s | {self.phase} | {message}"
        if sys.stdout is not None: print(line,flush=True)
        with (self.output/"diagnostica.txt").open("a",encoding="utf-8") as file:
            file.write(line+"\n")

    def timed_out(self):
        if self.phase=="search" and self.failures:
            self.finish(False," || ".join(self.failures),"no_match")
        else:
            self.finish(False,"Tempo superato nella fase: "+self.phase)

    def start(self):
        self.deadline.start(25000)
        if self.offline:
            self.view.setHtml(fixture())
        else:
            title=re.sub(r"\s*[\[(](?:extended|original)(?: mix)?[\])]\s*$","",self.local["title"],flags=re.I)
            self.search_url=beatport_search_url(self.local["artist"],title)
            self.view.load(QUrl(self.search_url))
        self.log("Richiesta di caricamento avviata")

    def loading_changed(self, info):
        if self.done:return
        status=info.status()
        self.log("Qt: "+status.name)
        if status==QWebEngineLoadingInfo.LoadStatus.LoadFailedStatus:
            self.finish(False,f"{info.errorDomain().name} {info.errorCode()}: {info.errorString()[:160]}")

    def renderer_stopped(self,status,code):
        if not self.done:self.finish(False,f"Processo grafico terminato: {status.name} ({code})")

    def loaded(self,ok):
        if self.done:return
        self.log("loadFinished: "+str(ok))
        if not ok:
            # loadingChanged may carry the actual error; report it if present.
            QTimer.singleShot(250,lambda:self.finish(False,"Caricamento non riuscito (vedi diagnostica)"))
            return
        if not self.offline:
            url=self.view.url().toString()
            if self.phase=="search" and not beatport_search_page(url):
                self.finish(False,"La ricerca non ha aperto una pagina consentita")
                return
            if self.phase=="release" and not beatport_release_url(url):
                self.finish(False,"La scheda release non è stata aperta")
                return
        self.status.setText("Pagina caricata — "+("ricerca della release" if self.phase=="search" else "acquisizione visiva"))
        self.poll.start()

    def check(self):
        if self.done or self.pending:return
        if self.phase=="search":
            script=beatport_link_script(0,self.visited)
        elif self.phase in ("release","fixture"):
            script=BEATPORT_GEOMETRY
        else:return
        self.pending=True
        phase=self.phase
        self.page.runJavaScript("JSON.stringify(("+script.strip()+"))",lambda value:self.got(value,phase))

    def got(self,value,phase):
        self.pending=False
        if self.done or phase!=self.phase:return
        try:
            result=json.loads(value)
        except (ValueError,TypeError):
            return
        if not result:return
        self.poll.stop()
        if phase=="search":
            self.phase="release"
            self.log("Link release visibile selezionato; attendo il caricamento")
            self.deadline.start(25000)
            return
        # The loaded document must still be a release, not a different site.
        if not self.offline and not beatport_release_url(self.view.url().toString()):
            self.finish(False,"Pagina release non verificata")
            return
        if not self.offline:
            release_id=self.view.url().path().rstrip("/").rsplit("/",1)[-1]
            if release_id in self.visited:
                self.finish(False,"Risultato già verificato","no_match")
                return
            self.visited.append(release_id)
        try:
            image=_snapshot(self.view)
            text,cover=locate_boxes(result,image.size)
            header=(cover[0],cover[1],text[2],cover[3])
            image.crop(header).save(self.output/"intestazione.png")
            image.crop(cover).save(self.output/"copertina.png")
            self.log(f"Screenshot acquisito, copertina {cover[2]-cover[0]} x {cover[3]-cover[1]}")
        except (ValueError,RuntimeError,OSError,KeyError,TypeError) as err:
            self.finish(False,"Screenshot non riuscito: "+str(err));return
        if self.offline:
            self.finish(True,"Scheda sintetica acquisita");return
        if not self.engine:
            self.finish(False,"Screenshot acquisito; motore OCR non disponibile");return
        self.phase="ocr"
        self.status.setText("Screenshot acquisito. Verifica del brano con OCR locale…")
        self.deadline.start(32000)
        self.ocr_diagnostics=[]
        self.pool=ThreadPoolExecutor(max_workers=1)
        self.future=self.pool.submit(read_automatic_beatport_pixels,image,text,cover,self.local,self.engine,self.ocr_diagnostics)
        self.ocr_poll=QTimer(self)
        self.ocr_poll.timeout.connect(self.check_ocr)
        self.ocr_poll.start(100)

    def check_ocr(self):
        if self.done or not self.future.done():return
        self.ocr_poll.stop()
        for entry in self.ocr_diagnostics:
            self.log("OCR: "+repr(entry))
        try:
            data,artwork=self.future.result()
        except ValueError as err:
            reason=str(err)
            transcript=" | ".join(x.replace("\n"," / ").strip() for x in self.ocr_diagnostics)
            message="Scheda "+str(len(self.visited))+": "+reason+(" — OCR: "+transcript[:650] if transcript else "")
            self.failures.append(message)
            # Other distinct visible releases are only useful if identity or
            # album mismatch. Never retry a site/load error or OCR engine error.
            if self.integrated and len(self.visited)<3 and reason in (
                "La release non corrisponde esattamente all'identità richiesta.",
                "Release diversa da quella già presente"):
                self.pool.shutdown(wait=False,cancel_futures=True)
                self.pool=None
                self.phase="search"
                self.status.setText("Scheda non corrispondente; ricerca di un'altra release…")
                self.deadline.start(12000)
                self.view.load(QUrl(self.search_url))
                return
            self.finish(False," || ".join(self.failures),"no_match");return
        except RuntimeError as err:
            self.finish(False,"OCR non disponibile: "+str(err));return
        (self.output/"risultato.json").write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
        if self.integrated:
            if artwork is None:
                (self.output/"copertina.png").unlink(missing_ok=True)
            else:
                artwork.save(self.output/"copertina.png")
        self.finish(True,f"Artista e titolo verificati | Etichetta: {data.get('label','—')} | Anno: {data.get('year','—')}")

    def finish(self,ok,message,outcome=None):
        if self.done:return
        self.done=True
        self.deadline.stop()
        self.poll.stop()
        if hasattr(self,"ocr_poll"):self.ocr_poll.stop()
        self.view.stop()
        self.log(("OK: " if ok else "STOP: ")+message)
        self.status.setText(("RIUSCITO — " if ok else "NON CONCLUSO — ")+message+"\nCartella risultati: "+str(self.output))
        if self.pool:self.pool.shutdown(wait=False,cancel_futures=True)
        if self.integrated:
            status=outcome or ("review" if ok else ("cancelled" if message=="Interrotto dall'utente" else "unavailable"))
            url=self.view.url().toString().split("?",1)[0].split("#",1)[0] if ok else ""
            (self.output/"status.json").write_text(json.dumps({"status":status,"message":message,"url":url},ensure_ascii=False),encoding="utf-8")
        if self.offline or self.integrated:
            QTimer.singleShot(0,lambda:self.app.exit(0 if ok else 1))

    def closeEvent(self,event):
        if not self.done:self.finish(False,"Interrotto dall'utente")
        event.accept()


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepared",type=Path)
    parser.add_argument("--self-test",type=Path,help="Render a synthetic release offline")
    parser.add_argument("--library-request",type=Path,help="Local request from Music Library")
    args=parser.parse_args(argv)
    if args.library_request:
        output=args.library_request.resolve().parent
        request=json.loads(args.library_request.read_text(encoding="utf-8"))
        local=request["local"]
        engine=ocr_engine(Path(request["engine_root"]))
    elif args.self_test:
        output=args.self_test
        output.mkdir(parents=True,exist_ok=True)
        local={"artist":"Artist","title":"Track"}
        engine=None
    else:
        if not args.prepared:parser.error("--prepared obbligatorio")
        from scripts.launch_trial import portable_paths, check_dependencies
        prepared,runtime,portable=portable_paths(args.prepared)
        if Path(sys.executable).resolve()!=runtime.resolve():
            parser.error("Usa il Python della precedente preparazione")
        check_dependencies(SOURCE/"requirements.txt")
        output=Path(tempfile.mkdtemp(prefix="Prova-Navigazione-",dir=SOURCE))
        local={"artist":"Nitrous Oxide & Tjam","title":"Different Places (Extended Mix)"}
        engine=ocr_engine(portable)
    app=QApplication([])
    app.setApplicationName("AudioStudioNavigationProbe")
    probe=Probe(app,output,local,engine,bool(args.self_test),bool(args.library_request))
    probe.show()
    QTimer.singleShot(0,probe.start)
    return app.exec()


if __name__=="__main__":
    sys.exit(main())
