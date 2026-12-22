"""Isolated visible browser for personal, user-initiated catalogue consultation."""
import io
import base64
import json
import sys
import tempfile
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtCore import QBuffer, QIODevice, QEventLoop, QTimer, QUrl, QProcess
from PySide6.QtWidgets import QApplication, QDialog, QVBoxLayout, QLabel, QLineEdit, QPushButton, QDialogButtonBox
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile,
    QWebEngineUrlRequestInterceptor, QWebEngineUrlRequestInfo, QWebEngineSettings, QWebEngineLoadingInfo)
from PIL import Image
from music_library.visual_metadata import (allowed_url, search_url, locate_boxes,
    read_pixels, MAX_CARDS, beatport_search_url, beatport_release_url, beatport_search_page, screenshot_header_boxes)


class LookupUnavailable(RuntimeError):
    pass


class SourceUnavailable(LookupUnavailable):
    """The source did not load; no retry or bypass is attempted."""


class RequestFilter(QWebEngineUrlRequestInterceptor):
    def __init__(self,parent,source="elektrobeats"):
        super().__init__(parent)
        self.source=source

    def interceptRequest(self, info):
        kind=QWebEngineUrlRequestInfo.ResourceType
        permitted={kind.ResourceTypeMainFrame,kind.ResourceTypeStylesheet,
                   kind.ResourceTypeScript,kind.ResourceTypeImage,
                   kind.ResourceTypeFontResource,kind.ResourceTypeFavicon}
        if (not allowed_url(info.requestUrl().toString(),self.source,info.resourceType()==kind.ResourceTypeImage) or
                info.resourceType() not in permitted or bytes(info.requestMethod())!=b"GET"):
            info.block(True)


class LookupPage(QWebEnginePage):
    def __init__(self,profile,parent,source="elektrobeats"):
        super().__init__(profile,parent)
        self.source=source

    def acceptNavigationRequest(self,url,kind,is_main_frame):
        if not is_main_frame:
            return False
        if self.source=="beatport":
            return beatport_search_page(url.toString()) or beatport_release_url(url.toString())
        return allowed_url(url.toString()) and url.path()=="/music"

    def createWindow(self,kind):
        return None


# Only inspect layout rectangles; never read page text, image URLs, HTML or
# hidden data. All metadata and all cover pixels come from the rendered view.
SCROLL_SCRIPT = """
(index => {
 const cards = [...document.querySelectorAll('[id^="new-music"]')];
 if (!cards[index]) return false;
 cards[index].scrollIntoView({block:'center',behavior:'instant'});
 return true;
})(INDEX)
"""
GEOMETRY_SCRIPT = """
(index => {
 const card = [...document.querySelectorAll('[id^="new-music"]')][index];
 if (!card) return null;
 const images = [...card.querySelectorAll('img')].map(img => ({
   img, rect:img.getBoundingClientRect()
 })).filter(({img,rect:r}) => img.complete && img.naturalWidth>0 &&
   r.width>=100 && Math.abs(r.width-r.height)<=2 &&
   r.left>=0 && r.top>=0 && r.right<=innerWidth && r.bottom<=innerHeight);
 if (images.length!==1) return null;
 const r=images[0].rect, outer=card.getBoundingClientRect();
 const end=Math.min(innerWidth,outer.right)-4;
 if(end-r.right<180)return null;
 return {viewport:[innerWidth,innerHeight],
   cover:[r.left,r.top,r.right,r.bottom],
   text:[r.right+2,r.top,end,r.bottom]};
})(INDEX)
"""



# Only navigate a visible release link, then delimit the visual header using
# its heading and square cover. No metadata or image URLs are read.
BEATPORT_LINK = r"""
((index,excluded) => {
 const main=document.querySelector('#main-content') || document.querySelector('main');
 if(!main)return false;
 const seen=new Set(), links=[];
 for(const a of main.querySelectorAll('a[href]')){
   if(a.origin!==location.origin||!/^\/(?:en\/|it\/|es\/|fr\/|de\/|ja\/|nl\/|pt\/)?release\/[a-zA-Z0-9_-]+\/[0-9]+\/?$/.test(a.pathname))continue;
   if(excluded.includes(a.pathname.split('/').filter(Boolean).pop()))continue;
   const r=a.getBoundingClientRect();
   if(r.width<10||r.height<10||getComputedStyle(a).visibility!=='visible'||seen.has(a.pathname))continue;
   seen.add(a.pathname);links.push(a);
 }
 const a=links[index];
 if(!a)return false;
 a.scrollIntoView({block:'center',inline:'nearest',behavior:'instant'});
 const r=a.getBoundingClientRect();
 if(r.left<0||r.right>innerWidth||r.top<0||r.bottom>innerHeight)return false;
 // The link must actually be visible, not behind a consent dialog.
 if(!a.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)))return false;
 setTimeout(()=>location.assign(a.href),100);
 return true;
})(INDEX,EXCLUDED)
"""


