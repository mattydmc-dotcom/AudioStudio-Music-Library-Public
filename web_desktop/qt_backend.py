from pathlib import Path
import subprocess, json, shutil, tempfile, base64, threading
from app_paths import ROOT
from PySide6.QtWidgets import QFileDialog

def resolve_ffmpeg():
    for candidate in (ROOT / "Engine" / "ffmpeg.exe", ROOT / "Engine" / "ffmpeg"):
        if candidate.is_file():
            return str(candidate)
    return shutil.which("ffmpeg")


class DesktopBridge:
    def _library_api(self):
        from app_paths import DATA
        from music_library.desktop_api import LibraryDesktopAPI
        if not hasattr(self, '_music_library_api'):
            self._music_library_api = LibraryDesktopAPI(DATA / 'music_library' / 'catalog.sqlite')
        return self._music_library_api

    def _library_monitor(self):
        from app_paths import DATA
        from music_library.monitored_folders import MonitoredFolders
        if not hasattr(self, "_music_monitor"):
            self._music_monitor = MonitoredFolders(self._library_api().model.catalog,
                                                   DATA / "music_library" / "covers",
                                                   on_added=self._enrichment().enqueue_import)
        return self._music_monitor

    def _enrichment(self):
        from app_paths import DATA
        from music_library.auto_enrichment import AutoEnrichment
        if not hasattr(self, "_auto_enrichment"):
            probe = next((str(p) for p in (ROOT / "Engine" / "ffprobe.exe", ROOT / "Engine" / "ffprobe") if p.is_file()), None) or shutil.which("ffprobe")
            service=self._ai_completion_service()
            self._auto_enrichment = AutoEnrichment(self._library_api().model.catalog,
                    DATA / "music_library" / "covers", resolve_ffmpeg(), probe, web_session=self._web_session(),
                    ai_completion=service,provider=service.artwork.musicbrainz,
                    coverart_provider=service.artwork.archive)
        return self._auto_enrichment

    def library_enrichment_status(self):
        return self._enrichment().snapshot()

    def library_scan_start(self, use_ai=False, ai_limit=10, track_ids=None):
        return self._enrichment().scan_start(use_ai,ai_limit,track_ids)

    def library_scan_status(self):
        return self._enrichment().scan_status()

    def library_enrichment_verify(self, source="musicbrainz"):
        return self._enrichment().verify_online(source)

    def library_enrichment_configure(self, paused=None, online=None, retry=False, itunes=None, coverart=None):
        return self._enrichment().configure(paused, online, retry, itunes, coverart)

    def library_import_ai_configure(self, enabled):
        return self._enrichment().configure_import_ai(enabled)

    def library_enrichment_close(self):
        if hasattr(self, "_auto_enrichment"):
            self._auto_enrichment.close()

    def library_visual_find(self, track_id, screenshot=False):
        """One user-initiated read-only consultation; the source has no local bridge."""
        from music_library.visual_metadata import ocr_engine, prepare_proposal, public_proposal
        from music_library.metadata_overrides import effective, web_missing
        from qt_visual_lookup import consult_beatport_process, consult_clipboard, LookupUnavailable, SourceUnavailable, LookupCancelled, LookupNoMatch
        from uuid import uuid4
        if getattr(self,"_visual_busy",False):
            return {"status":"unavailable","message":"Consultazione già in corso"}
        self._visual_busy=True
        try:
            catalog=self._library_api().model.catalog
            local=effective(catalog,track_id)
            missing=web_missing(catalog,track_id)
            if not missing["missing"] and not missing["missing_cover"]:
                return {"status":"complete"}
            engine=ocr_engine(ROOT)
            if not engine:
                return {"status":"unavailable","message":"OCR locale non disponibile"}
            if type(screenshot) is not bool:
                raise ValueError("Modalità di consultazione non valida")
            self._visual_pending=None
            try:
                if screenshot:
                    match=consult_clipboard(self._window,local,engine)
                    if match is None:
                        return {"status":"cancelled"}
                else:
                    match=consult_beatport_process(self._window,local,ROOT)
            except LookupCancelled:
                return {"status":"cancelled"}
            except LookupNoMatch as exc:
                return {"status":"no_match","manual_screenshot":True,"message":str(exc)}
            except SourceUnavailable as exc:
                return {"status":"unavailable","message":str(exc),"manual_screenshot":True}
            except LookupUnavailable as exc:
                return {"status":"unavailable","message":str(exc)}
            if match is None:
                return {"status":"no_match","manual_screenshot":True}
            data,cover,url=match
            proposal=prepare_proposal(catalog,track_id,data,cover,url,local)
            if not proposal["changes"] and not proposal["artwork"]:
                if data.get("_visual_unverified"):
                    return {"status":"no_match","manual_screenshot":True,"message":data.get("_review_reason","Nessun dato leggibile")}
                return {"status":"complete"}
            review_id=uuid4().hex
            # At most one proposal is retained, no images persisted until confirmation.
            self._visual_pending=(review_id,proposal)
            return {"status":"review","id":review_id,**public_proposal(proposal)}
        finally:
            self._visual_busy=False

    def library_visual_confirm(self, review_id, fields, cover):
        from app_paths import DATA
        from music_library.visual_metadata import confirm_proposal
        pending=getattr(self,"_visual_pending",None)
        if not pending or pending[0]!=review_id:
            raise ValueError("Proposta scaduta: ripetere l'analisi")
        result=confirm_proposal(self._library_api().model.catalog,pending[1],fields,cover,
                                DATA/"music_library"/"covers")
        self._visual_pending=None
        return result

    def library_web_search(self, track_id, source="web"):
        from urllib.parse import urlencode
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from music_library.metadata_overrides import effective
        sites = {"web":"", "beatport":"site:beatport.com", "traxsource":"site:traxsource.com", "bandcamp":"site:bandcamp.com", "covers":"cover artwork"}
        if source not in sites:
            raise ValueError("Fonte non valida")
        row=effective(self._library_api().model.catalog,track_id)
        query=" ".join(x for x in (row["artist"],row["title"],sites[source]) if x)
        if not QDesktopServices.openUrl(QUrl("https://www.google.com/search?"+urlencode({"q":query, **({"tbm":"isch"} if source=="covers" else {})}))):
            raise RuntimeError("Impossibile aprire il browser")
        return True

    def _web_session(self):
        from music_library.web_search_provider import WebSearchSession
        if not hasattr(self, "_web_search_session"):
            self._web_search_session=WebSearchSession()
        return self._web_search_session

    def library_web_status(self):
        return self._web_session().status()

    def library_web_configure(self, token, provider="brave"):
        return self._web_session().configure(token,provider)

    def library_web_background_start(self, auto_label=False):
        state=self._web_session().background_start(auto_label=auto_label)
        self._enrichment()._wake.set()
        return state

    def library_web_background_stop(self):
        return self._web_session().background_stop()

    def library_web_pending_list(self):
        return self._web_session().pending_list()

    def library_web_pending(self, track_id):
        from music_library.metadata_overrides import web_missing
        row=web_missing(self._library_api().model.catalog,track_id)
        return self._web_session().pending(track_id,row["artist"],row["title"])

    def library_web_dismiss(self, track_id):
        return self._web_session().dismiss(track_id)

    def library_web_find(self, track_id):
        from music_library.metadata_overrides import effective
        row=effective(self._library_api().model.catalog,track_id)
        return self._web_session().search(row["artist"],row["title"],row.get("album") or "")

    def _local_ai(self):
        from music_library.local_ai_trial import LocalAITrial
        if not hasattr(self,"_ai_trial"):
            self._ai_trial=LocalAITrial(ROOT)
        return self._ai_trial

    def library_ai_status(self):
        return self._local_ai().status()

    def library_ai_review(self, track_id, results):
        from music_library.metadata_overrides import effective, web_missing
        catalog=self._library_api().model.catalog
        row=effective(catalog,track_id)
        missing=web_missing(catalog,track_id)
        return self._local_ai().review(row,results,missing["missing"],missing["missing_cover"])

    def _ai_completion_service(self):
        from music_library.ai_completion import AICompletion
        if not hasattr(self, "_ai_completion"):
            from app_paths import DATA
            from music_library.verified_artwork import VerifiedArtwork
            catalog = self._library_api().model.catalog
            def configured_discogs():
                session = self._discogs_service().session
                return session.provider() if session.status()["configured"] else None
            artwork = VerifiedArtwork(catalog, DATA / "music_library" / "covers",
                                      discogs=configured_discogs)
            self._ai_completion = AICompletion(catalog, self._web_session(),
                                               self._local_ai(), artwork=artwork,catalog_verification=True)
        return self._ai_completion

    def library_ai_find(self, track_id, auto_label=False):
        return self._ai_completion_service().find(track_id, auto_label)

    def library_ai_pending(self, track_id):
        return self._ai_completion_service().pending(track_id)

    def library_ai_confirm(self, track_id, review_id, ids):
        result = self._ai_completion_service().confirm(track_id, review_id, ids)
        if hasattr(self,"_auto_enrichment"):
            self._auto_enrichment.dismiss_import_ai_review(track_id)
        return result

    def library_ai_demo(self):
        from music_library.local_ai_trial import demo_data
        local,results=demo_data()
        return self._local_ai().review(local,results,["label","album","genre","year"],True)

    def library_ai_cancel(self):
        if hasattr(self,"_ai_completion"):
            self._ai_completion.cancel()
        elif hasattr(self,"_ai_trial"):
            self._ai_trial.cancel()

    def library_web_missing(self, track_id):
        from music_library.metadata_overrides import web_missing
        return web_missing(self._library_api().model.catalog,track_id)

    def library_web_confirm(self, track_id, changes, url):
        from music_library.metadata_overrides import apply_web_missing
        return apply_web_missing(self._library_api().model.catalog,track_id,changes,url)

    def library_web_cover(self, track_id):
        from app_paths import DATA
        from music_library.covers import import_missing_cover
        path=QFileDialog.getOpenFileName(self._window,"Scegli una copertina verificata","","Immagini (*.jpg *.jpeg *.png *.webp)")[0]
        if not path:
            return {"updated":0}
        return import_missing_cover(self._library_api().model.catalog,track_id,path,DATA/"music_library"/"covers")

    def library_web_open(self, url):
        from music_library.web_search_provider import source_url
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        if not QDesktopServices.openUrl(QUrl(source_url(url))):
            raise RuntimeError("Impossibile aprire il browser")
        return True

    def library_import_folder(self, root):
        return self._library_monitor().import_path(root)

    def library_monitor_status(self):
        return self._library_monitor().status()

    def library_monitor_remove(self, root):
        return self._library_monitor().remove(root)

    def library_monitor_stop(self):
        if hasattr(self, "_music_monitor"):
            self._music_monitor.stop()

    def library_monitor_close(self):
        if hasattr(self, "_music_monitor"):
            self._music_monitor.close()

    def _discogs_service(self):
        import os
        from music_library.discogs_service import DiscogsService
        if not hasattr(self, "_discogs"):
            import app_paths
            root = os.environ.get("LOCALAPPDATA")
            path = (app_paths.DATA / "credentials" / "discogs.bin" if getattr(app_paths,"TRIAL_MODE",False)
                    else Path(root) / "AudioStudioMusicLibrary" / "credentials" / "discogs.bin" if root else None)
            self._discogs = DiscogsService(self._library_api().model.catalog, path)
        return self._discogs

    def discogs_configure(self, token, remember=False):
        service = self._discogs_service()
        with service._lock:
            service._pending.clear()
            return service.session.configure(token, remember is True)

    def discogs_restore(self):
        return self._discogs_service().session.restore()

    def discogs_verify(self):
        return self._discogs_service().session.verify()

    def discogs_status(self):
        return self._discogs_service().session.status()

    def discogs_disconnect(self):
        service = self._discogs_service()
        with service._lock:
            service._pending.clear()
            return service.session.clear()

    def discogs_search(self, track_id):
        return self._discogs_service().search(track_id)

    def discogs_candidates(self, track_id, release_id):
        return self._discogs_service().candidates(track_id, release_id)

    def discogs_confirm(self, proposal_id, fields):
        return self._discogs_service().confirm(proposal_id, fields)

    def discogs_reset(self, track_id, fields):
        return self._discogs_service().reset(track_id, fields)

    def discogs_artwork_preview(self, url):
        from music_library.discogs_artwork import preview
        return "data:image/jpeg;base64," + base64.b64encode(preview(url)).decode("ascii")

    def _library_playback(self):
        from music_library.playback import LibraryPlayback
        if not hasattr(self, "_playback"):
            self._playback = LibraryPlayback(self._library_api().model.catalog, self._window)
        return self._playback

    def library_play(self, track_id):
        if isinstance(track_id,str) and track_id.startswith("episode:"):
            return self._library_playback().open_episode(track_id[8:])
        return self._library_playback().open(track_id)

    def library_shuffle_start(self, total, current):
        from music_library.queue_order import ShuffleOrder
        self._library_shuffle = ShuffleOrder(total, current)
        return True

    def library_shuffle_step(self, direction, repeat=False):
        order = getattr(self, "_library_shuffle", None)
        if order is None:
            raise ValueError("Shuffle non inizializzato")
        if direction == -1:
            return order.previous()
        if direction == 1:
            return order.next(bool(repeat))
        raise ValueError("Direzione non valida")

    def library_playback_waveform(self, track_id):
        if isinstance(track_id,str) and track_id.startswith("episode:"):return []
        from music_library.view_model import LibraryViewModel
        model = LibraryViewModel(self._library_api().model.catalog)
        model.select(track_id)
        detail = model.details()
        raw = detail.get("waveform") if detail else None
        peaks = json.loads(raw) if isinstance(raw, str) else (raw or [])
        if peaks:
            return peaks
        if not detail:
            return []
        with model.catalog.connect() as c:
            paths = [r[0] for r in c.execute("SELECT path FROM locations WHERE track_id=? AND available=1 ORDER BY id", (track_id,))]
        source = next((p for p in paths if Path(p).is_file()), None)
        if not source:
            return []
        result = self.waveform(source, detail.get("duration"))
        return result.get("peaks", []) if result.get("ok") else []

    def library_playback_status(self):
        return self._library_playback().snapshot()

    def library_playback_toggle(self):
        return self._library_playback().toggle()

    def library_playback_seek(self, milliseconds):
        return self._library_playback().seek(milliseconds)

    def library_playback_volume(self, fraction):
        return self._library_playback().volume(fraction)

    def library_playback_stop(self):
        playback = getattr(self, "_playback", None)
        return playback.stop() if playback else None

    def library_artwork(self, track_id):
        from app_paths import DATA
        if isinstance(track_id,str) and track_id.startswith("episode:"):
            from music_library.episodes import details
            cover=details(self._library_api().model.catalog,track_id[8:],True)["cover"]
            return "data:image/png;base64,"+base64.b64encode(cover).decode("ascii") if cover else None
        return self._library_api().artwork(track_id, DATA / 'music_library' / 'covers')

    def library_episode_pick(self, action, number=None):
        if action=="import":return QFileDialog.getOpenFileName(self._window,"Importa episodio Fragmentation","","Fragmentation (*.frepisode)")[0] or None
        if action=="audio":return self.library_manage_pick("audio")
        if action=="export":
            path=QFileDialog.getSaveFileName(self._window,"Esporta episodio per Mobile","Fragmentation-"+str(number)+".frepisode","Fragmentation (*.frepisode)")[0]
            return (path if path.lower().endswith(".frepisode") else path+".frepisode") if path else None
        raise ValueError("Operazione non valida")

    def library_episode(self, action, args):
        from app_paths import DATA
        from music_library import episodes
        catalog=self._library_api().model.catalog
        if not isinstance(args,list):raise ValueError("Parametri non validi")
        ops={"list":episodes.list_episodes,"details":episodes.details,"link":episodes.link_track,"export":episodes.export_fragmentation,"update":episodes.update_set,"remove":episodes.remove}
        if action in ops:
            if action=="details" and len(args)!=1:raise ValueError("Parametri non validi")
            return ops[action](catalog,*args)
        if action=="import" and len(args)==1:return episodes.import_fragmentation(catalog,args[0],DATA/"episode_audio")
        if action=="add" and len(args)==5:
            kind,path,title,artist,raw=args
            probe=next((str(p) for p in (ROOT/"Engine"/"ffprobe.exe",ROOT/"Engine"/"ffprobe") if p.is_file()),None) or shutil.which("ffprobe")
            if not probe:raise ValueError("FFprobe non disponibile")
            result=subprocess.check_output([probe,"-v","error","-select_streams","a:0","-show_entries","stream=duration:format=duration","-of","json",str(path)],stderr=subprocess.PIPE,timeout=60,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            meta=json.loads(result);streams=meta.get("streams",[])
            if not streams:raise ValueError("File audio non valido")
            duration=float(meta.get("format",{}).get("duration") or streams[0].get("duration") or 0)
            return episodes.add_set(catalog,kind,path,title,artist,duration,raw)
        raise ValueError("Operazione non valida")

    def library_pick_playlist_destination(self):
        path = QFileDialog.getSaveFileName(self._window, "Esporta playlist", "playlist.m3u8", "Playlist M3U8 (*.m3u8)")[0]
        if not path:
            return None
        return path if path.lower().endswith(".m3u8") else path+".m3u8"

    def library_export_playlist(self, kind, identifier, destination, relative=False):
        from music_library.playlist_export import export
        return export(self._library_api().model.catalog,kind,identifier,destination,relative)

    def library_pick_mobile_destination(self):
        path = QFileDialog.getSaveFileName(self._window, "Esporta per AudioStudio Mobile", "Music Library.aslibrary", "AudioStudio Library (*.aslibrary)")[0]
        if not path:
            return None
        return path if path.lower().endswith(".aslibrary") else path+".aslibrary"

    def library_export_mobile(self, destination, track_ids=None):
        from music_library.mobile_package import export
        return export(self._library_api().model.catalog, destination, track_ids, self.library_artwork)

    def library_smart_playlists(self):
        from music_library.smart_playlists import list_playlists
        return list_playlists(self._library_api().model.catalog)

    def library_smart_edit(self, action, args):
        from music_library import smart_playlists
        operations = {"save":smart_playlists.save,"delete":smart_playlists.delete,"items":smart_playlists.items}
        if action not in operations or not isinstance(args,list):
            raise ValueError("Operazione playlist intelligente non valida")
        return operations[action](self._library_api().model.catalog,*args)

    def library_collections(self):
        from music_library.collections import list_collections
        return list_collections(self._library_api().model.catalog)

    def library_collection_edit(self, action, args):
        from music_library import collections
        operations = {"create":collections.create,"rename":collections.rename,"delete":collections.delete,"assign":collections.assign,"items":collections.items}
        if action not in operations or not isinstance(args,list):
            raise ValueError("Operazione raccolta non valida")
        return operations[action](self._library_api().model.catalog,*args)

    def library_playlists(self):
        from music_library.playlists import list_playlists
        return list_playlists(self._library_api().model.catalog)

    def library_playlist_edit(self, action, args):
        from music_library import playlists
        operations = {"create":playlists.create,"rename":playlists.rename,"delete":playlists.delete,"add":playlists.add,"remove":playlists.remove,"reorder":playlists.reorder,"items":playlists.items,"details":playlists.details}
        if action not in operations or not isinstance(args,list):
            raise ValueError("Operazione playlist non valida")
        return operations[action](self._library_api().model.catalog,*args)

    def library_update_metadata(self, track_ids, changes):
        from music_library.user_metadata import update
        if not isinstance(changes,dict) or not set(changes)<= {"favorite","rating","notes"}:
            raise ValueError("Metadati non validi")
        return update(self._library_api().model.catalog,track_ids,**changes)

    def library_manage_pick(self, kind):
        if kind=="backup":
            target=QFileDialog.getSaveFileName(self._window,"Crea backup libreria","Music-Library.asbackup","Backup AudioStudio (*.asbackup)")[0]
            return (target if target.lower().endswith(".asbackup") else target+".asbackup") if target else None
        if kind=="restore":
            return QFileDialog.getOpenFileName(self._window,"Apri backup libreria","","Backup AudioStudio (*.asbackup)")[0] or None
        if kind=="audio":
            return QFileDialog.getOpenFileName(self._window,"Individua file audio originale","","Audio (*.mp3 *.wav *.flac *.m4a *.aac *.ogg *.opus *.aiff *.aif)")[0] or None
        raise ValueError("Operazione non valida")

    def library_manage(self, action, args):
        from app_paths import DATA
        from music_library import catalog_management as management, catalog_backup as backup
        catalog=self._library_api().model.catalog
        if not isinstance(args,list):raise ValueError("Parametri non validi")
        operations={"edit":management.edit_metadata,"review":management.inspect_locations,"check":management.check_missing,"relink":management.relink}
        if action in operations:return operations[action](catalog,*args)
        if action=="backup" and len(args)==1:return backup.create(catalog,DATA/"music_library"/"covers",args[0])
        if action=="restore" and len(args)==2:
            result=backup.restore(*args)
            result["active_path"]=str(catalog.path.parent)
            return result
        raise ValueError("Operazione non valida")

    def library_set_tag(self, track_ids, tag, enabled):
        from music_library.tags import set_tag
        return set_tag(self._library_api().model.catalog, track_ids, tag, enabled)

    def library_get_tags(self, track_id):
        from music_library.tags import get_tags
        return get_tags(self._library_api().model.catalog, track_id)

    def library_tag_playlists(self):
        from music_library.tag_playlists import list_playlists
        return list_playlists(self._library_api().model.catalog)

    def library_tracks(self, *args):
        return self._library_api().tracks(*args)

    def library_groups(self, *args):
        return self._library_api().groups(*args)

    def library_select(self, track_id):
        return self._library_api().select(track_id)

    def library_mode(self, mode):
        return self._library_api().set_mode(mode)

    def library_next_page(self, *args):
        return self._library_api().next_page(*args)

    def library_analysis_start(self, track_ids):
        from music_library.analysis_queue import AnalysisQueue
        if not isinstance(track_ids,list):
            raise ValueError("Selezione non valida")
        if not hasattr(self, "_analysis_queue"):
            engine = resolve_ffmpeg()
            probe = next((str(p) for p in (ROOT / "Engine" / "ffprobe.exe", ROOT / "Engine" / "ffprobe") if p.is_file()), None) or shutil.which("ffprobe")
            if not engine or not probe:
                raise ValueError("Motori FFmpeg e FFprobe non disponibili")
            self._analysis_queue = AnalysisQueue(self._library_api().model.catalog,engine,probe)
        self._analysis_queue.start(track_ids)
        return self._analysis_queue.snapshot()

    def library_analysis_status(self):
        queue = getattr(self,"_analysis_queue",None)
        return queue.snapshot() if queue else {"status":"idle","total":0,"completed":0,"failed":0,"current":None,"errors":[],"percent":0}

    def library_analysis_cancel(self):
        queue = getattr(self,"_analysis_queue",None)
        if queue:
            queue.cancel()
        return self.library_analysis_status()

    def library_correct(self, track_id, changes):
        from music_library.corrections import correct
        if not isinstance(changes,dict) or not changes or set(changes)-{"bpm","camelot"}:
            raise ValueError("Correzione non valida")
        return correct(self._library_api().model.catalog,track_id,**changes)

    def waveform(self, source, duration):
        try:
            import array
            import math
            engine = resolve_ffmpeg()
            duration = float(duration)
            if not engine or not math.isfinite(duration) or duration <= 0 or duration > 86400:
                raise ValueError("Durata o motore non valido")
            rate = 800
            raw = subprocess.check_output([engine, "-nostdin", "-v", "error", "-i", str(Path(source)), "-map", "0:a:0", "-ac", "1", "-ar", str(rate), "-t", str(duration), "-f", "s16le", "pipe:1"], timeout=90, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            samples = array.array("h")
            samples.frombytes(raw)
            if not samples:
                raise ValueError("Audio vuoto")
            count = 240
            peaks = [max((abs(x) for x in samples[i*len(samples)//count:(i+1)*len(samples)//count]), default=0)/32768 for i in range(count)]
            return {"ok": True, "peaks": peaks}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
    def pick_folder(self):
        return QFileDialog.getExistingDirectory(self._window, "Seleziona cartella") or None


