from pathlib import Path
from PySide6.QtCore import QObject, QUrl, QTimer
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput

class AudioEngine(QObject):
    """Continuous local playback; independent of the player UI."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        self.output.setVolume(0.75)
        self.pending_play=False
        self.start_serial=0
        self.start_advanced=False
        self.player.positionChanged.connect(self._position_changed)
        self.player.mediaStatusChanged.connect(self._media_ready)
        self.player.errorOccurred.connect(self._media_error)

    def _media_error(self, error, message):
        if error != QMediaPlayer.Error.NoError:
            self.start_serial+=1
            self.pending_play=False

    def _position_changed(self,position):
        if position>0: self.start_advanced=True

    def _media_ready(self,status):
        if self.pending_play and status in (QMediaPlayer.MediaStatus.LoadedMedia,QMediaPlayer.MediaStatus.BufferedMedia):
            self.pending_play=False
            self.player.play()
        elif status==QMediaPlayer.MediaStatus.InvalidMedia:
            self.pending_play=False

    def open(self, path, autoplay=True):
        source = Path(path).expanduser().resolve(strict=True)
        if not source.is_file():
            raise ValueError("Selezionare un file audio")
        self.pending_play=False
        self.player.stop()
        self.start_serial+=1
        serial=self.start_serial
        self.start_advanced=False
        self.pending_play=autoplay
        self.player.setSource(QUrl.fromLocalFile(str(source)))
        if autoplay and self.player.mediaStatus() in (QMediaPlayer.MediaStatus.LoadedMedia,QMediaPlayer.MediaStatus.BufferedMedia):
            self.pending_play=False
            self.player.play()

        if autoplay:
            self.player.play()
            for delay in (250,750,1500):
                QTimer.singleShot(delay,lambda: self.ensure_play(serial))
            QTimer.singleShot(1800,lambda:self.check_start(serial,0))

    def check_start(self,serial,attempt):
        if serial!=self.start_serial or self.start_advanced or self.player.position()>0: return
        status=self.player.mediaStatus()
        if status in (QMediaPlayer.MediaStatus.InvalidMedia,QMediaPlayer.MediaStatus.NoMedia,QMediaPlayer.MediaStatus.EndOfMedia): return
        if status==QMediaPlayer.MediaStatus.LoadingMedia:
            if attempt<3: QTimer.singleShot(1000,lambda:self.check_start(serial,attempt+1))
            return
        if self.player.isSeekable() and self.player.duration()>100:
            self.player.setPosition(1)
        self.pending_play=False
        self.player.play()
        if attempt<2: QTimer.singleShot(1000,lambda:self.check_start(serial,attempt+1))

    def ensure_play(self,serial):
        if serial!=self.start_serial: return
        if self.player.mediaStatus() in (QMediaPlayer.MediaStatus.LoadedMedia,QMediaPlayer.MediaStatus.BufferedMedia,QMediaPlayer.MediaStatus.BufferingMedia) and self.player.playbackState()!=QMediaPlayer.PlaybackState.PlayingState:
            self.pending_play=False
            self.player.play()

    def pause(self):
        self.start_serial+=1
        self.pending_play=False
        self.player.pause()

    def toggle(self):
        self.start_serial+=1
        if self.pending_play:
            self.pending_play=False
            self.player.pause()
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def seek(self, milliseconds):
        if self.player.isSeekable():
            self.start_serial+=1
            self.pending_play=False
            self.player.setPosition(max(0, min(self.player.duration(), int(milliseconds))))

    def skip(self, seconds):
        self.seek(self.player.position() + int(seconds * 1000))

    def volume(self, fraction):
        self.output.setVolume(max(0.0, min(1.0, float(fraction))))

    def stop(self):
        self.start_serial+=1
        self.pending_play=False
        self.player.stop()
