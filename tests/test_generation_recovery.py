from __future__ import annotations

import json
import os
import shutil
import wave
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.core.audio_pipeline import (
    AudioGenerationOptions,
    AudioGroup,
    AudioPipeline,
    AudioPipelineError,
    GenerationCancelled,
)
from app.core.audiobook_store import PROJECT_MANIFEST_NAME, AudiobookStore
from app.core.text_processor import TextChunk
from app.tts.base import BaseTTSEngine, TTSCancelled
from app.workers.verification_worker import AudiobookRebuildWorker


class IntermittentEngine(BaseTTSEngine):
    def __init__(self):
        self.calls = []
        self.fail_text = "second"
        self.cancel_text = None

    def validate(self, config):
        pass

    def cancel_current(self):
        pass

    def synthesize_to_wav(self, text, output_wav, voice_config):
        self.calls.append(text)
        if text == self.cancel_text:
            raise TTSCancelled("Cancelled")
        with wave.open(str(output_wav), "wb") as audio:
            audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            audio.writeframes(b"" if text == self.fail_text else b"\x01\x00" * 160)
        return output_wav


@pytest.fixture
def job(tmp_path, monkeypatch):
    monkeypatch.setattr("app.core.audiobook_store.app_data_root", lambda: tmp_path)
    store = AudiobookStore(tmp_path / "db.sqlite3")
    book = store.create_audiobook(
        "first second", {"engine": "omnivoice"}, tmp_path / "exports",
        "safe_chunks", "single", "Recovery", {}, tmp_path / "project",
    )
    options = AudioGenerationOptions(
        tmp_path / "exports", {"engine": "omnivoice", "speed": 1.0}, "unused",
        project_audiobook_id=book.id,
    )
    engine = IntermittentEngine()
    groups = [AudioGroup("Chapter", (TextChunk("first", True), TextChunk("second", True)))]
    exports = Mock(return_value=SimpleNamespace(audio_path=tmp_path / "exports" / "book.mp3"))
    monkeypatch.setattr("app.core.audio_pipeline.find_ffmpeg", lambda _: "unused")
    monkeypatch.setattr("app.core.audio_pipeline.export_audiobook_subtitles", lambda *a: SimpleNamespace(files=[]))

    def run(opts=None, text="first second"):
        # Reopen the database and pipeline to exercise recovery after restarting the app.
        pipeline = AudioPipeline(engine, audiobook_store=AudiobookStore(store.db_path))
        monkeypatch.setattr(pipeline, "_prepare_groups", lambda *a: groups)
        monkeypatch.setattr(pipeline, "_export_single", exports)
        pipeline.generate(text, opts or options)
        return pipeline

    return SimpleNamespace(**locals())


def test_empty_audio_failure_resumes_without_resynthesizing_completed_segments(job):
    with pytest.raises(AudioPipelineError, match="4 attempts"):
        job.run()
    assert job.engine.calls == ["first", "second", "second", "second", "second"]
    job.exports.assert_not_called()
    first, second = job.store.list_segments(job.book.id)
    assert (first.status, second.status) == ("rendered", "failed")
    original = Path(first.wav_path).read_bytes()
    assert first.render_signature
    manifest = json.loads((job.book.project_dir / PROJECT_MANIFEST_NAME).read_text(encoding="utf-8"))
    assert manifest["segments"][0]["render_signature"] == first.render_signature

    job.engine.fail_text = None
    job.run()
    assert job.engine.calls == ["first", "second", "second", "second", "second", "second"]
    current = job.store.list_segments(job.book.id)
    assert [s.id for s in current] == [first.id, second.id]
    assert Path(current[0].wav_path).read_bytes() == original
    job.exports.assert_called_once()
    job.run()
    assert len(job.engine.calls) == 6  # A completed, unchanged project only re-exports.


