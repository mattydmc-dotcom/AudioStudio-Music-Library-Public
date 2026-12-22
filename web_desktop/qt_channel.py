import json
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtCore import QObject, Signal, Slot, QTimer

METHODS = frozenset("""
discogs_verify discogs_configure discogs_restore discogs_status discogs_disconnect discogs_search discogs_candidates discogs_confirm discogs_reset discogs_artwork_preview
library_playback_waveform library_shuffle_start library_shuffle_step
library_play library_playback_status library_playback_toggle library_playback_seek library_playback_volume library_playback_stop
library_visual_find library_visual_confirm library_import_ai_configure library_scan_start library_scan_status library_enrichment_status library_enrichment_configure library_enrichment_verify library_web_search library_web_status library_web_configure library_web_background_start library_web_background_stop library_web_pending_list library_web_pending library_web_dismiss library_web_find library_web_missing library_web_confirm library_web_open library_web_cover
library_ai_status library_ai_review library_ai_demo library_ai_cancel library_ai_find library_ai_pending library_ai_confirm
library_analysis_start library_analysis_status library_analysis_cancel library_correct library_manage library_manage_pick library_episode library_episode_pick
library_import_folder library_monitor_status library_monitor_remove library_pick_mobile_destination library_export_mobile library_pick_playlist_destination library_export_playlist library_smart_playlists library_smart_edit library_collections library_collection_edit library_playlists library_playlist_edit library_update_metadata library_set_tag library_get_tags library_tag_playlists library_artwork library_tracks library_groups library_select library_mode library_next_page
pick_folder
""".split())
GUI_METHODS = {"library_episode_pick", "library_manage_pick", "library_visual_find", "library_web_search", "library_web_open", "library_web_cover", "library_pick_mobile_destination", "library_pick_playlist_destination", "pick_folder", "library_play", "library_playback_status", "library_playback_toggle", "library_playback_seek", "library_playback_volume", "library_playback_stop"}
CONTROL_METHODS = {"library_analysis_status", "library_analysis_cancel", "library_ai_status", "library_ai_review", "library_ai_find", "library_ai_demo", "library_ai_cancel"}

class AudioChannel(QObject):
    completed = Signal(str, str)

    def __init__(self, backend, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.workers = ThreadPoolExecutor(max_workers=1)
        self.controls = ThreadPoolExecutor(max_workers=2)

    def _execute(self, request_id, method, args):
        try:
            result = getattr(self.backend, method)(*args)
            payload = {"ok": True, "value": result}
            encoded = json.dumps(payload, allow_nan=False)
        except Exception as exc:
            encoded = json.dumps({"ok": False, "error": str(exc)})
        self.completed.emit(request_id, encoded)

    @Slot(str, str, str)
    def invoke(self, request_id, method, raw_args):
        try:
            args = json.loads(raw_args)
            if method not in METHODS or not isinstance(args, list):
                raise ValueError("Richiesta non valida")
            if method=="library_visual_find":
                # Return from the WebChannel slot before starting its nested
                # loading/dialog loops, allowing Chromium IPC to progress.
                QTimer.singleShot(0,lambda:self._execute(request_id,method,args))
            elif method in GUI_METHODS:
                self._execute(request_id, method, args)
            else:
                pool = self.controls if method in CONTROL_METHODS else self.workers
                pool.submit(self._execute, request_id, method, args)
        except Exception as exc:
            self.completed.emit(request_id, json.dumps({"ok": False, "error": str(exc)}))

    def close(self):
        self.backend.library_ai_cancel()
        self.backend.library_playback_stop()
        self.backend.library_analysis_cancel()
        self.backend.library_monitor_stop()
        self.workers.shutdown(wait=True, cancel_futures=True)
        self.backend.library_monitor_close()
        self.backend.library_enrichment_close()
        self.controls.shutdown(wait=True, cancel_futures=True)


