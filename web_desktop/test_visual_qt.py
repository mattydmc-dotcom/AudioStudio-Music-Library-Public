"""Offline Windows smoke: synthetic card rendered by Qt, not a third-party site."""
import base64
import io
import unittest
from unittest.mock import patch
from pathlib import Path
from PySide6.QtWidgets import QApplication,QDialog,QVBoxLayout
from PySide6.QtCore import QEventLoop,QTimer
from PySide6.QtWebEngineWidgets import QWebEngineView
from PIL import Image
from qt_visual_lookup import _javascript,_snapshot,GEOMETRY_SCRIPT,SCROLL_SCRIPT,_wait,RequestFilter,BEATPORT_GEOMETRY
from music_library.visual_metadata import locate_boxes,read_pixels,ocr_engine

class VisualQtTests(unittest.TestCase):
    def test_visual_channel_returns_before_nested_gui_work(self):
        app=QApplication.instance() or QApplication([])
        from qt_channel import AudioChannel
        class Backend:
            def library_visual_find(self,track_id):
                return {"track":track_id}
        channel=AudioChannel(Backend())
        responses=[]
        loop=QEventLoop()
        def received(identifier,payload):
            responses.append((identifier,payload))
            loop.quit()
        channel.completed.connect(received)
        try:
            channel.invoke("1","library_visual_find",'["sample"]')
            self.assertFalse(responses,"GUI must not block inside WebChannel slot")
            QTimer.singleShot(2000,loop.quit)
            loop.exec()
            self.assertEqual(len(responses),1)
            import json
            self.assertEqual(json.loads(responses[0][1]),{"ok":True,"value":{"track":"sample"}})
        finally:
            channel.workers.shutdown()
            channel.controls.shutdown()

    def test_independent_process_transport_and_terminal_states(self):
        import json,sys,tempfile
        from qt_visual_lookup import consult_beatport_process,_probe_result,_probe_command,LookupCancelled,SourceUnavailable,LookupNoMatch,beatport_link_script
        app=QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            program,args=_probe_command(root/"request.json")
            self.assertEqual(program,sys.executable)
            self.assertIn("--library-request",args)
            # Exercise the actual QProcess transport with a local synthetic child.
            script=root/"fixture_child.py"
            script.write_text(
                "import json,sys\nfrom pathlib import Path\nfrom PIL import Image\n"
                "p=Path(sys.argv[1]); request=json.loads(p.read_text(encoding='utf-8')); d=p.parent\n"
                "assert request['local']['title']=='Track (Extended Mix)'\n"
                "(d/'status.json').write_text(json.dumps({'status':'review','url':'https://www.beatport.com/it/release/track/123'}))\n"
                "(d/'risultato.json').write_text(json.dumps({'artist':'Artist','album':'Track','label':'Fixture Label','year':2026,'_mix_unverified':True}))\n"
                "Image.new('RGB',(180,180),'blue').save(d/'copertina.png')\n",encoding="utf-8")
            with patch("qt_visual_lookup._probe_command",side_effect=lambda request:
                       (sys.executable,[str(script),str(request)])):
                data,cover,url=consult_beatport_process(None,{"artist":"Artist","title":"Track (Extended Mix)"},root)
            self.assertEqual(data["year"],2026)
            self.assertEqual(cover.size,(180,180))
            self.assertTrue(url.endswith("/123"))
            self.assertTrue(data["_mix_unverified"])
            for state,exception in (("cancelled",LookupCancelled),("unavailable",SourceUnavailable)):
                (root/"status.json").write_text(json.dumps({"status":state}),encoding="utf-8")
                with self.assertRaises(exception):
                    _probe_result(root,1)
            (root/"status.json").write_text(json.dumps({"status":"no_match"}),encoding="utf-8")
            with self.assertRaises(LookupNoMatch):
                _probe_result(root,1)
            self.assertIn('["123"]',beatport_link_script(0,["123"]))
            (root/"status.json").write_text(json.dumps({"status":"review","url":"https://example.test/invalid"}),encoding="utf-8")
            with self.assertRaises(SourceUnavailable):
                _probe_result(root,0)

    def test_localized_navigation_and_diagnostics_api(self):
        app=QApplication.instance() or QApplication([])
        from PySide6.QtCore import QUrl
        from PySide6.QtWebEngineCore import QWebEnginePage,QWebEngineProfile,QWebEngineLoadingInfo
        from qt_visual_lookup import LookupPage
        profile=QWebEngineProfile()
        page=LookupPage(profile,None,"beatport")
        kind=QWebEnginePage.NavigationType.NavigationTypeLinkClicked
        try:
            self.assertTrue(page.acceptNavigationRequest(QUrl("https://www.beatport.com/it/search?q=Track"),kind,True))
            self.assertTrue(page.acceptNavigationRequest(QUrl("https://www.beatport.com/it/release/track/123"),kind,True))
            self.assertFalse(page.acceptNavigationRequest(QUrl("https://www.beatport.com/it/track/track/123"),kind,True))
            self.assertFalse(page.acceptNavigationRequest(QUrl("https://www.beatport.com/it/release/track/123"),kind,False))
            self.assertTrue(hasattr(page,"loadingChanged"))
            self.assertTrue(hasattr(QWebEngineLoadingInfo.LoadStatus,"LoadFailedStatus"))
            self.assertTrue(hasattr(QWebEngineLoadingInfo,"errorString"))
        finally:
            page.deleteLater()
            app.processEvents()

    def test_rendered_card_geometry_and_screenshot(self):
        app=QApplication.instance() or QApplication([])
        dialog=QDialog()
        layout=QVBoxLayout(dialog)
        view=QWebEngineView(dialog)
        layout.addWidget(view)
        dialog.resize(1000,700)
        dialog.show()
        # Validate the request filter's enum symbols on the packaged Qt version.
        from PySide6.QtWebEngineCore import QWebEngineUrlRequestInfo
        for name in ("ResourceTypeMainFrame","ResourceTypeStylesheet","ResourceTypeScript",
                     "ResourceTypeImage","ResourceTypeFontResource","ResourceTypeFavicon"):
            self.assertTrue(hasattr(QWebEngineUrlRequestInfo.ResourceType,name),name)
        img=Image.new("RGB",(240,240),(27,80,150))
        img.paste((130,20,45),(0,0,85,85))
        mem=io.BytesIO();img.save(mem,"PNG")
        data=base64.b64encode(mem.getvalue()).decode("ascii")
        html="""<html><body style='margin:20px;background:#d8e6e3;font:18px Arial'>
          <div id='new-music1' style='width:820px;height:240px;background:white;display:flex'>
          <img width='240' height='240' src='data:image/png;base64,IMAGE'>
          <div style='padding:7px;line-height:30px'>Artist: Artist<br>Title: Track<br>
          Label: Exact Label<br>Catalog: AB123<br>Released: 18.12.2026<br>Type: Single<br>Genre: Trance</div>
          </div></body></html>""".replace("IMAGE",data)
        loaded=[];loop=QEventLoop()
        def done(ok):
            loaded.append(ok);loop.quit()
        view.loadFinished.connect(done)
        view.setHtml(html)
        QTimer.singleShot(10000,loop.quit)
        if not loaded:loop.exec()
        try:
            self.assertTrue(loaded and loaded[-1])
            _wait(500)
            self.assertTrue(_javascript(view.page(),SCROLL_SCRIPT.replace("INDEX","0"),dialog))
            geometry=_javascript(view.page(),GEOMETRY_SCRIPT.replace("INDEX","0"),dialog)
            self.assertIsNotNone(geometry)
            image=_snapshot(view)
            text,cover=locate_boxes(geometry,image.size)
            pixel=image.crop(cover).resize((1,1)).getpixel((0,0))
            self.assertGreater(pixel[2],pixel[0],pixel)
            # Server runners may lack Windows client OCR language packs.
            engine=ocr_engine(Path(__file__).resolve().parents[1])
            if not engine:
                print("OCR engine unavailable on runner; rendered screenshot verified")
            else:
                try:
                    metadata,artwork=read_pixels(image,text,cover,{"artist":"Artist","title":"Track"},engine)
                except RuntimeError as err:
                    print("OCR not available on runner:",err)
                else:
                    self.assertEqual(metadata["label"],"Exact Label")
                    self.assertEqual(metadata["year"],2026)
                    self.assertIsNotNone(artwork)
        finally:
            dialog.close()
            app.processEvents()

    def test_rendered_beatport_header(self):
        app=QApplication.instance() or QApplication([])
        dialog=QDialog()
        layout=QVBoxLayout(dialog)
        view=QWebEngineView(dialog)
        layout.addWidget(view)
        dialog.resize(1000,700)
        dialog.show()
        img=Image.new("RGB",(240,240),(27,80,150))
        img.paste((130,20,45),(0,0,85,85))
        mem=io.BytesIO();img.save(mem,"PNG")
        data=base64.b64encode(mem.getvalue()).decode("ascii")
        html="""<html><body style='margin:20px;background:#252525;color:white;font:18px Arial'>
          <main id='main-content' style='display:flex;gap:14px'>
          <img width='240' height='240' src='data:image/png;base64,IMAGE'>
          <div style='padding:8px;line-height:30px'><h1 style='margin:0;font: bold 28px/42px Arial'>Track</h1>
          <div style='font-weight:bold'>Artist</div><div>Release Date 2026-12-11</div><div>Label Exact Label</div><div>Catalog AB123</div></div>
          </main></body></html>""".replace("IMAGE",data)
        loaded=[];loop=QEventLoop()
        def done(ok):
            loaded.append(ok);loop.quit()
        view.loadFinished.connect(done)
        view.setHtml(html)
        QTimer.singleShot(10000,loop.quit)
        if not loaded:loop.exec()
        try:
            self.assertTrue(loaded and loaded[-1])
            _wait(500)
            geometry=_javascript(view.page(),BEATPORT_GEOMETRY,dialog)
            self.assertIsNotNone(geometry)
            image=_snapshot(view)
            text,cover=locate_boxes(geometry,image.size)
            pixel=image.crop(cover).resize((1,1)).getpixel((0,0))
            self.assertGreater(pixel[2],pixel[0],pixel)
            engine=ocr_engine(Path(__file__).resolve().parents[1])
            if engine:
                try:
                    from music_library.visual_metadata import recognize
                    def trace(file,ocr):
                        result=recognize(file,ocr)
                        print("OCR synthetic Beatport:",repr(result))
                        return result
                    with patch("music_library.visual_metadata.recognize",side_effect=trace):
                        metadata,artwork=read_pixels(image,text,cover,{"artist":"Artist","title":"Track"},engine,"beatport")
                except RuntimeError as err:
                    print("OCR unavailable:",err)
                else:
                    self.assertEqual(metadata["label"],"Exact Label")
                    self.assertEqual(metadata["year"],2026)
                    self.assertTrue(metadata["_mix_unverified"])
        finally:
            dialog.close()
            app.processEvents()

if __name__=="__main__":
    unittest.main()