def test_regenerate_all_failure_keeps_usable_previous_audio_and_metadata(job):
    job.engine.fail_text = None
    job.run()
    previous = job.store.list_segments(job.book.id)[0]
    original = Path(previous.wav_path).read_bytes()
    job.engine.calls.clear()
    job.exports.reset_mock()
    job.engine.fail_text = "first"
    with pytest.raises(AudioPipelineError):
        job.run(replace(job.options, generation_mode="regenerate"))
    current = job.store.get_segment(previous.id)
    assert current.status == previous.status == "rendered"
    assert current.engine_config_json == previous.engine_config_json
    assert current.render_signature == previous.render_signature
    assert current.attempt_count == previous.attempt_count
    assert Path(current.wav_path).read_bytes() == original
    assert "4 attempts" in current.error_message
    assert job.engine.calls == ["first"] * 4
    job.exports.assert_not_called()
    job.run()  # Resume still recognizes the original successful recording.
    assert job.engine.calls == ["first"] * 4


@pytest.mark.parametrize("change", ["voice", "speed", "postprocess", "reference", "corrupt", "missing"])
def test_changed_or_invalid_segments_are_not_reused(job, change):
    reference = job.tmp_path / "reference.wav"
    reference.write_bytes(b"reference one")
    config = {**job.options.voice_config, "reference_audio_path": str(reference)}
    options = replace(job.options, voice_config=config)
    job.engine.fail_text = None
    job.run(options)
    previous = job.store.list_segments(job.book.id)
    job.engine.calls.clear()
    if change == "voice":
        options = replace(options, voice_config={**config, "voice": "another"})
    elif change == "speed":
        options = replace(options, voice_config={**config, "speed": 1.2})
    elif change == "postprocess":
        options = replace(options, voice_config={**config, "_postprocess_volume_db": -3})
        job.monkeypatch.setattr(AudioPipeline, "_postprocess_chunk_wav", lambda *a: None)
    elif change == "reference":
        reference.write_bytes(b"reference two, changed")
    elif change == "corrupt":
        Path(previous[0].wav_path).write_bytes(b"broken")
    elif change == "missing":
        Path(previous[0].wav_path).unlink()
    job.run(options)
    assert job.engine.calls == (["first"] if change in {"corrupt", "missing"} else ["first", "second"])


def test_regenerating_after_insertion_uses_distinct_audio_paths(job):
    job.engine.fail_text = None
    job.run()
    previous = job.store.list_segments(job.book.id)
    job.engine.calls.clear()
    job.groups[:] = [AudioGroup("Chapter", (TextChunk("inserted", True), *job.groups[0].chunks))]
    job.run(replace(job.options, generation_mode="regenerate"), text="inserted first second")
    current = job.store.list_segments(job.book.id)
    assert job.engine.calls == ["inserted", "first", "second"]
    assert [s.id for s in current[1:]] == [s.id for s in previous]
    assert len({s.wav_path for s in current}) == 3


def test_failure_invalidates_later_stale_segments_and_blocks_review_export(job):
    job.engine.fail_text = None
    job.run()
    job.engine.fail_text = "first"
    changed = replace(job.options, voice_config={"engine": "omnivoice", "speed": 1.4})
    with pytest.raises(AudioPipelineError):
        job.run(changed)
    assert [s.status for s in job.store.list_segments(job.book.id)] == ["failed", "pending"]
    worker = AudiobookRebuildWorker(job.store, job.book.id, job.options.output_dir, "unused", changed)
    failures = []
    worker.failed.connect(failures.append)
    worker._encode_audio = Mock()
    worker.run()
    assert failures and "Pending/failed segments" in failures[0]
    worker._encode_audio.assert_not_called()


def test_export_only_settings_do_not_require_synthesis(job):
    job.engine.fail_text = None
    job.run()
    job.engine.calls.clear()
    job.run(replace(job.options, audio_quality="high", pause_between_blocks_ms=700))
    assert job.engine.calls == []


def test_regenerate_all_replaces_every_segment(job):
    job.engine.fail_text = None
    job.run()
    job.engine.calls.clear()
    job.run(replace(job.options, generation_mode="regenerate"))
    assert job.engine.calls == ["first", "second"]
    assert all(s.attempt_count == 2 for s in job.store.list_segments(job.book.id))


