"""Isolated visible browser for personal, user-initiated catalogue consultation."""
import io
import json
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtCore import QBuffer, QIODevice, QEventLoop, QTimer, QUrl
from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile,
    QWebEngineUrlRequestInterceptor, QWebEngineUrlRequestInfo, QWebEngineSettings)
from PIL import Image
from music_library.visual_metadata import (allowed_url, search_url, locate_boxes,
    read_pixels, MAX_CARDS, beatport_search_url, beatport_release_url)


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
            return allowed_url(url.toString(),"beatport") and (url.path()=="/search" or beatport_release_url(url.toString()))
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
BEATPORT_LINK = """
(index => {
 const main=document.querySelector('#main-content') || document.querySelector('main');
 if(!main)return false;
 const seen=new Set(), links=[];
 for(const a of main.querySelectorAll('a[href^="/release/"],a[href^="https://www.beatport.com/release/"]')){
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
})(INDEX)
"""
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
                raise SourceUnavailable(f"{name} non raggiungibile")
            _wait(700)
        load(url)
        for index in range(MAX_CARDS if source=="elektrobeats" else 3):
            if not dialog.isVisible():
                raise LookupUnavailable("Consultazione interrotta")
            if source=="beatport":
                if index:
                    load(url)
                # The public search page is rendered; no private catalogue API.
                if not _javascript(page,BEATPORT_LINK.replace("INDEX",str(index)),dialog):
                    break
                for _ in range(50):
                    if not dialog.isVisible():
                        raise LookupUnavailable("Consultazione interrotta")
                    if beatport_release_url(view.url().toString()):
                        break
                    _wait(100)
                else:
                    raise SourceUnavailable("Scheda Beatport non raggiungibile")
                _wait(1200)
                geometry=_javascript(page,BEATPORT_GEOMETRY,dialog)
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
