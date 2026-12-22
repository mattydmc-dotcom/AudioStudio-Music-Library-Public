"""Native playback controller; all methods must run on the Qt GUI thread."""
from pathlib import Path
import math
from PySide6.QtCore import QObject, QThread
from PySide6.QtMultimedia import QMediaPlayer
from .audio_engine import AudioEngine

class LibraryPlayback(QObject):
    def __init__(self, catalog, parent=None):
        super().__init__(parent)
        self.catalog = catalog
        self.engine = AudioEngine(self)
        self.track_id = None
        self.error = ""
        self.engine.player.errorOccurred.connect(self._error)

    def _check_thread(self):
        if QThread.currentThread() != self.thread():
            raise RuntimeError("Riproduzione fuori dal thread Qt")

    def _error(self, error, message):
        if error != QMediaPlayer.Error.NoError:
            self.error = str(message)

    def open(self, track_id):
        self._check_thread()
        if not isinstance(track_id,str):
            raise ValueError("Brano non valido")
        with self.catalog.connect() as c:
            paths = [r[0] for r in c.execute("SELECT path FROM locations WHERE track_id=? AND available=1 ORDER BY id",(track_id,))]
        source = next((p for p in paths if Path(p).is_file()),None)
        if source is None:
            raise ValueError("File audio non disponibile")
        self.error = ""
        self.engine.open(source)
        self.track_id = track_id
        return self.snapshot()

    def open_episode(self, episode_id):
        self._check_thread()
        from .episodes import details
        episode=details(self.catalog,episode_id)
        if not episode["available"]:raise ValueError("File audio non disponibile: reimporta l’episodio")
        self.error=""
        self.engine.open(episode["audio_path"])
        self.track_id="episode:"+episode_id
        return self.snapshot()

    def snapshot(self):
        self._check_thread()
        p = self.engine.player
        return {"track_id":self.track_id,"position":p.position(),"duration":p.duration(),"playing":p.playbackState()==QMediaPlayer.PlaybackState.PlayingState,"pending":self.engine.pending_play,"seekable":p.isSeekable(),"volume":self.engine.output.volume(),"error":self.error,"ended":p.mediaStatus()==QMediaPlayer.MediaStatus.EndOfMedia}

    def toggle(self):
        self._check_thread()
        if self.track_id is not None:
            self.engine.toggle()
        return self.snapshot()

    def seek(self, milliseconds):
        self._check_thread()
        if not isinstance(milliseconds,(int,float)) or not math.isfinite(milliseconds):
            raise ValueError("Posizione non valida")
        self.engine.seek(milliseconds)
        return self.snapshot()

    def volume(self, fraction):
        self._check_thread()
        if not isinstance(fraction,(int,float)) or not math.isfinite(fraction):
            raise ValueError("Volume non valido")
        self.engine.volume(fraction)
        return self.snapshot()

    def stop(self):
        self._check_thread()
        self.engine.stop()
        return self.snapshot()