def test_cancelled_generation_resumes_at_unfinished_segment(job):
    job.engine.fail_text = None
    job.engine.cancel_text = "second"
    with pytest.raises(GenerationCancelled):
        job.run()
    job.exports.assert_not_called()
    job.engine.cancel_text = None
    job.run()
    assert job.engine.calls == ["first", "second", "second"]


def test_legacy_recordings_acquire_signatures_and_keep_review_metadata(job):
    job.engine.fail_text = None
    job.run()
    first = job.store.list_segments(job.book.id)[0]
    job.store.update_segment_verification(first.id, "first", 1.0, 0, 0, "approved", 10)
    with job.store._connect() as connection:
        connection.execute("UPDATE audiobook_segments SET render_signature = ''")
    job.engine.calls.clear()
    job.run()
    assert job.engine.calls == []
    assert job.store.get_segment(first.id).verification_status == "approved"
    assert all(s.render_signature for s in job.store.list_segments(job.book.id))


def test_manifest_import_and_clone_preserve_recovery_signatures(job):
    job.engine.fail_text = None
    job.run()
    signatures = [s.render_signature for s in job.store.list_segments(job.book.id)]
    imported_store = AudiobookStore(job.tmp_path / "imported.sqlite3")
    imported = imported_store.import_project_manifest(job.book.project_dir / PROJECT_MANIFEST_NAME)
    assert [s.render_signature for s in imported_store.list_segments(imported.id)] == signatures
    clone = job.store.clone_audiobook(
        job.book.id, "Copy", "first second", job.options.voice_config, job.tmp_path / "copy-exports",
        "safe_chunks", "single", {}, job.tmp_path / "copy",
    )
    assert [s.render_signature for s in job.store.list_segments(clone.id)] == signatures


@pytest.mark.parametrize("mode", ["resume", "regenerate"])
def test_engine_host_receives_generation_choice(job, mode):
    from app.core.settings_manager import SettingsManager
    from app.server.ltv_service import LocalText2VoiceService

    service = LocalText2VoiceService(SettingsManager(job.tmp_path / "settings.json"))
    options = service._generation_options({"generation_mode": mode}, job.options.voice_config)
    assert options.generation_mode == mode


def test_cancel_dialog_returns_before_saving_or_starting_a_job():
    from app.ui.main_window import MainWindow

    window = SimpleNamespace(
        worker_thread=None, bulk_audiobook_thread=None,
        text_editor=SimpleNamespace(toPlainText=lambda: "A short story."),
        _current_voice_config=lambda: {"engine": "omnivoice", "language": "en"},
        current_audiobook_id=1, _choose_generation_mode=lambda: None,
        _save_settings=Mock(), engine_host_client=Mock(),
    )
    MainWindow._start_generation(window)
    window._save_settings.assert_not_called()
    window.engine_host_client.submit_job.assert_not_called()


@pytest.mark.parametrize("selection, expected", [(0, "resume"), (1, "regenerate"), (2, None), (None, None)])
def test_existing_audio_dialog_choices(job, monkeypatch, selection, expected):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

    from app.ui.main_window import MainWindow

    application = QApplication.instance() or QApplication([])
    job.engine.fail_text = None
    job.run()
    parent = QWidget()
    parent.current_audiobook_id = job.book.id
    parent.audiobook_store = job.store
    parent.text_editor = SimpleNamespace(toPlainText=lambda: "first second")
    parent.tr = lambda key, fallback: fallback
    selected = []

    def execute(dialog):
        buttons = dialog.buttons()
        # Identify by label, since Qt orders buttons according to the platform.
        labels = ["Continue generation", "Regenerate all", "Cancel"]
        selected.append(next((b for b in buttons if selection is not None and b.text() == labels[selection]), None))
        assert dialog.defaultButton().text() == labels[0]
        return 0

    monkeypatch.setattr(QMessageBox, "exec", execute)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda _: selected[0])
    assert MainWindow._choose_generation_mode(parent) == expected
    parent.close()
    assert application is not None