def beatport_link_script(index=0, excluded=()):
    return BEATPORT_LINK.replace("INDEX",str(index)).replace("EXCLUDED",json.dumps(list(excluded)))


BEATPORT_GEOMETRY = """
(() => {
 const main=document.querySelector('#main-content') || document.querySelector('main');
 if(!main)return null;
 const h=main.querySelector('h1');
 if(!h)return null;
 const hr=h.getBoundingClientRect();
 const images=[...main.querySelectorAll('img')].map(img=>({img,r:img.getBoundingClientRect()}))
   .filter(({img,r})=>img.complete&&img.naturalWidth>0&&r.width>=100&&
      Math.abs(r.width-r.height)<=2&&r.left>=0&&r.right<=innerWidth&&r.top>=0&&
      r.bottom<=innerHeight&&r.right<=hr.left+2&&hr.top>=r.top&&hr.top<r.bottom);
 if(images.length!==1)return null;
 const r=images[0].r;
 if(!images[0].img.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2)))return null;
 const x=Math.max(r.right+1,hr.left-2);
 const end=Math.min(innerWidth-16,x+700);
 if(end-x<180)return null;
 return {viewport:[innerWidth,innerHeight],cover:[r.left,r.top,r.right,r.bottom],
         text:[x,r.top,end,r.bottom]};
})()
"""

def _wait(milliseconds):
    loop=QEventLoop()
    QTimer.singleShot(milliseconds,loop.quit)
    loop.exec()


def _javascript(page,script,dialog,timeout=3000):
    loop=QEventLoop()
    result=[]
    def received(value):
        result.append(value)
        loop.quit()
    page.runJavaScript('JSON.stringify(('+script.strip()+'))',received)
    QTimer.singleShot(timeout,loop.quit)
    dialog.finished.connect(loop.quit)
    if not result and dialog.isVisible():
        loop.exec()
    dialog.finished.disconnect(loop.quit)
    if not dialog.isVisible():
        raise LookupUnavailable("Consultazione interrotta")
    if not result:
        raise LookupUnavailable("Pagina non pronta")
    try:
        return json.loads(result[0])
    except (TypeError,ValueError) as exc:
        raise LookupUnavailable('Geometria della pagina non disponibile') from exc


def _snapshot(view):
    pix=view.grab()
    if pix.isNull():
        raise LookupUnavailable("Non è stato possibile acquisire la pagina")
    buffer=QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not pix.save(buffer,"PNG"):
        raise LookupUnavailable("Screenshot non disponibile")
    return Image.open(io.BytesIO(bytes(buffer.data()))).convert("RGB")


