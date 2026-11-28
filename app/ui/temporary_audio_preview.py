from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QTimer, QUrl
from PySide6.QtMultimedia import QMediaPlayer


class TemporaryAudioPreview(QObject):
    """Own only generated preview files and retry deletion after Qt releases them."""

    def __init__(self, player: QMediaPlayer) -> None:
        super().__init__(player)
        self.player = player
        self.current_path: Path | None = None
        self.pending: set[Path] = set()
        self._releasing = False
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.cleanup)
        player.playbackStateChanged.connect(self._state_changed)
        player.mediaStatusChanged.connect(self._status_changed)

    def play(self, path: str) -> None:
        self.release()
        self.current_path = Path(path)
        self.player.setSource(QUrl.fromLocalFile(path))
        self.player.play()

    def release(self) -> None:
        if self._releasing:
            return
        self._releasing = True
        try:
            if self.current_path is not None:
                self.pending.add(self.current_path)
                self.current_path = None
            self.player.stop()
            self.player.setSource(QUrl())
            self.cleanup()
        finally:
            self._releasing = False

    def cleanup(self) -> None:
        for path in tuple(self.pending):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                continue  # Windows audio backends can release asynchronously.
            self.pending.discard(path)
        if self.pending:
            self.timer.start()
        else:
            self.timer.stop()

    def _state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        if state == QMediaPlayer.PlaybackState.StoppedState:
            self._schedule_release()

    def _schedule_release(self) -> None:
        path = self.current_path
        QTimer.singleShot(0, lambda: self._release_if_stopped(path))

    def _release_if_stopped(self, path: Path | None) -> None:
        # A delayed stop/end notification belongs to the source that emitted it.
        # A newer source may still be loading and also report StoppedState.
        if (
            self.current_path == path
            and self.player.playbackState() == QMediaPlayer.PlaybackState.StoppedState
        ):
            self.release()

    def _status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if status in {
            QMediaPlayer.MediaStatus.EndOfMedia,
            QMediaPlayer.MediaStatus.InvalidMedia,
        }:
            self._schedule_release()