def test_new_project_does_not_prompt(job, monkeypatch):
    from app.ui.main_window import MainWindow, QMessageBox
    prompt = Mock()
    monkeypatch.setattr(QMessageBox, "exec", prompt)
    window = SimpleNamespace(current_audiobook_id=job.book.id, audiobook_store=job.store,
                             text_editor=SimpleNamespace(toPlainText=lambda: "new draft"))
    assert MainWindow._choose_generation_mode(window) == "resume"
    prompt.assert_not_called()


def test_recovery_produces_real_m4b_only_after_all_segments_succeed(job, monkeypatch):
    from mutagen.mp4 import MP4
    from PySide6.QtWidgets import QApplication

    from app.core.subtitle_export import export_audiobook_subtitles

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg required")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    application = QApplication.instance() or QApplication([])
    monkeypatch.setattr("app.core.audio_pipeline.find_ffmpeg", lambda _: ffmpeg)
    monkeypatch.setattr("app.core.audio_pipeline.export_audiobook_subtitles", export_audiobook_subtitles)
    options = replace(job.options, audio_format="m4b", ffmpeg_path=ffmpeg)

    def generate():
        pipeline = AudioPipeline(job.engine, audiobook_store=job.store)
        monkeypatch.setattr(pipeline, "_prepare_groups", lambda *a: job.groups)
        return pipeline.generate("first second", options)

    with pytest.raises(AudioPipelineError):
        generate()
    assert list(options.output_dir.glob("*.m4b")) == []
    job.engine.fail_text = None
    outputs = generate()
    assert job.engine.calls == ["first", "second", "second", "second", "second", "second"]
    assert len(outputs) == 1 and outputs[0].suffix == ".m4b"
    assert MP4(outputs[0]).info.length > 0
    assert job.store.get_audiobook(job.book.id).clean_audio_path == str(outputs[0])
    assert application is not None


@pytest.mark.parametrize("limit", [1, 3, 20])
def test_configurable_empty_audio_retry_limit(tmp_path, limit):
    from app.tts.base import TTSEngineError
    engine = IntermittentEngine()
    engine.empty_audio_retries = limit
    with pytest.raises(TTSEngineError, match=f"{limit + 1} attempts"):
        engine.synthesize_to_wav("second", tmp_path / "out.wav", {})
    assert len(engine.calls) == limit + 1
    assert not (tmp_path / "out.wav").exists()


@pytest.mark.parametrize("cancel", [False, True])
def test_unlimited_empty_audio_retries_succeed_or_cancel(tmp_path, cancel):
    engine = IntermittentEngine()
    engine.empty_audio_retries = 0
    def progress(message):
        if len(engine.calls) == 25:
            if cancel:
                engine.cancel_text = "second"
            else:
                engine.fail_text = None
    engine.set_log_callback(progress)
    if cancel:
        with pytest.raises(TTSCancelled):
            engine.synthesize_to_wav("second", tmp_path / "out.wav", {})
        assert not (tmp_path / "out.wav").exists()
    else:
        engine.synthesize_to_wav("second", tmp_path / "out.wav", {})
        assert (tmp_path / "out.wav").is_file()
    assert len(engine.calls) == 26


@pytest.mark.parametrize("cached", [False, True])
def test_host_applies_empty_audio_setting_without_whisper(tmp_path, monkeypatch, cached):
    from app.core.settings_manager import SettingsManager
    from app.server.ltv_service import LocalText2VoiceService
    monkeypatch.setenv("LOCALTEXT2VOICE_ASSETS_BASE_DIR", str(tmp_path / "assets"))
    manager = SettingsManager(tmp_path / "settings.json")
    engine = IntermittentEngine()
    monkeypatch.setattr("app.server.ltv_service.create_tts_engine", lambda *a: engine)
    service = LocalText2VoiceService(manager, keep_engines_alive=cached)
    try:
        for limit in (3, 20, 0):
            manager.settings["review"].update(enabled=False, empty_audio_retries=limit)
            manager.save()
            service.refresh_settings()
            assert service._get_tts_engine("piper", lambda *a: None).empty_audio_retries == limit
    finally:
        service.close()


