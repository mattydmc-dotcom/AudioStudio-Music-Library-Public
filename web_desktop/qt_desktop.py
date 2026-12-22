import sys
import json
import tempfile, wave
from pathlib import Path
from PySide6.QtCore import QUrl, QTimer, QFile, QIODevice, QEvent
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QIcon
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEngineScript, QWebEnginePage
from PySide6.QtWebChannel import QWebChannel
from qt_backend import DesktopBridge
from qt_channel import AudioChannel, METHODS

class LocalPage(QWebEnginePage):
    def acceptNavigationRequest(self, url, kind, is_main_frame):
        return not is_main_frame or url.scheme() in ("file", "qrc", "about")

class AudioView(QWebEngineView):
    def eventFilter(self, watched, event):
        # Chromium receives native drops on its internal render widget.
        if event.type() in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
            if watched is self or (hasattr(watched, "parentWidget") and self.isAncestorOf(watched)):
                paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
                if paths:
                    if event.type() == QEvent.Type.Drop:
                        self.page().runJavaScript("window.audioNativeDrop && window.audioNativeDrop(" + json.dumps(paths) + ")")
                    event.acceptProposedAction()
                    return True
        return super().eventFilter(watched, event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.page().runJavaScript("window.audioNativeDrop && window.audioNativeDrop(" + json.dumps(paths) + ")")
            event.acceptProposedAction()
        else:
            super().dropEvent(event)

def main():
    if "--visual-child" in sys.argv:
        from scripts.visual_browser_probe import main as visual_main
        return visual_main(["--library-request",sys.argv[sys.argv.index("--visual-child")+1]])
    app = QApplication(sys.argv)
    view = AudioView()
    view.setAcceptDrops(True)
    page = LocalPage(view)
    view.setPage(page)
    # Never write test fixtures into the user\u0027s actual portable catalog.
    library_fixture = None
    if "--library-smoke-test" in sys.argv:
        import app_paths
        library_fixture = tempfile.TemporaryDirectory(prefix="audiostudio-library-smoke-")
        fixture_root = Path(library_fixture.name)
        app_paths.DATA = fixture_root / "data"
        fixture_audio = fixture_root / "audio"
        fixture_audio.mkdir()
        sample = fixture_audio / "MusicLibrarySmokeTrack.wav"
        with wave.open(str(sample), "wb") as w:
            w.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            w.writeframes(b"\x00\x00" * 8000)
    backend = DesktopBridge()
    backend._window = view
    adapter = AudioChannel(backend, page)
    channel = QWebChannel(page)
    channel.registerObject("audioBackend", adapter)
    page.setWebChannel(channel)
    resource = QFile(":/qtwebchannel/qwebchannel.js")
    if not resource.open(QIODevice.OpenModeFlag.ReadOnly):
        raise RuntimeError("QWebChannel resource unavailable")
    source = bytes(resource.readAll()).decode("utf-8")
    resource.close()
    source += """
new QWebChannel(qt.webChannelTransport, function(channel) {
  const bridge = channel.objects.audioBackend, pending = new Map();
  let seq = 0;
  bridge.completed.connect(function(id, raw) {
    const p = pending.get(id);
    if (!p) return;
    pending.delete(id);
    try {
      const result = JSON.parse(raw);
      if (result.ok) p.resolve(result.value);
      else p.reject(new Error(result.error));
    } catch (e) { p.reject(e); }
  });
  const api = {};
  for (const method of METHODS_PLACEHOLDER) {
    api[method] = (...args) => new Promise((resolve, reject) => {
      const id = String(++seq);
      pending.set(id, {resolve, reject});
      try { bridge.invoke(id, method, JSON.stringify(args)); }
      catch (e) { pending.delete(id); reject(e); }
    });
  }
  window.pywebview = {api};
  window.dispatchEvent(new Event('pywebviewready'));
});
""".replace("METHODS_PLACEHOLDER", json.dumps(sorted(METHODS)))
    script = QWebEngineScript()
    script.setName("AudioStudio compatibility bridge")
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
    script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
    script.setRunsOnSubFrames(False)
    script.setSourceCode(source)
    page.scripts().insert(script)
    root = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
    icon = QIcon(str(root / "web_desktop" / "assets" / "audiostudio.svg"))
    app.setWindowIcon(icon)
    view.setWindowIcon(icon)
    import app_paths
    view.setWindowTitle("AudioStudio — Music Library · Collaudo" if getattr(app_paths,"TRIAL_MODE",False) else "AudioStudio — Music Library")
    view.resize(1648, 920)
    view.setMinimumSize(1100, 680)
    entry = root / "web_desktop" / "music_library.html"
    live_script = QWebEngineScript()
    live_script.setName("Music Library live binding")
    live_script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
    live_script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
    live_script.setRunsOnSubFrames(False)
    live_source = (root / "web_desktop" / "music_library_live.js").read_text(encoding="utf-8")
    live_script.setSourceCode(live_source)
    page.scripts().insert(live_script)
    def install_library_drop_filter():
        target = view.focusProxy()
        if target is not None and target is not view:
            target.installEventFilter(view)
    view.loadFinished.connect(install_library_drop_filter)
    view.load(QUrl.fromLocalFile(str(entry)))
    view.show()
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            hwnd = wintypes.HWND(int(view.winId()))
            enabled = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(enabled), ctypes.sizeof(enabled))
        except (OSError, AttributeError):
            pass
    if "--library-smoke-test" in sys.argv:
        marker = Path(sys.argv[sys.argv.index("--library-smoke-test")+1])
        probe = """
        (() => {
          if (!window.pywebview?.api || !window.__musicLibraryStarted) return 'waiting';
          if (window.__libraryProbe) return window.__libraryProbe;
          window.__libraryProbe = 'pending';
          (async () => {
            const api = window.pywebview.api;
            for (const [tool,kind] of [["settings","discogs"],["filters","filters"],["storage","storage"]]) {
                const button=document.querySelector('[data-library-tool="'+tool+'"]');
                if(!button || button.tagName!=="BUTTON") throw Error("missing toolbar button: "+tool);
                button.click();
                let dialog;
                for(let i=0;i<60;i++){
                    dialog=document.querySelector('dialog[open][data-library-dialog="'+kind+'"]');
                    if(dialog)break;
                    await new Promise(resolve=>setTimeout(resolve,100));
                }
                if(!dialog)throw Error("toolbar dialog did not open: "+tool);
                dialog.close();
                await new Promise(resolve=>setTimeout(resolve,30));
            }
            if(document.querySelector("header > .window-controls"))throw Error("duplicate window controls");
            const analyze=document.querySelector('header > [data-library-tool="analyze"]');
            if(!analyze || analyze.textContent!=="Analizza" || !analyze.onclick)throw Error("missing Home Analyze command");

            const result = await api.library_tracks("", {}, "artist", false, 10, 0);
            if (!Array.isArray(result.items) || !Number.isInteger(result.total)) throw Error('catalog response');
            const imported = await api.library_import_folder(FIXTURE_AUDIO);
            if (imported.added !== 1 || imported.errors.length) throw Error('WAV import: '+JSON.stringify(imported));
            const tracks = await api.library_tracks("MusicLibrarySmokeTrack", {}, "artist", false, 10, 0);
            if (tracks.total !== 1 || tracks.items[0].rating !== 0 || tracks.items[0].bpm !== null || !tracks.items[0].available) throw Error('imported audio missing');
            const track = tracks.items[0];
            await api.library_update_metadata([track.id],{rating:4});
            const ratingPlaylist=document.querySelector('[data-rating-playlist="4"]');
            if(!ratingPlaylist)throw Error("rating playlist missing");
            ratingPlaylist.closest("details").open=true;
            ratingPlaylist.click();
            for(let i=0;i<60&&!ratingPlaylist.classList.contains("active");i++)await new Promise(resolve=>setTimeout(resolve,100));
            if(!ratingPlaylist.classList.contains("active"))throw Error("rating playlist not selected");
            const rated=await api.library_tracks("",{rating:4},"artist",false,10,0);
            if(!rated.items.some(item=>item.id===track.id))throw Error("rating filter missing track");
            document.querySelector("#nav button").click();
            await api.library_update_metadata([track.id],{rating:0});
            await api.library_set_tag([track.id], "revelation", true);
            const revelation = await api.library_tracks("", {revelation:true}, "artist", false, 10, 0);
            if (!revelation.items.some(item => item.id === track.id)) throw Error('Revelation must include unrated tracks');
            const monitor = await api.library_monitor_status();
            if (!Array.isArray(monitor.folders) || monitor.folders.length !== 1 || !Number.isInteger(monitor.revision)) throw Error('monitor response');
            const rows = document.getElementById('rows'), search = document.getElementById('search');
            if (!rows || !search) throw Error('library DOM');
            search.value = 'MusicLibrarySmokeTrack';
            search.dispatchEvent(new Event('input'));
            for (let i=0; i<50 && !rows.textContent.includes('MusicLibrarySmokeTrack'); i++) {
                await new Promise(resolve => setTimeout(resolve,100));
            }
            if (!rows.textContent.includes('MusicLibrarySmokeTrack')) throw Error('imported track not rendered');
            await api.library_monitor_remove(monitor.folders[0].path);
            if ((await api.library_monitor_status()).folders.length !== 0) throw Error('monitor removal');
            if ((await api.library_tracks("MusicLibrarySmokeTrack", {}, "artist", false, 10, 0)).total !== 1) throw Error('monitor removal removed audio');
            window.__libraryProbe = 'LIBRARY_READY';
          })().catch(e => window.__libraryProbe = 'ERROR: '+e.message);
          return window.__libraryProbe;
        })()
        """.replace("FIXTURE_AUDIO", json.dumps(str(fixture_audio)))
        def library_check():
            page.runJavaScript(probe, library_verified)
        def library_verified(value):
            if value == "LIBRARY_READY":
                marker.write_text(value, encoding="utf-8")
                app.quit()
            elif isinstance(value, str) and value.startswith("ERROR:"):
                marker.with_suffix(".log").write_text(value, encoding="utf-8")
                app.exit(1)
            else:
                QTimer.singleShot(500, library_check)
        QTimer.singleShot(500, library_check)
        QTimer.singleShot(60000, lambda: app.exit(1))
    app.aboutToQuit.connect(adapter.close)
    return app.exec()

if __name__ == "__main__":
    sys.exit(main())