def consult(parent,local,engine,source="elektrobeats"):
    url=(beatport_search_url if source=="beatport" else search_url)(local["artist"],local["title"])
    name="Beatport" if source=="beatport" else "Elektrobeats"
    dialog=QDialog(parent)
    dialog.setWindowTitle("AudioStudio — Consultazione visuale")
    dialog.resize(1320 if source=="beatport" else 1160,820 if source=="beatport" else 800)
    dialog.setStyleSheet("QDialog{background:#20383e;color:#edf4f5} QLabel{color:#edf4f5;padding:8px}")
    layout=QVBoxLayout(dialog)
    label=QLabel(f"Consultazione {name} · sola lettura · chiudi per interrompere")
    layout.addWidget(label)
    view=QWebEngineView(dialog)
    layout.addWidget(view)
    profile=QWebEngineProfile(dialog) # temporary, no shared cookies or channel
    profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
    interceptor=RequestFilter(profile,source)
    profile.setUrlRequestInterceptor(interceptor)
    profile.downloadRequested.connect(lambda download: download.cancel())
    page=LookupPage(profile,view,source)
    view.setPage(page)
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows,False)
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture,True)
    page.settings().setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled,False)
    view.setZoomFactor(1)
    failure=[]
    def loading_changed(info):
        if info.status()==QWebEngineLoadingInfo.LoadStatus.LoadStartedStatus:
            failure.clear()
        elif info.status()==QWebEngineLoadingInfo.LoadStatus.LoadFailedStatus:
            failure[:] = [f"{info.errorDomain().name} {info.errorCode()}: {info.errorString()[:160]}"]
    page.loadingChanged.connect(loading_changed)
    dialog.show()
    try:
        def load(destination):
            loop=QEventLoop()
            loaded=[]
            def ready(ok):
                loaded.append(ok)
                loop.quit()
            view.loadFinished.connect(ready)
            dialog.finished.connect(loop.quit)
            view.load(QUrl(destination))
            QTimer.singleShot(15000,loop.quit)
            if not loaded and dialog.isVisible():
                loop.exec()
            view.loadFinished.disconnect(ready)
            dialog.finished.disconnect(loop.quit)
            if not dialog.isVisible():
                raise LookupUnavailable("Consultazione interrotta")
            if not loaded or not loaded[-1]:
                raise SourceUnavailable(f"{name}: "+(failure[-1] if failure else ("caricamento non riuscito" if loaded else "tempo di caricamento superato")))
            _wait(700)
        load(url)
        for index in range(MAX_CARDS if source=="elektrobeats" else 3):
            if not dialog.isVisible():
                raise LookupUnavailable("Consultazione interrotta")
            if source=="beatport":
                if index:
                    load(url)
                # The public search page is rendered; no private catalogue API.
                if not _javascript(page,beatport_link_script(index),dialog):
                    break
                for _ in range(50):
                    if not dialog.isVisible():
                        raise LookupUnavailable("Consultazione interrotta")
                    if beatport_release_url(view.url().toString()):
                        break
                    _wait(100)
                else:
                    raise SourceUnavailable("Scheda Beatport non raggiungibile")
                # Wait until the actual release header is rendered. A changed URL
                # alone does not establish a successful page load.
                geometry=None
                for _ in range(10):
                    if failure:
                        raise SourceUnavailable("Beatport: "+failure[-1])
                    geometry=_javascript(page,BEATPORT_GEOMETRY,dialog)
                    if geometry:break
                    _wait(300)
            else:
                if not _javascript(page,SCROLL_SCRIPT.replace("INDEX",str(index)),dialog):
                    break
                _wait(400)
                geometry=_javascript(page,GEOMETRY_SCRIPT.replace("INDEX",str(index)),dialog)
            if not geometry:
                continue
            image=_snapshot(view)
            try:
                text_box,cover_box=locate_boxes(geometry,image.size)
            except (ValueError,KeyError,TypeError):
                continue
            # Keep the window responsive while the offline OCR process runs.
            with ThreadPoolExecutor(max_workers=1) as pool:
                future=pool.submit(read_pixels,image,text_box,cover_box,local,engine,source)
                while not future.done():
                    _wait(100)
                if not dialog.isVisible():
                    raise LookupUnavailable("Consultazione interrotta")
                try:
                    data,artwork=future.result()
                except ValueError:
                    continue
                except RuntimeError as err:
                    raise LookupUnavailable(str(err)) from err
            return data,artwork,("https://www.beatport.com"+view.url().path()) if source=="beatport" else url
        return None
    finally:
        view.stop()
        dialog.close()
        # Explicitly destroy the page before its off-the-record profile.
        page.deleteLater()
        dialog.deleteLater()


class LookupCancelled(LookupUnavailable):
    pass


class LookupNoMatch(LookupUnavailable):
    pass


def _probe_command(request):
    if getattr(sys,"frozen",False):
        return sys.executable,["--visual-child",str(request)]
    source=Path(__file__).resolve().parents[1]
    return sys.executable,["-I",str(source/"scripts"/"visual_browser_probe.py"),"--library-request",str(request)]


def _probe_result(output, exit_code):
    status=json.loads((output/"status.json").read_text(encoding="utf-8"))
    kind=status.get("status")
    if kind=="cancelled":
        raise LookupCancelled("Consultazione interrotta")
    if kind=="no_match":
        raise LookupNoMatch(str(status.get("message","Nessuna corrispondenza visiva certa.")))
    if kind!="review" or exit_code!=0:
        raise SourceUnavailable("Beatport: "+str(status.get("message","consultazione non riuscita")))
    url=status.get("url","")
    if not beatport_release_url(url):
        raise SourceUnavailable("Scheda Beatport non verificata")
    data=json.loads((output/"risultato.json").read_text(encoding="utf-8"))
    if not isinstance(data,dict):
        raise SourceUnavailable("Risposta visuale non valida")
    if data.get("_visual_unverified") and (output/"intestazione.png").is_file():
        with Image.open(output/"intestazione.png") as header:
            if 100<=header.height<=4096 and header.width<=8192:
                header=header.convert("RGB")
                header.thumbnail((1100,500))
                buffer=io.BytesIO()
                header.save(buffer,"JPEG",quality=90)
                data["_header_preview"]="data:image/jpeg;base64,"+base64.b64encode(buffer.getvalue()).decode("ascii")
    artwork=None
    cover_path=output/"copertina.png"
    if cover_path.is_file():
        with Image.open(cover_path) as image:
            if image.width==image.height and 100<=image.width<=4096:
                artwork=image.convert("RGB")
    return data,artwork,url