def test_empty_audio_settings_card_persists_numeric_limits(tmp_path, monkeypatch):
    from unittest.mock import patch
    from PySide6.QtWidgets import QApplication, QGroupBox
    from app.core.settings_manager import SettingsManager
    from app.core.bulk_audiobook_store import BulkAudiobookStore
    from app.ui.main_window import MainWindow
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("LOCALTEXT2VOICE_ASSETS_BASE_DIR", str(tmp_path / "assets"))
    manager = SettingsManager(tmp_path / "settings.json")
    with (
        patch("app.ui.main_window.SettingsManager", return_value=manager),
        patch("app.ui.main_window.AudiobookStore", return_value=AudiobookStore(tmp_path / "books.db")),
        patch("app.ui.main_window.BulkAudiobookStore", return_value=BulkAudiobookStore(tmp_path / "bulk.db")),
        patch.object(MainWindow, "_maybe_check_for_updates"),
        patch.object(MainWindow, "_refresh_local_server_status"),
        patch.object(MainWindow, "_sync_engine_host_memory_state"),
        patch.object(MainWindow, "_migrate_legacy_duplicate_asset_root"),
    ):
        window = MainWindow()
        try:
            spin = window.review_empty_audio_retries_spin
            assert spin.value() == 3 and spin.minimum() == 0
            assert isinstance(spin.parentWidget(), QGroupBox)
            assert spin.isEnabled()
            for value in (20, 0):
                spin.setValue(value)
                assert SettingsManager(manager.path).settings["review"]["empty_audio_retries"] == value
                window._restore_settings()
                assert spin.value() == value
        finally:
            window.deleteLater()
            app.processEvents()


@pytest.mark.parametrize("text", ["first", "first second third", "changed second", "second first",
                                  "first\nsecond", "[voice:another] first second"])
@pytest.mark.parametrize("save", [False, True])
def test_changed_script_cannot_resume_or_mutate_generated_project(job, text, save):
    job.engine.fail_text = None
    job.run()
    if save:
        job.store.update_audiobook_source(job.book.id, text)
    previous = job.store.list_segments(job.book.id)
    source = job.store.get_audiobook(job.book.id).source_text
    audio = {s.wav_path: Path(s.wav_path).read_bytes() for s in previous}
    job.engine.calls.clear()
    job.exports.reset_mock()
    with pytest.raises(AudioPipelineError, match="Stage 1 text has changed"):
        job.run(text=text)
    assert job.engine.calls == []
    job.exports.assert_not_called()
    assert job.store.list_segments(job.book.id) == previous
    assert job.store.get_audiobook(job.book.id).source_text == source
    assert all(Path(path).read_bytes() == content for path, content in audio.items())
    # Restoring the original draft permits recovery, even after saving the edit.
    job.run(text="first second")
    assert job.engine.calls == []


def test_shorter_script_requires_full_regeneration_then_can_resume(job):
    job.engine.fail_text = None
    job.run()
    job.engine.calls.clear()
    job.groups[:] = [AudioGroup("Chapter", (TextChunk("first", True),))]
    job.store.update_audiobook_source(job.book.id, "first")
    job.run(replace(job.options, generation_mode="regenerate"), text="first")
    assert job.engine.calls == ["first"]
    assert [s.source_text for s in job.store.list_segments(job.book.id)] == ["first"]
    job.run(text="first")
    assert job.engine.calls == ["first"]
    assert job.store.generation_source_status(job.book.id, "first second") == "changed"


def test_review_edits_do_not_change_generation_source_snapshot(job):
    job.engine.fail_text = None
    job.run()
    first = job.store.list_segments(job.book.id)[0]
    job.store.update_segment_text(first.id, "Review correction")
    assert job.store.generation_source_status(job.book.id, "first second") == "unchanged"
    assert job.store.generation_source_status(job.book.id, "Review correction second") == "changed"


