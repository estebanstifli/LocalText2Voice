from __future__ import annotations

import os
import wave
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.tts.qwen_manager import QwenError
from app.ui.qwen_download_settings import QwenDownloadSettingsDialog
from app.ui.temporary_audio_preview import TemporaryAudioPreview
from app.workers.qwen_worker import QwenPreviewWorker


@pytest.fixture
def application():
    return QApplication.instance() or QApplication([])


def write_wav(_text, path, _config):
    with wave.open(str(path), "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\x00\x00" * 1600)


def wait_for_preview_cleanup(path):
    # A real Windows media handle can outlive setSource(QUrl()). Exercise the
    # deferred timer instead of assuming the backend closes synchronously.
    for _ in range(60):
        if not path.exists():
            return
        QTest.qWait(50)
    assert not path.exists()


def test_repeated_worker_previews_use_unique_closed_files(application, tmp_path):
    paths = []
    worker = QwenPreviewWorker(Mock(synthesize=write_wav), {}, "test")
    worker.finished.connect(paths.append)
    with patch("tempfile.tempdir", str(tmp_path)):
        worker.run()
        # Keep the earlier result open, as the Windows media backend does.
        with open(paths[0], "rb"):
            worker.run()
    assert len(paths) == 2 and paths[0] != paths[1]
    assert all(Path(path).stat().st_size > 44 for path in paths)


@pytest.mark.skipif(os.name != "nt", reason="Windows sharing violations")
def test_second_preview_succeeds_with_first_wav_locked_by_windows(
    application, tmp_path
):
    import ctypes
    from ctypes import wintypes

    create_file = ctypes.windll.kernel32.CreateFileW
    create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    create_file.restype = wintypes.HANDLE
    close_handle = ctypes.windll.kernel32.CloseHandle
    close_handle.argtypes = [wintypes.HANDLE]
    paths, errors = [], []
    worker = QwenPreviewWorker(Mock(synthesize=write_wav), {}, "test")
    worker.finished.connect(paths.append)
    worker.failed.connect(errors.append)
    with patch("tempfile.tempdir", str(tmp_path)):
        worker.run()
        first = Path(paths[0])
        original = first.read_bytes()
        # Share reads only: replacement/deletion must fail on this handle.
        handle = create_file(str(first), 0x80000000, 1, None, 3, 0, None)
        assert handle != wintypes.HANDLE(-1).value
        try:
            with pytest.raises(PermissionError):
                first.unlink()
            worker.run()
            assert not errors
            assert len(paths) == 2 and paths[0] != paths[1]
            assert first.read_bytes() == original
        finally:
            close_handle(handle)


def test_failed_preview_removes_reserved_file(application, tmp_path):
    worker = QwenPreviewWorker(
        Mock(synthesize=Mock(side_effect=QwenError("failed"))), {}, "test"
    )
    errors = []
    worker.failed.connect(errors.append)
    with patch("tempfile.tempdir", str(tmp_path)):
        worker.run()
    assert errors == ["failed"]
    assert list(tmp_path.iterdir()) == []


def test_release_unloads_qt_source_and_retries_locked_file(application, tmp_path):
    path = tmp_path / "preview.wav"
    write_wav("test", path, {})
    player = QMediaPlayer()
    preview = TemporaryAudioPreview(player)
    preview.current_path = path
    player.setSource(QUrl.fromLocalFile(str(path)))
    try:
        with patch.object(
            Path, "unlink", side_effect=PermissionError("Windows backend releasing")
        ):
            preview.release()
        assert player.source().isEmpty()
        assert path in preview.pending and preview.timer.isActive()
        wait_for_preview_cleanup(path)
        assert not preview.pending and not preview.timer.isActive()
    finally:
        player.deleteLater()


def test_end_of_media_releases_preview(application, tmp_path):
    path = tmp_path / "preview.wav"
    write_wav("test", path, {})
    player = QMediaPlayer()
    preview = TemporaryAudioPreview(player)
    try:
        player.setSource(QUrl.fromLocalFile(str(path)))
        preview.current_path = path
        preview._status_changed(QMediaPlayer.MediaStatus.EndOfMedia)
        application.processEvents()
        assert player.source().isEmpty()
        wait_for_preview_cleanup(path)
    finally:
        player.deleteLater()


@pytest.mark.parametrize("event", ["ended", "stopped"])
def test_old_callback_cannot_unload_new_preview_while_loading(
    application, tmp_path, event
):
    class LoadingPlayer(QObject):
        mediaStatusChanged = Signal(object)
        playbackStateChanged = Signal(object)

        def __init__(self):
            super().__init__()
            self.stop = Mock()
            self.setSource = Mock()
            self.play = Mock()

        def playbackState(self):
            return QMediaPlayer.PlaybackState.StoppedState

    player = LoadingPlayer()
    preview = TemporaryAudioPreview(player)
    first, second = tmp_path / "first.wav", tmp_path / "second.wav"
    first.touch()
    second.touch()
    preview.play(str(first))
    if event == "ended":
        player.mediaStatusChanged.emit(QMediaPlayer.MediaStatus.EndOfMedia)
    else:
        player.playbackStateChanged.emit(QMediaPlayer.PlaybackState.StoppedState)
    preview.play(str(second))
    try:
        application.processEvents()
        assert preview.current_path == second
        assert second.exists()
    finally:
        preview.release()


def test_download_dialog_roundtrips_sources_and_offline(application, tmp_path):
    values = {
        "pip_find_links": "D:/offline wheels",
        "offline": True,
        "hf_endpoint": "https://models.example",
        "stall_timeout_seconds": 120,
        "disable_xet": "enabled",
    }
    dialog = QwenDownloadSettingsDialog(
        values, tmp_path, lambda _key, default, **kw: default.format(**kw)
    )
    try:
        assert all(dialog.values()[key] == value for key, value in values.items())
    finally:
        dialog.deleteLater()