def consult_beatport_process(parent,local,engine_root):
    """Reuse the independently tested browser with isolated temporary IPC."""
    with tempfile.TemporaryDirectory(prefix="audiostudio-visual-") as directory:
        output=Path(directory)
        request=output/"request.json"
        identity={key:local.get(key) for key in ("artist","title","album","label","year")}
        request.write_text(json.dumps({"local":identity,"engine_root":str(engine_root)},
                                     ensure_ascii=False),encoding="utf-8")
        program,args=_probe_command(request)
        process=QProcess()
        loop=QEventLoop()
        timeout=QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        process.finished.connect(loop.quit)
        process.errorOccurred.connect(loop.quit)
        process.start(program,args)
        timeout.start(150000)
        if process.state()!=QProcess.ProcessState.NotRunning:
            loop.exec()
        timeout.stop()
        if process.state()!=QProcess.ProcessState.NotRunning:
            process.kill()
            process.waitForFinished(3000)
            raise SourceUnavailable("Beatport: tempo di consultazione superato")
        try:
            if process.exitStatus()!=QProcess.ExitStatus.NormalExit:
                raise SourceUnavailable("Processo Beatport terminato in modo anomalo")
            return _probe_result(output,process.exitCode())
        except (OSError,ValueError,TypeError) as exc:
            raise SourceUnavailable("Beatport: risposta del browser non disponibile") from exc


def consult_clipboard(parent,local,engine):
    """Offline fallback: user supplies the release URL and manually captured header.
    No connection to the site, no screen capture outside the explicit user action."""
    dialog=QDialog(parent)
    dialog.setWindowTitle("AudioStudio — Screenshot Beatport")
    dialog.resize(640,300)
    layout=QVBoxLayout(dialog)
    label=QLabel("1. Incolla il link della release Beatport.\n"
                 "2. In Chrome premi Win+Maiusc+S e ritaglia solo l’intestazione: "
                 "parti dall’angolo superiore sinistro della copertina; termina alla destra "
                 "del testo, all’altezza del bordo inferiore della copertina.\n"
                 "3. Torna qui e premi Leggi screenshot.")
    label.setWordWrap(True)
    layout.addWidget(label)
    address=QLineEdit(dialog)
    address.setPlaceholderText("https://www.beatport.com/it/release/…")
    layout.addWidget(address)
    feedback=QLabel("")
    feedback.setWordWrap(True)
    from PySide6.QtCore import Qt
    feedback.setTextFormat(Qt.TextFormat.PlainText)
    feedback.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    layout.addWidget(feedback)
    buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel,dialog)
    read=buttons.addButton("Leggi screenshot",QDialogButtonBox.ButtonRole.ActionRole)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    result=[]
    def capture():
        url=address.text().strip()
        if not beatport_release_url(url):
            feedback.setText("Inserisci il link completo della release Beatport.")
            return
        qimage=QApplication.clipboard().image()
        if qimage.isNull():
            feedback.setText("Nessuna immagine negli appunti. Usa Win+Maiusc+S per ritagliarla.")
            return
        diagnostic=[]
        try:
            text_box,cover_box=screenshot_header_boxes((qimage.width(),qimage.height()))
            buffer=QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            if not qimage.save(buffer,"PNG"):
                raise ValueError("Screenshot non leggibile")
            image=Image.open(io.BytesIO(bytes(buffer.data()))).convert("RGB")
            read.setEnabled(False)
            feedback.setText("Lettura locale in corso…")
            with ThreadPoolExecutor(max_workers=1) as pool:
                future=pool.submit(read_pixels,image,text_box,cover_box,local,engine,"beatport",diagnostic)
                while not future.done():
                    _wait(100)
                if not dialog.isVisible():
                    return
                data,cover=future.result()
            result.append((data,cover,url.split("?",1)[0].split("#",1)[0]))
            dialog.accept()
        except (ValueError,RuntimeError,OSError) as exc:
            feedback.setText(str(exc)+" — verifica il ritaglio o la corrispondenza del brano."
                             +("\n\nTesto letto (solo locale):\n"+diagnostic[0] if diagnostic else ""))
        finally:
            read.setEnabled(True)
    read.clicked.connect(capture)
    dialog.exec()
    dialog.deleteLater()
    return result[0] if result else None