def test_source_snapshot_survives_saved_draft_import_and_clone(job):
    job.engine.fail_text = None
    job.run()
    job.store.update_audiobook_source(job.book.id, "edited draft")
    imported_store = AudiobookStore(job.tmp_path / "imported.sqlite3")
    imported = imported_store.import_project_manifest(job.book.project_dir / PROJECT_MANIFEST_NAME)
    clone = job.store.clone_audiobook(
        job.book.id, "Copy", "edited draft", job.options.voice_config, job.tmp_path / "copy-exports",
        "safe_chunks", "single", {}, job.tmp_path / "copy",
    )
    for store, book in [(imported_store, imported), (job.store, clone)]:
        assert store.generation_source_status(book.id, "edited draft") == "changed"
        assert store.generation_source_status(book.id, "first second") == "unchanged"


def test_legacy_project_without_snapshot_requires_regeneration(job):
    job.engine.fail_text = None
    job.run()
    with job.store._connect() as connection:
        connection.execute("UPDATE audiobooks SET generation_source_hash = ''")
    with pytest.raises(AudioPipelineError, match="older project"):
        job.run()
    job.run(replace(job.options, generation_mode="regenerate"))
    job.run()


@pytest.mark.parametrize("source_status", ["changed", "unknown"])
@pytest.mark.parametrize("selection, expected", [("Continue generation", None), ("Regenerate all", "regenerate"), ("Cancel", None)])
def test_changed_script_dialog_disables_resume(job, monkeypatch, source_status, selection, expected):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
    from app.ui.main_window import MainWindow
    application = QApplication.instance() or QApplication([])
    job.engine.fail_text = None
    job.run()
    if source_status == "unknown":
        with job.store._connect() as connection:
            connection.execute("UPDATE audiobooks SET generation_source_hash = ''")
    parent = QWidget()
    parent.current_audiobook_id = job.book.id
    parent.audiobook_store = job.store
    parent.text_editor = SimpleNamespace(toPlainText=lambda: "shorter script")
    parent.tr = lambda key, fallback: fallback
    selected = []
    def execute(dialog):
        buttons = {b.text(): b for b in dialog.buttons()}
        assert not buttons["Continue generation"].isEnabled()
        assert dialog.defaultButton() is buttons["Cancel"]
        assert "Review" in dialog.text()
        assert ("has changed" if source_status == "changed" else "older project") in dialog.text()
        selected.append(buttons[selection])
        return 0
    monkeypatch.setattr(QMessageBox, "exec", execute)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda _: selected[0])
    assert MainWindow._choose_generation_mode(parent) == expected
    parent.close()
    assert application is not None


@pytest.mark.parametrize("failure", ["empty", "cancel"])
def test_script_change_is_blocked_after_interrupted_first_generation(job, failure):
    if failure == "cancel":
        job.engine.fail_text = None
        job.engine.cancel_text = "first"
    else:
        job.engine.fail_text = "first"
    with pytest.raises((AudioPipelineError, GenerationCancelled)):
        job.run()
    job.engine.calls.clear()
    with pytest.raises(AudioPipelineError, match="Stage 1 text has changed"):
        job.run(text="different story")
    assert job.engine.calls == []
    job.engine.fail_text = job.engine.cancel_text = None
    job.run()
    assert job.engine.calls == ["first", "second"]


def test_database_migration_does_not_assume_saved_legacy_draft_was_generated(job):
    job.engine.fail_text = None
    job.run()
    job.store.update_audiobook_source(job.book.id, "edited draft")
    with job.store._connect() as connection:
        connection.execute("DROP TRIGGER manifest_generation_source_update")
        connection.execute("ALTER TABLE audiobooks DROP COLUMN generation_source_hash")
        connection.execute("UPDATE schema_info SET value = '7' WHERE key = 'schema_version'")
    reopened = AudiobookStore(job.store.db_path)
    assert reopened.generation_source_status(job.book.id, "edited draft") == "unknown"
    assert reopened.generation_source_status(job.book.id, "first second") == "unknown"
    assert all(Path(s.wav_path).is_file() for s in reopened.list_segments(job.book.id))
