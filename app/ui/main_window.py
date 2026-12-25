from __future__ import annotations

from app.tts.audiocpp_config import VOXCPM_MODELS
from app.ui.temporary_audio_preview import TemporaryAudioPreview
from app.ui.qwen_download_settings import QwenDownloadSettingsDialog

from app.core.storyboard_provider_label import active_provider_label
from app.core.project_rename import relocate_markup, relocate_paths, safe_project_folder_name
from app.core.project_output import output_preferences, resolve_project_output

import hashlib
import math
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import wave
from copy import deepcopy
from dataclasses import replace
from html import escape
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QSignalBlocker, QSize, QThread, QTimer, Qt, Slot
from PySide6.QtGui import (
    QAction,
    QBrush,
    QCloseEvent,
    QColor,
    QDesktopServices,
    QIcon,
    QImage,
    QImageReader,
    QPixmap,
    QTextCursor,
)
from PySide6.QtCore import QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMenuBar,
    QMessageBox,
    QProgressBar,
    QProgressDialog,
    QPushButton,
    QScrollArea,
    QSplitter,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QHeaderView,
    QInputDialog,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from app import __version__
from app.core.audio_formats import AUDIO_FORMATS, audio_format_spec
from app.core.audio_pipeline import AudioGenerationOptions
from app.core.asset_storage import (
    AssetStorageCancelled,
    AssetStorageManager,
    AssetTransferResult,
)
from app.core.audio_mix import AudioMixSettings
from app.core.book_metadata import (
    book_metadata_from_settings,
    prepare_project_cover,
    project_cover_path,
    settings_with_book_metadata,
    update_m4b_tags_atomic,
)
from app.core.audio_library import audio_library_files, library_directory
from app.core.audiobook_store import AudiobookStore, StoredSegment
from app.core.bulk_audiobook_store import BulkAudiobookStore
from app.core.audio_tail_review import (
    comparison_normalization_is_current,
    parse_review_metrics,
    tail_analysis_is_current,
)
from app.core.audio_tail_cut import full_tail_cut_seconds
from app.core.audio_event_timeline import (
    resolve_audio_event_timeline,
    resolved_audio_clips,
    speech_intervals_for_audiobook,
)
from app.core.ltv_markup import LTVMarkupParser
from app.core.project_manager import DocumentImportError, ProjectManager
from app.core.document_source import output_directory, settings_for_document
from app.core.settings_manager import (
    DEFAULT_SETTINGS,
    MAX_CHUNK_SIZE,
    MIN_CHUNK_SIZE,
    SettingsManager,
    sanitize_chunk_size,
)
from app.core.subtitle_export import export_audiobook_subtitles
from app.core.text_normalization import TextNormalizer, normalize_text_for_speech
from app.core.video_storyboard_source import (
    build_storyboard_narration_timeline,
)
from app.core.video_storyboard_project import (
    append_storyboard_analysis_request,
    append_storyboard_analysis_result,
    create_storyboard_analysis_request_log,
    finish_storyboard_analysis_request_log,
    load_storyboard_state,
    save_storyboard_state,
    storyboard_matches_source,
)
from app.core.video_storyboard_styles import normalize_storyboard_style_id
from app.core.update_manager import (
    CHECK_INTERVAL_SECONDS,
    UpdateError,
    UpdateInfo,
    UpdateManager,
    launch_installer,
)
from app.server.engine_host_client import EngineHostClient
from app.server.engine_host_config import engine_host_stderr_log_path
from app.server.server_controller import LocalServerController
from app.tts.base import BaseTTSEngine, TTSEngineError
from app.tts.engine_registry import TTS_ENGINES
from app.tts.chatterbox_manager import ChatterboxManager
from app.tts.f5_russian_manager import F5RussianManager
from app.tts.chatterbox_voice_manager import (
    ChatterboxReferenceVoice,
    ChatterboxReferenceVoiceManager,
)
from app.tts.kokoro_preview import kokoro_preview_text_for_language
from app.tts.kokoro_python_manager import KokoroPythonManager
from app.tts.install_logging import install_detail_text, is_install_detail
from app.tts.indextts_manager import IndexTTSManager
from app.tts.indextts_config import LICENSE_NOTICE as INDEXTTS_LICENSE_NOTICE, LICENSE_URL as INDEXTTS_LICENSE_URL
from app.ui.indextts_settings import IndexTTSSettingsMixin
from app.ui.audiocpp_settings import AudioCppSettingsMixin
from app.tts.audiocpp_manager import AudioCppManager
from app.tts.omnivoice_manager import OmniVoiceManager
from app.tts.qwen_manager import QwenManager
from app.tts.russian_normalization_manager import RussianNormalizationManager
from app.tts.piper_engine import PiperTTSEngine
from app.tts.voice_gallery_manager import (
    DEFAULT_GALLERY_CATALOG_URL,
    DEFAULT_OMNIVOICE_REFERENCE_VOICE_ID,
    GalleryVoice,
    VoiceGalleryManager,
)
from app.tts.voice_manager import VoiceInfo, VoiceManager
from app.ui.engine_install_dialog import (
    ENGINE_INSTALL_REQUIREMENTS,
    EngineInstallDialog,
    available_disk_space_gb,
)
from app.ui.text_normalization_settings import TextNormalizationSettingsWidget
from app.ui.video_storyboard_page import VideoStoryboardPage
from app.ui.video_storyboard_analysis_dialog import (
    VideoStoryboardAnalysisDialog,
)
from app.ui.video_storyboard_render_dialog import VideoStoryboardRenderDialog
from app.ui.video_storyboard_settings import VideoStoryboardSettingsWidget
from app.ui.storyboard_analysis_settings import StoryboardAnalysisSettingsWidget
from app.core.storyboard_analysis_settings import normalize as normalize_continuity_analysis, input_limit as continuity_input_limit
from app.workers.video_storyboard_planner_worker import (
    VideoStoryboardPlannerWorker,
)
from app.workers.video_storyboard_frame_worker import (
    VideoStoryboardFrameWorker,
)
from app.workers.video_storyboard_image_edit_worker import (
    VideoStoryboardImageEditWorker,
)
from app.workers.video_storyboard_render_worker import (
    VideoStoryboardRenderWorker,
)
from app.workers.video_storyboard_video_worker import (
    VideoStoryboardVideoWorker,
)
from app.workers.video_storyboard_video_import_worker import VideoStoryboardVideoImportWorker
from app.ui.audio_tail_cut_dialog import AudioTailCutDialog
from app.utils.i18n import Translator
from app.utils.paths import (
    app_data_root,
    application_root,
    large_assets_root,
    resolve_app_path,
    resolve_large_asset_path,
    resolve_executable,
    resource_root,
)
from app.utils.gpu_detection import (
    AUTO_GPU_DEVICE,
    configure_gpu_device,
    detect_gpus,
    format_gpu_detection,
    normalize_gpu_device,
    selectable_nvidia_gpus,
    selected_nvidia_gpu,
)
from app.workers.chatterbox_worker import (
    ChatterboxHardwareWorker,
    ChatterboxInstallWorker,
    ChatterboxPreviewWorker,
)
from app.workers.bulk_audiobook_worker import BulkAudiobookWorker
from app.workers.f5_russian_worker import (
    F5RussianInstallWorker,
    F5RussianPreviewWorker,
)
from app.workers.asset_storage_worker import AssetStorageMoveWorker
from app.workers.chatterbox_voice_worker import ChatterboxVoiceWorker
from app.workers.engine_host_generation_worker import EngineHostGenerationWorker
from app.workers.engine_host_memory_worker import EngineHostMemoryWorker
from app.workers.kokoro_worker import KokoroInstallWorker, KokoroPreviewWorker
from app.workers.omnivoice_worker import (
    OmniVoiceHardwareWorker,
    OmniVoiceInstallWorker,
    OmniVoicePreviewWorker,
)
from app.workers.qwen_worker import (
    QwenHardwareWorker,
    QwenInstallWorker,
    QwenPreviewWorker,
)
from app.workers.russian_normalization_worker import (
    RussianNormalizationInstallWorker,
    RussianNormalizationPreviewWorker,
)
from app.workers.verification_worker import (
    AudioTailCutWorker,
    AudiobookRebuildWorker,
    FasterWhisperInstallWorker,
    FasterWhisperPreloadWorker,
    EngineHostSegmentRegenerationWorker,
    SegmentVerificationWorker,
)
from app.workers.voice_catalog_worker import VoiceGalleryWorker
from app.workers.update_worker import UpdateCheckWorker, UpdateDownloadWorker
from app.verification.faster_whisper_manager import (
    FasterWhisperManager,
    FasterWhisperVerifier,
)
from mutagen import File as MutagenFile

from .audio_mix_preview_panel import AudioMixPreviewContext, AudioMixPreviewPanel
from .bulk_audiobooks_page import BulkAudiobooksPage
from .book_properties_dialog import BookPropertiesDialog
from .clone_voice_dialog import CloneVoiceDialog
from .icons import ICON_LIGHT, ui_icon
from .markup_highlighter import LTVMarkupHighlighter
from .wav_cache_stats import WavCacheStatsController
from app.core.wav_cache_stats import WavCacheStats, directory_file_stats, temporary_audio_directories
from .theme import DARK_THEME, DARK_THEME_STYLESHEET, normalize_theme, theme_palette
from .voice_manager_dialog import VoiceManagerDialog
from .widgets import FilePicker, LogView, PathPicker


MARKUP_COMMANDS: tuple[dict[str, str], ...] = (
    {
        "name": "pause",
        "label": "Pause",
        "template": "{{pause }}",
        "cursor": "{{pause ",
        "color": "#92400e",
        "background": "#fff7ed",
        "help": "Adds a silence pause. Examples: {{pause 700ms}}, {{pause 0.7s}}, {{pause.long}}, {{pause random 500 1200}}.",
    },
    {
        "name": "voice",
        "label": "Voice",
        "template": "{{voice \"\"}}",
        "cursor": "{{voice \"",
        "color": "#6d28d9",
        "background": "#f5f3ff",
        "help": "Changes the voice for following text. The name can be partial; the closest voice in the selected engine is used. Examples: {{voice \"Serena - Spanish\"}}, {{voice \"ser spa\"}}, {{voice \"edu\"}}.",
    },
    {
        "name": "lang",
        "label": "Lang",
        "template": "{{lang }}",
        "cursor": "{{lang ",
        "color": "#0f766e",
        "background": "#ecfdf5",
        "help": "Sets the language for following text. Example: {{lang es}}.",
    },
    {
        "name": "speed",
        "label": "Speed",
        "template": "{{speed }}",
        "cursor": "{{speed ",
        "color": "#7c2d12",
        "background": "#fffbeb",
        "help": "Changes speaking speed with FFmpeg postprocessing, so it works even if the TTS engine does not support speed. Examples: {{speed 0.9}}, {{speed.slow}}, {{speed.fast}}.",
    },
    {
        "name": "volume",
        "label": "Volume",
        "template": "{{volume }}",
        "cursor": "{{volume ",
        "color": "#0369a1",
        "background": "#eff6ff",
        "help": "Changes voice volume with FFmpeg postprocessing. Use a multiplier, percent, dB, or LUFS normalization. Examples: {{volume 0.8}}, {{volume 80%}}, {{volume -3db}}, {{volume.normalize -16}}.",
    },
    {
        "name": "chapter",
        "label": "Chapter",
        "template": "{{chapter \"\"}}",
        "cursor": "{{chapter \"",
        "color": "#2563eb",
        "background": "#eff6ff",
        "help": "Starts a new chapter/section. Example: {{chapter \"Lesson 1\"}}.",
    },
    {
        "name": "cmd",
        "label": "Model Cmd",
        "template": "{{cmd\n\"instruct\": \"\"}}",
        "cursor": "{{cmd\n\"instruct\": \"",
        "color": "#c2410c",
        "background": "#fff7ed",
        "help": "Applies TTS parameters only to the next segment. Example: {{cmd \"instruct\": \"Warm tone\", \"temperature\": 0.7, \"top_p\": 0.9}}.",
    },
    {
        "name": "preset",
        "label": "Preset",
        "template": "{{preset\n\"instruct\": \"\"}}",
        "cursor": "{{preset\n\"instruct\": \"",
        "color": "#b45309",
        "background": "#fffbeb",
        "help": "Applies TTS parameters to every following segment until {{reset.preset}}. One-shot {{cmd}} can override it for one segment.",
    },
    {
        "name": "emotion",
        "label": "Emotion",
        "template": "{{emotion sad 70%}}",
        "cursor": "{{emotion ",
        "color": "#be185d",
        "background": "#fdf2f8",
        "help": 'Choose IndexTTS presets or Custom, or Chatterbox Turbo emotions, styles and vocal events. Emotion applies to the next segment; vocal inserts a sound at the cursor. Turbo uses English tags and does not support intensity percentages or Custom descriptions. Examples: {{emotion happy}}, {{emotion whispering}}, {{vocal laugh}}, {{emotion off}}.',
    },
    {
        "name": "vocal",
        "label": "Vocal",
        "template": "{{vocal laugh}}",
        "cursor": "{{vocal ",
        "color": "#be185d",
        "background": "#fdf2f8",
        "help": 'Chatterbox Turbo (English) vocal sound at this position. Choose it from Emotion > Chatterbox. Values: clear_throat, sigh, shush, cough, groan, sniff, gasp, chuckle, laugh. Example: Hello {{vocal chuckle}} there.',
    },
    {
        "name": "play",
        "label": "Play",
        "template": "{{play \"\" track=sfx volume=1}}",
        "cursor": "{{play \"",
        "color": "#047857",
        "background": "#ecfdf5",
        "help": "Plays a local audio file at this word position after mandatory Whisper alignment. Example: {{play \"effects/door.mp3\" volume=-6db pan=0}}.",
    },
    {
        "name": "stop",
        "label": "Stop Audio",
        "template": "{{stop id=\"\" fade_out=2}}",
        "cursor": "{{stop id=\"",
        "color": "#b91c1c",
        "background": "#fef2f2",
        "help": "Stops an active PLAY id. Example: {{stop id=\"rain\" fade_out=4}}.",
    },
    {
        "name": "reset",
        "label": "Reset",
        "template": "{{reset}}",
        "cursor": "{{reset}}",
        "color": "#64748b",
        "background": "#f8fafc",
        "help": "Resets voice, language, speed and other markup state. Use {{reset.preset}} to clear persistent TTS parameters.",
    },
)

class MarkupAudioPickerDialog(QDialog):
    """Keyboard-friendly picker used when an audio library is large."""

    def __init__(
        self,
        files: list[Path],
        library: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        label = "music" if library == "music" else "sound effects"
        self.setWindowTitle(f"Choose {label}")
        self.setMinimumSize(520, 420)
        self._files = files
        self.selected_path: Path | None = None

        layout = QVBoxLayout(self)
        helper = QLabel(f"Search {len(files)} local {label} files:")
        helper.setObjectName("helperLabel")
        layout.addWidget(helper)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Type to filter files...")
        self.search_edit.setClearButtonEnabled(True)
        layout.addWidget(self.search_edit)
        self.files_list = QListWidget()
        self.files_list.setAlternatingRowColors(True)
        layout.addWidget(self.files_list, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel_button = QPushButton("Cancel")
        self.insert_button = QPushButton("Insert")
        self.insert_button.setEnabled(False)
        cancel_button.clicked.connect(self.reject)
        self.insert_button.clicked.connect(self._accept_selection)
        buttons.addWidget(cancel_button)
        buttons.addWidget(self.insert_button)
        layout.addLayout(buttons)

        self.search_edit.textChanged.connect(self._filter_files)
        self.files_list.currentItemChanged.connect(
            lambda current, _previous: self.insert_button.setEnabled(
                current is not None
            )
        )
        self.files_list.itemDoubleClicked.connect(
            lambda _item: self._accept_selection()
        )
        self.files_list.itemActivated.connect(
            lambda _item: self._accept_selection()
        )
        self._filter_files("")
        self.search_edit.setFocus()

    def _filter_files(self, query: str) -> None:
        normalized = query.strip().casefold()
        self.files_list.clear()
        for path in self._files:
            if normalized and normalized not in path.name.casefold():
                continue
            item = QListWidgetItem(path.name)
            item.setData(Qt.ItemDataRole.UserRole, path)
            self.files_list.addItem(item)
        if self.files_list.count():
            self.files_list.setCurrentRow(0)

    def _accept_selection(self) -> None:
        item = self.files_list.currentItem()
        path = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if not isinstance(path, Path):
            return
        self.selected_path = path
        self.accept()


class ReferenceVoiceImportDialog(QDialog):
    def __init__(
        self,
        source: Path,
        parent: QWidget | None = None,
        existing_voice: GalleryVoice | None = None,
    ) -> None:
        super().__init__(parent)
        self.source = source
        self.existing_voice = existing_voice
        self.replacement_source: Path | None = None
        editing = existing_voice is not None
        self.setWindowTitle("Edit reference voice" if editing else "Import reference voice")
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        title = QLabel("Edit reference voice" if editing else "Import reference voice")
        title.setObjectName("sectionLabel")
        helper = QLabel(
            "Reference audio is saved as mono WAV at both 24 kHz and 48 kHz. "
            "Use a clean voice-only clip between 3 and 20 seconds."
        )
        helper.setObjectName("helperLabel")
        helper.setWordWrap(True)
        source_row = QHBoxLayout()
        self.source_label = QLabel(str(source))
        self.source_label.setObjectName("helperLabel")
        self.source_label.setWordWrap(True)
        source_row.addWidget(self.source_label, 1)
        if editing:
            replace_audio_button = QPushButton("Replace audio sample")
            replace_audio_button.setIcon(ui_icon("folder"))
            replace_audio_button.clicked.connect(self._choose_replacement_source)
            source_row.addWidget(replace_audio_button)
        layout.addWidget(title)
        layout.addWidget(helper)
        layout.addLayout(source_row)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        self.name_edit = QLineEdit(existing_voice.name if existing_voice else source.stem)
        self.language_combo = QComboBox()
        for label, code in (
            ("Reference / Auto", "reference"),
            ("English", "en"),
            ("Spanish", "es"),
            ("French", "fr"),
            ("German", "de"),
            ("Italian", "it"),
            ("Portuguese", "pt"),
            ("Japanese", "ja"),
            ("Chinese", "zh"),
            ("Hindi", "hi"),
            ("Russian", "ru"),
        ):
            self.language_combo.addItem(label, code)
        self.short_description_edit = QLineEdit()
        self.short_description_edit.setPlaceholderText(
            "Warm narrator, energetic promo, calm teacher..."
        )
        self.gender_combo = QComboBox()
        for label, value in (
            ("Not specified", ""),
            ("Female", "female"),
            ("Male", "male"),
            ("Neutral", "neutral"),
        ):
            self.gender_combo.addItem(label, value)
        self.age_style_combo = QComboBox()
        for label, value in (
            ("Not specified", ""),
            ("Child", "child"),
            ("Young adult", "young_adult"),
            ("Middle aged", "middle_aged"),
            ("Mature", "mature"),
            ("Elderly", "elderly"),
        ):
            self.age_style_combo.addItem(label, value)
        self.voice_style_edit = QLineEdit()
        self.voice_style_edit.setPlaceholderText(
            "storyteller, documentary, character, podcast..."
        )
        self.reference_text_edit = QTextEdit()
        self.reference_text_edit.setMaximumHeight(90)
        self.reference_text_edit.setPlaceholderText(
            "Transcript of the reference audio. Recommended for better cloning."
        )
        if existing_voice is not None:
            language_index = self.language_combo.findData(existing_voice.language)
            if language_index >= 0:
                self.language_combo.setCurrentIndex(language_index)
            self.short_description_edit.setText(existing_voice.short_description)
            gender_index = self.gender_combo.findData(existing_voice.gender)
            if gender_index >= 0:
                self.gender_combo.setCurrentIndex(gender_index)
            age_style_index = self.age_style_combo.findData(existing_voice.age_style)
            if age_style_index >= 0:
                self.age_style_combo.setCurrentIndex(age_style_index)
            self.voice_style_edit.setText(existing_voice.voice_style)
            self.reference_text_edit.setPlainText(existing_voice.ref_text)
        form.addRow("Voice name", self.name_edit)
        form.addRow("Language", self.language_combo)
        form.addRow("Short description", self.short_description_edit)
        form.addRow("Gender", self.gender_combo)
        form.addRow("Age style", self.age_style_combo)
        form.addRow("Voice style", self.voice_style_edit)
        form.addRow("Reference transcript", self.reference_text_edit)
        layout.addLayout(form)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel_button = QPushButton("Cancel")
        import_button = QPushButton("Save changes" if editing else "Import voice")
        import_button.setIcon(ui_icon("save"))
        cancel_button.clicked.connect(self.reject)
        import_button.clicked.connect(self.accept)
        buttons.addWidget(cancel_button)
        buttons.addWidget(import_button)
        layout.addLayout(buttons)

    def _choose_replacement_source(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "Replace reference audio",
            str(self.source.parent),
            "Audio files (*.mp3 *.wav)",
        )
        if not selected:
            return
        self.replacement_source = Path(selected)
        self.source_label.setText(str(self.replacement_source))

    def values(self) -> dict[str, object]:
        language_code = str(self.language_combo.currentData() or "reference")
        language_name = self.language_combo.currentText()
        if language_code == "reference":
            language_name = "Reference"
        gender = str(self.gender_combo.currentData() or "")
        age_style = str(self.age_style_combo.currentData() or "")
        voice_style = self.voice_style_edit.text().strip()
        tags = ["imported", "reference"]
        for value in (language_code, gender, age_style, voice_style):
            if value and value != "reference":
                tags.append(value)
        return {
            "name": self.name_edit.text().strip() or self.source.stem,
            "language": language_code,
            "language_name": language_name,
            "ref_text": self.reference_text_edit.toPlainText().strip(),
            "short_description": self.short_description_edit.text().strip(),
            "gender": gender,
            "age_style": age_style,
            "voice_style": voice_style,
            "tags": tags,
            "source": self.replacement_source,
        }


class OmniVoiceDesignDialog(QDialog):
    VALID_GENDERS = {"male", "female"}
    VALID_AGES = {"child", "teenager", "young adult", "middle-aged", "elderly"}
    VALID_PITCHES = {
        "very low pitch",
        "low pitch",
        "moderate pitch",
        "high pitch",
        "very high pitch",
    }
    VALID_ACCENTS = {
        "american accent",
        "british accent",
        "australian accent",
        "chinese accent",
        "canadian accent",
        "indian accent",
        "korean accent",
        "portuguese accent",
        "russian accent",
        "japanese accent",
    }

    def __init__(
        self,
        parent: QWidget | None = None,
        translate: Callable[[str, str], str] | None = None,
    ) -> None:
        super().__init__(parent)
        self._translate = translate or (lambda _key, default: default)
        self.preview_path: Path | None = None
        self.setWindowTitle(self.tr_text("omnivoice_design_title", "OmniVoice Voice Designer"))
        self.setMinimumSize(860, 620)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(16)

        left = QFrame()
        left.setObjectName("card")
        left_layout = QVBoxLayout(left)
        title = QLabel(self.tr_text("omnivoice_design_title", "OmniVoice Voice Designer"))
        title.setObjectName("sectionLabel")
        subtitle = QLabel(
            self.tr_text(
                "omnivoice_design_subtitle",
                "Create a synthetic reference voice using only OmniVoice supported parameters.",
            )
        )
        subtitle.setObjectName("helperLabel")
        subtitle.setWordWrap(True)
        left_layout.addWidget(title)
        left_layout.addWidget(subtitle)

        form = QFormLayout()
        self.name_edit = QLineEdit(
            self.tr_text("omnivoice_design_default_name", "New designed voice")
        )
        self.language_combo = QComboBox()
        for label, value in (
            (self.tr_text("language_english", "English"), "English"),
            (self.tr_text("language_spanish", "Spanish"), "Spanish"),
            (self.tr_text("language_french", "French"), "French"),
            (self.tr_text("language_german", "German"), "German"),
            (self.tr_text("language_italian", "Italian"), "Italian"),
            (self.tr_text("language_portuguese", "Portuguese"), "Portuguese"),
            (self.tr_text("auto", "Auto"), "auto"),
        ):
            self.language_combo.addItem(label, value)

        self.gender_combo = QComboBox()
        for label, value in (
            (self.tr_text("none_option", "None"), ""),
            (self.tr_text("omnivoice_gender_female", "Female"), "female"),
            (self.tr_text("omnivoice_gender_male", "Male"), "male"),
        ):
            self.gender_combo.addItem(label, value)
        self.gender_combo.setCurrentIndex(1)

        self.age_combo = QComboBox()
        for label, value in (
            (self.tr_text("none_option", "None"), ""),
            (self.tr_text("omnivoice_age_child", "Child"), "child"),
            (self.tr_text("omnivoice_age_teenager", "Teenager"), "teenager"),
            (self.tr_text("omnivoice_age_young_adult", "Young adult"), "young adult"),
            (self.tr_text("omnivoice_age_middle_aged", "Middle-aged"), "middle-aged"),
            (self.tr_text("omnivoice_age_elderly", "Elderly"), "elderly"),
        ):
            self.age_combo.addItem(label, value)
        self.age_combo.setCurrentIndex(3)

        self.pitch_combo = QComboBox()
        for label, value in (
            (self.tr_text("none_option", "None"), ""),
            (self.tr_text("omnivoice_pitch_very_low", "Very low pitch"), "very low pitch"),
            (self.tr_text("omnivoice_pitch_low", "Low pitch"), "low pitch"),
            (self.tr_text("omnivoice_pitch_moderate", "Moderate pitch"), "moderate pitch"),
            (self.tr_text("omnivoice_pitch_high", "High pitch"), "high pitch"),
            (self.tr_text("omnivoice_pitch_very_high", "Very high pitch"), "very high pitch"),
        ):
            self.pitch_combo.addItem(label, value)
        self.pitch_combo.setCurrentIndex(3)

        self.whisper_checkbox = QCheckBox(
            self.tr_text("omnivoice_style_whisper", "Whisper")
        )

        self.accent_combo = QComboBox()
        self.accent_combo.addItem(
            self.tr_text("omnivoice_no_accent", "No accent instruction"),
            "",
        )
        for accent in sorted(self.VALID_ACCENTS):
            self.accent_combo.addItem(
                self.tr_text(
                    f"omnivoice_accent_{accent.replace(' ', '_')}",
                    accent.title(),
                ),
                accent,
            )

        form.addRow(self.tr_text("name", "Name"), self.name_edit)
        form.addRow(self.tr_text("language", "Language"), self.language_combo)
        form.addRow(self.tr_text("omnivoice_gender", "Gender"), self.gender_combo)
        form.addRow(self.tr_text("omnivoice_age", "Age"), self.age_combo)
        form.addRow(self.tr_text("omnivoice_pitch", "Pitch"), self.pitch_combo)
        form.addRow(self.tr_text("omnivoice_style", "Style"), self.whisper_checkbox)
        form.addRow(self.tr_text("omnivoice_accent", "Accent"), self.accent_combo)
        left_layout.addLayout(form)

        valid_help = QLabel(
            self.tr_text(
                "omnivoice_design_help",
                "OmniVoice accepts one value per category: gender, age, pitch, optional whisper, and optional English accent.",
            )
        )
        valid_help.setObjectName("helperLabel")
        valid_help.setWordWrap(True)
        left_layout.addWidget(valid_help)

        self.instruct_preview_label = QLabel("")
        self.instruct_preview_label.setObjectName("helperLabel")
        self.instruct_preview_label.setWordWrap(True)
        left_layout.addWidget(self.instruct_preview_label)
        left_layout.addStretch(1)

        right = QFrame()
        right.setObjectName("card")
        right_layout = QVBoxLayout(right)
        preview_title = QLabel(self.tr_text("preview", "Preview"))
        preview_title.setObjectName("sectionLabel")
        self.sample_text_edit = QTextEdit()
        self.sample_text_edit.setPlainText(
            self.tr_text(
                "omnivoice_design_sample_text",
                "The sun dipped below the horizon, painting the sky in shades of gold and violet as the quiet village came to life.",
            )
        )
        self.sample_text_edit.setMinimumHeight(140)
        self.status_label = QLabel(
            self.tr_text(
                "omnivoice_design_status_ready",
                "Choose parameters and generate a preview.",
            )
        )
        self.status_label.setObjectName("helperLabel")
        self.status_label.setWordWrap(True)
        self.generate_button = QPushButton(
            self.tr_text("generate_preview", "Generate Preview")
        )
        self.generate_button.setIcon(ui_icon("preview"))
        self.play_button = QPushButton(self.tr_text("play_preview", "Play Preview"))
        self.play_button.setIcon(ui_icon("play"))
        self.play_button.setEnabled(False)
        self.save_button = QPushButton(self.tr_text("save_as_voice", "Save as Voice"))
        self.save_button.setIcon(ui_icon("save"))
        self.save_button.setEnabled(False)
        close_button = QPushButton(self.tr_text("close", "Close"))
        close_button.clicked.connect(self.reject)
        right_layout.addWidget(preview_title)
        right_layout.addWidget(QLabel(self.tr_text("sample_text", "Sample text")))
        right_layout.addWidget(self.sample_text_edit)
        right_layout.addWidget(self.status_label)
        right_layout.addStretch(1)
        right_layout.addWidget(self.generate_button)
        right_layout.addWidget(self.play_button)
        right_layout.addWidget(self.save_button)
        right_layout.addWidget(close_button)

        layout.addWidget(left, 3)
        layout.addWidget(right, 1)

        for widget in (
            self.gender_combo,
            self.age_combo,
            self.pitch_combo,
            self.accent_combo,
        ):
            widget.currentIndexChanged.connect(self._refresh_instruct_preview)
        self.whisper_checkbox.toggled.connect(self._refresh_instruct_preview)
        self._refresh_instruct_preview()

    def tr_text(self, key: str, default: str) -> str:
        return self._translate(key, default)

    def instruction(self) -> str:
        parts: list[str] = []
        gender = str(self.gender_combo.currentData() or "").strip().lower()
        age = str(self.age_combo.currentData() or "").strip().lower()
        pitch = str(self.pitch_combo.currentData() or "").strip().lower()
        accent = str(self.accent_combo.currentData() or "").strip().lower()
        if gender in self.VALID_GENDERS:
            parts.append(gender)
        if age in self.VALID_AGES:
            parts.append(age)
        if pitch in self.VALID_PITCHES:
            parts.append(pitch)
        if self.whisper_checkbox.isChecked():
            parts.append("whisper")
        if accent in self.VALID_ACCENTS:
            parts.append(accent)

        deduped: list[str] = []
        for part in parts:
            if part and part not in deduped:
                deduped.append(part)
        return ", ".join(deduped)

    def _refresh_instruct_preview(self) -> None:
        instruction = self.instruction()
        fallback = self.tr_text("none_option", "None")
        self.instruct_preview_label.setText(
            self.tr_text(
                "omnivoice_design_current_instruction",
                "Current OmniVoice instruction: {instruction}",
            ).format(instruction=instruction or fallback)
        )

    def voice_metadata(self) -> dict[str, object]:
        language = str(self.language_combo.currentData() or "auto")
        instruction = self.instruction()
        tags = [
            "designed",
            "omnivoice",
            *[
                part.casefold().replace(" ", "_")
                for part in instruction.split(", ")
                if part
            ],
        ]
        return {
            "name": self.name_edit.text().strip()
            or self.tr_text("omnivoice_design_default_name", "Designed voice"),
            "language": language.casefold() if language != "auto" else "reference",
            "language_name": self.language_combo.currentText()
            if language != "auto"
            else self.tr_text("reference", "Reference"),
            "ref_text": self.sample_text_edit.toPlainText().strip(),
            "short_description": instruction,
            "gender": str(self.gender_combo.currentData() or ""),
            "age_style": str(self.age_combo.currentData() or "").replace(" ", "_"),
            "voice_style": instruction,
            "tags": tags,
        }

    def done(self, result):
        if getattr(self, "_design_busy", False):
            return
        super().done(result)


class MainWindow(AudioCppSettingsMixin, IndexTTSSettingsMixin, QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.settings_manager = SettingsManager()
        self.settings = self.settings_manager.settings
        self.ui_theme = normalize_theme(self.settings.get("ui_theme", "light"))
        self.gpu_detection_result = detect_gpus()
        self.gpu_device_selection = configure_gpu_device(
            self.settings.get("gpu_device_index", AUTO_GPU_DEVICE),
            self.gpu_detection_result,
        )
        application = QApplication.instance()
        if application is not None:
            application.setProperty("uiTheme", self.ui_theme)
        self._restoring_settings = False
        self.engine_host_client = EngineHostClient(self.settings_manager)
        self.local_server_controller = LocalServerController(self.settings_manager)
        self.translator = Translator(str(self.settings.get("ui_language", "en")))
        self.kokoro_python_manager = KokoroPythonManager()
        self.chatterbox_manager = ChatterboxManager()
        self.chatterbox_reference_voice_manager = ChatterboxReferenceVoiceManager()
        self.qwen_manager = QwenManager()
        self.indextts_manager = IndexTTSManager()
        self.audiocpp_manager = AudioCppManager()
        self.omnivoice_manager = OmniVoiceManager()
        self.f5_russian_manager = F5RussianManager()
        self.russian_normalization_manager = RussianNormalizationManager()
        gallery_settings = self.settings.get("voice_gallery", {})
        self.voice_gallery_manager = VoiceGalleryManager(
            catalog_url=str(
                gallery_settings.get("catalog_url") or DEFAULT_GALLERY_CATALOG_URL
            ),
            local_catalog_path=str(gallery_settings.get("local_catalog_path", "")),
        )
        self.voice_gallery_manager.ensure_seed_loaded()
        self.audiobook_store = AudiobookStore()
        self.wav_cache_stats_controller = WavCacheStatsController(self)
        self.wav_cache_stats_controller.ready.connect(self._apply_wav_cache_stats)
        self.wav_cache_stats_controller.busy.connect(self._wav_cache_stats_busy)
        self.wav_cache_stats_controller.failed.connect(self._wav_cache_stats_failed)
        self._draft_project_title = self.audiobook_store.next_project_title()
        self.bulk_audiobook_store = BulkAudiobookStore()
        self.bulk_audiobook_worker: BulkAudiobookWorker | None = None
        self.bulk_audiobook_thread: QThread | None = None
        self.active_bulk_batch_id: int | None = None
        self.faster_whisper_manager = FasterWhisperManager()
        self.current_audiobook_id = self._stored_project_id()
        # Resolve legacy output preferences before widgets or saves can turn an
        # inferred absolute path into an explicit choice inherited by New Project.
        active_project = self.audiobook_store.get_audiobook(self.current_audiobook_id)
        self.settings.update(output_preferences(
            self.settings,
            active_project.project_dir if active_project is not None else None,
            active_project.output_dir if active_project is not None else None,
        ))
        self.project_dirty = False
        self._loading_project = False
        self.voices: list[VoiceInfo] = []
        self.voice_page_rows: list[dict[str, object]] = []
        self.worker: EngineHostGenerationWorker | None = None
        self.worker_thread: QThread | None = None
        self.worker_uses_preloaded_engine = False
        self.kokoro_python_worker: KokoroInstallWorker | None = None
        self.kokoro_python_thread: QThread | None = None
        self.kokoro_python_preview_worker: KokoroPreviewWorker | None = None
        self.kokoro_python_preview_thread: QThread | None = None
        self.chatterbox_worker: ChatterboxInstallWorker | None = None
        self.chatterbox_thread: QThread | None = None
        self.chatterbox_preview_worker: ChatterboxPreviewWorker | None = None
        self.chatterbox_preview_thread: QThread | None = None
        self.chatterbox_hardware_worker: ChatterboxHardwareWorker | None = None
        self.chatterbox_hardware_thread: QThread | None = None
        self.chatterbox_voice_worker: ChatterboxVoiceWorker | None = None
        self.chatterbox_voice_thread: QThread | None = None
        self.voice_gallery_worker: VoiceGalleryWorker | None = None
        self.voice_gallery_thread: QThread | None = None
        self.pending_qwen_gallery_voice_id: str | None = None
        self.pending_f5_russian_gallery_voice_id: str | None = None
        self.pending_indextts_gallery_voice_id: str | None = None
        self.pending_audiocpp_gallery_voice_id: str | None = None
        self.pending_removed_gallery_voice: tuple[str, GalleryVoice] | None = None
        self.qwen_worker: QwenInstallWorker | None = None
        self.qwen_thread: QThread | None = None
        self.qwen_preview_worker: QwenPreviewWorker | None = None
        self.qwen_preview_thread: QThread | None = None
        self.qwen_hardware_worker: QwenHardwareWorker | None = None
        self.qwen_hardware_thread: QThread | None = None
        self.indextts_thread = None
        self.indextts_worker = None
        self.omnivoice_worker: OmniVoiceInstallWorker | None = None
        self.omnivoice_thread: QThread | None = None
        self.omnivoice_preview_worker: OmniVoicePreviewWorker | None = None
        self.omnivoice_preview_thread: QThread | None = None
        self.omnivoice_design_dialog: OmniVoiceDesignDialog | None = None
        self.omnivoice_design_preview_path: Path | None = None
        self.omnivoice_design_worker: OmniVoicePreviewWorker | None = None
        self.omnivoice_design_thread: QThread | None = None
        self.omnivoice_hardware_worker: OmniVoiceHardwareWorker | None = None
        self.omnivoice_hardware_thread: QThread | None = None
        self.f5_russian_worker: F5RussianInstallWorker | None = None
        self.f5_russian_thread: QThread | None = None
        self.f5_russian_preview_worker: F5RussianPreviewWorker | None = None
        self.f5_russian_preview_thread: QThread | None = None
        self.russian_normalization_worker: RussianNormalizationInstallWorker | None = None
        self.russian_normalization_thread: QThread | None = None
        self.russian_normalization_preview_worker: RussianNormalizationPreviewWorker | None = None
        self.russian_normalization_preview_thread: QThread | None = None
        self.russian_normalization_preview_source = ""
        self.russian_normalization_install_dialog: EngineInstallDialog | None = None
        self.preload_worker: EngineHostMemoryWorker | None = None
        self.preload_thread: QThread | None = None
        self.whisper_worker: FasterWhisperInstallWorker | None = None
        self.whisper_thread: QThread | None = None
        self.whisper_preload_worker: FasterWhisperPreloadWorker | None = None
        self.whisper_preload_thread: QThread | None = None
        self.verification_worker: SegmentVerificationWorker | None = None
        self.verification_thread: QThread | None = None
        self.segment_regeneration_worker: EngineHostSegmentRegenerationWorker | None = None
        self.segment_regeneration_thread: QThread | None = None
        self.segment_regeneration_uses_preloaded_engine = False
        self.audio_tail_cut_worker: AudioTailCutWorker | None = None
        self.audio_tail_cut_thread: QThread | None = None
        self.review_tail_cut_reverify_pending = False
        self.audiobook_rebuild_worker: AudiobookRebuildWorker | None = None
        self.audiobook_rebuild_thread: QThread | None = None
        self.review_segments: list[StoredSegment] = []
        self.selected_review_segment_id: int | None = None
        self.review_regeneration_dialog: QDialog | None = None
        self.review_rebuild_dialog: QDialog | None = None
        self.review_rebuild_dialog_label: QLabel | None = None
        self.review_rebuild_dialog_progress: QProgressBar | None = None
        self.review_candidate_segment_id: int | None = None
        self.review_candidate_wav: Path | None = None
        self.review_after_generation_outputs: list[str] = []
        self.markup_audio_review_required = False
        self.preloaded_whisper_verifier: FasterWhisperVerifier | None = None
        self.whisper_model_loaded = False
        self.preloaded_tts_engine: BaseTTSEngine | None = None
        self.preloaded_tts_engine_id: str | None = None
        self.host_loaded_tts_engine_ids: set[str] = set()
        self.host_generation_engine_id: str | None = None
        self.preloading_tts_engine_id: str | None = None
        self.preload_memory_action_load: bool | None = None
        self.engine_memory_progress_dialog: QProgressDialog | None = None
        self.loaded_tts_engine_id: str | None = None
        self.installer_setup_queue: list[str] = []
        self.installer_setup_running = False
        self.update_manager = UpdateManager()
        self.update_check_worker: UpdateCheckWorker | None = None
        self.update_check_thread: QThread | None = None
        self.update_download_worker: UpdateDownloadWorker | None = None
        self.asset_storage_worker: AssetStorageMoveWorker | None = None
        self.asset_storage_thread: QThread | None = None
        self.asset_storage_progress_dialog: QProgressDialog | None = None
        self.video_storyboard_planner_worker: VideoStoryboardPlannerWorker | None = None
        self.video_storyboard_planner_thread: QThread | None = None
        self.video_storyboard_analysis_dialog: VideoStoryboardAnalysisDialog | None = None
        self.video_storyboard_analysis_request_log_path: Path | None = None
        self.video_storyboard_analysis_request_count = 0
        self.video_storyboard_analysis_request_log_finished = False
        self.video_storyboard_frame_worker: VideoStoryboardFrameWorker | None = None
        self.video_storyboard_frame_thread: QThread | None = None
        self.video_storyboard_frame_mode = ""
        self.video_storyboard_frame_scene_id = ""
        self.video_storyboard_image_edit_worker: VideoStoryboardImageEditWorker | None = None
        self.video_storyboard_image_edit_thread: QThread | None = None
        self.video_storyboard_image_edit_scene_id = ""
        self.video_storyboard_video_worker: VideoStoryboardVideoWorker | VideoStoryboardVideoImportWorker | None = None
        self.video_storyboard_video_thread: QThread | None = None
        self.video_storyboard_video_scene_id = ""
        self.video_storyboard_auto_video_queue: list[dict[str, object]] = []
        self.video_storyboard_auto_video_total = 0
        self.video_storyboard_auto_video_completed = 0
        self.video_storyboard_auto_video_failed = 0
        self.video_storyboard_auto_video_waiting = False
        self.video_storyboard_render_worker: VideoStoryboardRenderWorker | None = None
        self.video_storyboard_render_thread: QThread | None = None
        self.video_storyboard_analysis_status = "ready"
        self.update_download_thread: QThread | None = None
        self.update_progress_dialog: QProgressDialog | None = None
        self.theme_progress_dialog: QProgressDialog | None = None
        self.engine_install_dialogs: dict[str, EngineInstallDialog] = {}
        self._update_check_manual = False
        self.generation_started_at: float | None = None
        self.progress_current = 0
        self.progress_total = 0
        self.last_output_folder: Path | None = None
        self.generation_timer = QTimer(self)
        self.generation_timer.setInterval(1000)
        self.generation_timer.timeout.connect(self._update_generation_time)
        self.kokoro_audio_output = QAudioOutput(self)
        self.kokoro_sample_player = QMediaPlayer(self)
        self.kokoro_sample_player.setAudioOutput(self.kokoro_audio_output)
        self.kokoro_sample_player.playbackStateChanged.connect(
            self._on_kokoro_playback_state_changed
        )
        self.chatterbox_audio_output = QAudioOutput(self)
        self.chatterbox_sample_player = QMediaPlayer(self)
        self.chatterbox_sample_player.setAudioOutput(self.chatterbox_audio_output)
        self.chatterbox_sample_player.playbackStateChanged.connect(
            self._on_chatterbox_playback_state_changed
        )
        self.qwen_audio_output = QAudioOutput(self)
        self.qwen_sample_player = QMediaPlayer(self)
        self.qwen_sample_player.setAudioOutput(self.qwen_audio_output)
        self.qwen_temporary_preview = TemporaryAudioPreview(self.qwen_sample_player)
        self.qwen_sample_player.playbackStateChanged.connect(
            self._on_qwen_playback_state_changed
        )
        self.omnivoice_audio_output = QAudioOutput(self)
        self.omnivoice_sample_player = QMediaPlayer(self)
        self.omnivoice_sample_player.setAudioOutput(self.omnivoice_audio_output)
        self.omnivoice_sample_player.playbackStateChanged.connect(
            self._on_omnivoice_playback_state_changed
        )
        self.f5_russian_audio_output = QAudioOutput(self)
        self.f5_russian_sample_player = QMediaPlayer(self)
        self.f5_russian_sample_player.setAudioOutput(self.f5_russian_audio_output)
        self.music_library_audio_output = QAudioOutput(self)
        self.music_library_player = QMediaPlayer(self)
        self.music_library_player.setAudioOutput(self.music_library_audio_output)
        self.voices_audio_output = QAudioOutput(self)
        self.voices_audio_output.setVolume(1.0)
        self.voices_player = QMediaPlayer(self)
        self.voices_player.setAudioOutput(self.voices_audio_output)
        self.voices_player.playbackStateChanged.connect(
            self._on_voice_preview_playback_state_changed
        )
        self.review_audio_output = QAudioOutput(self)
        self.review_audio_output.setVolume(1.0)
        self.review_player = QMediaPlayer(self)
        self.review_player.setAudioOutput(self.review_audio_output)

        self.setWindowTitle(self.tr("app_title", "LocalText2Voice"))
        logo_path = resource_root() / "assets" / "logotipo.png"
        self.setWindowIcon(QIcon(str(logo_path)))
        self.setMinimumSize(1180, 760)
        self.resize(1360, 860)
        self._build_ui()
        self._apply_style()
        self._load_voices()
        self._restore_settings()
        self._restore_active_project()
        self._set_running(False)
        QTimer.singleShot(0, self._migrate_legacy_duplicate_asset_root)
        QTimer.singleShot(700, self._refresh_local_server_status)
        QTimer.singleShot(900, self._run_pending_installer_setup)
        QTimer.singleShot(1200, self._sync_engine_host_memory_state)
        QTimer.singleShot(3000, self._maybe_check_for_updates)

    def tr(self, key: str, default: str | None = None, **values: object) -> str:
        return self.translator.text(key, default, **values)

    def _build_ui(self) -> None:
        central_widget = QWidget()
        central_widget.setObjectName("rootWidget")
        root_layout = QVBoxLayout(central_widget)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        self.app_menu_bar = QMenuBar(self)
        self.app_menu_bar.setObjectName("appMenuBar")
        self._populate_app_menus()
        self.setMenuBar(self.app_menu_bar)

        body_widget = QWidget()
        body_widget.setObjectName("appBody")
        body_layout = QHBoxLayout(body_widget)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        body_layout.addWidget(self._build_sidebar())

        content_widget = QWidget()
        content_widget.setObjectName("contentArea")
        content_layout = QVBoxLayout(content_widget)
        content_layout.setContentsMargins(24, 18, 24, 20)
        content_layout.setSpacing(14)
        content_layout.addWidget(self._build_page_header())

        self.page_stack = QStackedWidget()
        self.page_stack.addWidget(self._build_generation_page())
        self.page_stack.addWidget(self._build_settings_page())
        self.page_stack.addWidget(self._build_music_page())
        self.page_stack.addWidget(self._build_review_page())
        self.audio_mix_preview_panel = AudioMixPreviewPanel(self.tr)
        self.audio_mix_preview_panel.backRequested.connect(self._show_generation)
        self.audio_mix_preview_panel.openFolderRequested.connect(
            self._open_last_output_folder
        )
        self.audio_mix_preview_panel.changeMusicRequested.connect(self._show_music_page)
        self.audio_mix_preview_panel.settingsChanged.connect(
            self._on_mix_preview_settings_changed
        )
        self.audio_mix_preview_panel.renderFinished.connect(
            self._on_mix_preview_render_finished
        )
        self.audio_mix_preview_panel.errorOccurred.connect(
            lambda message: self.log_view.append_event(message)
        )
        self.audio_mix_preview_panel.log.connect(self.log_view.append_event)
        self.audio_mix_preview_panel.sourcePositionRequested.connect(
            self._jump_to_markup_source_position
        )
        self.audio_mix_preview_panel.resolveTimelineRequested.connect(
            self._resolve_current_audio_timeline
        )
        self.page_stack.addWidget(self.audio_mix_preview_panel)
        self.page_stack.addWidget(self._build_voices_page())
        self.bulk_audiobooks_page = BulkAudiobooksPage(self.tr)
        self.bulk_audiobooks_page.createRequested.connect(
            self._create_bulk_audiobook_task
        )
        self.bulk_audiobooks_page.batchSelectionChanged.connect(
            self._refresh_bulk_audiobook_details
        )
        self.bulk_audiobooks_page.startRequested.connect(
            self._start_bulk_audiobook_task
        )
        self.bulk_audiobooks_page.pauseRequested.connect(
            self._pause_bulk_audiobook_task
        )
        self.bulk_audiobooks_page.cancelRequested.connect(
            self._cancel_bulk_audiobook_task
        )
        self.bulk_audiobooks_page.retryRequested.connect(
            self._retry_bulk_audiobook_task
        )
        self.bulk_audiobooks_page.refreshRequested.connect(
            self._refresh_bulk_audiobooks_page
        )
        self.bulk_audiobooks_page.openProjectRequested.connect(
            self._open_bulk_audiobook_project
        )
        self.bulk_audiobooks_page.openFolderRequested.connect(
            self._open_bulk_audiobook_output
        )
        self.page_stack.addWidget(self.bulk_audiobooks_page)
        self.video_storyboard_page = VideoStoryboardPage(self.tr)
        self.video_storyboard_page.set_ffmpeg_path(
            str(self.settings.get("ffmpeg_path", "ffmpeg/ffmpeg.exe"))
        )
        self.video_storyboard_page.analyzeRequested.connect(
            self._start_video_storyboard_analysis
        )
        self.video_storyboard_page.generateFramesRequested.connect(
            self._start_video_storyboard_frame_generation
        )
        self.video_storyboard_page.regenerateRequested.connect(
            self._start_video_storyboard_regeneration
        )
        self.video_storyboard_page.regenerationAccepted.connect(
            self._accept_video_storyboard_candidate
        )
        self.video_storyboard_page.regenerationRejected.connect(
            self._reject_video_storyboard_candidate
        )
        self.video_storyboard_page.replaceFrameRequested.connect(
            self._replace_video_storyboard_frame
        )
        self.video_storyboard_page.editFrameRequested.connect(
            self._save_video_storyboard_frame_edit
        )
        self.video_storyboard_page.imageEditRequested.connect(
            self._start_video_storyboard_image_edit
        )
        self.video_storyboard_page.cancelImageEditRequested.connect(
            self._cancel_video_storyboard_image_edit
        )
        self.video_storyboard_page.cancelAllVideosRequested.connect(self._cancel_video_storyboard_automatic_videos)
        self.video_storyboard_page.cancelFrameGenerationRequested.connect(
            self._cancel_video_storyboard_frame_generation
        )
        self.video_storyboard_page.storyboardSettingsRequested.connect(
            self._show_video_storyboard_settings
        )
        self.video_storyboard_page.generateVideoRequested.connect(
            self._start_video_storyboard_video_generation
        )
        self.video_storyboard_page.importVideoRequested.connect(
            self._start_video_storyboard_video_import
        )
        self.video_storyboard_page.generateAllVideosRequested.connect(
            self._start_video_storyboard_automatic_video_generation
        )
        self.video_storyboard_page.videoCandidateAccepted.connect(
            self._accept_video_storyboard_video_candidate
        )
        self.video_storyboard_page.videoCandidateRejected.connect(
            self._reject_video_storyboard_video_candidate
        )
        self.video_storyboard_page.renderRequested.connect(
            self._start_video_storyboard_render
        )
        self.video_storyboard_page.openOutputFolderRequested.connect(
            self._open_video_storyboard_output_folder
        )
        self.video_storyboard_page.scenesChanged.connect(
            self._persist_video_storyboard_state
        )
        self.video_storyboard_page.projectChanged.connect(
            self._persist_video_storyboard_state
        )
        self.page_stack.addWidget(self.video_storyboard_page)
        content_layout.addWidget(self.page_stack, 1)

        body_layout.addWidget(content_widget, 1)
        root_layout.addWidget(body_widget, 1)
        self.setCentralWidget(central_widget)
        self._apply_language_direction()
        self._show_generation()

    def _populate_app_menus(self) -> None:
        file_menu = self.app_menu_bar.addMenu(self.tr("menu_file", "File"))
        self.new_project_action = QAction(
            self.tr("file_new_project", "New Project"),
            self,
        )
        self.new_project_action.setShortcut("Ctrl+N")
        self.new_project_action.triggered.connect(self._new_project)
        file_menu.addAction(self.new_project_action)

        self.open_project_action = QAction(
            self.tr("file_open_project", "Open Project"),
            self,
        )
        self.open_project_action.setShortcut("Ctrl+O")
        self.open_project_action.triggered.connect(self._open_project_dialog)
        file_menu.addAction(self.open_project_action)

        self.recent_projects_menu = file_menu.addMenu(
            self.tr("file_open_recent", "Open Recent")
        )
        self.recent_projects_menu.aboutToShow.connect(
            self._populate_recent_projects_menu
        )

        file_menu.addSeparator()
        self.save_project_action = QAction(self.tr("file_save", "Save"), self)
        self.save_project_action.setShortcut("Ctrl+S")
        self.save_project_action.triggered.connect(self._save_project)
        file_menu.addAction(self.save_project_action)

        self.save_project_as_action = QAction(
            self.tr("file_save_as", "Save As"),
            self,
        )
        self.save_project_as_action.setShortcut("Ctrl+Shift+S")
        self.save_project_as_action.triggered.connect(self._save_project_as)
        file_menu.addAction(self.save_project_as_action)

        file_menu.addSeparator()
        self.export_source_text_action = QAction(
            self.tr("file_export_source_text", "Export Source Text..."),
            self,
        )
        self.export_source_text_action.triggered.connect(self._export_source_text)
        file_menu.addAction(self.export_source_text_action)

        file_menu.addSeparator()
        exit_action = QAction(self.tr("file_exit", "Exit"), self)
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

        edit_menu = self.app_menu_bar.addMenu(self.tr("menu_edit", "Edit"))
        undo_action = QAction(self.tr("edit_undo", "Undo"), self)
        undo_action.setShortcut("Ctrl+Z")
        undo_action.triggered.connect(lambda: self.text_editor.undo())
        edit_menu.addAction(undo_action)
        redo_action = QAction(self.tr("edit_redo", "Redo"), self)
        redo_action.setShortcut("Ctrl+Y")
        redo_action.triggered.connect(lambda: self.text_editor.redo())
        edit_menu.addAction(redo_action)
        edit_menu.addSeparator()
        cut_action = QAction(self.tr("edit_cut", "Cut"), self)
        cut_action.setShortcut("Ctrl+X")
        cut_action.triggered.connect(lambda: self.text_editor.cut())
        edit_menu.addAction(cut_action)
        copy_action = QAction(self.tr("edit_copy", "Copy"), self)
        copy_action.setShortcut("Ctrl+C")
        copy_action.triggered.connect(lambda: self.text_editor.copy())
        edit_menu.addAction(copy_action)
        paste_action = QAction(self.tr("edit_paste", "Paste"), self)
        paste_action.setShortcut("Ctrl+V")
        paste_action.triggered.connect(lambda: self.text_editor.paste())
        edit_menu.addAction(paste_action)

        self.tools_menu = tools_menu = self.app_menu_bar.addMenu(self.tr("menu_tools", "Tools"))
        self.storyboard_all_transitions_action = QAction(
            self.tr("storyboard_all_transitions", "Change all storyboard transitions…"), self,
        )
        self.storyboard_all_transitions_action.triggered.connect(
            lambda: self.video_storyboard_page.request_all_transitions()
        )
        tools_menu.addAction(self.storyboard_all_transitions_action)
        tools_menu.aboutToShow.connect(lambda: self.storyboard_all_transitions_action.setEnabled(
            len(self.video_storyboard_page.scenes()) > 1
        ))
        tools_menu.addSeparator()
        self.selection_menu = selection_menu = tools_menu.addMenu(self.tr("menu_selection", "Selection"))
        select_all_action = QAction(self.tr("selection_select_all", "Select All"), self)
        select_all_action.setShortcut("Ctrl+A")
        select_all_action.triggered.connect(lambda: self.text_editor.selectAll())
        selection_menu.addAction(select_all_action)

        view_menu = self.app_menu_bar.addMenu(self.tr("menu_view", "View"))
        for label_key, default, callback in (
            ("nav_generate", "Generate", self._show_generation),
            ("nav_bulk_audiobooks", "Bulk Audiobooks", self._show_bulk_audiobooks_page),
            ("nav_voices", "Voices", self._show_voices_page),
            ("nav_music", "Music", self._show_music_page),
            ("nav_review", "Review", self._show_review_page),
            ("audio_mix_preview", "Audio Mix", self._show_mix_preview_page),
        ):
            action = QAction(self.tr(label_key, default), self)
            action.triggered.connect(callback)
            view_menu.addAction(action)
        view_menu.addSeparator()
        self.markup_toolbar_action = QAction(
            self.tr("markup_toolbar", "Markup Toolbar"),
            self,
        )
        self.markup_toolbar_action.setCheckable(True)
        self.markup_toolbar_action.setChecked(
            bool(self.settings.get("show_markup_toolbar", True))
        )
        self.markup_toolbar_action.toggled.connect(self._set_markup_toolbar_visible)
        view_menu.addAction(self.markup_toolbar_action)

        help_menu = self.app_menu_bar.addMenu(self.tr("menu_help", "Help"))
        self.general_documentation_action = QAction(
            self.tr("help_general_documentation", "General Documentation"),
            self,
        )
        self.general_documentation_action.triggered.connect(
            lambda _checked=False: QDesktopServices.openUrl(
                QUrl("https://github.com/estebanstifli/LocalText2Voice")
            )
        )
        help_menu.addAction(self.general_documentation_action)

        self.markup_help_action = QAction(
            self.tr("help_markup", "Markup Help"),
            self,
        )
        self.markup_help_action.triggered.connect(
            lambda _checked=False: QDesktopServices.openUrl(
                QUrl(
                    "https://github.com/estebanstifli/LocalText2Voice/"
                    "blob/main/docs/LTV_MARKUP.md"
                )
            )
        )
        help_menu.addAction(self.markup_help_action)
        help_menu.addSeparator()

        self.check_updates_action = QAction(
            self.tr("check_for_updates", "Check for updates..."),
            self,
        )
        self.check_updates_action.triggered.connect(
            lambda _checked=False: self._check_for_updates(manual=True)
        )
        help_menu.addAction(self.check_updates_action)
        help_menu.addSeparator()
        about_action = QAction(self.tr("help_about", "About LocalText2Voice"), self)
        about_action.triggered.connect(self._show_about_dialog)
        help_menu.addAction(about_action)

    def _build_sidebar(self) -> QWidget:
        sidebar = QFrame()
        self.sidebar = sidebar
        self._sidebar_collapsed = False
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(260)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(14)

        brand_widget = QWidget()
        brand_widget.setObjectName("sidebarBrand")
        brand_widget.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        brand_layout = QHBoxLayout(brand_widget)
        brand_layout.setContentsMargins(0, 8, 0, 12)
        brand_layout.setSpacing(4)
        logo_label = QPushButton()
        self.sidebar_logo_button = logo_label
        logo_label.setObjectName("logoLabel")
        logo_label.setFixedSize(44, 44)
        logo_label.setIcon(QIcon(str(resource_root() / "assets" / "logotipo.png")))
        logo_label.setIconSize(QSize(44, 44))
        logo_label.setFlat(True)
        logo_label.setStyleSheet("QPushButton { border: 0; padding: 0; background: transparent; }")
        logo_label.setCursor(Qt.CursorShape.PointingHandCursor)
        logo_label.setToolTip(self.tr("sidebar_expand", "Expand sidebar"))
        logo_label.setAccessibleName(logo_label.toolTip())
        logo_label.clicked.connect(lambda: self._set_sidebar_collapsed(False))
        self.sidebar_title_widget = QWidget()
        self.sidebar_title_widget.setStyleSheet("background: transparent;")
        title_layout = QVBoxLayout(self.sidebar_title_widget)
        title_layout.setContentsMargins(0, 0, 0, 0)
        title_layout.setSpacing(0)
        title = QLabel(self.tr("app_title", "LocalText2Voice"))
        title.setObjectName("sidebarTitleLabel")
        title.setStyleSheet("font-size: 10pt;")
        sidebar_subtitle = QLabel(self.tr("sidebar_subtitle", "AI Voice & Audio Production"))
        sidebar_subtitle.setObjectName("sidebarSubtitleLabel")
        sidebar_subtitle.setWordWrap(True)
        title_layout.addWidget(title)
        title_layout.addWidget(sidebar_subtitle)
        brand_layout.addWidget(logo_label)
        brand_layout.addWidget(self.sidebar_title_widget, 1)
        self.sidebar_collapse_button = QPushButton("‹")
        self.sidebar_collapse_button.setFixedSize(18, 30)
        self.sidebar_collapse_button.setStyleSheet("QPushButton { border: 0; padding: 0; font-size: 24px; background: transparent; }")
        self.sidebar_collapse_button.setToolTip(self.tr("sidebar_collapse", "Collapse sidebar"))
        self.sidebar_collapse_button.setAccessibleName(self.sidebar_collapse_button.toolTip())
        self.sidebar_collapse_button.clicked.connect(lambda: self._set_sidebar_collapsed(True))
        brand_layout.addWidget(self.sidebar_collapse_button)
        layout.addWidget(brand_widget)

        self.nav_buttons: dict[str, QPushButton] = {}
        nav_items = (
            ("generate", "generate", self.tr("nav_generate", "Generate"), self._show_generation),
            (
                "bulk",
                "bulk",
                self.tr("nav_bulk_audiobooks", "Bulk Audiobooks"),
                self._show_bulk_audiobooks_page,
            ),
            ("voices", "voice", self.tr("nav_voices", "Voices"), self._show_voices_page),
            ("music", "music", self.tr("nav_music", "Music"), self._show_music_page),
            ("review", "review", self.tr("nav_review", "Review"), self._show_review_page),
            (
                "mix",
                "waveform",
                self.tr("audio_mix_preview", "Audio Mix"),
                self._show_mix_preview_page,
            ),
            (
                "video_storyboard",
                "storyboard",
                self.tr("nav_video_storyboard", "Video Storyboard (Beta)"),
                self._show_video_storyboard_page,
            ),
        )
        for key, icon_name, text, callback in nav_items:
            button = self._sidebar_button(icon_name, text)
            button.clicked.connect(callback)
            self.nav_buttons[key] = button
            layout.addWidget(button)

        layout.addStretch(1)

        engine_card = QFrame()
        self.sidebar_engine_card = engine_card
        engine_card.setObjectName("sidebarStatusCard")
        engine_layout = QVBoxLayout(engine_card)
        engine_layout.setContentsMargins(14, 14, 14, 14)
        engine_layout.setSpacing(8)
        engine_header = QHBoxLayout()
        engine_icon = QLabel()
        engine_icon.setObjectName("engineStatusIcon")
        engine_icon.setPixmap(ui_icon("voice", color=ICON_LIGHT).pixmap(22, 22))
        engine_icon.setFixedSize(34, 34)
        engine_header_text = QVBoxLayout()
        engine_title = QLabel(self.tr("voice_generation_engine", "Voice Generation Engine"))
        engine_title.setObjectName("sidebarStatusTitle")
        engine_title.setWordWrap(True)
        self.header_engine_label = QLabel()
        self.header_engine_label.setObjectName("sidebarStatusText")
        self.sidebar_ready_label = QLabel(self.tr("ready", "Ready"))
        self.sidebar_ready_label.setObjectName("sidebarReadyText")
        engine_header_text.addWidget(engine_title)
        engine_header_text.addWidget(self.sidebar_ready_label)
        engine_header.addWidget(engine_icon)
        engine_header.addLayout(engine_header_text, 1)
        engine_layout.addLayout(engine_header)
        self.sidebar_engine_detail_label = QLabel("Piper")
        self.sidebar_engine_detail_label.setObjectName("helperLabel")
        self.sidebar_engine_detail_label.setWordWrap(True)
        engine_layout.addWidget(self.sidebar_engine_detail_label)
        self.sidebar_change_gpu_button = QPushButton(
            self.tr("change_gpu", "Change GPU")
        )
        self.sidebar_change_gpu_button.setObjectName("inlineActionButton")
        self.sidebar_change_gpu_button.setIcon(ui_icon("settings"))
        self.sidebar_change_gpu_button.setToolTip(
            self.tr(
                "change_gpu_tooltip",
                "Choose which NVIDIA GPU runs the AI models",
            )
        )
        self.sidebar_change_gpu_button.setAccessibleName(
            self.sidebar_change_gpu_button.toolTip()
        )
        self.sidebar_change_gpu_button.setVisible(
            len(selectable_nvidia_gpus(self.gpu_detection_result)) > 1
        )
        self.sidebar_change_gpu_button.clicked.connect(self._show_gpu_settings)
        engine_layout.addWidget(self.sidebar_change_gpu_button)
        layout.addWidget(engine_card)

        self.sidebar_footer = QWidget()
        self.sidebar_footer.setStyleSheet("background: transparent;")
        footer = QHBoxLayout(self.sidebar_footer)
        footer.setContentsMargins(0, 0, 0, 0)
        footer.addWidget(QLabel(f"v{__version__}"))
        footer.addStretch(1)
        author_credit = QLabel(
            'By Esteban, <a href="https://andromedanova.com">'
            "AndromedaNova.com</a>"
        )
        author_credit.setObjectName("authorCreditLabel")
        author_credit.setOpenExternalLinks(True)
        author_credit.setWordWrap(True)
        footer.addWidget(author_credit)
        layout.addWidget(self.sidebar_footer)
        self._set_sidebar_collapsed(
            self.settings.get("sidebar_collapsed", False) is True, persist=False
        )
        return sidebar

    def _set_sidebar_collapsed(self, collapsed: bool, *, persist: bool = True) -> None:
        self._sidebar_collapsed = collapsed
        self.sidebar.setFixedWidth(72 if collapsed else 260)
        self.sidebar_title_widget.setVisible(not collapsed)
        self.sidebar_collapse_button.setVisible(not collapsed)
        self.sidebar_engine_card.setVisible(not collapsed)
        self.sidebar_footer.setVisible(not collapsed)
        for button in self.nav_buttons.values():
            button.setText("" if collapsed else str(button.property("navigationLabel")))
            button.setStyleSheet("text-align: center; padding: 10px 0;" if collapsed else "")
        if persist:
            self.settings["sidebar_collapsed"] = collapsed
            try:
                self.settings_manager.save(self.settings)
            except OSError as exc:
                self.log_view.append_event(f"Could not save sidebar preference: {exc}")

    def _sidebar_button(self, icon_name: str, text: str) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("navButton")
        button.setIcon(ui_icon(icon_name))
        button.setIconSize(QSize(20, 20))
        button.setCheckable(True)
        button.setProperty("active", False)
        button.setProperty("icon_name", icon_name)
        button.setProperty("navigationLabel", text)
        button.setToolTip(text)
        button.setAccessibleName(text)
        return button

    def _build_page_header(self) -> QWidget:
        header = QWidget()
        header.setObjectName("pageHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(14)
        self.page_icon_label = QLabel()
        self.page_icon_label.setObjectName("pageIconLabel")
        self.page_icon_label.setFixedSize(48, 48)
        self.page_icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        page_title_layout = QVBoxLayout()
        page_title_layout.setSpacing(2)
        self.page_title_label = QLabel()
        self.page_title_label.setObjectName("pageTitleLabel")
        self.subtitle_label = QLabel()
        self.subtitle_label.setObjectName("subtitleLabel")
        page_title_layout.addWidget(self.page_title_label)
        page_title_layout.addWidget(self.subtitle_label)
        header_layout.addWidget(self.page_icon_label)
        header_layout.addLayout(page_title_layout, 1)

        appearance_controls = QWidget()
        appearance_controls.setObjectName("appearanceControls")
        appearance_controls.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        appearance_layout = QHBoxLayout(appearance_controls)
        appearance_layout.setContentsMargins(0, 0, 0, 0)
        appearance_layout.setSpacing(8)
        self.theme_button = QPushButton()
        self.theme_button.setObjectName("themeToggleButton")
        self.theme_button.setFixedSize(40, 40)
        self.theme_button.setIconSize(QSize(18, 18))
        self.theme_button.clicked.connect(self._toggle_ui_theme)
        self._refresh_theme_button()
        self.ui_language_combo = QComboBox()
        self.ui_language_combo.setIconSize(QSize(18, 18))
        self.ui_language_combo.setToolTip(
            self.tr("interface_language", "Interface language")
        )
        available_locales = Translator.available_languages()
        self.ui_language_combo.setMaxVisibleItems(len(available_locales))
        for locale in available_locales:
            self.ui_language_combo.addItem(
                ui_icon("language"),
                locale.name,
                locale.code,
            )
        self._select_combo_data(self.ui_language_combo, self.translator.language)
        self.ui_language_combo.currentIndexChanged.connect(
            self._change_ui_language
        )
        self.settings_button = QPushButton(self.tr("settings", "Settings"))
        self.settings_button.setIcon(ui_icon("settings"))
        self.settings_button.setIconSize(QSize(18, 18))
        self.settings_button.clicked.connect(self._toggle_settings)
        self.header_open_output_button = QPushButton(
            self.tr("open_output_folder", "Open output folder")
        )
        self.header_open_output_button.setIcon(ui_icon("folder"))
        self.header_open_output_button.setIconSize(QSize(18, 18))
        self.header_open_output_button.clicked.connect(self._open_last_output_folder)
        self.header_open_output_button.setVisible(False)
        appearance_layout.addWidget(self.theme_button)
        appearance_layout.addWidget(self.ui_language_combo)
        header_layout.addWidget(appearance_controls)
        header_layout.addWidget(self.settings_button)
        header_layout.addWidget(self.header_open_output_button)
        return header

    def _refresh_theme_button(self) -> None:
        dark = self.ui_theme == DARK_THEME
        label = self.tr(
            "switch_to_light_theme" if dark else "switch_to_dark_theme",
            "Switch to light theme" if dark else "Switch to dark theme",
        )
        icon_name = "moon" if dark else "sun"
        self.theme_button.setProperty("themeIcon", icon_name)
        self.theme_button.setIcon(ui_icon(icon_name))
        self.theme_button.setToolTip(label)
        self.theme_button.setAccessibleName(label)

    def _toggle_ui_theme(self, _checked: bool = False) -> None:
        if self.theme_progress_dialog is not None:
            return
        target_theme = "light" if self.ui_theme == DARK_THEME else DARK_THEME
        message = self.tr(
            (
                "changing_to_light_theme"
                if target_theme == "light"
                else "changing_to_dark_theme"
            ),
            (
                "Changing to light theme..."
                if target_theme == "light"
                else "Changing to dark theme..."
            ),
        )
        dialog = QProgressDialog(message, "", 0, 0, self)
        dialog.setWindowTitle(self.tr("settings", "Settings"))
        dialog.setCancelButton(None)
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.setMinimumWidth(360)
        self.theme_progress_dialog = dialog
        dialog.show()
        QApplication.processEvents()
        QTimer.singleShot(
            80,
            lambda: self._apply_ui_theme_change(
                dialog,
                target_theme,
            ),
        )

    def _apply_ui_theme_change(
        self,
        dialog: QProgressDialog,
        target_theme: str,
    ) -> None:
        self.setUpdatesEnabled(False)
        try:
            self.ui_theme = target_theme
            self.settings["ui_theme"] = self.ui_theme
            self.settings_manager.save(self.settings)
            application = QApplication.instance()
            if application is not None:
                application.setProperty("uiTheme", self.ui_theme)
            self._apply_style()
            self._refresh_theme_button()
            self._refresh_theme_pixmaps()
            self.log_view.refresh_theme()
            self._refresh_review_item_styles()
        finally:
            self.setUpdatesEnabled(True)
            self.update()
            dialog.close()
            dialog.deleteLater()
            if self.theme_progress_dialog is dialog:
                self.theme_progress_dialog = None

    def _refresh_theme_pixmaps(self) -> None:
        for label in self.findChildren(QLabel):
            icon_name = str(label.property("themeIconName") or "")
            if not icon_name:
                continue
            width = int(label.property("themeIconWidth") or 16)
            height = int(label.property("themeIconHeight") or width)
            label.setPixmap(ui_icon(icon_name).pixmap(width, height))

    def _apply_language_direction(self) -> None:
        direction = (
            Qt.LayoutDirection.RightToLeft
            if self.translator.direction == "rtl"
            else Qt.LayoutDirection.LeftToRight
        )
        self.setLayoutDirection(direction)

    def _build_generation_page(self) -> QWidget:
        widget = QWidget()
        root_layout = QVBoxLayout(widget)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(14)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(self._build_editor_panel())

        lower_panel = QWidget()
        lower_layout = QHBoxLayout(lower_panel)
        lower_layout.setContentsMargins(0, 0, 0, 0)
        lower_layout.setSpacing(14)
        self.hidden_voice_panel = self._build_voice_panel()
        self.hidden_voice_panel.setVisible(False)
        lower_layout.addWidget(self._build_log_panel(), 1)
        splitter.addWidget(lower_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root_layout.addWidget(splitter, 1)

        status_frame = QFrame()
        status_frame.setObjectName("card")
        status_layout = QVBoxLayout(status_frame)
        status_layout.setContentsMargins(16, 14, 16, 14)
        status_layout.setSpacing(8)

        self.status_label = QLabel(self.tr("ready", "Ready"))
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        status_layout.addWidget(self.status_label)
        status_layout.addWidget(self.progress_bar)
        self.time_label = QLabel()
        self.time_label.setObjectName("helperLabel")
        self.time_label.setVisible(False)
        status_layout.addWidget(self.time_label)

        button_layout = QHBoxLayout()
        self.open_output_button = QPushButton(
            self.tr("open_output_folder", "Open output folder")
        )
        self.open_output_button.setIcon(ui_icon("folder"))
        self.open_output_button.setIconSize(QSize(18, 18))
        self.open_output_button.clicked.connect(self._open_last_output_folder)
        self.open_output_button.setVisible(False)
        self.generation_voice_label = QLabel(self.tr("select_voice", "Select Voice"))
        self.generation_voice_label.setObjectName("formLabel")
        self.generation_voice_combo = QComboBox()
        self.generation_voice_combo.setMinimumContentsLength(24)
        self.generation_voice_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.generation_voice_combo.currentIndexChanged.connect(
            self._on_generation_voice_selected
        )
        button_layout.addWidget(self.generation_voice_label)
        button_layout.addWidget(self.generation_voice_combo, 1)
        button_layout.addStretch(1)
        self.cancel_button = QPushButton(self.tr("cancel", "Cancel"))
        self.cancel_button.setIcon(ui_icon("cancel"))
        self.cancel_button.setIconSize(QSize(18, 18))
        self.cancel_button.setObjectName("secondaryButton")
        self.cancel_button.clicked.connect(self._cancel_generation)
        self.generate_button = QPushButton(
            self.tr("generate_audio", "Generate Audio")
        )
        self.generate_button.setIcon(ui_icon("generate"))
        self.generate_button.setIconSize(QSize(18, 18))
        self.generate_button.setObjectName("primaryButton")
        self.generate_button.clicked.connect(self._start_generation)
        button_layout.addWidget(self.cancel_button)
        button_layout.addWidget(self.generate_button)
        status_layout.addLayout(button_layout)
        root_layout.addWidget(status_frame)
        return widget

    def _build_editor_panel(self) -> QWidget:
        frame = QFrame()
        frame.setObjectName("card")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        header_layout = QHBoxLayout()
        self.project_title_edit = QLineEdit(self._current_project_title())
        self.project_title_edit.setObjectName("projectTitleEdit")
        self.project_title_edit.setToolTip(
            self.tr("rename_project_hint", "Click to rename this project")
        )
        self.project_title_edit.setMaximumWidth(460)
        self.project_title_edit.setStyleSheet(
            "QLineEdit { border: 1px solid transparent; background: transparent; "
            "font-weight: 600; padding: 3px 5px; } "
            "QLineEdit:hover, QLineEdit:focus { border-color: #94a3b8; "
            "border-radius: 4px; background: rgba(148,163,184,0.08); }"
        )
        self.project_title_edit.editingFinished.connect(self._commit_project_title)
        self.project_title_edit.returnPressed.connect(
            lambda: self._commit_project_title(sync_folder=True)
        )
        header_layout.addWidget(self.project_title_edit)
        self.project_rename_button = QPushButton()
        self.project_rename_button.setFlat(True)
        self.project_rename_button.setIcon(ui_icon("edit"))
        self.project_rename_button.setIconSize(QSize(15, 15))
        self.project_rename_button.setFixedSize(27, 27)
        self.project_rename_button.setToolTip(
            self.tr("rename_project", "Rename project")
        )
        self.project_rename_button.clicked.connect(self._start_project_title_edit)
        header_layout.addWidget(self.project_rename_button)
        self.project_properties_button = QPushButton()
        self.project_properties_button.setFlat(True)
        self.project_properties_button.setIcon(ui_icon("settings"))
        self.project_properties_button.setIconSize(QSize(16, 16))
        self.project_properties_button.setFixedSize(28, 28)
        self.project_properties_button.setToolTip(
            self.tr("book_properties", "M4B book properties")
        )
        self.project_properties_button.clicked.connect(self._open_book_properties)
        header_layout.addWidget(self.project_properties_button)
        header_layout.addStretch(1)

        self.import_button = QPushButton(self.tr("import_file", "Import file"))
        self.import_button.setIcon(ui_icon("file"))
        self.import_button.setIconSize(QSize(18, 18))
        self.import_button.clicked.connect(self._import_document)
        header_layout.addWidget(self.import_button)
        layout.addLayout(header_layout)
        self.markup_toolbar = self._build_markup_toolbar()
        self.markup_toolbar.setVisible(
            bool(self.settings.get("show_markup_toolbar", True))
        )
        self.editor_tabs = QTabWidget()
        self.original_text_page = QWidget()
        original_layout = QVBoxLayout(self.original_text_page)
        original_layout.setContentsMargins(0, 0, 0, 0)
        original_layout.setSpacing(8)
        original_layout.addWidget(self.markup_toolbar)
        self.text_editor = QTextEdit()
        self.text_editor.setAcceptRichText(False)
        self.text_editor.setPlaceholderText(
            self.tr(
                "text_placeholder",
                "Paste a chapter, lesson, article, or complete course here...",
            )
        )
        self.markup_highlighter = LTVMarkupHighlighter(self.text_editor.document())
        self.markup_highlighter.set_enabled(
            bool(self.settings.get("editor_syntax_highlighting", True))
        )
        self.text_editor.textChanged.connect(self._mark_project_dirty)
        self.text_editor.textChanged.connect(
            self._mark_normalization_preview_stale
        )
        self.text_editor.textChanged.connect(self._update_markup_editor_assist)
        self.text_editor.cursorPositionChanged.connect(self._update_markup_editor_assist)
        original_layout.addWidget(self.text_editor, 1)
        self.editor_tabs.addTab(
            self.original_text_page,
            self.tr("original_text_tab", "Original"),
        )

        self.normalized_text_page = QWidget()
        normalized_layout = QVBoxLayout(self.normalized_text_page)
        normalized_layout.setContentsMargins(0, 0, 0, 0)
        normalized_layout.setSpacing(8)
        normalized_header = QHBoxLayout()
        self.normalization_preview_status = QLabel(
            self.tr(
                "normalization_preview_stale",
                "Preview pending. Normalize to review the spoken text.",
            )
        )
        self.normalization_preview_status.setObjectName("helperLabel")
        self.normalization_preview_status.setWordWrap(True)
        self.normalize_preview_button = QPushButton(
            self.tr("normalize_preview_button", "Normalize / Refresh")
        )
        self.normalize_preview_button.setIcon(ui_icon("refresh"))
        self.normalize_preview_button.clicked.connect(
            self._refresh_normalized_preview
        )
        normalized_header.addWidget(self.normalization_preview_status, 1)
        normalized_header.addWidget(self.normalize_preview_button)
        normalized_layout.addLayout(normalized_header)
        self.normalized_text_editor = QTextEdit()
        self.normalized_text_editor.setAcceptRichText(False)
        self.normalized_text_editor.setReadOnly(True)
        self.normalized_text_editor.setPlaceholderText(
            self.tr(
                "normalized_text_placeholder",
                "The normalized preview will appear here.",
            )
        )
        self.normalized_markup_highlighter = LTVMarkupHighlighter(
            self.normalized_text_editor.document()
        )
        self.normalized_markup_highlighter.set_corrector_enabled(False)
        normalized_layout.addWidget(self.normalized_text_editor, 1)
        self.normalized_text_tab_label = self.tr(
            "normalized_text_tab",
            "Normalized",
        )
        self.editor_tabs.addTab(
            self.normalized_text_page,
            self.normalized_text_tab_label,
        )
        self.normalization_preview_stale = True
        self.editor_tabs.currentChanged.connect(self._on_editor_tab_changed)
        layout.addWidget(self.editor_tabs, 1)
        self._update_text_normalization_editor_state()
        return frame

    def _build_markup_toolbar(self) -> QWidget:
        toolbar = QFrame()
        toolbar.setObjectName("markupToolbar")
        self._markup_command_button_specs: list[tuple[QPushButton, dict[str, str]]] = []
        layout = QHBoxLayout(toolbar)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(6)
        intro = QLabel(self.tr("markup_toolbar_hint", "Insert markup:"))
        intro.setObjectName("helperLabel")
        layout.addWidget(intro)
        for command in MARKUP_COMMANDS:
            if command["name"] == "vocal":
                continue  # Available inside Emotion > Chatterbox, with context help.
            if command["name"] == "voice":
                layout.addWidget(self._build_markup_voice_button(command))
                continue
            if command["name"] == "emotion":
                layout.addWidget(self._build_markup_emotion_button(command))
                continue
            if command["name"] == "play":
                layout.addWidget(self._build_markup_play_button(command, "music"))
                layout.addWidget(self._build_markup_play_button(command, "sfx"))
                continue
            button = QPushButton(command["label"])
            button.setObjectName("markupCommandButton")
            button.setProperty("markup_color", command["color"])
            button.setToolTip(command["help"])
            self._style_markup_command_button(button, command)
            button.clicked.connect(
                lambda _checked=False, item=command: self._insert_markup_template(item)
            )
            layout.addWidget(button)
        layout.addStretch(1)
        return toolbar

    def _build_markup_emotion_button(self, command: dict[str, str]) -> QPushButton:
        from app.tts.indextts_emotions import EMOTION_PRESETS
        from app.tts.chatterbox_tags import EMOTION_TAGS, VOCAL_TAGS
        from app.tts.higgs_tags import TAG_GROUPS

        button = QPushButton(self.tr("markup_emotion_label", "Emotion"))
        button.setObjectName("markupCommandButton")
        button.setProperty("markup_color", command["color"])
        self._style_markup_command_button(button, command)
        button.setToolTip(self.tr(
            "markup_emotion_help",
            "Choose a menu by engine. IndexTTS: presets, intensity and Custom. Chatterbox Turbo (English): native emotion, style and vocal tags inserted directly into the text. Higgs and Fish Audio: native emotion, style, prosody and vocal tags inserted directly into the text. Choosing a menu does not switch the active engine.",
        ) + '\n[happy]\n[whispering]\n[laugh]\n{{emotion custom "Friendly and energetic" 90%}}')
        menu = QMenu(button)
        submenus = []

        def add_submenu(parent, title):
            # Explicit ownership prevents temporary QAction wrappers from deleting menus.
            child = QMenu(title, parent)
            parent.addMenu(child)
            submenus.append(child)
            return child

        chatterbox_menu = add_submenu(menu, "Chatterbox")
        chatterbox_menu.setToolTipsVisible(True)
        chatterbox_menu.addSection(f"Turbo · {self.tr('language_english')}")
        for kind, category, label, names in (
            ("emotion", "emotion", "Emotions", EMOTION_TAGS),
            ("vocal", "sfx", "Vocal sounds", VOCAL_TAGS),
        ):
            category_menu = add_submenu(chatterbox_menu, self.tr("higgs_category_" + category, label))
            category_menu.setToolTipsVisible(True)
            for name in names:
                template = "[" + name.replace("_", " ") + "]"
                label = self.tr("indextts_emotion_off", "Off") if name == "off" else name.replace("_", " ").capitalize()
                action = category_menu.addAction(label)
                action.setData(name)
                action.setToolTip(template)
                item = {**command, "template": template, "cursor": template}
                action.triggered.connect(
                    lambda _checked=False, entry=item: self._insert_markup_template(entry)
                )
        indextts_menu = add_submenu(menu, "IndexTTS")
        indextts_emotions_menu = add_submenu(indextts_menu, self.tr("higgs_category_emotion", "Emotions"))
        emotion_keys = {"fear": "afraid", "disgust": "disgusted", "surprise": "surprised"}
        for name in [*EMOTION_PRESETS, "off", "custom"]:
            key = emotion_keys.get(name, name)
            label = self.tr("indextts_emotion_" + key, name.title())
            template = (
                '{{emotion custom ""}}' if name == "custom"
                else '{{emotion ' + name + '}}'
            )
            item = {
                **command,
                "template": template,
                "cursor": '{{emotion custom "' if name == "custom" else template,
            }
            action = indextts_emotions_menu.addAction(label)
            action.setData(name)
            action.triggered.connect(
                lambda _checked=False, entry=item: self._insert_markup_template(entry)
            )
        higgs_menu = add_submenu(menu, "Higgs")
        higgs_menu.setToolTipsVisible(True)
        for category, category_label, tags in TAG_GROUPS:
            category_menu = add_submenu(higgs_menu, self.tr("higgs_category_" + category, category_label))
            category_menu.setToolTipsVisible(True)
            for value, label, vocal_text in tags:
                token = f"<|{category}:{value}|>"
                template = token + vocal_text + (" " if vocal_text else "")
                action = category_menu.addAction(self.tr("higgs_tag_" + value, label))
                action.setData(token)
                action.setToolTip(template + "\n" + self.tr(
                    "higgs_native_help",
                    "Native Higgs tag. Put emotion, style and delivery controls at the start of the sentence; pauses and vocal sounds at the desired position. Vocal sounds include editable vocal text.",
                ))
                item = {**command, "template": template, "cursor": template}
                action.triggered.connect(
                    lambda _checked=False, entry=item: self._insert_markup_template(entry)
                )
        from app.tts.fish_tags import TAG_GROUPS as FISH_TAG_GROUPS
        fish_menu = add_submenu(menu, "Fish Audio")
        fish_menu.setToolTipsVisible(True)
        for category, label, tags in FISH_TAG_GROUPS:
            category_menu = add_submenu(fish_menu, self.tr("higgs_category_" + category, label))
            category_menu.setToolTipsVisible(True)
            for tag in tags:
                token = "[" + tag + "]"
                action = category_menu.addAction(tag.capitalize())
                action.setData(token)
                action.setToolTip(self.tr("fish_native_help", "Native Fish Audio tag, inserted directly into the text. You can edit the instruction inside the brackets."))
                item = {**command, "template": token, "cursor": token}
                action.triggered.connect(lambda _checked=False, entry=item: self._insert_markup_template(entry))
        from app.tts.breeze_tags import EMOTION_INSTRUCTIONS, STYLE_INSTRUCTIONS, VOCAL_TAGS
        breeze_menu = add_submenu(menu, "Breeze TTS 2")
        emotions_menu = add_submenu(breeze_menu, self.tr("higgs_category_emotion", "Emotions"))
        styles_menu = add_submenu(breeze_menu, self.tr("higgs_category_style", "Styles"))
        vocal_menu = add_submenu(breeze_menu, self.tr("higgs_category_sfx", "Vocal sounds"))
        entries = []
        for name in [*EMOTION_INSTRUCTIONS, "off", "custom"]:
            template = '{{emotion custom ""}}' if name == "custom" else '{{emotion ' + name + '}}'
            label = self.tr("indextts_emotion_" + emotion_keys.get(name, name), name.capitalize())
            entries.append((emotions_menu, label, template, '{{emotion custom "' if name == "custom" else template))
        for label, instruction in STYLE_INSTRUCTIONS.items():
            template = '{{emotion custom "' + instruction + '"}}'
            entries.append((styles_menu, self.tr("breeze_style_" + label.lower(), label), template, template))
        for token in VOCAL_TAGS:
            entries.append((vocal_menu, token[1:-1].capitalize(), token, token))
        for parent, label, template, cursor in entries:
            action = parent.addAction(label)
            action.setToolTip(template)
            action.setData(template)
            item = {**command, "template": template, "cursor": cursor}
            action.triggered.connect(lambda _checked=False, entry=item: self._insert_markup_template(entry))
        from app.tts.cosyvoice3_tags import (EMOTION_INSTRUCTIONS as COSYVOICE3_EMOTIONS,
                                             STYLE_INSTRUCTIONS as COSYVOICE3_STYLES)
        cosyvoice3_menu = add_submenu(menu, "CosyVoice3")
        emotions_menu = add_submenu(cosyvoice3_menu, self.tr("higgs_category_emotion", "Emotions"))
        styles_menu = add_submenu(cosyvoice3_menu, self.tr("higgs_category_style", "Styles"))
        for name in [*COSYVOICE3_EMOTIONS, "custom", "off"]:
            template = '{{emotion custom ""}}' if name == "custom" else '{{emotion ' + name + '}}'
            action = emotions_menu.addAction(self.tr("indextts_emotion_" + emotion_keys.get(name, name), name.capitalize()))
            action.setData(template)
            action.setToolTip(template)
            item = {**command, "template": template, "cursor": '{{emotion custom "' if name == "custom" else template}
            action.triggered.connect(lambda _checked=False, entry=item: self._insert_markup_template(entry))
        for label, instruction in COSYVOICE3_STYLES.items():
            template = '{{emotion custom "' + instruction + '"}}'
            action = styles_menu.addAction(self.tr("breeze_style_" + label.lower(), label))
            action.setData(template)
            action.setToolTip(template)
            item = {**command, "template": template, "cursor": template}
            action.triggered.connect(lambda _checked=False, entry=item: self._insert_markup_template(entry))
        from app.tts.voxcpm_tags import EMOTION_INSTRUCTIONS as VOXCPM_EMOTIONS
        voxcpm_menu = add_submenu(menu, "VoxCPM 2")
        emotions_menu = add_submenu(voxcpm_menu, self.tr("higgs_category_emotion", "Emotions"))
        for name in [*VOXCPM_EMOTIONS, "custom", "off"]:
            template = '{{emotion custom ""}}' if name == "custom" else '{{emotion ' + name + '}}'
            action = emotions_menu.addAction(self.tr("indextts_emotion_" + emotion_keys.get(name, name), name.capitalize()))
            action.setData(template)
            action.setToolTip(template)
            item = {**command, "template": template, "cursor": '{{emotion custom "' if name == "custom" else template}
            action.triggered.connect(lambda _checked=False, entry=item: self._insert_markup_template(entry))
        button.setMenu(menu)
        self.markup_emotion_menu = menu
        self.markup_emotion_submenus = tuple(submenus)
        self.markup_emotion_menu_button = button
        return button

    def _build_markup_play_button(
        self,
        command: dict[str, str],
        library: str,
    ) -> QPushButton:
        label = "Play Music" if library == "music" else "Play SFX"
        menu = QMenu(self)
        menu.aboutToShow.connect(
            lambda source=library: self._populate_markup_audio_menu(source)
        )
        if not hasattr(self, "markup_audio_menus"):
            self.markup_audio_menus: dict[str, QMenu] = {}
            self.markup_audio_menu_buttons: dict[str, QPushButton] = {}
        self.markup_audio_menus[library] = menu

        button = QPushButton(label)
        button.setObjectName("markupCommandButton")
        button.setProperty("markup_color", command["color"])
        button.setToolTip(
            self.tr(
                "markup_play_library_select",
                "Choose a local audio file to play at this position",
            )
        )
        self._style_markup_command_button(button, command)
        button.clicked.connect(
            lambda _checked=False, source=library: self._show_markup_audio_menu(
                source
            )
        )
        self.markup_audio_menu_buttons[library] = button
        return button

    def _show_markup_audio_menu(self, library: str) -> None:
        menu = self.markup_audio_menus[library]
        button = self.markup_audio_menu_buttons[library]
        files = self._markup_audio_library_files(library)
        if len(files) > 20:
            dialog = MarkupAudioPickerDialog(files, library, self)
            if (
                dialog.exec() == QDialog.DialogCode.Accepted
                and dialog.selected_path is not None
            ):
                self._insert_markup_play(dialog.selected_path, library)
            return
        self._populate_markup_audio_menu(library, files)
        menu.popup(button.mapToGlobal(button.rect().bottomLeft()))

    def _populate_markup_audio_menu(
        self,
        library: str,
        files: list[Path] | None = None,
    ) -> None:
        menu = self.markup_audio_menus.get(library)
        if menu is None:
            return
        menu.clear()
        if files is None:
            files = self._markup_audio_library_files(library)
        if not files:
            library_name = "music" if library == "music" else "sound effects"
            empty_action = menu.addAction(
                self.tr(
                    "markup_play_library_empty",
                    f"No local {library_name} files are available.",
                )
            )
            empty_action.setEnabled(False)
            return
        for path in files:
            action = menu.addAction(path.name)
            action.triggered.connect(
                lambda _checked=False, selected_path=path, track=library: self._insert_markup_play(
                    selected_path, track
                )
            )

    def _markup_audio_library_directory(self, library: str) -> Path:
        return library_directory(self.settings, library, create=True)

    def _markup_audio_library_files(self, library: str) -> list[Path]:
        return audio_library_files(self._markup_audio_library_directory(library))

    def _build_markup_voice_button(self, command: dict[str, str]) -> QWidget:
        """Create the Voice selector for the locally available voices."""
        self.markup_voice_menu = QMenu(self)
        self.markup_voice_menu.aboutToShow.connect(
            self._populate_markup_voice_menu
        )
        self.markup_voice_menu_button = QPushButton(command["label"])
        self.markup_voice_menu_button.setObjectName("markupCommandButton")
        self.markup_voice_menu_button.setProperty("markup_color", command["color"])
        self.markup_voice_menu_button.setText(command["label"])
        self.markup_voice_menu_button.setToolTip(
            self.tr("markup_voice_select", "Choose an available local voice")
        )
        self.markup_voice_menu_button.clicked.connect(
            self._show_markup_voice_menu
        )
        self._style_markup_command_button(self.markup_voice_menu_button, command)
        return self.markup_voice_menu_button

    def _style_markup_command_button(
        self,
        button: QPushButton,
        command: dict[str, str],
    ) -> None:
        if not hasattr(self, "_markup_command_button_specs"):
            self._markup_command_button_specs = []
        if not any(existing is button for existing, _command in self._markup_command_button_specs):
            self._markup_command_button_specs.append((button, command))
        if self.ui_theme == DARK_THEME:
            dark_color = {
                "pause": "#fdba74",
                "voice": "#c4b5fd",
                "lang": "#5eead4",
                "speed": "#fdba74",
                "volume": "#7dd3fc",
                "chapter": "#93c5fd",
                "cmd": "#fb923c",
                "preset": "#fcd34d",
                "play": "#6ee7b7",
                "stop": "#fca5a5",
                "reset": "#cbd5e1",
            }.get(command["name"], "#b8c6da")
            button.setStyleSheet(
                "QPushButton#markupCommandButton {"
                "background: #142238;"
                f"color: {dark_color};"
                f"border: 1px solid {dark_color};"
                "border-radius: 14px;"
                "padding: 5px 10px;"
                "font-weight: 600;"
                "}"
                "QPushButton#markupCommandButton:hover {"
                "background: #1b2d47;"
                f"border-color: {dark_color};"
                f"color: {dark_color};"
                "}"
            )
            return
        button.setStyleSheet(
            "QPushButton#markupCommandButton {"
            f"background: {command['background']};"
            f"color: {command['color']};"
            f"border: 1px solid {command['color']};"
            "border-radius: 14px;"
            "padding: 5px 10px;"
            "font-weight: 700;"
            "}"
            "QPushButton#markupCommandButton:hover { background: #ffffff; }"
        )

    def _refresh_markup_command_button_styles(self) -> None:
        for button, command in getattr(self, "_markup_command_button_specs", []):
            self._style_markup_command_button(button, command)

    def _show_markup_voice_menu(self) -> None:
        self._populate_markup_voice_menu()
        self.markup_voice_menu.popup(
            self.markup_voice_menu_button.mapToGlobal(
                self.markup_voice_menu_button.rect().bottomLeft()
            )
        )

    def _populate_markup_voice_menu(self) -> None:
        """Refresh the Voice menu so downloads/imports appear immediately."""
        if not hasattr(self, "markup_voice_menu"):
            return
        menu = self.markup_voice_menu
        menu.clear()
        choices = self._local_markup_voice_choices()
        if not choices:
            empty_action = menu.addAction(
                self.tr(
                    "markup_voice_no_local",
                    "No local voices are available for the selected engine.",
                )
            )
            empty_action.setEnabled(False)
            return
        for name, label in choices:
            action = menu.addAction(label)
            action.triggered.connect(
                lambda _checked=False, voice_name=name: self._insert_markup_voice(
                    voice_name
                )
            )

    def _local_markup_voice_choices(self) -> list[tuple[str, str]]:
        """Return voices usable by markup for the currently selected local engine."""
        if not hasattr(self, "tts_engine_combo"):
            return []
        engine_id = str(self.tts_engine_combo.currentData() or "piper")
        # Use the same catalog as Selected voice. Availability is checked per
        # row below, so new local engines do not need a second allowlist here.
        choices: list[tuple[str, str]] = []
        seen: set[str] = set()
        for row in self._voice_page_rows(engine_id):
            if not self._markup_voice_row_is_local(engine_id, row):
                continue
            name = str(row.get("name", "")).strip()
            if not name or name.casefold() in seen:
                continue
            seen.add(name.casefold())
            language = str(
                row.get("language_name") or row.get("language") or ""
            ).strip()
            # Always make the language a distinct field in the menu. It may
            # also form part of a Qwen display name, but hiding it there made
            # the selector inconsistent with every other engine.
            label = f"{name} ({language or 'Unknown language'})"
            choices.append((name, label))
        return choices

    def _markup_voice_row_is_local(
        self, engine_id: str, row: dict[str, object]
    ) -> bool:
        gallery_voice = row.get("gallery_voice")
        if isinstance(gallery_voice, GalleryVoice):
            return gallery_voice.is_builtin or self.voice_gallery_manager.is_installed(
                gallery_voice
            )
        if bool(row.get("installed", False)):
            return True
        if engine_id == "piper":
            return True
        if engine_id == "kokoro":
            return self.kokoro_python_manager.is_installed()
        if engine_id == "qwen":
            return self.qwen_manager.is_installed()
        return False

    def _text_normalization_configuration(self) -> dict[str, object]:
        if hasattr(self, "text_normalization_panel"):
            return self.text_normalization_panel.configuration()
        value = self.settings.get("text_normalization", {})
        return dict(value) if isinstance(value, dict) else {}

    def _on_text_normalization_settings_changed(self) -> None:
        self._update_text_normalization_editor_state()
        self._refresh_russian_silero_status()
        self._mark_normalization_preview_stale()
        self._save_settings()
        # A project/settings refresh may run during persistence; finish by
        # making the editor reflect the checkbox that is currently visible.
        self._update_text_normalization_editor_state()

    def _update_text_normalization_editor_state(self) -> None:
        if not hasattr(self, "editor_tabs") or not hasattr(
            self,
            "normalized_text_page",
        ):
            return
        enabled = bool(
            self._text_normalization_configuration().get("enabled", False)
        )
        normalized_index = self.editor_tabs.indexOf(self.normalized_text_page)
        if enabled:
            # Removing and reinserting also repairs a tab left hidden by a Qt
            # visibility state from an earlier interface/project refresh.
            if normalized_index >= 0 and not self.editor_tabs.isTabVisible(
                normalized_index
            ):
                self.editor_tabs.removeTab(normalized_index)
                normalized_index = -1
            if normalized_index < 0:
                self.editor_tabs.insertTab(
                    1,
                    self.normalized_text_page,
                    self.normalized_text_tab_label,
                )
            return
        if normalized_index >= 0:
            if self.editor_tabs.currentWidget() is self.normalized_text_page:
                self.editor_tabs.setCurrentWidget(self.original_text_page)
            self.editor_tabs.removeTab(normalized_index)

    def _mark_normalization_preview_stale(self) -> None:
        if not hasattr(self, "normalized_text_editor"):
            return
        if self.russian_normalization_preview_worker is not None:
            self.russian_normalization_preview_worker.request_cancel()
        self.normalization_preview_stale = True
        self.normalization_preview_status.setText(
            self.tr(
                "normalization_preview_stale",
                "Preview pending. Normalize to review the spoken text.",
            )
        )

    def _on_editor_tab_changed(self, index: int) -> None:
        if (
            self.editor_tabs.widget(index) is self.normalized_text_page
            and self.normalization_preview_stale
        ):
            self._refresh_normalized_preview()

    def _show_original_text_tab(self) -> None:
        if hasattr(self, "editor_tabs"):
            self.editor_tabs.setCurrentWidget(self.original_text_page)

    def _normalization_language_hint(self) -> str:
        if hasattr(self, "generation_voice_combo"):
            row = self.generation_voice_combo.currentData()
            if isinstance(row, dict):
                language = str(
                    row.get("language") or row.get("language_name") or ""
                ).strip()
                if language:
                    return language
        engine_id = str(self.tts_engine_combo.currentData() or "piper")
        if engine_id == "f5_russian":
            return "ru"
        if engine_id == "indextts":
            return str(self.indextts_fields["language"].currentData()).lower()
        if engine_id == "omnivoice":
            return self._omnivoice_language_value()
        combo_by_engine = {
            "piper": self.language_combo,
            "chatterbox": self.chatterbox_language_combo,
            "qwen": self.qwen_language_combo,
        }
        combo = combo_by_engine.get(engine_id)
        if combo is not None:
            return str(combo.currentData() or "")
        if engine_id == "kokoro":
            voice_id = str(
                self.kokoro_python_voice_combo.currentData() or "af_heart"
            )
            return self._kokoro_python_language_for_voice(voice_id)
        return ""

    def _refresh_normalized_preview(
        self,
        _checked: bool = False,
        *,
        language_hint: str = "",
    ) -> str:
        if not hasattr(self, "normalized_text_editor"):
            return ""
        source = self.text_editor.toPlainText()
        config = self._text_normalization_configuration()
        if not bool(config.get("enabled", False)):
            self.normalized_text_editor.clear()
            self.normalization_preview_stale = True
            self._update_text_normalization_editor_state()
            return ""
        selected_language = str(config.get("language", "auto"))
        hint = language_hint or self._normalization_language_hint()
        resolved_language = TextNormalizer.resolve_language(
            selected_language,
            hint,
        )
        if resolved_language is None:
            normalized = source
            status = self.tr(
                "normalization_preview_no_dictionary",
                "No dictionary matches the selected voice language. The original text is shown unchanged.",
            )
        else:
            russian_silero = config.get("russian_silero")
            use_russian_silero = bool(
                russian_silero.get("enabled", False)
                if isinstance(russian_silero, dict)
                else False
            )
            if (
                use_russian_silero
                and resolved_language.split("-", 1)[0] == "ru"
            ):
                if not self.russian_normalization_manager.is_installed():
                    normalized = source
                    status = self.tr(
                        "russian_silero_preview_missing",
                        "Russian Silero normalization is enabled but not installed. Install it from Text Normalization first.",
                    )
                else:
                    self._start_russian_normalization_preview(
                        source,
                        language=selected_language,
                        language_hint=hint,
                        rules=config.get("rules"),
                    )
                    return ""
            else:
                result = normalize_text_for_speech(
                    source,
                    enabled=True,
                    language=selected_language,
                    language_hint=hint,
                    preserve_markup=True,
                    rules=config.get("rules"),
                    store=(
                        self.text_normalization_panel.store
                        if hasattr(self, "text_normalization_panel")
                        else None
                    ),
                    engine_id=str(self.tts_engine_combo.currentData() or ""),
                )
                normalized = result.text
                status = self.tr(
                    "normalization_preview_ready",
                    "Preview updated. This is the text that will be prepared for speech.",
                )
        self.normalized_text_editor.setPlainText(normalized)
        self.normalization_preview_status.setText(status)
        self.normalization_preview_stale = False
        return normalized

    def _start_russian_normalization_preview(
        self,
        source: str,
        *,
        language: str,
        language_hint: str,
        rules: object,
    ) -> None:
        if self.russian_normalization_preview_thread is not None:
            return
        self.russian_normalization_preview_source = source
        self.normalization_preview_stale = True
        self.normalization_preview_status.setText(
            self.tr(
                "russian_silero_preview_running",
                "Applying Russian Silero normalization...",
            )
        )
        thread = QThread(self)
        worker = RussianNormalizationPreviewWorker(
            self.russian_normalization_manager,
            source,
            language=language,
            language_hint=language_hint,
            rules=rules,
            engine_id=str(self.tts_engine_combo.currentData() or ""),
            db_path=(
                self.text_normalization_panel.store.db_path
                if hasattr(self, "text_normalization_panel")
                else None
            ),
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_russian_normalization_preview_finished)
        worker.failed.connect(self._on_russian_normalization_preview_failed)
        worker.cancelled.connect(self._on_russian_normalization_preview_cancelled)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_russian_normalization_preview_worker)
        self.russian_normalization_preview_worker = worker
        self.russian_normalization_preview_thread = thread
        thread.start()

    def _on_russian_normalization_preview_finished(
        self,
        text: str,
        _language: str,
        _silero_applied: bool,
    ) -> None:
        if self.text_editor.toPlainText() != self.russian_normalization_preview_source:
            return
        self.normalized_text_editor.setPlainText(text)
        self.normalization_preview_status.setText(
            self.tr(
                "russian_silero_preview_ready",
                "Preview updated with Russian Silero normalization.",
            )
        )
        self.normalization_preview_stale = False

    def _on_russian_normalization_preview_failed(self, message: str) -> None:
        self.log_view.append_event(message)
        self.normalization_preview_status.setText(message)
        self.normalization_preview_stale = True

    def _on_russian_normalization_preview_cancelled(self) -> None:
        self.normalization_preview_stale = True

    def _clear_russian_normalization_preview_worker(self) -> None:
        self.russian_normalization_preview_worker = None
        self.russian_normalization_preview_thread = None

    def _refresh_russian_silero_status(self) -> None:
        if not hasattr(self, "text_normalization_panel"):
            return
        self.text_normalization_panel.set_russian_silero_status(
            self.russian_normalization_manager.is_installed(),
            installing=self.russian_normalization_thread is not None,
        )

    def _show_russian_normalization_install_dialog(self) -> None:
        if self.russian_normalization_thread is not None:
            return
        dialog = self.russian_normalization_install_dialog
        if dialog is not None:
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()
            return
        requirement = ENGINE_INSTALL_REQUIREMENTS["russian_normalization"]
        install_path = self.russian_normalization_manager.dependency_dir
        free_gb, volume = available_disk_space_gb(install_path)
        dialog = EngineInstallDialog(
            self.tr(
                "russian_silero_component_name",
                "Russian normalization (Silero Stress)",
            ),
            requirement,
            free_gb,
            volume,
            self.tr,
            self,
            install_path=install_path,
            existing_model_detected=install_path.exists(),
        )
        self.russian_normalization_install_dialog = dialog
        dialog.install_requested.connect(self._start_russian_normalization_install)
        dialog.cancel_requested.connect(self._cancel_russian_normalization_operation)
        dialog.rejected.connect(
            lambda opened=dialog: self._defer_russian_normalization_install(opened)
        )
        dialog.finished.connect(
            lambda _result, opened=dialog: self._forget_russian_normalization_install_dialog(opened)
        )
        dialog.open()

    def _defer_russian_normalization_install(
        self,
        dialog: EngineInstallDialog,
    ) -> None:
        if dialog.installation_started:
            return
        self.log_view.append_event("Russian Silero normalization installation postponed.")

    def _forget_russian_normalization_install_dialog(
        self,
        dialog: EngineInstallDialog,
    ) -> None:
        if self.russian_normalization_install_dialog is dialog:
            self.russian_normalization_install_dialog = None

    def _start_russian_normalization_install(self) -> None:
        self._start_russian_normalization_operation("install")

    def _remove_russian_normalization(self) -> None:
        if self.russian_normalization_thread is not None:
            return
        answer = QMessageBox.question(
            self,
            self.tr("russian_silero_remove_title", "Remove Russian normalization"),
            self.tr(
                "russian_silero_remove_message",
                "Remove the local Silero Stress runtime? F5-TTS Russian keeps its own separate runtime.",
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._start_russian_normalization_operation("remove")

    def _start_russian_normalization_operation(self, operation: str) -> None:
        if self.russian_normalization_thread is not None:
            return
        thread = QThread(self)
        worker = RussianNormalizationInstallWorker(
            RussianNormalizationManager(),
            operation,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_russian_normalization_progress)
        worker.finished.connect(self._on_russian_normalization_finished)
        worker.failed.connect(self._on_russian_normalization_failed)
        worker.cancelled.connect(self._on_russian_normalization_cancelled)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_russian_normalization_worker)
        self.russian_normalization_worker = worker
        self.russian_normalization_thread = thread
        self._refresh_russian_silero_status()
        thread.start()

    def _cancel_russian_normalization_operation(self) -> None:
        if self.russian_normalization_worker is not None:
            self.russian_normalization_worker.request_cancel()

    def _on_russian_normalization_progress(
        self,
        current: int,
        total: int,
        message: str,
    ) -> None:
        dialog = self.russian_normalization_install_dialog
        if dialog is not None:
            dialog.update_progress(current, total, message)
        self.log_view.append_event(
            install_detail_text(message) if is_install_detail(message) else message
        )

    def _on_russian_normalization_finished(self, path: str) -> None:
        installed = self.russian_normalization_manager.is_installed()
        if hasattr(self, "text_normalization_panel"):
            self.text_normalization_panel.russian_silero_checkbox.setChecked(installed)
        dialog = self.russian_normalization_install_dialog
        if dialog is not None:
            dialog.finish(
                True,
                self.tr(
                    "russian_silero_install_complete",
                    "Russian Silero normalization installation completed.",
                ),
            )
        self.log_view.append_event(f"Russian Silero normalization ready: {path}")
        self._refresh_russian_silero_status()
        self._mark_normalization_preview_stale()

    def _on_russian_normalization_failed(self, message: str) -> None:
        dialog = self.russian_normalization_install_dialog
        if dialog is not None:
            dialog.finish(False, message)
        self.log_view.append_event(message)
        self._refresh_russian_silero_status()
        self._show_error(self.tr("generation_failed", "Generation failed"), message)

    def _on_russian_normalization_cancelled(self) -> None:
        message = self.tr("engine_install_cancelled", "Installation cancelled.")
        dialog = self.russian_normalization_install_dialog
        if dialog is not None:
            dialog.finish(False, message)
        self.log_view.append_event(message)
        self._refresh_russian_silero_status()

    def _clear_russian_normalization_worker(self) -> None:
        self.russian_normalization_worker = None
        self.russian_normalization_thread = None
        self.russian_normalization_manager = RussianNormalizationManager()
        self._refresh_russian_silero_status()

    def _insert_markup_template(self, command: dict[str, str]) -> None:
        if not hasattr(self, "text_editor"):
            return
        template = command["template"]
        cursor_marker = command["cursor"]
        cursor = self.text_editor.textCursor()
        insert_position = cursor.position()
        cursor.insertText(template)
        cursor_position = insert_position + len(cursor_marker)
        cursor.setPosition(cursor_position)
        self.text_editor.setTextCursor(cursor)
        self.text_editor.setFocus()
        self._update_markup_editor_assist()

    def _insert_markup_voice(self, voice_name: str) -> None:
        """Insert a complete, quoted voice command selected from the local menu."""
        if not hasattr(self, "text_editor"):
            return
        name = str(voice_name).strip()
        if not name:
            return
        # LTV markup values are quoted. Voice names normally do not contain
        # quotes, but escaping them preserves a name imported from a file.
        escaped_name = name.replace("\\", "\\\\").replace('"', '\\"')
        cursor = self.text_editor.textCursor()
        cursor.insertText(f'{{{{voice "{escaped_name}"}}}}')
        self.text_editor.setTextCursor(cursor)
        self.text_editor.setFocus()
        self._update_markup_editor_assist()

    def _insert_markup_play(self, path: Path, track: str) -> None:
        """Insert a PLAY command that unambiguously identifies a local asset."""
        if not hasattr(self, "text_editor") or track not in {"music", "sfx"}:
            return
        reference = path.name.replace('"', '\\"')
        cursor = self.text_editor.textCursor()
        cursor.insertText(f'{{{{play "{reference}" track={track} volume=1}}}}')
        self.text_editor.setTextCursor(cursor)
        self.text_editor.setFocus()
        self._update_markup_editor_assist()

    def _update_markup_editor_assist(self) -> None:
        if not hasattr(self, "text_editor"):
            return
        self._show_markup_context_help()

    def _show_markup_context_help(self) -> None:
        context = self._markup_context()
        if context is None:
            QToolTip.hideText()
            return
        command_name = context.get("command", "")
        if not command_name:
            QToolTip.hideText()
            return
        command = self._markup_command_by_name(command_name)
        if command is None:
            QToolTip.showText(
                self.text_editor.mapToGlobal(
                    self.text_editor.cursorRect().bottomRight()
                ),
                self._markup_help_card(
                    "Unknown command",
                    self.tr(
                        "markup_unknown_command_help",
                        "Unknown markup command. Try {{pause}}, {{voice}}, {{lang}}, {{speed}}, {{play}}, {{stop}}, {{chapter}}, {{cmd}} or {{preset}}.",
                    ),
                ),
                self.text_editor,
            )
            return
        QToolTip.showText(
            self.text_editor.mapToGlobal(self.text_editor.cursorRect().bottomRight()),
            self._markup_help_card(
                f"{{{{{command['name']}}}}}",
                self.tr(f"markup_{command['name']}_help", command["help"]),
            ),
            self.text_editor,
        )

    @staticmethod
    def _markup_help_card(title: str, help_text: str) -> str:
        body = escape(help_text)
        body = body.replace(". Examples:", ".<br><br><b>Examples:</b>")
        body = body.replace(". Example:", ".<br><br><b>Example:</b>")
        body = body.replace(". Try", ".<br><br><b>Try:</b>")
        return (
            "<qt>"
            "<div style='min-width: 380px; padding: 10px; line-height: 145%;'>"
            f"<b>{escape(title)}</b><br><br>{body}"
            "</div>"
            "</qt>"
        )

    def _markup_context(self) -> dict[str, str] | None:
        text = self.text_editor.toPlainText()
        cursor_position = self.text_editor.textCursor().position()
        before_cursor = text[:cursor_position]
        opening = before_cursor.rfind("{{")
        if opening < 0:
            return None
        closing = before_cursor.rfind("}}")
        if closing > opening:
            return None
        content = before_cursor[opening + 2 :]
        command_match = re.match(r"\s*([A-Za-z]*)", content)
        command = command_match.group(1).casefold() if command_match else ""
        return {"content": content, "command": command, "start": str(opening)}

    @staticmethod
    def _markup_command_by_name(name: str) -> dict[str, str] | None:
        normalized = name.casefold()
        for command in MARKUP_COMMANDS:
            if command["name"] == normalized:
                return command
        return None

    def _build_voice_panel(self) -> QWidget:
        frame = QFrame()
        frame.setObjectName("card")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(12)

        title = QLabel(self.tr("voice_selection", "Voice selection"))
        title.setObjectName("sectionLabel")
        layout.addWidget(title)

        form = QFormLayout()
        form.setSpacing(12)
        self.language_combo = QComboBox()
        self.language_combo.currentIndexChanged.connect(self._filter_voices)

        voice_row = QWidget()
        voice_layout = QHBoxLayout(voice_row)
        voice_layout.setContentsMargins(0, 0, 0, 0)
        voice_layout.setSpacing(8)
        self.voice_combo = QComboBox()
        self.voice_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.voice_combo.setMinimumContentsLength(24)
        self.manage_voices_button = QPushButton(
            self.tr("manage_voices", "Manage voices")
        )
        self.manage_voices_button.setIcon(ui_icon("voice"))
        self.manage_voices_button.setIconSize(QSize(18, 18))
        self.manage_voices_button.clicked.connect(self._open_voice_manager)
        voice_layout.addWidget(self.voice_combo, 1)
        voice_layout.addWidget(self.manage_voices_button)

        form.addRow(self.tr("language", "Language"), self.language_combo)
        form.addRow(self.tr("voice", "Voice"), voice_row)
        layout.addLayout(form)

        self.voice_help_label = QLabel(
            self.tr(
                "voice_help",
                "Voices are discovered from voices/**/*.onnx when the matching "
                ".onnx.json file is present.",
            )
        )
        self.voice_help_label.setWordWrap(True)
        self.voice_help_label.setObjectName("helperLabel")
        layout.addWidget(self.voice_help_label)
        layout.addStretch(1)
        return frame

    def _build_music_page(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 14, 16, 14)
        card_layout.setSpacing(12)

        title = QLabel(self.tr("audio_libraries", "Audio libraries"))
        title.setObjectName("sectionLabel")
        subtitle = QLabel(
            self.tr(
                "audio_libraries_help",
                "Manage background music and sound effects used by podcast mixes and PLAY markup.",
            )
        )
        subtitle.setObjectName("helperLabel")
        subtitle.setWordWrap(True)
        card_layout.addWidget(title)
        card_layout.addWidget(subtitle)

        self.audio_library_tabs = QTabWidget()
        self.audio_library_tabs.addTab(
            self._build_audio_library_tab("music"),
            self.tr("background_music", "Background music"),
        )
        self.audio_library_tabs.addTab(
            self._build_audio_library_tab("sfx"),
            self.tr("sfx_library", "SFX Library"),
        )
        card_layout.addWidget(self.audio_library_tabs, 1)

        layout.addWidget(card, 1)
        return widget

    def _build_audio_library_tab(self, library: str) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(10, 12, 10, 10)
        layout.setSpacing(10)
        controls = QHBoxLayout()
        controls.addStretch(1)
        label = (
            self.tr("music", "music")
            if library == "music"
            else self.tr("sfx", "SFX")
        )
        import_button = QPushButton(
            self.tr("import_audio_library", "Import {library}", library=label)
        )
        import_button.setIcon(ui_icon("file"))
        import_button.setIconSize(QSize(18, 18))
        import_button.clicked.connect(
            self._import_music_file if library == "music" else self._import_sfx_file
        )
        download_button = QPushButton(
            self.tr(
                "download_remote_music"
                if library == "music"
                else "download_remote_sfx",
                "Download Remote Music"
                if library == "music"
                else "Download Remote SFX",
            )
        )
        download_button.setIcon(ui_icon("export"))
        download_button.setIconSize(QSize(18, 18))
        download_button.clicked.connect(
            lambda _checked=False, item=library: self._show_remote_audio_sources(
                item
            )
        )
        open_button = QPushButton(
            self.tr("open_audio_library", "Open {library} folder", library=label)
        )
        open_button.setIcon(ui_icon("folder"))
        open_button.setIconSize(QSize(18, 18))
        open_button.clicked.connect(
            self._open_music_folder if library == "music" else self._open_sfx_folder
        )
        controls.addWidget(import_button)
        controls.addWidget(download_button)
        controls.addWidget(open_button)
        layout.addLayout(controls)

        columns = 5 if library == "music" else 4
        table = QTableWidget(0, columns)
        headers = [
            self.tr("track_name", "Track"),
            self.tr("duration", "Duration"),
            self.tr("file_size", "Size"),
            self.tr("actions", "Actions"),
        ]
        if library == "music":
            headers.insert(0, self.tr("default", "Default"))
        table.setHorizontalHeaderLabels(headers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        for column in range(columns):
            table.horizontalHeader().setSectionResizeMode(
                column,
                QHeaderView.ResizeMode.Stretch
                if column == (1 if library == "music" else 0)
                else QHeaderView.ResizeMode.ResizeToContents,
            )
        table.setAlternatingRowColors(True)
        layout.addWidget(table, 1)
        status = QLabel()
        status.setObjectName("helperLabel")
        status.setWordWrap(True)
        layout.addWidget(status)

        if library == "music":
            self.import_music_button = import_button
            self.download_remote_music_button = download_button
            self.open_music_folder_button = open_button
            self.music_table = table
            self.music_status_label = status
        else:
            self.import_sfx_button = import_button
            self.download_remote_sfx_button = download_button
            self.open_sfx_folder_button = open_button
            self.sfx_table = table
            self.sfx_status_label = status
        return widget

    def _show_remote_audio_sources(self, library: str) -> None:
        is_music = library == "music"
        dialog = QDialog(self)
        dialog.setModal(True)
        dialog.setWindowTitle(
            self.tr(
                "remote_music_sources_title"
                if is_music
                else "remote_sfx_sources_title",
                "Download Remote Music"
                if is_music
                else "Download Remote SFX",
            )
        )
        dialog.setMinimumSize(680, 480)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)

        title = QLabel(dialog.windowTitle())
        title.setObjectName("sectionLabel")
        layout.addWidget(title)
        help_label = QLabel(
            self.tr(
                "remote_audio_sources_help",
                "These links open in your browser. Review the license of each "
                "download before publishing it; free does not always mean "
                "attribution-free or commercial use.",
            )
        )
        help_label.setObjectName("helperLabel")
        help_label.setWordWrap(True)
        layout.addWidget(help_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        source_container = QWidget()
        source_layout = QVBoxLayout(source_container)
        source_layout.setContentsMargins(0, 0, 4, 0)
        source_layout.setSpacing(8)
        for name, url, description in self._remote_audio_sources(library):
            source_frame = QFrame()
            source_frame.setObjectName("inlineStatusFrame")
            item_layout = QVBoxLayout(source_frame)
            item_layout.setContentsMargins(12, 10, 12, 10)
            item_layout.setSpacing(4)
            name_label = QLabel(name)
            name_font = name_label.font()
            name_font.setBold(True)
            name_label.setFont(name_font)
            link_label = QLabel(
                f'<a href="{escape(url)}">{escape(url)}</a>'
            )
            link_label.setOpenExternalLinks(True)
            link_label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextBrowserInteraction
            )
            description_label = QLabel(description)
            description_label.setObjectName("helperLabel")
            description_label.setWordWrap(True)
            item_layout.addWidget(name_label)
            item_layout.addWidget(link_label)
            item_layout.addWidget(description_label)
            source_layout.addWidget(source_frame)
        source_layout.addStretch(1)
        scroll.setWidget(source_container)
        layout.addWidget(scroll, 1)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        close_button = QPushButton(self.tr("close", "Close"))
        close_button.setIcon(ui_icon("close"))
        close_button.setMinimumWidth(120)
        close_button.setDefault(True)
        close_button.clicked.connect(dialog.accept)
        button_row.addWidget(close_button)
        layout.addLayout(button_row)
        dialog.exec()

    def _remote_audio_sources(
        self,
        library: str,
    ) -> tuple[tuple[str, str, str], ...]:
        if library == "music":
            return (
                (
                    "Pixabay Music",
                    "https://pixabay.com/es/music/",
                    self.tr(
                        "remote_music_pixabay_description",
                        "260,000+ royalty-free music tracks. The Pixabay "
                        "Content License generally allows use without "
                        "attribution, subject to its prohibited uses.",
                    ),
                ),
                (
                    "Mixkit Music",
                    "https://mixkit.co/free-stock-music/",
                    self.tr(
                        "remote_music_mixkit_description",
                        "Free stock music organized by genre and mood under "
                        "the Mixkit Stock Music Free License.",
                    ),
                ),
                (
                    "Free Music Archive",
                    "https://freemusicarchive.org/home",
                    self.tr(
                        "remote_music_fma_description",
                        "Original music under Creative Commons, public-domain "
                        "or custom licenses. Check the license shown on every track.",
                    ),
                ),
                (
                    "Incompetech",
                    "https://incompetech.com/music/royalty-free/",
                    self.tr(
                        "remote_music_incompetech_description",
                        "Kevin MacLeod's royalty-free catalog. Free Creative "
                        "Commons use requires visible attribution; a paid "
                        "license is available when credit is not possible.",
                    ),
                ),
                (
                    "YouTube Audio Library",
                    "https://www.youtube.com/audiolibrary",
                    self.tr(
                        "remote_music_youtube_description",
                        "Royalty-free production music in YouTube Studio. A "
                        "Google sign-in is required and some Creative Commons "
                        "tracks require attribution.",
                    ),
                ),
            )
        return (
            (
                "Pixabay Sound Effects",
                "https://pixabay.com/es/sound-effects/",
                self.tr(
                    "remote_sfx_pixabay_description",
                    "120,000+ free sound-effect tracks under the Pixabay "
                    "Content License, generally without required attribution.",
                ),
            ),
            (
                "Mixkit Sound Effects",
                "https://mixkit.co/free-sound-effects/",
                self.tr(
                    "remote_sfx_mixkit_description",
                    "Free MP3 and WAV effects for personal and commercial "
                    "projects, with no sign-up or attribution required.",
                ),
            ),
            (
                "Freesound",
                "https://freesound.org/",
                self.tr(
                    "remote_sfx_freesound_description",
                    "A large community library of recordings, ambiences, loops "
                    "and samples. Each sound has its own CC0, CC BY or CC BY-NC "
                    "license, so check attribution and commercial-use terms.",
                ),
            ),
            (
                "ZapSplat",
                "https://www.zapsplat.com/",
                self.tr(
                    "remote_sfx_zapsplat_description",
                    "160,000+ effects. The free Basic account provides MP3 "
                    "downloads and requires attribution; Premium removes that "
                    "requirement.",
                ),
            ),
            (
                "YouTube Audio Library",
                "https://www.youtube.com/audiolibrary",
                self.tr(
                    "remote_sfx_youtube_description",
                    "Downloadable MP3 sound effects inside YouTube Studio, "
                    "searchable by category and duration. Google sign-in required.",
                ),
            ),
        )

    def _show_external_voice_libraries(self) -> None:
        dialog = QDialog(self)
        dialog.setModal(True)
        dialog.setWindowTitle(
            self.tr("external_voice_libraries", "External Voice Libraries")
        )
        dialog.setMinimumSize(720, 520)

        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(12)
        title = QLabel(dialog.windowTitle())
        title.setObjectName("sectionLabel")
        help_label = QLabel(
            self.tr(
                "external_voice_libraries_help",
                "These links open in your browser. Before downloading or cloning a "
                "voice, verify the license, source terms, and the speaker's consent. "
                "Some datasets are intended for research only or contain mixed licenses.",
            )
        )
        help_label.setObjectName("helperLabel")
        help_label.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(help_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        entries = QWidget()
        entries_layout = QVBoxLayout(entries)
        entries_layout.setContentsMargins(0, 0, 4, 0)
        entries_layout.setSpacing(8)
        for name, url, description in self._external_voice_libraries():
            source_frame = QFrame()
            source_frame.setObjectName("inlineStatusFrame")
            source_layout = QVBoxLayout(source_frame)
            source_layout.setContentsMargins(12, 10, 12, 10)
            source_layout.setSpacing(4)
            name_label = QLabel(name)
            name_label.setObjectName("sectionLabel")
            url_label = QLabel(f'<a href="{url}">{url}</a>')
            url_label.setOpenExternalLinks(True)
            url_label.setTextInteractionFlags(
                Qt.TextInteractionFlag.TextBrowserInteraction
            )
            description_label = QLabel(description)
            description_label.setObjectName("helperLabel")
            description_label.setWordWrap(True)
            source_layout.addWidget(name_label)
            source_layout.addWidget(url_label)
            source_layout.addWidget(description_label)
            entries_layout.addWidget(source_frame)
        entries_layout.addStretch(1)
        scroll.setWidget(entries)
        layout.addWidget(scroll, 1)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        close_button = QPushButton(self.tr("close", "Close"))
        close_button.clicked.connect(dialog.accept)
        button_row.addWidget(close_button)
        layout.addLayout(button_row)
        dialog.exec()

    @staticmethod
    def _external_voice_libraries() -> tuple[tuple[str, str, str], ...]:
        return (
            (
                "yaph/tts-samples",
                "https://github.com/yaph/tts-samples/tree/main/mp3",
                "300+ synthetic TTS samples across 70+ languages. Useful as a "
                "demonstration catalog, not as original human voices.",
            ),
            (
                "Voice-Zero",
                "https://github.com/OwenTyme/voice-zero",
                "About 150 clean, normalized FLAC samples prepared for cloning. "
                "The base folder is CC0; emotional variations are separate.",
            ),
            (
                "Kyutai TTS Voices",
                "https://huggingface.co/kyutai/tts-voices",
                "228 verified donated voices plus other packs. The voice-donations "
                "folder is CC0; licenses vary in other folders.",
            ),
            (
                "Open Swara",
                "https://github.com/jaymunshi/open-swara",
                "4,065 multilingual voices in 44 languages, organized by language "
                "and gender. Some upstream sources have non-commercial restrictions.",
            ),
            (
                "MiniMax TTS Multilingual Test Set",
                "https://huggingface.co/datasets/MiniMaxAI/TTS-Multilingual-Test-Set",
                "A small multilingual catalog: one male and one female voice in 24 "
                "languages, with Spanish, transcripts, and short samples.",
            ),
            (
                "YodasSpeakerPool",
                "https://huggingface.co/datasets/fangningshao/YodasSpeakerPool",
                "7,600 English and Chinese speakers with transcripts, emotion, "
                "dialect, style, noise level, and voice descriptions.",
            ),
        )

    def _build_review_page(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 14, 16, 14)
        card_layout.setSpacing(12)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel(self.tr("review_library", "Generation Review"))
        title.setObjectName("sectionLabel")
        self.review_subtitle_label = QLabel(
            self.tr(
                "review_library_help",
                "Review generated segments, similarity scores, and transcripts.",
            )
        )
        self.review_subtitle_label.setObjectName("helperLabel")
        self.review_subtitle_label.setWordWrap(True)
        title_box.addWidget(title)
        title_box.addWidget(self.review_subtitle_label)
        header.addLayout(title_box, 1)

        filter_box = QHBoxLayout()
        filter_box.setSpacing(6)
        filter_label = QLabel(self.tr("filter", "Filter"))
        filter_label.setObjectName("helperLabel")
        self.review_filter_combo = QComboBox()
        self.review_filter_combo.addItem(self.tr("review_filter_all", "All"), "all")
        self.review_filter_combo.addItem(
            self.tr("review_filter_attention", "Needs attention"),
            "attention",
        )
        self.review_filter_combo.addItem(
            self.tr("review_filter_retry", "Needs retry"),
            "retry_needed",
        )
        self.review_filter_combo.addItem(
            self.tr("review_filter_review", "Needs review"),
            "review",
        )
        self.review_filter_combo.addItem(
            self.tr("review_filter_approved", "Approved"),
            "approved",
        )
        self.review_filter_combo.addItem(
            self.tr("review_filter_not_verified", "Not verified"),
            "not_verified",
        )
        self.review_filter_combo.addItem(
            self.tr("review_filter_edited", "Edited"),
            "edited",
        )
        self.review_filter_combo.currentIndexChanged.connect(
            lambda _index: self._refresh_review_page()
        )
        filter_box.addWidget(filter_label)
        filter_box.addWidget(self.review_filter_combo)
        header.addLayout(filter_box)

        self.review_refresh_button = QPushButton(self.tr("refresh", "Refresh"))
        self.review_refresh_button.setIcon(ui_icon("refresh"))
        self.review_refresh_button.setIconSize(QSize(18, 18))
        self.review_refresh_button.clicked.connect(self._refresh_review_page)
        self.review_verify_button = QPushButton(
            self.tr("verify_segments", "Verify segments")
        )
        self.review_verify_button.setIcon(ui_icon("review"))
        self.review_verify_button.setIconSize(QSize(18, 18))
        self.review_verify_button.clicked.connect(self._start_latest_verification)
        self.review_rebuild_button = QPushButton(
            self.tr("review_rebuild_audiobook", "Rebuild audiobook")
        )
        self.review_rebuild_button.setIcon(ui_icon("render"))
        self.review_rebuild_button.setIconSize(QSize(18, 18))
        self.review_rebuild_button.clicked.connect(self._start_review_rebuild)
        header.addWidget(self.review_refresh_button)
        header.addWidget(self.review_verify_button)
        header.addWidget(self.review_rebuild_button)
        card_layout.addLayout(header)

        self.review_table = QTableWidget(0, 8)
        self.review_table.setHorizontalHeaderLabels(
            [
                "#",
                self.tr("chapter", "Chapter"),
                self.tr("status", "Status"),
                self.tr("similarity", "Similarity"),
                self.tr("review_tail", "Audio tail"),
                self.tr("source_text", "Source text"),
                self.tr("transcript", "Transcript"),
                self.tr("actions", "Actions"),
            ]
        )
        self.review_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.review_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.review_table.verticalHeader().setVisible(False)
        self.review_table.setAlternatingRowColors(True)
        self.review_table.itemSelectionChanged.connect(
            self._on_review_selection_changed
        )
        review_header = self.review_table.horizontalHeader()
        review_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        review_header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        review_header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        review_header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        review_header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        review_header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        review_header.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        review_header.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        card_layout.addWidget(self.review_table, 1)

        detail_frame = QFrame()
        detail_frame.setObjectName("inlineStatusFrame")
        detail_layout = QVBoxLayout(detail_frame)
        detail_layout.setContentsMargins(12, 10, 12, 10)
        detail_layout.setSpacing(8)
        self.review_detail_label = QLabel(
            self.tr(
                "review_select_segment",
                "Select a segment to inspect the full original and transcript.",
            )
        )
        self.review_detail_label.setObjectName("helperLabel")
        detail_layout.addWidget(self.review_detail_label)
        detail_splitter = QSplitter(Qt.Orientation.Horizontal)
        source_box = QWidget()
        source_layout = QVBoxLayout(source_box)
        source_layout.setContentsMargins(0, 0, 0, 0)
        source_layout.setSpacing(4)
        source_label = QLabel(
            self.tr("review_source_editable", "Source text (editable)")
        )
        source_label.setObjectName("helperLabel")
        self.review_source_detail = QTextEdit()
        self.review_source_detail.setReadOnly(False)
        self.review_source_detail.setMinimumHeight(110)
        self.review_source_detail.setPlaceholderText(
            self.tr(
                "review_source_edit_hint",
                "You can edit this text here, then save and regenerate the segment.",
            )
        )
        source_layout.addWidget(source_label)
        source_layout.addWidget(self.review_source_detail)
        transcript_box = QWidget()
        transcript_layout = QVBoxLayout(transcript_box)
        transcript_layout.setContentsMargins(0, 0, 0, 0)
        transcript_layout.setSpacing(4)
        transcript_label = QLabel(self.tr("transcript", "Transcript"))
        transcript_label.setObjectName("helperLabel")
        self.review_transcript_detail = QTextEdit()
        self.review_transcript_detail.setReadOnly(True)
        self.review_transcript_detail.setMinimumHeight(110)
        transcript_layout.addWidget(transcript_label)
        transcript_layout.addWidget(self.review_transcript_detail)
        detail_splitter.addWidget(source_box)
        detail_splitter.addWidget(transcript_box)
        detail_splitter.setSizes([1, 1])
        detail_layout.addWidget(detail_splitter)
        detail_actions = QHBoxLayout()
        detail_actions.setSpacing(8)
        self.review_save_text_button = QPushButton(
            self.tr("review_save_text", "Save text changes")
        )
        self.review_save_text_button.setIcon(ui_icon("save"))
        self.review_save_text_button.clicked.connect(self._save_review_segment_text)
        self.review_play_current_button = QPushButton(
            self.tr("review_play_current", "Play current audio")
        )
        self.review_play_current_button.setIcon(ui_icon("play"))
        self.review_play_current_button.clicked.connect(self._play_selected_review_audio)
        self.review_waveform_cut_button = QPushButton(
            self.tr("review_waveform_cut", "Waveform & Cut")
        )
        self.review_waveform_cut_button.setIcon(ui_icon("edit"))
        self.review_waveform_cut_button.clicked.connect(
            self._open_selected_tail_waveform
        )
        self.review_waveform_cut_button.setVisible(False)
        self.review_cut_audio_tail_button = QPushButton(
            self.tr("review_cut_audio_tail", "Cut Audio Tail")
        )
        self.review_cut_audio_tail_button.setIcon(ui_icon("edit"))
        self.review_cut_audio_tail_button.clicked.connect(
            self._quick_cut_selected_audio_tail
        )
        self.review_cut_audio_tail_button.setVisible(False)
        self.review_regenerate_button = QPushButton(
            self.tr("review_regenerate_segment", "Regenerate segment")
        )
        self.review_regenerate_button.setIcon(ui_icon("regenerate"))
        self.review_regenerate_button.clicked.connect(
            self._regenerate_selected_review_segment
        )
        detail_actions.addWidget(self.review_save_text_button)
        detail_actions.addWidget(self.review_play_current_button)
        self.review_segment_detail_button = QPushButton(self.tr("segment_detail", "Segment detail"))
        self.review_segment_detail_button.setIcon(ui_icon("edit"))
        self.review_segment_detail_button.clicked.connect(self._open_review_segment_detail)
        detail_actions.addWidget(self.review_segment_detail_button)
        detail_actions.addWidget(self.review_waveform_cut_button)
        detail_actions.addWidget(self.review_cut_audio_tail_button)
        detail_actions.addWidget(self.review_regenerate_button)
        detail_actions.addStretch(1)
        detail_layout.addLayout(detail_actions)
        card_layout.addWidget(detail_frame)

        self.review_status_label = QLabel()
        self.review_status_label.setObjectName("helperLabel")
        self.review_status_label.setWordWrap(True)
        self.review_progress_bar = QProgressBar()
        self.review_progress_bar.setRange(0, 100)
        self.review_progress_bar.setValue(0)
        self.review_progress_bar.setVisible(False)
        card_layout.addWidget(self.review_status_label)
        card_layout.addWidget(self.review_progress_bar)

        layout.addWidget(card, 1)
        return widget

    def _build_voices_page(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        card = QFrame()
        card.setObjectName("card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(16, 14, 16, 14)
        card_layout.setSpacing(12)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel(self.tr("voices_library", "Voice Library"))
        title.setObjectName("sectionLabel")
        self.voices_engine_label = QLabel()
        self.voices_engine_label.setObjectName("helperLabel")
        self.voices_engine_label.setWordWrap(True)
        title_box.addWidget(title)
        title_box.addWidget(self.voices_engine_label)
        header.addLayout(title_box, 1)

        self.voices_refresh_button = QPushButton(self.tr("refresh", "Refresh"))
        self.voices_refresh_button.setIcon(ui_icon("refresh"))
        self.voices_refresh_button.setIconSize(QSize(18, 18))
        self.voices_refresh_button.clicked.connect(self._refresh_voices_page)
        self.voices_sync_button = QPushButton(self.tr("sync_catalog", "Sync catalog"))
        self.voices_sync_button.setIcon(ui_icon("save"))
        self.voices_sync_button.setIconSize(QSize(18, 18))
        self.voices_sync_button.clicked.connect(self._sync_voice_gallery)
        self.voices_external_libraries_button = QPushButton(
            self.tr("external_voice_libraries", "External Voice Libraries")
        )
        self.voices_external_libraries_button.setIcon(ui_icon("export"))
        self.voices_external_libraries_button.setIconSize(QSize(18, 18))
        self.voices_external_libraries_button.clicked.connect(
            self._show_external_voice_libraries
        )
        self.voices_manage_button = QPushButton(self.tr("manage", "Manage"))
        self.voices_manage_button.setIcon(ui_icon("settings"))
        self.voices_manage_button.setIconSize(QSize(18, 18))
        self.voices_manage_button.clicked.connect(self._voices_primary_manage_action)
        self.voices_design_button = QPushButton("Design Voice")
        self.voices_design_button.setIcon(ui_icon("render"))
        self.voices_design_button.setIconSize(QSize(18, 18))
        self.voices_design_button.clicked.connect(self._open_voice_design_dialog)
        header.addWidget(self.voices_refresh_button)
        header.addWidget(self.voices_sync_button)
        header.addWidget(self.voices_external_libraries_button)
        header.addWidget(self.voices_manage_button)
        header.addWidget(self.voices_design_button)
        card_layout.addLayout(header)

        filters = QHBoxLayout()
        filters.setSpacing(8)
        self.voices_filter_edit = QLineEdit()
        self.voices_filter_edit.setPlaceholderText(
            self.tr(
                "search_voices_descriptions_tags",
                "Search voices, descriptions, styles or tags...",
            )
        )
        self.voices_filter_timer = QTimer(self)
        self.voices_filter_timer.setSingleShot(True)
        self.voices_filter_timer.setInterval(120)
        self.voices_filter_timer.timeout.connect(self._refresh_voices_page)
        self.voices_filter_edit.textChanged.connect(
            lambda _text: self.voices_filter_timer.start()
        )
        self.voices_filter_field_combo = QComboBox()
        for label, field in (
            (self.tr("all_fields", "All fields"), "all"),
            (self.tr("voice", "Voice"), "name"),
            (self.tr("short_description", "Short description"), "short_description"),
            (self.tr("language", "Language"), "language"),
            (self.tr("gender", "Gender"), "gender"),
            (self.tr("age_style", "Age style"), "age_style"),
            (self.tr("voice_style", "Voice style"), "voice_style"),
            (self.tr("tags", "Tags"), "tags"),
        ):
            self.voices_filter_field_combo.addItem(label, field)
        self.voices_filter_field_combo.currentIndexChanged.connect(
            self._refresh_voices_page
        )
        filters.addWidget(self.voices_filter_edit, 1)
        filters.addWidget(self.voices_filter_field_combo)
        card_layout.addLayout(filters)

        self.voices_table = QTableWidget(0, 10)
        self.voices_table.setHorizontalHeaderLabels(
            [
                self.tr("selected", "Selected"),
                self.tr("voice", "Voice"),
                self.tr("short_description", "Short description"),
                self.tr("language", "Language"),
                self.tr("gender", "Gender"),
                self.tr("age_style", "Age style"),
                self.tr("voice_style", "Voice style"),
                self.tr("type", "Type"),
                self.tr("status", "Status"),
                self.tr("actions", "Actions"),
            ]
        )
        self.voices_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.voices_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.voices_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        # Row highlighting alone is not a voice selection.  Treat a click on
        # any data cell as the same explicit action as the Select (✓) button.
        self.voices_table.cellClicked.connect(self._on_voice_page_cell_clicked)
        self.voices_table.verticalHeader().setVisible(False)
        self.voices_table.setAlternatingRowColors(True)
        self.voices_table.setSortingEnabled(True)
        voices_header = self.voices_table.horizontalHeader()
        voices_header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        voices_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        voices_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        voices_header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        voices_header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        voices_header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        voices_header.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        voices_header.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        voices_header.setSectionResizeMode(8, QHeaderView.ResizeMode.ResizeToContents)
        voices_header.setSectionResizeMode(9, QHeaderView.ResizeMode.ResizeToContents)
        card_layout.addWidget(self.voices_table, 1)

        self.voices_status_label = QLabel()
        self.voices_status_label.setObjectName("helperLabel")
        self.voices_status_label.setWordWrap(True)
        self.voices_progress_bar = QProgressBar()
        self.voices_progress_bar.setRange(0, 100)
        self.voices_progress_bar.setValue(0)
        self.voices_progress_bar.setVisible(False)
        card_layout.addWidget(self.voices_status_label)
        card_layout.addWidget(self.voices_progress_bar)

        self.voice_preview_frame = QFrame()
        self.voice_preview_frame.setObjectName("inlineStatusFrame")
        preview_layout = QHBoxLayout(self.voice_preview_frame)
        preview_layout.setContentsMargins(12, 10, 12, 10)
        preview_layout.setSpacing(10)
        self.voice_preview_status_label = QLabel()
        self.voice_preview_status_label.setObjectName("helperLabel")
        self.voice_preview_status_label.setWordWrap(True)
        self.voice_preview_bar = QProgressBar()
        self.voice_preview_bar.setRange(0, 0)
        self.voice_preview_bar.setTextVisible(False)
        self.voice_preview_bar.setFixedWidth(150)
        preview_layout.addWidget(self.voice_preview_status_label, 1)
        preview_layout.addWidget(self.voice_preview_bar)
        self.voice_preview_pause_button = QPushButton(self.tr("pause", "Pause"))
        self.voice_preview_pause_button.setIcon(ui_icon("pause"))
        self.voice_preview_pause_button.setToolTip(self.tr("pause", "Pause"))
        self.voice_preview_pause_button.clicked.connect(self._pause_voice_preview)
        self.voice_preview_stop_button = QPushButton(self.tr("stop", "Stop"))
        self.voice_preview_stop_button.setIcon(ui_icon("stop", danger=True))
        self.voice_preview_stop_button.setToolTip(self.tr("stop", "Stop"))
        self.voice_preview_stop_button.clicked.connect(self._stop_voice_preview)
        self.voice_preview_restart_button = QPushButton(
            self.tr("restart_preview", "Restart")
        )
        self.voice_preview_restart_button.setIcon(ui_icon("refresh"))
        self.voice_preview_restart_button.setToolTip(
            self.tr("restart_preview", "Restart")
        )
        self.voice_preview_restart_button.clicked.connect(self._restart_voice_preview)
        preview_layout.addWidget(self.voice_preview_pause_button)
        preview_layout.addWidget(self.voice_preview_stop_button)
        preview_layout.addWidget(self.voice_preview_restart_button)
        self._refresh_voice_preview_controls()
        self.voice_preview_frame.setVisible(False)
        card_layout.addWidget(self.voice_preview_frame)

        layout.addWidget(card, 1)
        return widget

    def _build_settings_page(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        header_layout = QHBoxLayout()
        self.back_button = QPushButton(
            self.tr("back_to_generation", "Back to generation")
        )
        self.back_button.setIcon(ui_icon("back"))
        self.back_button.clicked.connect(self._show_generation)
        self.back_button.setVisible(False)
        title = QLabel(self.tr("settings", "Settings"))
        title.setObjectName("sectionLabel")
        title.setVisible(False)
        header_layout.addWidget(self.back_button)
        header_layout.addWidget(title)
        header_layout.addStretch(1)
        layout.addLayout(header_layout)

        self.settings_tabs = QTabWidget()
        self.settings_tabs.addTab(
            self._build_general_settings(),
            ui_icon("settings"),
            self.tr("general_settings", "General"),
        )
        self.settings_tabs.addTab(
            self._build_tts_engine_settings(),
            ui_icon("voice"),
            self.tr("tts_models_tab", "TTS Engines"),
        )
        self.settings_tabs.addTab(
            self._build_review_settings(),
            ui_icon("review"),
            self.tr("review_settings", "Review"),
        )
        self.text_normalization_panel = TextNormalizationSettingsWidget(self.tr)
        self.text_normalization_panel.settingsChanged.connect(
            self._on_text_normalization_settings_changed
        )
        self.text_normalization_panel.dictionaryChanged.connect(
            self._mark_normalization_preview_stale
        )
        self.text_normalization_panel.russianSileroInstallRequested.connect(
            self._show_russian_normalization_install_dialog
        )
        self.text_normalization_panel.russianSileroRemoveRequested.connect(
            self._remove_russian_normalization
        )
        self._refresh_russian_silero_status()
        self.settings_tabs.addTab(
            self.text_normalization_panel,
            ui_icon("language"),
            self.tr("text_normalization_tab", "Text Normalization"),
        )
        self.settings_tabs.addTab(
            self._build_local_server_settings(),
            ui_icon("server"),
            self.tr("local_server_settings", "Shared Engine Host"),
        )
        self.settings_tabs.addTab(
            self._build_advanced_settings(),
            ui_icon("settings"),
            self.tr("advanced_settings", "Advanced"),
        )
        self.video_storyboard_settings = VideoStoryboardSettingsWidget(self.tr)
        self.video_storyboard_settings.settingsChanged.connect(
            self._on_video_storyboard_settings_changed
        )
        self.settings_tabs.addTab(
            self.video_storyboard_settings,
            ui_icon("storyboard"),
            self.tr("video_storyboard_settings", "Video Storyboard (Beta)"),
        )
        layout.addWidget(self.settings_tabs, 1)
        self.continuity_analysis_settings = StoryboardAnalysisSettingsWidget(self.tr)
        self.continuity_analysis_settings.settingsChanged.connect(self._on_video_storyboard_settings_changed)
        self.continuity_settings_dialog = QDialog(self)
        self.continuity_settings_dialog.setWindowTitle(self.tr("continuity_settings_tab", "Continuity analysis"))
        self.continuity_settings_dialog.resize(1380, 900)
        self.continuity_settings_dialog.setModal(True)
        continuity_layout = QVBoxLayout(self.continuity_settings_dialog)
        continuity_layout.addWidget(self.continuity_analysis_settings)
        continuity_note = QLabel(self.tr("continuity_settings_autosave", "Changes are saved automatically and apply to the next analysis."))
        continuity_note.setWordWrap(True)
        continuity_layout.addWidget(continuity_note)
        continuity_close = QPushButton(self.tr("close", "Close"))
        continuity_close.clicked.connect(self.continuity_settings_dialog.close)
        continuity_layout.addWidget(continuity_close)
        self.video_storyboard_settings.continuitySettingsRequested.connect(self.continuity_settings_dialog.open)
        return widget

    def _toggle_settings(self) -> None:
        if self.page_stack.currentIndex() != 1:
            self._show_settings_page()
        else:
            self._show_generation()

    def _show_generation(self) -> None:
        self._update_text_normalization_editor_state()
        self._show_page(
            0,
            "generate",
            self.tr("generation_settings", "Generation"),
            self.tr(
                "generation_page_subtitle",
                "Paste long-form text, choose a voice, and generate clean MP3 narration.",
            ),
            "generate",
        )

    def _show_settings_page(self) -> None:
        self._show_page(
            1,
            "settings",
            self.tr("settings", "Settings"),
            self.tr(
                "settings_page_subtitle",
                "Configure engines, output, podcast mixing, and advanced generation options.",
            ),
            "settings",
        )
        self._refresh_wav_cache_stats(force=False)

    def _show_gpu_settings(self, _checked: bool = False) -> None:
        self._show_settings_page()
        self.settings_tabs.setCurrentIndex(0)
        self.gpu_device_combo.setFocus(Qt.FocusReason.ShortcutFocusReason)
        QTimer.singleShot(
            0,
            lambda: self.general_settings_scroll.ensureWidgetVisible(
                self.gpu_settings_group
            ),
        )

    def _run_pending_installer_setup(self) -> None:
        setup = self.settings.get("installer_setup", {})
        if not isinstance(setup, dict) or setup.get("completed"):
            return
        pending = [
            str(item)
            for item in setup.get("pending_installs", [])
            if str(item) in {"omnivoice", "faster_whisper"}
        ]
        if not pending:
            return

        selected_engine = str(self.settings.get("tts_engine", "")).strip()
        if "omnivoice" in pending and selected_engine != "omnivoice":
            self._complete_pending_installer_setup(
                notify=False,
                note=(
                    "Skipped optional OmniVoice first-run setup because the "
                    f"selected TTS engine is {selected_engine or 'not OmniVoice'}."
                ),
            )
            return

        profile = str(setup.get("profile", "gpu")).casefold()
        if "faster_whisper" in pending:
            review = self.settings.get("review", {})
            if not isinstance(review, dict):
                review = {}
            review["enabled"] = True
            review["auto_verify_after_generation"] = True
            self.settings["review"] = review
        self.settings_manager.save(self.settings)
        self._restore_settings()
        self._show_settings_page()
        if hasattr(self, "settings_tabs"):
            self.settings_tabs.setCurrentIndex(1)

        QMessageBox.information(
            self,
            self.tr("installer_setup_title", "LocalText2Voice setup"),
            self.tr(
                "installer_gpu_setup_message",
                "The GPU profile was selected during installation. "
                "LocalText2Voice will now download and prepare OmniVoice and Faster Whisper. "
                "This can take several minutes and requires an internet connection.",
            )
            if profile == "gpu"
            else self.tr(
                "installer_setup_message",
                "LocalText2Voice will now prepare the selected optional components.",
            ),
        )
        self.installer_setup_queue = pending
        self.installer_setup_running = True
        self._start_next_installer_setup_task()

    def _start_next_installer_setup_task(self) -> None:
        if not self.installer_setup_running:
            return
        while self.installer_setup_queue:
            task = self.installer_setup_queue.pop(0)
            if task == "omnivoice":
                if OmniVoiceManager().is_installed():
                    self.log_view.append_event("Installer setup: OmniVoice already installed.")
                    continue
                self._select_combo_data(self.tts_engine_combo, "omnivoice")
                self._on_tts_engine_changed()
                if hasattr(self, "settings_tabs"):
                    self.settings_tabs.setCurrentIndex(1)
                self._install_omnivoice()
                return
            if task == "faster_whisper":
                if FasterWhisperManager().is_installed():
                    self.log_view.append_event(
                        "Installer setup: Faster Whisper already installed."
                    )
                    continue
                if hasattr(self, "settings_tabs"):
                    self.settings_tabs.setCurrentIndex(2)
                self._install_faster_whisper()
                return
        self._complete_pending_installer_setup()

    def _continue_pending_installer_setup(self) -> None:
        if self.installer_setup_running:
            QTimer.singleShot(500, self._start_next_installer_setup_task)

    def _abort_pending_installer_setup(self, message: str) -> None:
        if not self.installer_setup_running:
            return
        setup = self.settings.get("installer_setup", {})
        if not isinstance(setup, dict):
            setup = {}
        setup["completed"] = False
        setup["last_error"] = message
        setup["pending_installs"] = self.installer_setup_queue
        self.settings["installer_setup"] = setup
        self.settings_manager.save(self.settings)
        self.installer_setup_queue = []
        self.installer_setup_running = False

    def _complete_pending_installer_setup(
        self,
        *,
        notify: bool = True,
        note: str = "",
    ) -> None:
        setup = self.settings.get("installer_setup", {})
        if not isinstance(setup, dict):
            setup = {}
        setup["pending_installs"] = []
        setup["completed"] = True
        setup["completed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        if note:
            setup["completion_note"] = note
        self.settings["installer_setup"] = setup
        self.settings_manager.save(self.settings)
        self.installer_setup_running = False
        self._refresh_tts_engine_table()
        self._refresh_whisper_status()
        if notify:
            QMessageBox.information(
                self,
                self.tr("installer_setup_title", "LocalText2Voice setup"),
                self.tr(
                    "installer_setup_complete",
                    "Optional components are ready. You can start creating audiobooks.",
                ),
            )
        elif note:
            self.log_view.append_event(note)

    def _show_mix_preview_page(self) -> None:
        self._ensure_audio_mix_preview_context()
        self._show_page(
            4,
            "mix",
            self.tr("audio_mix_preview", "Audio Mix"),
            self.tr(
                "audio_mix_preview_subtitle",
                "Mix your voice narration with background music.",
            ),
            "generate",
        )

    def _show_bulk_audiobooks_page(self) -> None:
        self._refresh_bulk_audiobooks_page()
        self._show_page(
            6,
            "bulk",
            self.tr("nav_bulk_audiobooks", "Bulk Audiobooks"),
            self.tr(
                "bulk_audiobooks_subtitle",
                "Create and monitor unattended audiobook production tasks.",
            ),
            "bulk",
        )

    def _show_voices_page(self) -> None:
        self._show_page(
            5,
            "voices",
            self.tr("voices_library", "Voice Library"),
            self.tr(
                "voices_library_subtitle",
                "Manage and test voices for the currently selected TTS engine.",
            ),
            "voice",
        )
        self._refresh_voices_page()

    def _show_review_page(self) -> None:
        self._show_page(
            3,
            "review",
            self.tr("review_library", "Generation Review"),
            self.tr(
                "review_page_subtitle",
                "Inspect generated segments and automatic transcription scores.",
            ),
            "review",
        )
        self._refresh_review_page()

    def _show_music_page(self) -> None:
        self._show_page(
            2,
            "music",
            self.tr("music_library", "Music Library"),
            self.tr(
                "music_library_subtitle",
                "Manage reusable MP3/WAV music tracks for podcast intros, backgrounds, and outros.",
            ),
            "music",
        )
        self._refresh_music_library()

    def _show_video_storyboard_page(self) -> None:
        self.video_storyboard_page.set_ffmpeg_path(
            str(self.settings.get("ffmpeg_path", "ffmpeg/ffmpeg.exe"))
        )
        self.video_storyboard_page.set_configuration(
            self.settings.get("video_storyboard", {})
        )
        audiobook = (
            self.audiobook_store.get_audiobook(self.current_audiobook_id)
            if self.current_audiobook_id is not None
            else None
        )
        segments = (
            self.audiobook_store.list_segments(audiobook.id)
            if audiobook is not None
            else []
        )
        voice_start_offset_seconds = max(
            0.0,
            float(self.settings.get("voice_start_offset_ms", 2000)) / 1000.0,
        )
        narration_cues, duration_seconds = (
            build_storyboard_narration_timeline(
                segments,
                round(voice_start_offset_seconds * 1000),
            )
        )
        if audiobook is not None and audiobook.clean_audio_path:
            narration_path = Path(audiobook.clean_audio_path)
            if narration_path.is_file():
                duration_seconds = max(
                    duration_seconds,
                    (self._probe_audio_duration(narration_path) or 0.0)
                    + voice_start_offset_seconds,
                )
        preview_audio_path = next(
            (
                str(path)
                for value in (
                    audiobook.mix_audio_path if audiobook is not None else "",
                    audiobook.clean_audio_path if audiobook is not None else "",
                )
                if value and (path := Path(value)).is_file()
            ),
            "",
        )
        previous_blocked = self.video_storyboard_page.blockSignals(True)
        try:
            self.video_storyboard_page.set_audiobook_source(
                audiobook.id if audiobook is not None else None,
                audiobook.title if audiobook is not None else self._current_project_title(),
                self.text_editor.toPlainText(),
                [cue.as_dict() for cue in narration_cues],
                duration_seconds,
                preview_audio_path,
                voice_start_offset_seconds,
                str(audiobook.project_dir) if audiobook is not None else "",
            )
            if audiobook is not None:
                self._restore_video_storyboard_state(audiobook)
        finally:
            self.video_storyboard_page.blockSignals(previous_blocked)
        self._show_page(
            7,
            "video_storyboard",
            self.tr("video_storyboard_title", "Video Storyboard (Beta)"),
            self.tr(
                "video_storyboard_page_subtitle",
                "Plan consistent visual scenes for an audiobook and prepare a final MP4 video.",
            ),
            "storyboard",
        )

    def _show_video_storyboard_settings(self) -> None:
        self._show_settings_page()
        self.settings_tabs.setCurrentWidget(self.video_storyboard_settings)

    def _start_video_storyboard_analysis(self, source: object) -> None:
        analysis_dialog = getattr(self, "video_storyboard_analysis_dialog", None)
        if analysis_dialog is not None and analysis_dialog._reference_worker is not None:
            analysis_dialog.show_and_raise()
            return
        if self.video_storyboard_planner_thread is not None:
            return
        if (
            self.video_storyboard_video_thread is not None
            or self.video_storyboard_frame_thread is not None
            or getattr(self, "video_storyboard_image_edit_thread", None) is not None
            or self.video_storyboard_render_thread is not None
        ):
            self.video_storyboard_page.set_analysis_failed(
                self.tr(
                    "video_storyboard_video_generation_busy",
                    "Another image or video is currently being generated.",
                )
            )
            return
        if not isinstance(source, dict):
            self.video_storyboard_page.set_analysis_failed(
                self.tr(
                    "video_storyboard_invalid_source",
                    "The audiobook data is invalid.",
                )
            )
            return
        from app.ui.storyboard_prompt_import_dialog import (
            StoryboardSourceDialog, StoryboardPromptImportDialog,
        )
        chooser = StoryboardSourceDialog(self.tr, self)
        if chooser.exec() != QDialog.DialogCode.Accepted:
            chooser.deleteLater()
            return
        if chooser.choice == "external":
            editor = StoryboardPromptImportDialog(
                self.tr, source, self.video_storyboard_page.project_state(), self,
            )
            if editor.exec() == QDialog.DialogCode.Accepted and editor.imported_plan is not None:
                self._close_storyboard_review_window()
                if self.video_storyboard_analysis_dialog is not None:
                    previous_dialog = self.video_storyboard_analysis_dialog
                    previous_dialog.close()
                    previous_dialog.deleteLater()
                    self.video_storyboard_analysis_dialog = None
                self.video_storyboard_page.apply_imported_plan(editor.imported_plan)
                self.video_storyboard_analysis_status = "ready"
                self._persist_video_storyboard_state()
            editor.deleteLater()
            chooser.deleteLater()
            return
        chooser.deleteLater()
        configuration = deepcopy(
            self.settings.get("video_storyboard", {})
        )
        overrides = source.get("storyboard_overrides", {})
        if isinstance(overrides, dict):
            style_mode = normalize_storyboard_style_id(
                overrides.get("style_mode")
                or configuration.get("image", {}).get("style_mode")
            )
            configuration.setdefault("image", {})["style_mode"] = style_mode
            try:
                seed_override = int(overrides.get("seed"))
            except (TypeError, ValueError):
                seed_override = -1
            if seed_override >= 0:
                configuration["seed_override"] = min(
                    seed_override,
                    2**63 - 1,
                )
            style_override = overrides.get("style", {})
            narrative_override = overrides.get("narrative", {})
            video_override = overrides.get("video", {})
            if isinstance(style_override, dict) and any(
                str(value).strip()
                for key, value in style_override.items()
                if key != "characters"
            ):
                # Character lines in a saved storyboard are a generated legacy
                # projection of the continuity ledger. A fresh analysis must
                # rebuild that ledger instead of promoting old/generated states
                # to user-authored characters.
                clean_style_override = deepcopy(style_override)
                clean_style_override.pop("characters", None)
                configuration["style_override"] = clean_style_override
            if style_mode == "custom" and isinstance(style_override, dict):
                configuration.setdefault("image", {})["style_prompt"] = str(
                    style_override.get("medium") or ""
                ).strip()
            if (
                isinstance(narrative_override, dict)
                and narrative_override.get("era_source") != "detected"
            ):
                configuration["narrative_context"] = {
                    "era": str(narrative_override.get("era") or "").strip(),
                }
            if isinstance(video_override, dict):
                configuration.setdefault("video", {}).update(
                    {
                        key: value
                        for key, value in video_override.items()
                        if key in {"zoom_percent", "transition_seconds"}
                    }
                )
        if self.video_storyboard_analysis_dialog is not None:
            previous_dialog = self.video_storyboard_analysis_dialog
            previous_dialog.close()
            previous_dialog.deleteLater()
        provider = str(configuration.get("llm_provider") or "ollama")
        provider_settings = configuration.get(provider, {})
        if not isinstance(provider_settings, dict):
            provider_settings = {}
        model = str(provider_settings.get("model") or "").strip()
        analysis_settings = configuration.get("analysis", {})
        if not isinstance(analysis_settings, dict):
            analysis_settings = {}
        from app.core.storyboard_analysis_settings import conversation_input_limit
        default_input = int(conversation_input_limit(normalize_continuity_analysis(configuration.get("continuity_analysis"))))
        default_output = int(
            provider_settings.get("max_output_tokens")
            or (16000 if provider == "litellm" else 4096)
        )
        from app.core.storyboard_analysis_review import load_review, resume_maximum_seconds
        audiobook = self.audiobook_store.get_audiobook(self.current_audiobook_id) if self.current_audiobook_id is not None else None
        review_state = load_review(audiobook.project_dir) if audiobook else {}
        configuration["review_project_dir"] = str(audiobook.project_dir) if audiobook else ""
        saved_limits = review_state.get("limits", {})
        # Upgrade the previous default while preserving other user choices.
        if saved_limits.get("max_input_characters") == 12000 and default_input == 17000:
            saved_limits = dict(saved_limits, max_input_characters=default_input)
        current_narrative = self.video_storyboard_page.project_state().get("plan", {}).get("narrative_context", {})
        configuration.setdefault("narrative_context", {})["era_visual_context"] = bool(current_narrative.get("era_visual_context", False))
        selected_choices = dict(review_state.get("choices", {}))
        selected_choices["era_mode"] = current_narrative.get("era_mode", selected_choices.get("era_mode", "manual"))
        manual_era = saved_limits.get("audiobook_era", configuration.get("narrative_context", {}).get("era", ""))
        if current_narrative.get("era_mode") == "manual":
            manual_era = str(current_narrative.get("era") or "")
        dialog = VideoStoryboardAnalysisDialog(
            self.tr,
            self,
            provider=("LiteLLM" if provider == "litellm" else "Ollama"),
            model=model,
            max_input_characters=saved_limits.get("max_input_characters", default_input),
            analysis_process=self.tr("continuity_conversational", "Conversational · scene-first"),
            max_output_tokens=saved_limits.get("max_output_tokens", default_output),
            replaces_existing=bool(self.video_storyboard_page.scenes()),
            analysis_choices=selected_choices,
            maximum_scene_seconds=resume_maximum_seconds(source, configuration, review_state, manual_era),
            audiobook_era=manual_era,
            resume_available=review_state.get("draft", {}).get("status") in {"pending", "approved"},
        )
        self.video_storyboard_analysis_dialog = dialog

        def clear_dialog_reference(
            _object: object | None = None,
            closed_dialog: VideoStoryboardAnalysisDialog = dialog,
        ) -> None:
            self._clear_video_storyboard_analysis_dialog(closed_dialog)

        dialog.destroyed.connect(clear_dialog_reference)
        dialog.rejected.connect(
            lambda closed_dialog=dialog: self._clear_video_storyboard_analysis_dialog(
                closed_dialog
            )
        )
        dialog.startRequested.connect(
            lambda limits, selected_source=deepcopy(source), selected_config=configuration,
            selected_dialog=dialog: self._begin_video_storyboard_analysis(
                selected_source,
                selected_config,
                limits,
                selected_dialog,
            )
        )
        dialog.open()

    def _begin_video_storyboard_analysis(
        self,
        source: dict[str, object],
        configuration: dict[str, object],
        raw_limits: object,
        dialog: VideoStoryboardAnalysisDialog,
    ) -> None:
        if (
            dialog is not self.video_storyboard_analysis_dialog
            or self.video_storyboard_planner_thread is not None
        ):
            return
        limits = raw_limits if isinstance(raw_limits, dict) else {}
        from app.core.storyboard_analysis_review import choices, load_review, save_review, load_recovery_plan
        configuration["analysis_choices"] = choices(limits.get("analysis_choices"))
        if "audiobook_era" in limits:
            configuration["narrative_context"] = {**configuration.get("narrative_context", {}), "era": str(limits["audiobook_era"] or "").strip()}
        configuration["generate_character_references"] = bool(limits.get("generate_character_references", False))
        scene_settings = configuration.setdefault("scene", {})
        scene_settings["maximum_seconds"] = max(4, min(60, int(
            limits.get("maximum_scene_seconds") or scene_settings.get("maximum_seconds") or 8
        )))
        project_dir = configuration.get("review_project_dir")
        saved_review = load_review(project_dir) if project_dir else {}
        if limits.get("resume_review"):
            configuration["review_checkpoint"] = saved_review.get("draft", {})
            configuration["analysis_checkpoint"] = load_recovery_plan(project_dir)
        else:
            configuration.pop("review_checkpoint", None)
            configuration.pop("analysis_checkpoint", None)
        if project_dir:
            try:
                save_review(project_dir, {**saved_review, "choices": configuration["analysis_choices"],
                    "limits": {k: limits.get(k) for k in ("max_input_characters", "max_output_tokens", "audiobook_era", "maximum_scene_seconds")}})
            except OSError as exc:
                dialog.set_finished(False, f"Could not save analysis choices: {exc}")
                return
        max_input_characters = max(
            1000,
            min(100000, int(limits.get("max_input_characters") or 4000)),
        )
        max_output_tokens = max(
            512,
            min(131072, int(limits.get("max_output_tokens") or 4096)),
        )
        analysis = configuration.setdefault("analysis", {})
        if not isinstance(analysis, dict):
            analysis = {}
            configuration["analysis"] = analysis
        analysis["max_block_characters"] = max_input_characters
        # The time guard grows with the text allowance so either limit can
        # protect a small local model without silently defeating larger runs.
        analysis["max_block_seconds"] = max(
            10.0,
            min(1000.0, max_input_characters / 100.0),
        )
        analysis["max_output_tokens"] = max_output_tokens
        provider = str(configuration.get("llm_provider") or "ollama")
        provider_settings = configuration.setdefault(provider, {})
        if isinstance(provider_settings, dict):
            provider_settings["max_output_tokens"] = max_output_tokens
        if provider == "ollama":
            self._release_storyboard_local_vram("audiobook analysis")
        self.video_storyboard_page.set_analysis_started()
        self.video_storyboard_analysis_status = "analyzing"
        self._persist_video_storyboard_state()
        self._create_video_storyboard_analysis_request_log(source, configuration)
        dialog.set_request_log_path(
            str(self.video_storyboard_analysis_request_log_path or "")
        )
        thread = QThread(self)
        worker = VideoStoryboardPlannerWorker(source, configuration)
        dialog.cancelRequested.connect(lambda: worker.cancel())
        worker.reviewRequested.connect(self._on_video_storyboard_review_requested)
        worker.paused.connect(self._on_video_storyboard_analysis_paused)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.status.connect(self._on_video_storyboard_analysis_status)
        worker.progress.connect(self._on_video_storyboard_analysis_progress)
        worker.trace.connect(self._on_video_storyboard_analysis_trace)
        worker.partial.connect(self._on_video_storyboard_analysis_partial)
        worker.finished.connect(self._on_video_storyboard_analysis_finished)
        worker.failed.connect(self._on_video_storyboard_analysis_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.paused.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_video_storyboard_planner)
        self.video_storyboard_planner_worker = worker
        self.video_storyboard_planner_thread = thread
        thread.start()

    def _on_video_storyboard_review_requested(self, draft):
        from app.core.storyboard_analysis_review import load_review, save_review
        from app.ui.storyboard_review_dialog import StoryboardReviewDialog
        worker = self.video_storyboard_planner_worker
        if worker is None:
            return
        project_dir = worker.settings.get("review_project_dir")
        try:
            if project_dir:
                save_review(project_dir, {**load_review(project_dir), "draft": draft})
        except OSError as exc:
            self.log_view.append_event(f"Could not save analysis review: {exc}")
            worker.cancel()
            return
        self.video_storyboard_analysis_status = "awaiting_review"
        self.video_storyboard_page.set_operation(self.tr("storyboard_waiting_review", "Análisis pausado: esperando revisión del resumen."))
        self._persist_video_storyboard_state()
        review_dialog = StoryboardReviewDialog(draft, self.tr, self)
        self.video_storyboard_review_dialog = review_dialog

        def autosave(edited_draft):
            try:
                if project_dir:
                    save_review(project_dir, {**load_review(project_dir), "draft": edited_draft})
            except OSError as exc:
                self.log_view.append_event(f"Could not autosave analysis review: {exc}")

        review_dialog.draftChanged.connect(autosave)

        def submit(payload):
            try:
                if project_dir:
                    save_review(project_dir, {**load_review(project_dir), "draft": payload["draft"]})
            except OSError as exc:
                self.log_view.append_event(f"Could not save analysis review: {exc}")
                worker.cancel()
                return
            if payload["action"] == "cancel":
                worker.cancel()
            else:
                worker.submit_review(payload)
            self.video_storyboard_review_dialog = None

        review_dialog.submitted.connect(submit)
        review_dialog.open()

    def _on_video_storyboard_analysis_paused(self):
        message = self.tr("storyboard_review_saved", "Revisión guardada. Pulsa Analyze audiobook para retomarla.")
        self.video_storyboard_analysis_status = "awaiting_review"
        self.video_storyboard_page.analyze_button.setEnabled(True)
        self.video_storyboard_page.finish_operation(message)
        self.video_storyboard_page.append_activity(message)
        self._persist_video_storyboard_state()
        self._finish_video_storyboard_analysis_request_log("paused", message)
        if self.video_storyboard_analysis_dialog is not None:
            self.video_storyboard_analysis_dialog.set_finished(False, message)

    def _on_video_storyboard_analysis_status(self, stage: str) -> None:
        if stage != "release_comfyui":
            return
        message = self.tr(
            "video_storyboard_unloading_comfyui",
            "Freeing ComfyUI GPU memory before analysis...",
        )
        self.video_storyboard_page.set_operation(message, 0)
        self.video_storyboard_page.append_activity(message)

    def _on_video_storyboard_analysis_progress(
        self,
        current: int,
        total: int,
    ) -> None:
        storyboard = self.settings.get("video_storyboard", {})
        provider = str(storyboard.get("llm_provider") or "ollama")
        model = str(storyboard.get(provider, {}).get("model", ""))
        message = self.tr(
            "video_storyboard_planning_block",
            "Planning block {current}/{total} with {model}...",
            current=current,
            total=total,
            model=model or self.tr("unknown", "Unknown"),
        )
        progress = round((current - 1) / max(1, total) * 100)
        self.video_storyboard_page.set_operation(message, progress)
        self.video_storyboard_page.append_activity(message)
        if self.video_storyboard_analysis_dialog is not None:
            self.video_storyboard_analysis_dialog.set_progress(
                current,
                total,
                message,
            )

    def _on_video_storyboard_analysis_trace(self, event: object) -> None:
        if isinstance(event, dict) and event.get("kind") == "request":
            target = self.video_storyboard_analysis_request_log_path
            if target is not None:
                self.video_storyboard_analysis_request_count += 1
                try:
                    append_storyboard_analysis_request(
                        target,
                        event,
                        self.video_storyboard_analysis_request_count,
                    )
                except OSError as exc:
                    self.log_view.append_event(
                        f"Could not write Video Storyboard request log: {exc}"
                    )
        elif (
            isinstance(event, dict)
            and event.get("kind") in {"raw_response", "warning", "error"}
        ):
            target = self.video_storyboard_analysis_request_log_path
            if target is not None:
                try:
                    append_storyboard_analysis_result(
                        target,
                        event,
                        max(1, self.video_storyboard_analysis_request_count),
                    )
                except OSError as exc:
                    self.log_view.append_event(
                        f"Could not write Video Storyboard response log: {exc}"
                    )
        if self.video_storyboard_analysis_dialog is not None:
            self.video_storyboard_analysis_dialog.append_trace(event)

    def _on_video_storyboard_analysis_finished(self, result: object) -> None:
        self._close_storyboard_review_window()
        from app.core.storyboard_analysis_review import load_review, save_review
        worker = self.video_storyboard_planner_worker
        project_dir = worker.settings.get("review_project_dir") if worker else None
        if project_dir:
            try:
                saved = load_review(project_dir)
                if isinstance(saved.get("draft"), dict):
                    saved["draft"]["status"] = "completed"
                    save_review(project_dir, saved)
            except OSError as exc:
                self.log_view.append_event(f"Could not mark analysis review completed: {exc}")
        if not isinstance(result, dict):
            self._on_video_storyboard_analysis_failed(
                self.tr(
                    "video_storyboard_invalid_plan",
                    "The LLM returned an invalid storyboard plan.",
                )
            )
            return
        self.video_storyboard_page.set_analysis_result(result)
        self.video_storyboard_analysis_status = "ready"
        self._persist_video_storyboard_state()
        scene_count = len(result.get("scenes", []))
        self._finish_video_storyboard_analysis_request_log(
            "completed",
            f"{scene_count} frames planned and saved.",
        )
        if self.video_storyboard_analysis_dialog is not None:
            self.video_storyboard_analysis_dialog.update_plan(result, final=True)
            self.video_storyboard_analysis_dialog.set_finished(
                True,
                self.tr(
                    "video_storyboard_analysis_dialog_complete",
                    "Analysis complete: {count} frames planned and saved.",
                    count=scene_count,
                ),
            )
        dialog = self.video_storyboard_analysis_dialog
        if dialog is not None and worker is not None and project_dir:
            audiobook_id = self.current_audiobook_id
            def save_reference(record):
                if self.current_audiobook_id != audiobook_id:
                    return
                records = self.video_storyboard_page._plan_metadata.get("continuity", {}).get("characters", [])
                for existing in records:
                    if existing.get("id") == record.get("id"):
                        existing.update({key: record[key] for key in ("reference_image_path", "reference_image_prompt")})
                        self.video_storyboard_page._sync_continuity_trees()
                        self.video_storyboard_page._commit_continuity_changes()
                        self._persist_video_storyboard_state()
                        break
            dialog.referenceReady.connect(save_reference)
            dialog.reference_start_allowed = lambda: (
                self.current_audiobook_id == audiobook_id
                and self.video_storyboard_analysis_dialog is dialog
                and self.video_storyboard_frame_thread is None
                and getattr(self, "video_storyboard_image_edit_thread", None) is None
                and self.video_storyboard_video_thread is None
                and self.video_storyboard_render_thread is None
            )
            dialog.configure_references(result, worker.settings, project_dir)
            if worker.settings.get("generate_character_references"):
                dialog.start_references()
        self.log_view.append_event(
            self.tr(
                "video_storyboard_plan_created",
                "Video Storyboard created a plan with {count} scenes.",
                count=scene_count,
            )
        )

    def _on_video_storyboard_analysis_failed(self, error: str) -> None:
        self._close_storyboard_review_window()
        self.video_storyboard_page.set_analysis_failed(error)
        self.video_storyboard_analysis_status = "failed"
        self._persist_video_storyboard_state(error=error)
        self._finish_video_storyboard_analysis_request_log("failed", error)
        if self.video_storyboard_analysis_dialog is not None:
            self.video_storyboard_analysis_dialog.set_finished(False, error)
        self.log_view.append_event(
            self.tr(
                "video_storyboard_plan_failed_log",
                "Video Storyboard analysis failed: {error}",
                error=error,
            )
        )

    def _close_storyboard_review_window(self):
        dialog = getattr(self, "video_storyboard_review_dialog", None)
        if dialog is not None:
            dialog.blockSignals(True)
            dialog.close()
            dialog.deleteLater()
            self.video_storyboard_review_dialog = None

    def _clear_video_storyboard_planner(self) -> None:
        self.video_storyboard_planner_worker = None
        self.video_storyboard_planner_thread = None

    def _create_video_storyboard_analysis_request_log(
        self,
        source: dict[str, object],
        configuration: dict[str, object],
    ) -> None:
        self.video_storyboard_analysis_request_log_path = None
        self.video_storyboard_analysis_request_count = 0
        self.video_storyboard_analysis_request_log_finished = False
        audiobook = (
            self.audiobook_store.get_audiobook(self.current_audiobook_id)
            if self.current_audiobook_id is not None
            else None
        )
        if audiobook is None:
            return
        provider = str(configuration.get("llm_provider") or "ollama")
        provider_settings = configuration.get(provider, {})
        model = (
            str(provider_settings.get("model") or "")
            if isinstance(provider_settings, dict)
            else ""
        )
        try:
            self.video_storyboard_analysis_request_log_path = (
                create_storyboard_analysis_request_log(
                    audiobook.project_dir,
                    title=str(source.get("title") or audiobook.title),
                    provider=provider,
                    model=model,
                )
            )
        except OSError as exc:
            self.log_view.append_event(
                f"Could not create Video Storyboard request log: {exc}"
            )

    def _finish_video_storyboard_analysis_request_log(
        self,
        status: str,
        detail: str,
    ) -> None:
        target = self.video_storyboard_analysis_request_log_path
        if target is None or self.video_storyboard_analysis_request_log_finished:
            return
        try:
            finish_storyboard_analysis_request_log(
                target,
                status=status,
                detail=detail,
            )
            self.video_storyboard_analysis_request_log_finished = True
        except OSError as exc:
            self.log_view.append_event(
                f"Could not finalize Video Storyboard request log: {exc}"
            )

    def _clear_video_storyboard_analysis_dialog(
        self,
        closed_dialog: VideoStoryboardAnalysisDialog,
    ) -> None:
        if self.video_storyboard_analysis_dialog is closed_dialog:
            self.video_storyboard_analysis_dialog = None

    def _on_video_storyboard_analysis_partial(self, result: object) -> None:
        if not isinstance(result, dict):
            return
        self.video_storyboard_page.set_analysis_partial_result(result)
        self.video_storyboard_analysis_status = "analyzing"
        self._persist_video_storyboard_state()
        if self.video_storyboard_analysis_dialog is not None:
            completed = max(0, int(result.get("completed_blocks") or 0))
            total = max(completed, int(result.get("total_blocks") or completed or 1))
            scenes = result.get("scenes", [])
            continuity = result.get("continuity", {})
            characters = (
                continuity.get("characters", [])
                if isinstance(continuity, dict)
                else []
            )
            locations = (
                continuity.get("locations", [])
                if isinstance(continuity, dict)
                else []
            )
            self.video_storyboard_analysis_dialog.mark_partial_saved(
                completed,
                total,
                len(scenes) if isinstance(scenes, list) else 0,
                phase=str(result.get("analysis_phase") or "scenes"),
                characters=(
                    len(characters) if isinstance(characters, list) else 0
                ),
                locations=len(locations) if isinstance(locations, list) else 0,
            )
            self.video_storyboard_analysis_dialog.update_plan(result)

    def _persist_video_storyboard_state(
        self,
        _scenes: object | None = None,
        *,
        error: str = "",
    ) -> None:
        audiobook = (
            self.audiobook_store.get_audiobook(self.current_audiobook_id)
            if self.current_audiobook_id is not None
            else None
        )
        if audiobook is None or not hasattr(self, "video_storyboard_page"):
            return
        try:
            page_state = self.video_storyboard_page.project_state()
            save_storyboard_state(
                audiobook.project_dir,
                page_state,
                analysis_status=self.video_storyboard_analysis_status,
                error=error,
                expected_revision=getattr(self.video_storyboard_page, "_storage_revision", None),
            )
            self.video_storyboard_page._storage_revision = page_state["_revision"]
        except OSError as exc:
            self.log_view.append_event(
                f"Could not save Video Storyboard progress: {exc}"
            )

    def _restore_video_storyboard_state(self, audiobook) -> None:
        state = load_storyboard_state(audiobook.project_dir)
        if state is None or (not state.get("plan", {}).get("mcp_managed") and not storyboard_matches_source(
            state,
            self.text_editor.toPlainText(),
        )):
            return
        if state.get("plan", {}).get("mcp_managed"):
            source = state.get("source", {})
            self.video_storyboard_page.set_audiobook_source(
                audiobook.id, source.get("title", audiobook.title), source.get("text", ""),
                source.get("narration_cues", []), source.get("duration_seconds", 0),
                source.get("audio_path", ""), source.get("voice_start_offset_seconds") or 0,
                str(audiobook.project_dir),
            )
            self.video_storyboard_page._source_audio_sha256 = source.get("audio_sha256", "")
        self.video_storyboard_analysis_status = str(
            state.get("analysis_status") or "ready"
        )
        self.video_storyboard_page.restore_project_state(state)
        output_dir = audiobook.output_dir
        if not str(output_dir).strip() or output_dir == Path():
            output_dir = audiobook.project_dir / "exports"
        existing_video = output_dir / (
            f"{self._safe_project_folder_name(audiobook.title)}-storyboard.mp4"
        )
        saved_render = state.get("plan", {}).get("rendered_output_path")
        if saved_render and Path(saved_render).is_file():
            existing_video = Path(saved_render)
        self.video_storyboard_page.set_existing_render_output(
            str(existing_video) if existing_video.is_file() else ""
        )
        if self.video_storyboard_planner_thread is not None:
            self.video_storyboard_page.analyze_button.setEnabled(False)
            self.video_storyboard_page.generate_frames_button.setEnabled(False)
            self.video_storyboard_page.render_button.setEnabled(False)

    def _confirm_runpod_batch_cost(self, cost):
        amount = f"~${cost:.3f} USD" if cost is not None else self.tr("runpod_cost_unknown", "Depends on the endpoint")
        return QMessageBox.question(
            self, "Runpod",
            self.tr("runpod_batch_estimate", "Estimated batch cost: {amount}. Recovered jobs are reused; additional generations may add cost. Check current Runpod prices. Start?", amount=amount),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes

    def _confirm_runpod_storage(self, configuration, *, role="image"):
        from app.core.runpod_h3 import is_h3
        if role == "video" and is_h3(configuration.get("runpod", {})):
            return True  # H3 embeds the reference directly; no Cloudflare upload.
        from app.ui.storyboard_storage_consent import ensure_storage_consent
        try:
            return ensure_storage_consent(configuration.get("runpod", {}), self, self.tr)
        except (OSError, ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, self.tr("error", "Error"), str(exc))
            return False

    def _start_video_storyboard_frame_generation(self, payload: object) -> None:
        if self.video_storyboard_frame_thread is not None:
            self.video_storyboard_page.set_frame_generation_failed(
                self.tr(
                    "video_storyboard_generation_busy",
                    "Another frame is currently being generated.",
                )
            )
            return
        if (
            self.video_storyboard_video_thread is not None
            or self.video_storyboard_planner_thread is not None
            or self.video_storyboard_render_thread is not None
            or getattr(self, "video_storyboard_image_edit_thread", None) is not None
        ):
            self.video_storyboard_page.set_frame_generation_failed(
                self.tr(
                    "video_storyboard_video_generation_busy",
                    "Another image or video is currently being generated.",
                )
            )
            return
        if not isinstance(payload, dict):
            self.video_storyboard_page.set_frame_generation_failed(
                self.tr(
                    "video_storyboard_invalid_plan",
                    "The storyboard plan is invalid.",
                )
            )
            return
        config = self.settings.get("video_storyboard", {})
        if config.get("image_provider") == "runpod":
            selected = [scene for scene in payload.get("scenes", []) if isinstance(scene, dict) and not Path(str(scene.get("image_path") or "")).is_file()]
            from app.core.video_storyboard_runpod import estimate_cost
            cost = estimate_cost(config, images=len(selected))
            if not self._confirm_runpod_batch_cost(cost):
                self.video_storyboard_page.set_frame_generation_failed(self.tr("cancelled", "Cancelled"))
                return
        self._start_video_storyboard_frame_worker(
            payload,
            self._video_storyboard_output_dir(candidate=False),
            candidate=False,
        )

    def _start_video_storyboard_regeneration(
        self,
        request: object,
    ) -> None:
        if not isinstance(request, dict):
            return
        scene_id = str(request.get("scene_id") or "")
        prompt = str(request.get("prompt") or "")
        shot = str(request.get("shot") or "")
        overrides = request.get("overrides", {})
        if (
            self.video_storyboard_frame_thread is not None
            or self.video_storyboard_video_thread is not None
            or getattr(self, "video_storyboard_image_edit_thread", None) is not None
        ):
            self.video_storyboard_page.set_regeneration_failed(
                scene_id,
                self.tr(
                    "video_storyboard_generation_busy",
                    "Another frame is currently being generated.",
                ),
            )
            return
        payload = self.video_storyboard_page.regeneration_payload(
            scene_id,
            prompt,
            overrides if isinstance(overrides, dict) else {},
            shot,
        )
        if payload is None:
            self.video_storyboard_page.set_regeneration_failed(
                scene_id,
                self.tr(
                    "video_storyboard_scene_missing",
                    "The selected scene no longer exists.",
                ),
            )
            return
        self._start_video_storyboard_frame_worker(
            payload,
            self._video_storyboard_output_dir(candidate=True),
            candidate=True,
        )

    def _start_video_storyboard_frame_worker(
        self,
        payload: dict[str, object],
        output_dir: Path,
        *,
        candidate: bool,
    ) -> None:
        configuration = deepcopy(self.settings.get("video_storyboard", {}))
        from app.core.runpod_image_models import image_model_id
        if (configuration.get("image_provider") == "runpod"
                and image_model_id(configuration.get("runpod", {})) == "qwen-image-edit-2511"
                and not self._confirm_runpod_storage(configuration)):
            message = self.tr("cancelled", "Cancelled")
            if candidate:
                scenes = payload.get("scenes", [])
                scene = scenes[0] if scenes else {}
                self.video_storyboard_page.set_regeneration_failed(str(scene.get("scene_id") or scene.get("id") or ""), message)
            else:
                self.video_storyboard_page.set_frame_generation_failed(message)
            return
        if str(configuration.get("image_provider") or "comfyui") in {"comfyui", "custom_comfyui"}:
            self._release_storyboard_local_vram("frame generation")
        audiobook = self.audiobook_store.get_audiobook(self.current_audiobook_id) if self.current_audiobook_id is not None else None
        checkpoint_state = self.video_storyboard_page.project_state()
        if audiobook is not None and not candidate:
            try:
                save_storyboard_state(audiobook.project_dir, checkpoint_state, analysis_status=self.video_storyboard_analysis_status,
                                      expected_revision=getattr(self.video_storyboard_page, "_storage_revision", None))
                self.video_storyboard_page._storage_revision = checkpoint_state["_revision"]
            except OSError as exc:
                self.video_storyboard_page.set_frame_generation_failed(f"Cannot save storyboard before generation: {exc}")
                return
        thread = QThread(self)
        worker = VideoStoryboardFrameWorker(
            payload,
            configuration,
            output_dir,
            candidate=candidate,
            checkpoint_project_dir=audiobook.project_dir if audiobook else None,
            checkpoint_state=checkpoint_state,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_video_storyboard_frame_progress)
        worker.frameReady.connect(self._on_video_storyboard_frame_ready)
        worker.frameFailed.connect(self._on_video_storyboard_frame_scene_failed)
        worker.finished.connect(self._on_video_storyboard_frames_finished)
        worker.failed.connect(self._on_video_storyboard_frames_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_video_storyboard_frame_worker)
        self.video_storyboard_frame_mode = "candidate" if candidate else "batch"
        scenes = payload.get("scenes", [])
        self.video_storyboard_frame_scene_id = (
            str(scenes[0].get("scene_id") or scenes[0].get("id") or "")
            if candidate
            and isinstance(scenes, list)
            and scenes
            and isinstance(scenes[0], dict)
            else ""
        )
        self.video_storyboard_frame_worker = worker
        self.video_storyboard_frame_thread = thread
        thread.start()

    def _on_video_storyboard_frame_progress(
        self,
        current: int,
        total: int,
        scene_id: str,
        stage: str,
    ) -> None:
        stage_messages = {
            "unload_ollama": self.tr(
                "video_storyboard_unloading_ollama",
                "Freeing Ollama GPU memory...",
            ),
            "check_comfyui": self.tr(
                "video_storyboard_checking_comfyui",
                "Checking ComfyUI nodes and models...",
            ),
            "check_comfyui_edit": self.tr(
                "video_storyboard_checking_image_editor",
                "Checking the image editing provider...",
            ),
            "queue_edit": self.tr(
                "video_storyboard_queueing_image_edit",
                "Sending referenced scene {scene} to the image editor ({current}/{total})...",
                scene=scene_id,
                current=current,
                total=total,
            ),
            "editing": self.tr(
                "video_storyboard_editing_referenced_scene",
                "Generating referenced scene {scene} ({current}/{total})...",
                scene=scene_id,
                current=current,
                total=total,
            ),
            "downloading_edit": self.tr(
                "video_storyboard_downloading_referenced_scene",
                "Saving referenced scene {scene} ({current}/{total})...",
                scene=scene_id,
                current=current,
                total=total,
            ),
            "preparing": self.tr(
                "video_storyboard_preparing_scene",
                "Preparing scene {scene} ({current}/{total})...",
                scene=scene_id,
                current=current,
                total=total,
            ),
            "queue": self.tr(
                "video_storyboard_queueing_scene",
                "Sending scene {scene} for generation ({current}/{total})...",
                scene=scene_id,
                current=current,
                total=total,
            ),
            "generating": self.tr(
                "video_storyboard_comfy_generating_scene",
                "Generating scene {scene} ({current}/{total})...",
                scene=scene_id,
                current=current,
                total=total,
            ),
            "downloading": self.tr(
                "video_storyboard_downloading_scene",
                "Saving scene {scene} ({current}/{total})...",
                scene=scene_id,
                current=current,
                total=total,
            ),
            "existing": self.tr(
                "video_storyboard_reusing_scene",
                "Keeping existing frame for scene {scene} ({current}/{total})...",
                scene=scene_id,
                current=current,
                total=total,
            ),
        }
        stage_messages["retrying"] = self.tr(
            "video_storyboard_frame_retrying",
            "Temporary provider error in scene {scene}. Retrying shortly...", scene=scene_id,
        )
        message = stage_messages.get(stage, stage)
        if stage.startswith("upload_reference_"):
            message = self.tr(
                "video_storyboard_uploading_edit_reference",
                "Uploading reference image {number} for scene {scene}...",
                number=stage.rsplit("_", 1)[-1],
                scene=scene_id,
            )
        message = f"{active_provider_label(self)} — {message}"
        progress = (
            round((current - 1) / max(1, total) * 100)
            if current and total
            else 0
        )
        if self.video_storyboard_frame_mode == "candidate":
            progress = {
                "unload_ollama": 5,
                "check_comfyui": 12,
                "check_comfyui_edit": 12,
                "preparing": 18,
                "queue": 28,
                "queue_edit": 28,
                "generating": 45,
                "editing": 45,
                "downloading": 92,
                "downloading_edit": 92,
            }.get(stage, progress)
        self.video_storyboard_page.set_operation(message, progress)
        if self.video_storyboard_frame_mode == "candidate":
            self.video_storyboard_page.set_regeneration_progress(
                scene_id or self.video_storyboard_frame_scene_id,
                message,
                progress,
            )
        else:
            self.video_storyboard_page.set_frame_generation_progress(
                current,
                total,
                message,
                progress,
            )
        if stage in {
            "unload_ollama",
            "check_comfyui",
            "preparing",
            "generating",
            "existing",
        }:
            self.video_storyboard_page.append_activity(message)

    def _on_video_storyboard_frame_ready(self, raw_result: object) -> None:
        if not self._frame_generation_matches_current_project():
            return
        if not isinstance(raw_result, dict):
            return
        scene_id = str(raw_result.get("scene_id") or "")
        image_path = str(raw_result.get("image_path") or "")
        if self.video_storyboard_frame_mode == "candidate":
            self.video_storyboard_page.set_regeneration_preview(
                scene_id,
                image_path,
                str(raw_result.get("compiled_prompt") or ""),
            )
        else:
            self.video_storyboard_page.set_frame_generated(
                scene_id,
                image_path,
            )

    def _on_video_storyboard_frame_scene_failed(self, failure: object) -> None:
        if not self._frame_generation_matches_current_project():
            return
        self.video_storyboard_page.set_frame_generation_scene_failed(failure)
        self.log_view.append_event(
            f"Scene {failure['scene_id']} · {failure.get('provider', '')}: {failure.get('error', '')}"
        )

    def _on_video_storyboard_frames_finished(self, results: object) -> None:
        if not self._frame_generation_matches_current_project():
            return
        if self.video_storyboard_frame_mode == "batch":
            message = self.video_storyboard_page.set_frame_generation_finished(results)
            self.log_view.append_event(message)
            worker = self.video_storyboard_frame_worker
            if worker is not None and worker.checkpoint is not None:
                if worker.payload.get("source", {}).get("project_id") == self.current_audiobook_id:
                    try:
                        page_state = self.video_storyboard_page.project_state()
                        save_storyboard_state(worker.checkpoint_project_dir, page_state,
                                              analysis_status=self.video_storyboard_analysis_status,
                                              expected_revision=getattr(self.video_storyboard_page, "_storage_revision", None))
                        self.video_storyboard_page._storage_revision = page_state["_revision"]
                        worker.checkpoint.finish()
                    except OSError as exc:
                        self.log_view.append_event(f"Progress remains in the recovery journal: {exc}")


    def _on_video_storyboard_frames_failed(self, error: str) -> None:
        if not self._frame_generation_matches_current_project():
            return
        if self.video_storyboard_frame_mode == "candidate":
            self.video_storyboard_page.set_regeneration_failed(
                self.video_storyboard_frame_scene_id or "?",
                error,
            )
        else:
            self.video_storyboard_page.set_frame_generation_failed(error)
        self.log_view.append_event(
            self.tr(
                "video_storyboard_comfy_failed_log",
                "{provider} — Frame generation failed: {error}",
                provider=active_provider_label(self),
                error=error,
            )
        )

    def _frame_generation_matches_current_project(self) -> bool:
        worker = self.video_storyboard_frame_worker
        return worker is None or worker.payload.get("source", {}).get("project_id") == self.current_audiobook_id

    def _clear_video_storyboard_frame_worker(self) -> None:
        self.video_storyboard_frame_worker = None
        self.video_storyboard_frame_thread = None
        self.video_storyboard_frame_mode = ""
        self.video_storyboard_frame_scene_id = ""

    def _cancel_video_storyboard_frame_generation(self) -> None:
        worker = self.video_storyboard_frame_worker
        if worker is not None and self.video_storyboard_frame_mode == "batch":
            worker.cancel()

    def _video_storyboard_output_dir(self, *, candidate: bool) -> Path:
        audiobook = (
            self.audiobook_store.get_audiobook(self.current_audiobook_id)
            if self.current_audiobook_id is not None
            else None
        )
        root = (
            self.audiobook_store.project_paths(audiobook.id).resolve("storyboard")
            if audiobook is not None
            else app_data_root() / "storyboards" / "draft"
        )
        return root / ("candidates" if candidate else "frames")

    def _video_storyboard_video_output_dir(self, *, candidate: bool) -> Path:
        audiobook = (
            self.audiobook_store.get_audiobook(self.current_audiobook_id)
            if self.current_audiobook_id is not None
            else None
        )
        root = (
            self.audiobook_store.project_paths(audiobook.id).resolve("storyboard")
            if audiobook is not None
            else app_data_root() / "storyboards" / "draft"
        )
        return root / "video" / ("candidates" if candidate else "clips")

    def _start_video_storyboard_video_import(self, request: object) -> None:
        if not isinstance(request, dict):
            return
        scene_id = str(request.get("scene_id") or "")
        if not any(str(scene.get("scene_id") or "") == scene_id for scene in self.video_storyboard_page.scenes()):
            return
        if any(getattr(self, name, None) is not None for name in (
            "video_storyboard_video_thread", "video_storyboard_frame_thread",
            "video_storyboard_planner_thread", "video_storyboard_render_thread",
            "video_storyboard_image_edit_thread",
        )):
            self.video_storyboard_page.set_video_generation_failed(scene_id, self.tr(
                "video_storyboard_video_generation_busy", "Another image or video is currently being generated."))
            return
        output_dir = self._video_storyboard_video_output_dir(candidate=True)
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.video_storyboard_page.set_video_generation_failed(scene_id, str(exc))
            return
        worker = VideoStoryboardVideoImportWorker(
            scene_id, Path(str(request.get("source_path") or "")),
            output_dir / f"video-import-{time.time_ns()}.mp4",
            str(self.settings.get("ffmpeg_path", "ffmpeg/ffmpeg.exe")),
        )
        thread = QThread(self)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_video_storyboard_video_progress)
        worker.finished.connect(self._on_video_storyboard_video_ready)
        worker.failed.connect(self._on_video_storyboard_video_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_video_storyboard_video_worker)
        self.video_storyboard_video_worker = worker
        self.video_storyboard_video_thread = thread
        self.video_storyboard_video_scene_id = scene_id
        thread.start()

    def _start_video_storyboard_video_generation(self, request: object) -> None:
        if not isinstance(request, dict):
            return
        scene = request.get("scene", {})
        plan = request.get("plan", {})
        scene_id = (
            str(scene.get("scene_id") or scene.get("id") or "")
            if isinstance(scene, dict)
            else ""
        )
        if (
            not isinstance(scene, dict)
            or not isinstance(plan, dict)
            or not scene_id
        ):
            self.video_storyboard_page.set_video_generation_failed(
                scene_id or "?",
                self.tr(
                    "video_storyboard_scene_missing",
                    "The selected scene no longer exists.",
                ),
            )
            return
        if (
            self.video_storyboard_video_thread is not None
            or self.video_storyboard_frame_thread is not None
            or self.video_storyboard_planner_thread is not None
            or self.video_storyboard_render_thread is not None
            or getattr(self, "video_storyboard_image_edit_thread", None) is not None
        ):
            self.video_storyboard_page.set_video_generation_failed(
                scene_id,
                self.tr(
                    "video_storyboard_video_generation_busy",
                    "Another image or video is currently being generated.",
                ),
            )
            return

        configuration = deepcopy(self.settings.get("video_storyboard", {}))
        if configuration.get("video_provider", "comfyui") == "comfyui":
            self._release_storyboard_local_vram("scene video generation")
        elif (configuration.get("video_provider") == "runpod"
              and (request.get("frame_role", "start") != "none"
                   or (scene.get("generation_overrides") or {}).get("video_reference_images"))
              and not self._confirm_runpod_storage(configuration, role="video")):
            self.video_storyboard_page.set_video_generation_failed(scene_id, self.tr("cancelled", "Cancelled"))
            return
        configuration["ffmpeg_path"] = self.settings.get(
            "ffmpeg_path", "ffmpeg/ffmpeg.exe"
        )
        safe_scene_id = re.sub(r"[^A-Za-z0-9._-]+", "-", scene_id).strip("-.")
        safe_scene_id = safe_scene_id or "scene"
        output_dir = self._video_storyboard_video_output_dir(candidate=True)
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / (
            f"video-candidate-{safe_scene_id}-{time.time_ns()}.mp4"
        )
        thread = QThread(self)
        worker = VideoStoryboardVideoWorker(
            scene,
            {**plan, "source": self.video_storyboard_page.source_payload()},
            configuration,
            output_path,
            prompt=str(request.get("prompt") or ""),
            frame_role=str(request.get("frame_role") or "start"),
            prepare_runtime=bool(request.get("prepare_runtime", True)),
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_video_storyboard_video_progress)
        worker.finished.connect(self._on_video_storyboard_video_ready)
        worker.failed.connect(self._on_video_storyboard_video_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_video_storyboard_video_worker)
        self.video_storyboard_video_worker = worker
        self.video_storyboard_video_thread = thread
        self.video_storyboard_video_scene_id = scene_id
        thread.start()

    def _start_video_storyboard_automatic_video_generation(
        self,
        raw_requests: object,
    ) -> None:
        requests = (
            [dict(item) for item in raw_requests if isinstance(item, dict)]
            if isinstance(raw_requests, list)
            else []
        )
        if not requests:
            self.video_storyboard_page.finish_auto_video_generation(0, 0, 0)
            return
        if (
            self.video_storyboard_video_thread is not None
            or self.video_storyboard_frame_thread is not None
            or self.video_storyboard_planner_thread is not None
            or self.video_storyboard_render_thread is not None
            or getattr(self, "video_storyboard_image_edit_thread", None) is not None
        ):
            self.video_storyboard_page.finish_auto_video_generation(0, len(requests), len(requests))
            self.video_storyboard_page.append_activity(
                self.tr(
                    "video_storyboard_video_generation_busy",
                    "Another image or video is currently being generated.",
                )
            )
            return
        config = self.settings.get("video_storyboard", {})
        if config.get("video_provider") == "runpod":
            if not self._confirm_runpod_storage(config, role="video"):
                self.video_storyboard_page.finish_auto_video_generation(0, len(requests), 0)
                return
            from app.core.video_storyboard_runpod import estimate_cost
            cost = estimate_cost(config, durations=[item.get("scene", {}).get("duration_seconds", 5) for item in requests])
            if not self._confirm_runpod_batch_cost(cost):
                self.video_storyboard_page.finish_auto_video_generation(0, len(requests), 0)
                return
        self.video_storyboard_auto_video_queue = requests
        self.video_storyboard_auto_video_total = len(requests)
        self.video_storyboard_auto_video_completed = 0
        self.video_storyboard_auto_video_failed = 0
        self.video_storyboard_auto_video_waiting = False
        self._start_next_video_storyboard_automatic_video()

    def _cancel_video_storyboard_automatic_videos(self) -> None:
        # Let the in-flight paid request finish and keep its result; stop the queue.
        self.video_storyboard_auto_video_queue = []
        if not self.video_storyboard_auto_video_waiting:
            self._start_next_video_storyboard_automatic_video()

    def _start_next_video_storyboard_automatic_video(self) -> None:
        if self.video_storyboard_video_thread is not None:
            return
        if self.video_storyboard_auto_video_waiting:
            return
        if not self.video_storyboard_auto_video_queue:
            if self.video_storyboard_auto_video_total:
                self.video_storyboard_page.finish_auto_video_generation(
                    self.video_storyboard_auto_video_completed,
                    self.video_storyboard_auto_video_total,
                    self.video_storyboard_auto_video_failed,
                )
            self.video_storyboard_auto_video_total = 0
            return
        request = self.video_storyboard_auto_video_queue.pop(0)
        scene = request.get("scene", {})
        scene_id = (
            str(scene.get("scene_id") or scene.get("id") or "")
            if isinstance(scene, dict)
            else "?"
        )
        current = (
            self.video_storyboard_auto_video_completed
            + self.video_storyboard_auto_video_failed
            + 1
        )
        # Validate/free the selected ComfyUI runtime once per batch. Keeping
        # it warm avoids reloading multi-gigabyte Wan/LTX checkpoints for
        # every scene, which is especially costly on a remote GPU.
        request["prepare_runtime"] = current == 1
        self.video_storyboard_auto_video_waiting = True
        self.video_storyboard_page.set_auto_video_generation_progress(
            current,
            self.video_storyboard_auto_video_total,
            scene_id,
        )
        self._start_video_storyboard_video_generation(request)

    def _complete_video_storyboard_automatic_video(
        self,
        *,
        succeeded: bool,
        error: str = "",
    ) -> None:
        if not self.video_storyboard_auto_video_waiting:
            return
        self.video_storyboard_auto_video_waiting = False
        if succeeded:
            self.video_storyboard_auto_video_completed += 1
        else:
            self.video_storyboard_auto_video_failed += 1
            self.video_storyboard_page.set_video_generation_failed(self.video_storyboard_video_scene_id or "?", error or "Unknown error")
            self.video_storyboard_page.append_activity(
                self.tr(
                    "video_storyboard_auto_video_failed",
                    "Scene video failed: {error}. Continuing.",
                    error=error or "Unknown error",
                )
            )
        if self.video_storyboard_video_thread is None:
            QTimer.singleShot(0, self._start_next_video_storyboard_automatic_video)

    def _on_video_storyboard_video_progress(self, stage: str) -> None:
        scene_id = self.video_storyboard_video_scene_id
        messages = {
            "importing_video": self.tr("storyboard_importing_video", "Preparing a copy of the selected video…"),
            "unload_ollama": self.tr(
                "video_storyboard_unloading_ollama",
                "Freeing Ollama GPU memory...",
            ),
            "unload_comfyui": self.tr(
                "video_storyboard_unloading_comfyui_video",
                "Freeing the current ComfyUI model from GPU memory...",
            ),
            "check_comfyui_video": self.tr(
                "video_storyboard_checking_comfyui_video",
                "Checking ComfyUI video nodes and models...",
            ),
            "uploading_frame": self.tr(
                "video_storyboard_uploading_video_frame",
                "Uploading the reference frame for scene {scene}...",
                scene=scene_id,
            ),
            "queue_video": self.tr(
                "video_storyboard_queueing_video",
                "Sending scene {scene} for video generation...",
                scene=scene_id,
            ),
            "generating_video": self.tr(
                "video_storyboard_comfy_generating_video",
                "Generating the video for scene {scene}...",
                scene=scene_id,
            ),
            "downloading_video": self.tr(
                "video_storyboard_downloading_video",
                "Downloading the generated video for scene {scene}...",
                scene=scene_id,
            ),
            "reversing_video": self.tr(
                "video_storyboard_reversing_video",
                "Placing the reference frame at the end of the clip...",
            ),
            "retiming_video": self.tr(
                "video_storyboard_retiming_video",
                "Fitting the generated clip to the complete scene duration...",
            ),
        }
        progress = {
            "importing_video": -1,
            "unload_ollama": 5,
            "unload_comfyui": 10,
            "check_comfyui_video": 18,
            "uploading_frame": 28,
            "queue_video": 35,
            "generating_video": 45,
            "downloading_video": 90,
            "reversing_video": 95,
            "retiming_video": 97,
        }.get(stage, 0)
        message = f"{active_provider_label(self, 'video')} — {messages.get(stage, stage)}"
        if stage.startswith(("Runpod ·", "LiteLLM ·")):
            progress = -1
        self.video_storyboard_page.set_video_generation_progress(
            scene_id,
            message,
            progress,
        )
        self.video_storyboard_page.append_activity(message)

    def _on_video_storyboard_video_ready(self, raw_result: object) -> None:
        result = raw_result if isinstance(raw_result, dict) else {}
        scene_id = str(result.get("scene_id") or self.video_storyboard_video_scene_id)
        if self.video_storyboard_auto_video_waiting:
            self._accept_video_storyboard_video_candidate(
                {
                    "scene_id": scene_id,
                    "video_path": str(result.get("video_path") or ""),
                    "prompt": str(result.get("video_prompt") or ""),
                    "frame_role": str(result.get("video_frame_role") or "start"),
                    "video_duration_seconds": float(
                        result.get("video_duration_seconds") or 0.0
                    ),
                },
                automatic=True,
            )
            return
        self.video_storyboard_page.set_video_candidate(
            scene_id,
            str(result.get("video_path") or ""),
            float(result.get("video_duration_seconds") or 0.0),
        )

    def _on_video_storyboard_video_failed(self, error: str) -> None:
        if self.video_storyboard_auto_video_waiting:
            self._complete_video_storyboard_automatic_video(
                succeeded=False,
                error=error,
            )
            return
        self.video_storyboard_page.set_video_generation_failed(
            self.video_storyboard_video_scene_id or "?",
            error,
        )
        self.log_view.append_event(
            self.tr(
                "video_storyboard_video_generation_failed",
                "{provider} — Video generation failed: {error}",
                provider=active_provider_label(self, "video"),
                error=error,
            )
        )

    def _clear_video_storyboard_video_worker(self) -> None:
        self.video_storyboard_video_worker = None
        self.video_storyboard_video_thread = None
        self.video_storyboard_video_scene_id = ""
        if (
            self.video_storyboard_auto_video_total
            and not self.video_storyboard_auto_video_waiting
        ):
            QTimer.singleShot(0, self._start_next_video_storyboard_automatic_video)

    def _accept_video_storyboard_video_candidate(
        self,
        raw_payload: object,
        *,
        attempt: int = 0,
        automatic: bool = False,
    ) -> None:
        payload = raw_payload if isinstance(raw_payload, dict) else {}
        scene_id = str(payload.get("scene_id") or "")
        source = Path(str(payload.get("video_path") or ""))
        expected_dir = self._video_storyboard_video_output_dir(candidate=True)
        try:
            valid_candidate = (
                source.is_file()
                and source.suffix.casefold() == ".mp4"
                and source.resolve().parent == expected_dir.resolve()
            )
        except OSError:
            valid_candidate = False
        if not valid_candidate:
            if automatic:
                self._complete_video_storyboard_automatic_video(
                    succeeded=False,
                    error=self.tr(
                        "video_storyboard_invalid_video_candidate",
                        "The generated video candidate is missing or invalid.",
                    ),
                )
                return
            self.video_storyboard_page.set_video_generation_failed(
                scene_id or "?",
                self.tr(
                    "video_storyboard_invalid_video_candidate",
                    "The generated video candidate is missing or invalid.",
                ),
            )
            return
        scenes = self.video_storyboard_page.scenes()
        index = next(
            (
                position
                for position, scene in enumerate(scenes, start=1)
                if str(scene.get("scene_id") or "") == scene_id
            ),
            1,
        )
        safe_scene_id = re.sub(r"[^A-Za-z0-9._-]+", "-", scene_id).strip("-.")
        safe_scene_id = safe_scene_id or f"{index:03d}"
        target_dir = self._video_storyboard_video_output_dir(candidate=False)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / (
            f"scene-{index:03d}-{safe_scene_id}-{time.time_ns()}.mp4"
        )
        continuation_frame = ""
        continuation_duration = 0.0
        metadata = source.with_suffix(".continuation.json")
        try:
            if metadata.is_file():
                continuation_duration = float(json.loads(metadata.read_text(encoding="utf-8"))["duration_seconds"])
                frame = QImage(str(source.with_suffix(".continuation.png")))
                saved_frame = target.with_suffix(".png")
                if frame.isNull() or not frame.save(str(saved_frame), "PNG"):
                    raise OSError("Cannot save the continuation frame.")
                continuation_frame = str(saved_frame)
            os.replace(source, target)
        except (OSError, ValueError, KeyError) as exc:
            sharing_violation = isinstance(exc, PermissionError) or getattr(
                exc, "winerror", None
            ) in {32, 33}
            if sharing_violation and attempt < 12:
                # QMediaPlayer releases Media Foundation file handles
                # asynchronously on Windows.  Retrying in the event loop keeps
                # the UI responsive and prevents a valid accepted clip failing
                # merely because its preview closed a moment ago.
                QTimer.singleShot(
                    150,
                    lambda value=dict(payload), retry=attempt + 1: self._accept_video_storyboard_video_candidate(
                        value,
                        attempt=retry,
                        automatic=automatic,
                    ),
                )
                return
            self.video_storyboard_page.set_video_generation_failed(scene_id, str(exc))
            if automatic:
                self._complete_video_storyboard_automatic_video(
                    succeeded=False,
                    error=str(exc),
                )
            return
        self.video_storyboard_page.set_scene_video(
            scene_id,
            str(target),
            str(payload.get("prompt") or ""),
            str(payload.get("frame_role") or "start"),
            continuation_duration or float(payload.get("video_duration_seconds") or 0.0),
            **({"continuation_frame": continuation_frame} if continuation_frame else {}),
        )
        for companion in (metadata, source.with_suffix(".continuation.png")):
            companion.unlink(missing_ok=True)
        if automatic:
            self._complete_video_storyboard_automatic_video(succeeded=True)

    def _reject_video_storyboard_video_candidate(
        self,
        _scene_id: str,
        candidate_path: str,
    ) -> None:
        path = Path(candidate_path)
        expected_dir = self._video_storyboard_video_output_dir(candidate=True)
        try:
            valid_candidate = (
                path.suffix.casefold() == ".mp4"
                and path.resolve().parent == expected_dir.resolve()
            )
        except OSError:
            valid_candidate = False
        if not valid_candidate:
            return
        try:
            path.unlink(missing_ok=True)
            path.with_suffix(".continuation.png").unlink(missing_ok=True)
            path.with_suffix(".continuation.json").unlink(missing_ok=True)
        except OSError as exc:
            self.log_view.append_event(
                f"Could not delete rejected storyboard video candidate: {exc}"
            )

    def _open_video_storyboard_output_folder(self) -> None:
        audiobook = (
            self.audiobook_store.get_audiobook(self.current_audiobook_id)
            if self.current_audiobook_id is not None
            else None
        )
        if audiobook is not None:
            output_dir = audiobook.output_dir
            if not str(output_dir).strip() or output_dir == Path():
                output_dir = audiobook.project_dir / "exports"
        else:
            output_dir = self._video_storyboard_output_dir(candidate=False).parent
        output_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(output_dir.resolve())))

    def _replace_video_storyboard_frame(
        self,
        scene_id: str,
        source_path: str,
    ) -> None:
        source = Path(source_path)
        supported_suffixes = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
        if (
            not source.is_file()
            or source.suffix.casefold() not in supported_suffixes
            or not QImageReader(str(source)).canRead()
        ):
            self.video_storyboard_page.set_frame_replacement_failed(
                self.tr(
                    "video_storyboard_invalid_replacement_image",
                    "The selected file is not a readable image.",
                )
            )
            return
        scenes = self.video_storyboard_page.scenes()
        index = next(
            (
                position
                for position, scene in enumerate(scenes, start=1)
                if str(scene.get("scene_id") or "") == scene_id
            ),
            1,
        )
        safe_scene_id = re.sub(r"[^A-Za-z0-9._-]+", "-", scene_id).strip("-.")
        safe_scene_id = safe_scene_id or f"{index:03d}"
        suffix = source.suffix.casefold() or ".png"
        target_dir = self._video_storyboard_output_dir(candidate=False)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / (
            f"scene-{index:03d}-{safe_scene_id}-manual-{time.time_ns()}{suffix}"
        )
        temporary = target.with_name(f".{target.name}.part")
        try:
            shutil.copy2(source, temporary)
            os.replace(temporary, target)
        except OSError as exc:
            temporary.unlink(missing_ok=True)
            self.video_storyboard_page.set_frame_replacement_failed(str(exc))
            return
        self.video_storyboard_page.set_frame_replaced(scene_id, str(target))

    def _save_video_storyboard_frame_edit(
        self,
        scene_id: str,
        raw_image: object,
    ) -> None:
        if not isinstance(raw_image, QImage) or raw_image.isNull():
            self.video_storyboard_page.set_frame_replacement_failed(
                self.tr(
                    "video_storyboard_invalid_edited_image",
                    "The edited frame is not a valid image.",
                )
            )
            return
        scenes = self.video_storyboard_page.scenes()
        index = next(
            (
                position
                for position, scene in enumerate(scenes, start=1)
                if str(scene.get("scene_id") or "") == scene_id
            ),
            1,
        )
        safe_scene_id = re.sub(r"[^A-Za-z0-9._-]+", "-", scene_id).strip("-.")
        safe_scene_id = safe_scene_id or f"{index:03d}"
        target_dir = self._video_storyboard_output_dir(candidate=False)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / (
            f"scene-{index:03d}-{safe_scene_id}-edit-{time.time_ns()}.png"
        )
        temporary = target.with_name(f".{target.stem}.part.png")
        try:
            if not raw_image.save(str(temporary), "PNG"):
                raise OSError("Qt could not encode the edited image as PNG.")
            os.replace(temporary, target)
        except OSError as exc:
            temporary.unlink(missing_ok=True)
            self.video_storyboard_page.set_frame_replacement_failed(str(exc))
            return
        self.video_storyboard_page.set_frame_replaced(scene_id, str(target))

    def _start_video_storyboard_image_edit(self, request: object) -> None:
        if not isinstance(request, dict):
            return
        scene_id = str(request.get("scene_id") or "")
        if (
            getattr(self, "video_storyboard_image_edit_thread", None) is not None
            or self.video_storyboard_frame_thread is not None
            or self.video_storyboard_video_thread is not None
            or self.video_storyboard_render_thread is not None
        ):
            self.video_storyboard_page.set_image_edit_failed(
                scene_id,
                self.tr("video_storyboard_generation_busy", "Another image or video operation is running."),
            )
            return
        configuration = deepcopy(self.settings.get("video_storyboard", {}))
        if str(configuration.get("image_edit_provider") or "disabled") == "comfyui":
            self._release_storyboard_local_vram("image editing")
        elif configuration.get("image_edit_provider") == "runpod" and not self._confirm_runpod_storage(configuration):
            self.video_storyboard_page.set_image_edit_failed(scene_id, self.tr("cancelled", "Cancelled"))
            return
        safe_scene = re.sub(r"[^A-Za-z0-9._-]+", "-", scene_id).strip("-.") or "scene"
        output_dir = self._video_storyboard_output_dir(candidate=True)
        output_dir.mkdir(parents=True, exist_ok=True)
        target = output_dir / f"edit-candidate-{safe_scene}-{time.time_ns()}.png"
        thread = QThread(self)
        worker = VideoStoryboardImageEditWorker(request, configuration, target)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_video_storyboard_image_edit_progress)
        worker.finished.connect(self._on_video_storyboard_image_edit_finished)
        worker.failed.connect(self._on_video_storyboard_image_edit_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_video_storyboard_image_edit_worker)
        self.video_storyboard_image_edit_scene_id = scene_id
        self.video_storyboard_image_edit_worker = worker
        self.video_storyboard_image_edit_thread = thread
        thread.start()

    @Slot(str)
    def _on_video_storyboard_image_edit_progress(self, stage: str) -> None:
        scene_id = self.video_storyboard_image_edit_scene_id
        if stage.startswith("upload_reference_"):
            number = stage.rsplit("_", 1)[-1]
            message = self.tr("video_storyboard_uploading_edit_reference", "Uploading reference image {number}...", number=number)
            percentage = 15
        else:
            message, percentage = {
                "check_comfyui_edit": (self.tr("video_storyboard_checking_image_editor", "Checking image editing provider..."), 5),
                "queue_edit": (self.tr("video_storyboard_queueing_image_edit", "Sending edit workflow..."), 25),
                "editing": (self.tr("video_storyboard_editing_image", "Generating edited image..."), 45),
                "downloading_edit": (self.tr("video_storyboard_downloading_image_edit", "Downloading edited image..."), 92),
            }.get(stage, (stage, -1))
        message = f"{active_provider_label(self, 'edit')} — {message}"
        self.video_storyboard_page.set_image_edit_progress(scene_id, message, percentage)

    @Slot(object)
    def _on_video_storyboard_image_edit_finished(self, result: object) -> None:
        if not isinstance(result, dict):
            return
        scene_id = str(result.get("scene_id") or self.video_storyboard_image_edit_scene_id)
        self.video_storyboard_page.set_image_edit_candidate(
            scene_id, str(result.get("image_path") or "")
        )

    @Slot(str)
    def _on_video_storyboard_image_edit_failed(self, error: str) -> None:
        scene_id = self.video_storyboard_image_edit_scene_id
        self.video_storyboard_page.set_image_edit_failed(scene_id, error)
        self.log_view.append_event(f"Storyboard image edit failed: {error}")

    def _cancel_video_storyboard_image_edit(self) -> None:
        if self.video_storyboard_image_edit_worker is not None:
            self.video_storyboard_image_edit_worker.cancel()

    def _clear_video_storyboard_image_edit_worker(self) -> None:
        self.video_storyboard_image_edit_worker = None
        self.video_storyboard_image_edit_thread = None
        self.video_storyboard_image_edit_scene_id = ""

    def _release_storyboard_local_vram(self, operation: str) -> None:
        """Best-effort release of app-owned speech models before local AI work."""
        has_loaded_models = bool(
            self.preloaded_whisper_verifier is not None
            or self.whisper_model_loaded
            or self.preloaded_tts_engine_id
            or self.host_loaded_tts_engine_ids
        )
        if not has_loaded_models:
            return
        self.video_storyboard_page.append_activity(
            f"Releasing TTS and Whisper VRAM before {operation}..."
        )
        released: list[str] = []
        if self.preloaded_whisper_verifier is not None or self.whisper_model_loaded:
            self._unload_faster_whisper()
            released.append("Faster Whisper")

        engine_id = self.preloaded_tts_engine_id
        self._unload_preloaded_tts_engine(log_message=False)
        if engine_id:
            released.append(self._tts_engine_label(engine_id))

        host_is_running = bool(
            self.host_loaded_tts_engine_ids
            and self.engine_host_client.health(timeout=0.25)
        )
        stale_host_engines: tuple[str, ...] = ()
        if self.host_loaded_tts_engine_ids and not host_is_running:
            stale_host_engines = tuple(self.host_loaded_tts_engine_ids)
            self.host_loaded_tts_engine_ids.clear()
            self.loaded_tts_engine_id = None
        for host_engine_id in (
            tuple(self.host_loaded_tts_engine_ids) if host_is_running else ()
        ):
            try:
                self.engine_host_client.request_json(
                    "POST",
                    f"/engines/{host_engine_id}/unload",
                    {},
                    timeout=30.0,
                )
            except Exception as exc:
                self.log_view.append_event(
                    f"TTS engine unload warning ({host_engine_id}): {exc}"
                )
                continue
            self.host_loaded_tts_engine_ids.discard(host_engine_id)
            if self.loaded_tts_engine_id == host_engine_id:
                self.loaded_tts_engine_id = None
            released.append(self._tts_engine_label(host_engine_id))

        if stale_host_engines:
            self._refresh_all_engine_status()

        if released:
            self._refresh_all_engine_status()
            message = (
                f"Released local VRAM before {operation}: "
                + ", ".join(dict.fromkeys(released))
                + "."
            )
            self.log_view.append_event(message)
            self.video_storyboard_page.append_activity(message)

    def _start_video_storyboard_render(self, raw_scenes: object) -> None:
        active_dialog = getattr(self, "video_storyboard_render_dialog", None)
        if active_dialog is not None and not active_dialog._finished:
            active_dialog.show_and_raise()
            return
        if active_dialog is not None:
            active_dialog.close()
        if (
            self.video_storyboard_render_thread is not None
            or self.video_storyboard_video_thread is not None
            or getattr(self, "video_storyboard_image_edit_thread", None) is not None
        ):
            return
        scenes = raw_scenes if isinstance(raw_scenes, list) else []
        audiobook = (
            self.audiobook_store.get_audiobook(self.current_audiobook_id)
            if self.current_audiobook_id is not None
            else None
        )
        if audiobook is None:
            self.video_storyboard_page.set_render_failed(
                self.tr(
                    "video_storyboard_render_project_required",
                    "Save or open the audiobook project before rendering the video.",
                )
            )
            return

        audio_path = next(
            (
                path
                for value in (audiobook.mix_audio_path, audiobook.clean_audio_path)
                if value and (path := Path(value)).is_file()
            ),
            None,
        )
        if audio_path is None:
            self.video_storyboard_page.set_render_failed(
                self.tr(
                    "video_storyboard_render_audio_required",
                    "Generate the audiobook audio before rendering the video.",
                )
            )
            return

        output_dir = audiobook.output_dir
        if not str(output_dir).strip() or output_dir == Path():
            output_dir = audiobook.project_dir / "exports"
        output_dir.mkdir(parents=True, exist_ok=True)
        filename = f"{self._safe_project_folder_name(audiobook.title)}-storyboard.mp4"
        output_path = output_dir / filename
        render_settings = deepcopy(self.settings.get("video_storyboard", {}))
        render_settings.setdefault("video", {}).update(
            {
                key: value
                for key, value in self.video_storyboard_page.render_overrides().items()
                if key in {
                    "zoom_percent", "transition_seconds", "clip_audio_enabled",
                    "clip_audio_volume", "soundtrack_volume",
                }
            }
        )
        render_settings["ffmpeg_path"] = self.settings.get(
            "ffmpeg_path", "ffmpeg/ffmpeg.exe"
        )

        dialog = VideoStoryboardRenderDialog(self.tr, render_settings.get("video", {}), self)
        self.video_storyboard_render_dialog = dialog
        dialog.startRequested.connect(
            lambda: self._launch_video_storyboard_render(dialog, scenes, audio_path, output_path, render_settings)
        )
        dialog.cancelRequested.connect(self._cancel_video_storyboard_render)
        dialog.finished.connect(lambda _result: self._close_video_storyboard_render_dialog(dialog))
        dialog.show_and_raise()

    def _close_video_storyboard_render_dialog(self, dialog) -> None:
        if getattr(self, "video_storyboard_render_dialog", None) is dialog:
            self.video_storyboard_render_dialog = None
            if not dialog._running:
                self.video_storyboard_page.finish_operation()
                self.video_storyboard_page._sync_output_actions()
        dialog.deleteLater()

    def _cancel_video_storyboard_render(self) -> None:
        worker = self.video_storyboard_render_worker
        if worker is not None:
            worker.cancel()

    def _launch_video_storyboard_render(self, dialog, scenes, audio_path, output_path, render_settings) -> None:
        render_settings.setdefault("video", {}).update(dialog.values())

        thread = QThread(self)
        worker = VideoStoryboardRenderWorker(
            scenes,
            audio_path,
            output_path,
            render_settings,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_video_storyboard_render_progress)
        worker.finished.connect(self._on_video_storyboard_render_finished)
        worker.failed.connect(self._on_video_storyboard_render_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_video_storyboard_render_worker)
        self.video_storyboard_render_worker = worker
        self.video_storyboard_render_thread = thread
        self.video_storyboard_page.append_activity(
            self.tr(
                "video_storyboard_render_started",
                "FFmpeg started. Encoding {count} scenes with audiobook audio...",
                count=len(scenes),
            )
        )
        thread.start()

    def _on_video_storyboard_render_progress(
        self,
        stage: str,
        percentage: int,
    ) -> None:
        messages = {
            "validating": self.tr(
                "video_storyboard_render_validating",
                "Checking frames and audiobook audio...",
            ),
            "preparing": self.tr(
                "video_storyboard_render_preparing",
                "Preparing animated scene clips...",
            ),
            "rendering": self.tr(
                "video_storyboard_render_encoding",
                "FFmpeg is encoding the final video...",
            ),
            "finalizing": self.tr(
                "video_storyboard_render_finalizing",
                "Finalizing the MP4 file...",
            ),
            "complete": self.tr(
                "video_storyboard_render_done",
                "Final video render complete.",
            ),
        }
        self.video_storyboard_page.set_operation(
            messages.get(stage, messages["rendering"]),
            percentage,
        )

        dialog = getattr(self, "video_storyboard_render_dialog", None)
        if dialog is not None:
            dialog.set_progress(messages.get(stage, messages["rendering"]), percentage)

    def _on_video_storyboard_render_finished(self, raw_result: object) -> None:
        result = raw_result if isinstance(raw_result, dict) else {}
        output_path = str(result.get("output_path") or "")
        self.video_storyboard_page.set_render_finished(output_path)
        dialog = getattr(self, "video_storyboard_render_dialog", None)
        if dialog is not None:
            dialog.set_finished(True, self.tr("video_storyboard_render_complete", "Final video created: {path}", path=output_path))
        self.log_view.append_event(
            self.tr(
                "video_storyboard_render_complete",
                "Final video created: {path}",
                path=output_path,
            )
        )

    def _on_video_storyboard_render_failed(self, error: str) -> None:
        self.video_storyboard_page.set_render_failed(error)
        dialog = getattr(self, "video_storyboard_render_dialog", None)
        if dialog is not None:
            dialog.set_finished(False, error)
        self.log_view.append_event(
            self.tr(
                "video_storyboard_render_failed",
                "Video rendering failed: {error}",
                error=error,
            )
        )

    def _clear_video_storyboard_render_worker(self) -> None:
        self.video_storyboard_render_worker = None
        self.video_storyboard_render_thread = None

    def _accept_video_storyboard_candidate(
        self,
        scene_id: str,
        candidate_path: str,
        _prompt: str,
    ) -> None:
        source = Path(candidate_path)
        if not source.is_file() or source.parent.name != "candidates":
            return
        scenes = self.video_storyboard_page.scenes()
        index = next(
            (
                position
                for position, scene in enumerate(scenes, start=1)
                if scene.get("scene_id") == scene_id
            ),
            1,
        )
        target_dir = self._video_storyboard_output_dir(candidate=False)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"scene-{index:03d}-{scene_id}.png"
        try:
            os.replace(source, target)
        except OSError as exc:
            self.log_view.append_event(
                f"Could not accept storyboard candidate: {exc}"
            )
            return
        self.video_storyboard_page.set_frame_generated(
            scene_id,
            str(target),
        )

    def _reject_video_storyboard_candidate(
        self,
        _scene_id: str,
        candidate_path: str,
    ) -> None:
        path = Path(candidate_path)
        if path.parent.name != "candidates" or path.suffix.casefold() != ".png":
            return
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            self.log_view.append_event(
                f"Could not delete rejected storyboard candidate: {exc}"
            )

    def _on_video_storyboard_settings_changed(self) -> None:
        if self._restoring_settings:
            return
        configuration = self.video_storyboard_settings.configuration()
        configuration["continuity_analysis"] = self.continuity_analysis_settings.configuration()
        self.settings["video_storyboard"] = configuration
        self.video_storyboard_page.set_configuration(configuration)
        self._save_settings()

    def _show_page(
        self,
        index: int,
        nav_key: str,
        title: str,
        subtitle: str,
        icon_name: str,
    ) -> None:
        if nav_key != "video_storyboard" and hasattr(
            self, "video_storyboard_page"
        ):
            self.video_storyboard_page.stop_preview()
        self.page_stack.setCurrentIndex(index)
        self.settings_button.setText(self.tr("settings", "Settings"))
        self.settings_button.setIcon(ui_icon("settings"))
        self._set_active_nav(nav_key)
        self.page_title_label.setText(title)
        self.subtitle_label.setText(subtitle)
        self.page_icon_label.setPixmap(ui_icon(icon_name, color=ICON_LIGHT).pixmap(32, 32))
        show_output_button = nav_key == "mix"
        self.header_open_output_button.setVisible(show_output_button)
        self.header_open_output_button.setEnabled(
            show_output_button and self._current_output_folder() is not None
        )

    def _custom_tts_engines(self) -> list[dict[str, object]]:
        engines = self.settings.get("custom_tts_engines", [])
        if not isinstance(engines, list):
            return []
        result: list[dict[str, object]] = []
        for item in engines:
            if isinstance(item, dict) and str(item.get("id", "")).strip():
                result.append(dict(item))
        return result

    @staticmethod
    def _custom_engine_key(engine_id: object) -> str:
        return f"custom:{str(engine_id).strip()}"

    def _custom_engine_by_key(self, engine_key: str) -> dict[str, object] | None:
        if not engine_key.startswith("custom:"):
            return None
        wanted = engine_key.split(":", 1)[1]
        for engine in self._custom_tts_engines():
            if str(engine.get("id", "")) == wanted:
                return engine
        return None

    def _populate_tts_engine_combo(self, selected_engine: object | None = None) -> None:
        if not hasattr(self, "tts_engine_combo"):
            return
        selected = (
            selected_engine
            if selected_engine is not None
            else self.tts_engine_combo.currentData()
        )
        self.tts_engine_combo.blockSignals(True)
        self.tts_engine_combo.clear()
        for engine in TTS_ENGINES:
            self.tts_engine_combo.addItem(
                ui_icon("voice"),
                self._tts_engine_label(engine.engine_id),
                engine.engine_id,
            )
        for engine in self._custom_tts_engines():
            key = self._custom_engine_key(engine.get("id", ""))
            self.tts_engine_combo.addItem(
                ui_icon("settings"),
                self._tts_engine_label(key),
                key,
            )
        if selected is not None:
            self._select_combo_data(self.tts_engine_combo, selected)
        self.tts_engine_combo.blockSignals(False)

    @staticmethod
    def _custom_tts_engine_defaults() -> dict[str, object]:
        return {
            "id": "",
            "name": "",
            "location": "local_http",
            "url": "http://127.0.0.1:7851/api/tts-generate",
            "method": "POST",
            "voice": "",
            "language": "",
            "api_key": "",
            "auth_header": "",
            "headers_json": '{\n  "Content-Type": "application/json"\n}',
            "body_template": (
                '{\n'
                '  "text": "{{text}}",\n'
                '  "voice": "{{voice}}",\n'
                '  "language": "{{language}}",\n'
                '  "speed": {{speed}}\n'
                '}'
            ),
            "response_mode": "audio_wav",
            "json_audio_path": "",
            "sample_rate": 24000,
            "timeout_seconds": 120,
        }

    @staticmethod
    def _custom_engine_slug(name: str) -> str:
        slug = re.sub(r"[^a-zA-Z0-9]+", "-", name.strip().lower()).strip("-")
        return slug[:48] or "custom-engine"

    def _unique_custom_engine_id(
        self,
        name: str,
        existing_id: str | None = None,
    ) -> str:
        base = existing_id or self._custom_engine_slug(name)
        existing = {
            str(engine.get("id", ""))
            for engine in self._custom_tts_engines()
            if str(engine.get("id", "")) != (existing_id or "")
        }
        candidate = base
        suffix = 2
        while candidate in existing:
            candidate = f"{base}-{suffix}"
            suffix += 1
        return candidate

    def _set_active_nav(self, active_key: str) -> None:
        if not hasattr(self, "nav_buttons"):
            return
        for key, button in self.nav_buttons.items():
            is_active = key == active_key
            button.setChecked(is_active)
            button.setProperty("active", is_active)
            icon_name = str(button.property("icon_name") or key)
            button.setIcon(ui_icon(icon_name, active=is_active))
            button.style().unpolish(button)
            button.style().polish(button)

    def _build_review_settings(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        self.whisper_missing_frame = QFrame()
        self.whisper_missing_frame.setObjectName("whisperMissingFrame")
        missing_layout = QHBoxLayout(self.whisper_missing_frame)
        missing_layout.setContentsMargins(14, 12, 14, 12)
        missing_layout.setSpacing(12)
        missing_icon = QLabel()
        missing_icon.setProperty("themeIconName", "warning")
        missing_icon.setProperty("themeIconWidth", 22)
        missing_icon.setProperty("themeIconHeight", 22)
        missing_icon.setPixmap(ui_icon("warning").pixmap(22, 22))
        missing_text = QLabel(
            self.tr(
                "whisper_missing_message",
                "Faster Whisper is not installed. Generation Review needs it "
                "to transcribe segment audio, compare it with the source text, "
                "and mark segments that need attention.",
            )
        )
        missing_text.setWordWrap(True)
        missing_text.setObjectName("helperLabel")
        self.whisper_missing_install_button = QPushButton(
            self.tr("install_whisper_now", "Install Faster Whisper")
        )
        self.whisper_missing_install_button.setIcon(ui_icon("apply"))
        self.whisper_missing_install_button.clicked.connect(self._install_faster_whisper)
        missing_layout.addWidget(missing_icon)
        missing_layout.addWidget(missing_text, 1)
        missing_layout.addWidget(self.whisper_missing_install_button)
        layout.addWidget(self.whisper_missing_frame)

        group = QGroupBox(self.tr("review_settings", "Generation Review"))
        form = QFormLayout(group)
        form.setSpacing(10)

        self.review_enabled_checkbox = QCheckBox(
            self.tr("review_enable", "Enable generation review")
        )
        self.review_enabled_checkbox.toggled.connect(self._on_review_enabled_toggled)
        self.review_auto_checkbox = QCheckBox(
            self.tr(
                "review_auto",
                "Automatically review generated segments after generation",
            )
        )
        self.review_auto_checkbox.toggled.connect(lambda _checked: self._save_settings())
        form.addRow("", self.review_enabled_checkbox)
        form.addRow("", self.review_auto_checkbox)

        self.review_model_combo = QComboBox()
        self.review_model_combo.addItem("Faster Whisper small", "small")
        self.review_model_combo.currentIndexChanged.connect(lambda _index: self._save_settings())
        form.addRow(self.tr("review_model", "Review model"), self.review_model_combo)

        self.review_device_combo = QComboBox()
        self.review_device_combo.addItem("CPU", "cpu")
        self.review_device_combo.addItem("Auto", "auto")
        self.review_device_combo.addItem("CUDA / NVIDIA GPU", "cuda")
        self.review_device_combo.currentIndexChanged.connect(lambda _index: self._save_settings())
        form.addRow(self.tr("review_device", "Compute device"), self.review_device_combo)

        self.review_compute_combo = QComboBox()
        self.review_compute_combo.addItem("int8 (recommended CPU)", "int8")
        self.review_compute_combo.addItem("default", "default")
        self.review_compute_combo.addItem("float16", "float16")
        self.review_compute_combo.currentIndexChanged.connect(lambda _index: self._save_settings())
        form.addRow(self.tr("review_compute_type", "Compute type"), self.review_compute_combo)

        self.review_language_combo = QComboBox()
        for label, value in (
            ("Auto", "auto"),
            ("English", "en"),
            ("Spanish", "es"),
            ("French", "fr"),
            ("German", "de"),
            ("Italian", "it"),
            ("Portuguese", "pt"),
            ("Russian", "ru"),
        ):
            self.review_language_combo.addItem(label, value)
        self.review_language_combo.currentIndexChanged.connect(lambda _index: self._save_settings())
        form.addRow(self.tr("review_language", "Transcription language"), self.review_language_combo)

        self.review_beam_spin = QSpinBox()
        self.review_beam_spin.setRange(1, 5)
        self.review_beam_spin.setValue(1)
        self.review_beam_spin.valueChanged.connect(lambda _value: self._save_settings())
        form.addRow(self.tr("review_beam_size", "Beam size"), self.review_beam_spin)

        self.review_threshold_spin = QDoubleSpinBox()
        self.review_threshold_spin.setRange(50.0, 100.0)
        self.review_threshold_spin.setDecimals(1)
        self.review_threshold_spin.setSuffix(" %")
        self.review_threshold_spin.setValue(92.0)
        self.review_threshold_spin.valueChanged.connect(lambda _value: self._save_settings())
        form.addRow(
            self.tr("review_threshold", "Approval threshold"),
            self.review_threshold_spin,
        )

        self.review_max_retries_spin = QSpinBox()
        self.review_max_retries_spin.setRange(0, 5)
        self.review_max_retries_spin.setValue(0)
        self.review_max_retries_spin.valueChanged.connect(lambda _value: self._save_settings())
        form.addRow(
            self.tr("review_max_retries", "Automatic retries"),
            self.review_max_retries_spin,
        )
        retries_help = QLabel(
            self.tr(
                "review_retries_layers_help",
                "Automatic retries run when either enabled review layer does not pass. "
                "Each retry regenerates a candidate, transcribes it with Whisper, "
                "checks its audio tail, and keeps the best combined result.",
            )
        )
        retries_help.setObjectName("helperLabel")
        retries_help.setWordWrap(True)
        form.addRow("", retries_help)

        actions = QHBoxLayout()
        self.whisper_install_button = QPushButton(self.tr("install", "Install"))
        self.whisper_install_button.setIcon(ui_icon("apply"))
        self.whisper_install_button.clicked.connect(self._install_faster_whisper)
        self.whisper_remove_button = QPushButton(self.tr("remove", "Remove"))
        self.whisper_remove_button.setIcon(ui_icon("delete"))
        self.whisper_remove_button.clicked.connect(self._remove_faster_whisper)
        self.whisper_load_button = QPushButton(
            self.tr("load_into_memory", "Load into memory")
        )
        self.whisper_load_button.setIcon(ui_icon("open"))
        self.whisper_load_button.clicked.connect(self._toggle_faster_whisper_preload)
        actions.addWidget(self.whisper_install_button)
        actions.addWidget(self.whisper_remove_button)
        actions.addWidget(self.whisper_load_button)
        form.addRow("", actions)

        self.whisper_progress_bar = QProgressBar()
        self.whisper_progress_bar.setRange(0, 100)
        self.whisper_progress_bar.setValue(0)
        self.whisper_progress_bar.setVisible(False)
        self.whisper_status_label = QLabel()
        self.whisper_status_label.setObjectName("helperLabel")
        self.whisper_status_label.setWordWrap(True)
        form.addRow("", self.whisper_status_label)
        form.addRow("", self.whisper_progress_bar)

        note = QLabel(
            self.tr(
                "review_help",
                "Faster Whisper small is downloaded on demand and used to "
                "transcribe generated segment WAV files for similarity scoring. "
                "When language is Auto, LocalText2Voice uses the segment language "
                "when available and falls back to Whisper auto-detection.",
            )
        )
        note.setObjectName("helperLabel")
        note.setWordWrap(True)
        form.addRow("", note)

        layout.addWidget(group)

        tail_group = QGroupBox(
            self.tr("review_tail_settings", "Audio tail review (requires Whisper)")
        )
        tail_form = QFormLayout(tail_group)
        tail_form.setSpacing(10)
        self.review_tail_enabled_checkbox = QCheckBox(
            self.tr(
                "review_tail_enable",
                "Detect unexplained audio after the last valid word",
            )
        )
        self.review_tail_enabled_checkbox.setChecked(False)
        self.review_tail_enabled_checkbox.toggled.connect(
            self._on_review_tail_enabled_toggled
        )
        tail_form.addRow("", self.review_tail_enabled_checkbox)

        self.review_tail_autocut_checkbox = QCheckBox(
            self.tr(
                "review_tail_autocut",
                "Automatically trim excessive tails and re-review with Whisper",
            )
        )
        self.review_tail_autocut_checkbox.setChecked(False)
        self.review_tail_autocut_checkbox.toggled.connect(
            lambda _checked: self._save_settings()
        )
        tail_form.addRow("", self.review_tail_autocut_checkbox)

        self.review_tail_safety_spin = QDoubleSpinBox()
        self.review_tail_safety_spin.setRange(0.0, 2.0)
        self.review_tail_safety_spin.setDecimals(2)
        self.review_tail_safety_spin.setSingleStep(0.05)
        self.review_tail_safety_spin.setSuffix(" s")
        self.review_tail_safety_spin.setValue(0.40)
        self.review_tail_safety_spin.valueChanged.connect(
            lambda _value: self._save_settings()
        )
        tail_form.addRow(
            self.tr("review_tail_safety", "Whisper safety margin"),
            self.review_tail_safety_spin,
        )

        self.review_tail_warning_spin = QDoubleSpinBox()
        self.review_tail_warning_spin.setRange(0.05, 10.0)
        self.review_tail_warning_spin.setDecimals(2)
        self.review_tail_warning_spin.setSingleStep(0.05)
        self.review_tail_warning_spin.setSuffix(" s")
        self.review_tail_warning_spin.setValue(0.50)
        self.review_tail_warning_spin.valueChanged.connect(
            self._on_review_tail_threshold_changed
        )
        tail_form.addRow(
            self.tr("review_tail_warning", "Possible-artifact threshold"),
            self.review_tail_warning_spin,
        )

        self.review_tail_failure_spin = QDoubleSpinBox()
        self.review_tail_failure_spin.setRange(0.10, 20.0)
        self.review_tail_failure_spin.setDecimals(2)
        self.review_tail_failure_spin.setSingleStep(0.10)
        self.review_tail_failure_spin.setSuffix(" s")
        self.review_tail_failure_spin.setValue(1.00)
        self.review_tail_failure_spin.valueChanged.connect(
            self._on_review_tail_threshold_changed
        )
        tail_form.addRow(
            self.tr("review_tail_failure", "Retry-needed threshold"),
            self.review_tail_failure_spin,
        )
        tail_help = QLabel(
            self.tr(
                "review_tail_help",
                "Whisper timestamps are aligned with the source text so trailing "
                "hallucinated syllables are ignored. The thresholds measure the "
                "remaining tail after the safety margin. Tail risk is a transparent "
                "severity estimate, not a model probability. Auto-cut removes only "
                "the part beyond the possible-artifact threshold, then sends the "
                "trimmed candidate back to Whisper and keeps it only if it reviews "
                "better. Generation Review also provides exact waveform and quick "
                "tail-cut tools.",
            )
        )
        tail_help.setObjectName("helperLabel")
        tail_help.setWordWrap(True)
        tail_form.addRow("", tail_help)
        layout.addWidget(tail_group)
        empty_group = QGroupBox(self.tr("review_empty_audio_title", "Empty audio recovery"))
        empty_form = QFormLayout(empty_group)
        self.review_empty_audio_retries_spin = QSpinBox()
        self.review_empty_audio_retries_spin.setRange(0, 2147483647)
        self.review_empty_audio_retries_spin.setValue(3)
        self.review_empty_audio_retries_spin.valueChanged.connect(lambda _value: self._save_settings())
        empty_form.addRow(self.tr("review_empty_audio_retries", "Retries (0 = unlimited)"), self.review_empty_audio_retries_spin)
        empty_help = QLabel(self.tr("review_empty_audio_help", "Retries after empty synthesis, independently of Whisper. Default: 3 additional attempts. A value of 0 means unlimited retries until success or cancellation. Other errors stop generation."))
        empty_help.setWordWrap(True)
        empty_form.addRow(empty_help)
        layout.addWidget(empty_group)
        layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(widget)
        return scroll

    def _on_review_enabled_toggled(self, _checked: bool) -> None:
        self._update_review_tail_controls_state()
        self._save_settings()

    def _on_review_tail_enabled_toggled(self, _checked: bool) -> None:
        if not _checked and hasattr(self, "review_tail_autocut_checkbox"):
            self.review_tail_autocut_checkbox.setChecked(False)
        self._update_review_tail_controls_state()
        self._save_settings()
        if not self._restoring_settings and hasattr(self, "review_table"):
            self._refresh_review_page()

    def _on_review_tail_threshold_changed(self, _value: float) -> None:
        warning = self.review_tail_warning_spin.value()
        if self.review_tail_failure_spin.value() <= warning:
            previous = self.review_tail_failure_spin.blockSignals(True)
            self.review_tail_failure_spin.setValue(min(20.0, warning + 0.05))
            self.review_tail_failure_spin.blockSignals(previous)
        self._save_settings()
        if not self._restoring_settings and hasattr(self, "review_table"):
            self._refresh_review_page()

    def _update_review_tail_controls_state(self) -> None:
        if not hasattr(self, "review_tail_enabled_checkbox"):
            return
        review_enabled = self.review_enabled_checkbox.isChecked()
        self.review_tail_enabled_checkbox.setEnabled(review_enabled)
        controls_enabled = review_enabled and self.review_tail_enabled_checkbox.isChecked()
        self.review_tail_autocut_checkbox.setEnabled(controls_enabled)
        for widget in (
            self.review_tail_safety_spin,
            self.review_tail_warning_spin,
            self.review_tail_failure_spin,
        ):
            widget.setEnabled(controls_enabled)

    def _build_local_server_settings(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        desktop_group = QGroupBox(
            self.tr("desktop_mcp_settings", "MCP Desktop Clients")
        )
        desktop_layout = QVBoxLayout(desktop_group)
        desktop_layout.setSpacing(10)

        desktop_intro = QLabel(
            self.tr(
                "desktop_mcp_intro",
                "Use this stdio MCP configuration for Claude Desktop and other "
                "desktop clients that launch local MCP servers.",
            )
        )
        desktop_intro.setObjectName("helperLabel")
        desktop_intro.setWordWrap(True)
        desktop_layout.addWidget(desktop_intro)

        claude_title = QLabel(self.tr("claude_desktop", "Claude Desktop"))
        claude_title.setObjectName("sectionTitle")
        desktop_layout.addWidget(claude_title)

        self.local_mcp_json_edit = QTextEdit()
        self.local_mcp_json_edit.setReadOnly(True)
        self.local_mcp_json_edit.setMinimumHeight(150)
        self.local_mcp_json_edit.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        desktop_layout.addWidget(self.local_mcp_json_edit)

        mcp_actions = QHBoxLayout()
        self.copy_mcp_json_button = QPushButton(
            self.tr("copy_mcp_json", "Copy JSON")
        )
        self.copy_mcp_json_button.setIcon(ui_icon("copy"))
        self.copy_mcp_json_button.clicked.connect(self._copy_mcp_desktop_json)
        self.open_claude_config_button = QPushButton(
            self.tr("open_claude_config", "Open Claude config")
        )
        self.open_claude_config_button.setIcon(ui_icon("open"))
        self.open_claude_config_button.clicked.connect(self._open_claude_config)
        mcp_actions.addWidget(self.copy_mcp_json_button)
        mcp_actions.addWidget(self.open_claude_config_button)
        mcp_actions.addStretch(1)
        desktop_layout.addLayout(mcp_actions)

        claude_help = QLabel(
            self.tr(
                "claude_mcp_help",
                "Paste or merge this block into %APPDATA%\\Claude\\claude_desktop_config.json, "
                "then restart Claude Desktop. Use Developer settings or Connectors in Claude "
                "to confirm that LocalText2Voice tools are loaded.",
            )
        )
        claude_help.setObjectName("helperLabel")
        claude_help.setWordWrap(True)
        desktop_layout.addWidget(claude_help)

        codex_separator = QFrame()
        codex_separator.setFrameShape(QFrame.Shape.HLine)
        codex_separator.setFrameShadow(QFrame.Shadow.Sunken)
        desktop_layout.addWidget(codex_separator)

        codex_title = QLabel(
            self.tr("codex_chatgpt_desktop", "Codex / ChatGPT Desktop")
        )
        codex_title.setObjectName("sectionTitle")
        desktop_layout.addWidget(codex_title)

        self.local_codex_toml_edit = QTextEdit()
        self.local_codex_toml_edit.setReadOnly(True)
        self.local_codex_toml_edit.setMinimumHeight(135)
        self.local_codex_toml_edit.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        desktop_layout.addWidget(self.local_codex_toml_edit)

        codex_actions = QHBoxLayout()
        self.copy_codex_toml_button = QPushButton(
            self.tr("copy_codex_toml", "Copy TOML")
        )
        self.copy_codex_toml_button.setIcon(ui_icon("copy"))
        self.copy_codex_toml_button.clicked.connect(self._copy_codex_mcp_toml)
        self.open_codex_config_button = QPushButton(
            self.tr("open_codex_config", "Open Codex config")
        )
        self.open_codex_config_button.setIcon(ui_icon("open"))
        self.open_codex_config_button.clicked.connect(self._open_codex_config)
        codex_actions.addWidget(self.copy_codex_toml_button)
        codex_actions.addWidget(self.open_codex_config_button)
        codex_actions.addStretch(1)
        desktop_layout.addLayout(codex_actions)

        codex_help = QLabel(
            self.tr(
                "codex_mcp_help",
                "Paste or merge this block into ~/.codex/config.toml, then restart Codex "
                "or ChatGPT Desktop. The paths are generated for this Windows user and the "
                "current LocalText2Voice installation.",
            )
        )
        codex_help.setObjectName("helperLabel")
        codex_help.setWordWrap(True)
        desktop_layout.addWidget(codex_help)

        layout.addWidget(desktop_group)

        group = QGroupBox(self.tr("local_server_settings", "Shared Engine Host"))
        form = QFormLayout(group)
        form.setSpacing(10)

        intro = QLabel(
            self.tr(
                "local_server_intro",
                "LocalText2VoiceEngineHost.exe is the shared background process used "
                "automatically by the desktop app and MCP stdio clients. It owns the "
                "job queue and keeps TTS models loaded between requests.",
            )
        )
        intro.setObjectName("helperLabel")
        intro.setWordWrap(True)
        form.addRow("", intro)

        self.local_server_port_spin = QSpinBox()
        self.local_server_port_spin.setRange(1024, 65535)
        self.local_server_port_spin.setValue(8765)
        self.local_server_port_spin.valueChanged.connect(
            self._on_engine_host_port_changed
        )
        form.addRow(
            self.tr("local_server_bind", "Internal EngineHost port"),
            self.local_server_port_spin,
        )

        self.local_server_status_label = QLabel("")
        self.local_server_status_label.setObjectName("helperLabel")
        self.local_server_status_label.setWordWrap(True)
        form.addRow("", self.local_server_status_label)

        self.local_server_log_label = QLabel(str(engine_host_stderr_log_path()))
        self.local_server_log_label.setObjectName("helperLabel")
        self.local_server_log_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.local_server_log_label.setWordWrap(True)
        form.addRow(self.tr("engine_host_log", "Diagnostic log"), self.local_server_log_label)

        actions = QHBoxLayout()
        self.local_server_start_stop_button = QPushButton()
        self.local_server_start_stop_button.setIcon(ui_icon("server"))
        self.local_server_start_stop_button.clicked.connect(
            self._toggle_local_server
        )
        actions.addWidget(self.local_server_start_stop_button)
        actions.addStretch(1)
        form.addRow("", actions)

        layout.addWidget(group)
        layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(widget)
        self._refresh_local_server_status()
        self._refresh_mcp_desktop_json()
        return scroll

    def _internal_engine_host_port_from_ui(self) -> int:
        if not hasattr(self, "local_server_port_spin"):
            return int(self.settings.get("internal_engine_host_port", 8765) or 8765)
        return self.local_server_port_spin.value()

    def _mcp_desktop_config(self) -> dict[str, object]:
        app_root = application_root()
        if getattr(sys, "frozen", False):
            command = app_root / "LocalText2VoiceMCP.exe"
            args: list[str] = []
        else:
            venv_python = app_root / ".venv" / "Scripts" / "python.exe"
            command = venv_python if venv_python.exists() else Path(sys.executable)
            args = [str(app_root / "mcp_stdio_bridge.py")]
        return {
            "mcpServers": {
                "localtext2voice": {
                    "command": str(command),
                    "args": args,
                    "cwd": str(app_root),
                }
            }
        }

    def _mcp_desktop_config_text(self) -> str:
        return json.dumps(self._mcp_desktop_config(), indent=2, ensure_ascii=False)

    def _refresh_mcp_desktop_json(self) -> None:
        if hasattr(self, "local_mcp_json_edit"):
            self.local_mcp_json_edit.setPlainText(self._mcp_desktop_config_text())
        if hasattr(self, "local_codex_toml_edit"):
            self.local_codex_toml_edit.setPlainText(self._codex_mcp_config_text())

    def _copy_mcp_desktop_json(self) -> None:
        QApplication.clipboard().setText(self._mcp_desktop_config_text())
        self.statusBar().showMessage(
            self.tr("mcp_json_copied", "MCP configuration copied to clipboard."),
            3000,
        )

    def _claude_config_path(self) -> Path:
        app_data = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
        return app_data / "Claude" / "claude_desktop_config.json"

    def _codex_mcp_config_text(self) -> str:
        app_root = application_root()
        if getattr(sys, "frozen", False):
            command = app_root / "LocalText2VoiceMCP.exe"
            args: list[str] = []
        else:
            venv_python = app_root / ".venv" / "Scripts" / "python.exe"
            command = venv_python if venv_python.exists() else Path(sys.executable)
            args = [str(app_root / "mcp_stdio_bridge.py")]

        def literal(value: str) -> str:
            if "'" not in value:
                return f"'{value}'"
            escaped = value.replace("\\", "\\\\").replace('"', '\\"')
            return f'"{escaped}"'

        args_text = ", ".join(literal(value) for value in args)
        return "\n".join(
            [
                "[mcp_servers.localtext2voice]",
                f"command = {literal(str(command))}",
                f"args = [{args_text}]",
                f"cwd = {literal(str(app_root))}",
            ]
        )

    def _copy_codex_mcp_toml(self) -> None:
        QApplication.clipboard().setText(self._codex_mcp_config_text())
        self.statusBar().showMessage(
            self.tr("codex_toml_copied", "Codex MCP configuration copied to clipboard."),
            3000,
        )

    @staticmethod
    def _codex_config_path() -> Path:
        codex_home = os.environ.get("CODEX_HOME", "").strip()
        return (Path(codex_home) if codex_home else Path.home() / ".codex") / "config.toml"

    def _open_codex_config(self) -> None:
        path = self._codex_config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text("", encoding="utf-8")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _open_claude_config(self) -> None:
        path = self._claude_config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text('{\n  "mcpServers": {}\n}\n', encoding="utf-8")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _restore_local_server_settings(self) -> None:
        if not hasattr(self, "local_server_port_spin"):
            return
        self.local_server_port_spin.blockSignals(True)
        self.local_server_port_spin.setValue(
            int(self.settings.get("internal_engine_host_port", 8765) or 8765)
        )
        self.local_server_port_spin.blockSignals(False)
        self._refresh_local_server_status()
        self._refresh_mcp_desktop_json()

    def _toggle_local_server(self) -> None:
        if self.local_server_controller.is_running():
            self._stop_local_server()
            return
        self._start_local_server(show_errors=True)

    def _start_local_server(self, show_errors: bool = True) -> None:
        self._save_settings()
        try:
            self.local_server_controller.start()
            self.log_view.append_event(
                "Shared LocalText2Voice EngineHost started."
            )
        except Exception as exc:
            message = f"Could not start LocalText2Voice EngineHost: {exc}"
            self.log_view.append_event(message)
            if show_errors:
                self._show_error(
                    self.tr("local_server_start_failed", "Engine Host failed"),
                    message,
                )
        self._refresh_local_server_status()

    def _stop_local_server(self) -> None:
        self.local_server_controller.stop()
        self.log_view.append_event("Shared LocalText2Voice EngineHost stopped.")
        self._refresh_local_server_status()

    def _on_engine_host_port_changed(self, _port: int) -> None:
        was_running = self.local_server_controller.is_running()
        if was_running:
            self.local_server_controller.stop()
        self._save_settings()
        if was_running:
            try:
                self.local_server_controller.start()
            except Exception as exc:
                self.log_view.append_event(
                    f"Could not restart LocalText2Voice EngineHost: {exc}"
                )
        self._refresh_local_server_status()

    def _refresh_local_server_status(self) -> None:
        if not hasattr(self, "local_server_status_label"):
            return
        running = self.local_server_controller.is_running()
        self.local_server_start_stop_button.setText(
            self.tr("stop_server", "Stop Engine Host")
            if running
            else self.tr("start_server", "Start Engine Host")
        )
        self.local_server_start_stop_button.setIcon(
            ui_icon("stop", danger=True) if running else ui_icon("server")
        )
        status = (
            self.tr("local_server_running", "Running")
            if running
            else self.tr("local_server_stopped", "Stopped")
        )
        self.local_server_status_label.setText(
            self.tr(
                "local_server_status_text",
                "Status: {status}. Internal port: {port}. It starts automatically when "
                "the desktop app or an MCP client needs it.",
                status=status,
                port=self._internal_engine_host_port_from_ui(),
            )
        )

    def _build_tts_engine_settings(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        group = QGroupBox(
            self.tr("voice_generation_engine", "Voice Generation Engine")
        )
        group_layout = QVBoxLayout(group)
        group_layout.setSpacing(12)

        self.tts_engine_combo = QComboBox()
        self._populate_tts_engine_combo()
        self.tts_engine_combo.setVisible(False)

        intro = QLabel(
            self.tr(
                "tts_models_intro",
                "Choose the voice generation engine here. Local engines can be "
                "installed or removed on demand; API engines only need their "
                "credentials below.",
            )
        )
        intro.setWordWrap(True)
        intro.setObjectName("helperLabel")
        group_layout.addWidget(intro)

        engine_actions = QHBoxLayout()
        engine_actions.setSpacing(8)
        self.add_custom_engine_button = QPushButton(
            self.tr("add_new_engine", "Add New Engine")
        )
        self.add_custom_engine_button.setIcon(ui_icon("add"))
        self.add_custom_engine_button.clicked.connect(self._add_custom_tts_engine)
        engine_actions.addStretch(1)
        engine_actions.addWidget(self.add_custom_engine_button)
        group_layout.addLayout(engine_actions)

        self.tts_engine_table = QTableWidget()
        self.tts_engine_table.setColumnCount(8)
        self.tts_engine_table.setHorizontalHeaderLabels(
            [
                self.tr("engine_table_type", "Type"),
                self.tr("engine_table_name", "Name"),
                self.tr("engine_table_speed", "Speed"),
                self.tr("engine_table_quality", "Quality"),
                self.tr("engine_table_gpu", "Needs GPU"),
                self.tr("engine_table_installed", "Installed"),
                self.tr("engine_table_selected", "Selected"),
                self.tr("engine_table_actions", "Actions"),
            ]
        )
        self.tts_engine_table.verticalHeader().setVisible(False)
        self.tts_engine_table.setAlternatingRowColors(True)
        self.tts_engine_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.tts_engine_table.setSelectionMode(
            QAbstractItemView.SelectionMode.SingleSelection
        )
        self.tts_engine_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.tts_engine_table.setMinimumHeight(245)
        header = self.tts_engine_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        self.tts_engine_table.cellClicked.connect(self._on_tts_engine_table_clicked)
        group_layout.addWidget(self.tts_engine_table)

        selected_title = QLabel(
            self.tr("selected_engine_parameters", "Selected engine parameters")
        )
        selected_title.setObjectName("sectionLabel")
        group_layout.addWidget(selected_title)

        self.engine_settings_stack = QStackedWidget()
        self.engine_stack_indexes: dict[str, int] = {}
        for engine_id, panel in (
            ("piper", self._build_piper_engine_panel()),
            ("kokoro", self._build_kokoro_python_engine_panel()),
            ("chatterbox", self._build_chatterbox_engine_panel()),
            ("qwen", self._build_qwen_engine_panel()),
            ("indextts", self._build_indextts_engine_panel()),
            ("audiocpp", self._build_audiocpp_engine_panel()),
            ("omnivoice", self._build_omnivoice_engine_panel()),
            ("f5_russian", self._build_f5_russian_engine_panel()),
            ("openai", self._build_openai_engine_panel()),
            ("elevenlabs", self._build_elevenlabs_engine_panel()),
            ("gemini", self._build_gemini_engine_panel()),
            ("azure", self._build_azure_engine_panel()),
            ("custom", self._build_custom_engine_panel()),
        ):
            self.engine_stack_indexes[engine_id] = self.engine_settings_stack.addWidget(
                panel
            )
        group_layout.addWidget(self.engine_settings_stack)

        note = QLabel(
            self.tr(
                "api_key_local_note",
                "API keys are stored locally in config.json. Leave API engines "
                "empty unless you want to use that provider.",
            )
        )
        note.setWordWrap(True)
        note.setObjectName("helperLabel")
        group_layout.addWidget(note)
        self.tts_engine_combo.currentIndexChanged.connect(
            self._on_tts_engine_changed
        )
        self._refresh_tts_engine_table()
        layout.addWidget(group)
        layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(widget)
        self._refresh_mcp_desktop_json()
        return scroll

    def _build_piper_engine_panel(self) -> QWidget:
        panel = QWidget()
        form = QFormLayout(panel)
        form.setSpacing(10)
        self.piper_path_edit = QLineEdit()
        self.piper_path_edit.setPlaceholderText("engines/piper/piper.exe")
        self.piper_path_edit.textChanged.connect(
            lambda _text: self._refresh_tts_engine_table()
        )
        form.addRow(
            self.tr("piper_executable", "Piper executable"),
            self.piper_path_edit,
        )
        helper = QLabel(
            self.tr(
                "piper_engine_help",
                "Free and offline. Uses local .onnx voices from the voices folder.",
            )
        )
        helper.setWordWrap(True)
        helper.setObjectName("helperLabel")
        form.addRow("", helper)
        return panel

    def _on_kokoro_playback_state_changed(
        self,
        state: QMediaPlayer.PlaybackState,
    ) -> None:
        if not hasattr(self, "kokoro_python_preview_frame"):
            return
        if state == QMediaPlayer.PlaybackState.PlayingState:
            if self.kokoro_python_preview_frame.isVisible():
                self._show_kokoro_python_preview_status(
                    self.tr(
                        "kokoro_preview_ready",
                        "Playing Kokoro preview.",
                    ),
                    busy=False,
                )
        elif (
            state == QMediaPlayer.PlaybackState.StoppedState
            and self.kokoro_python_preview_thread is None
        ):
            QTimer.singleShot(800, self._hide_kokoro_python_preview_status)

    def _build_kokoro_python_engine_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setSpacing(6)

        form = QFormLayout()
        form.setSpacing(6)
        form.setContentsMargins(0, 0, 0, 0)
        self.kokoro_python_voice_combo = QComboBox()
        for voice in self.kokoro_python_manager.list_voices():
            self.kokoro_python_voice_combo.addItem(voice.display_name, voice.voice_id)
        form.addRow(
            self.tr("kokoro_voice", "Kokoro voice"),
            self.kokoro_python_voice_combo,
        )
        layout.addLayout(form)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.kokoro_python_install_button = QPushButton(
            self.tr("install", "Install")
        )
        self.kokoro_python_install_button.setIcon(ui_icon("apply"))
        self.kokoro_python_install_button.clicked.connect(
            self._install_kokoro_python
        )
        self.kokoro_python_remove_button = QPushButton(self.tr("remove", "Remove"))
        self.kokoro_python_remove_button.setIcon(ui_icon("delete"))
        self.kokoro_python_remove_button.clicked.connect(self._remove_kokoro_python)
        self.kokoro_python_test_button = QPushButton(
            self.tr("test_voice", "Test voice")
        )
        self.kokoro_python_test_button.setIcon(ui_icon("preview"))
        self.kokoro_python_test_button.clicked.connect(self._test_kokoro_python_voice)
        self.kokoro_python_load_button = QPushButton(
            self.tr("load_into_memory", "Load into memory")
        )
        self.kokoro_python_load_button.setIcon(ui_icon("open"))
        self.kokoro_python_load_button.clicked.connect(
            lambda _checked=False: self._toggle_preloaded_tts_engine("kokoro")
        )
        self.kokoro_python_cancel_button = QPushButton(self.tr("cancel", "Cancel"))
        self.kokoro_python_cancel_button.setIcon(ui_icon("cancel"))
        self.kokoro_python_cancel_button.setObjectName("secondaryButton")
        self.kokoro_python_cancel_button.clicked.connect(
            self._cancel_kokoro_python_operation
        )
        actions.addWidget(self.kokoro_python_install_button)
        actions.addWidget(self.kokoro_python_remove_button)
        actions.addWidget(self.kokoro_python_test_button)
        actions.addWidget(self.kokoro_python_load_button)
        actions.addWidget(self.kokoro_python_cancel_button)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.kokoro_python_progress_bar = QProgressBar()
        self.kokoro_python_progress_bar.setRange(0, 100)
        self.kokoro_python_progress_bar.setValue(0)
        self.kokoro_python_progress_bar.setVisible(False)
        layout.addWidget(self.kokoro_python_progress_bar)

        info_frame = QFrame()
        info_frame.setObjectName("inlineStatusFrame")
        info_layout = QVBoxLayout(info_frame)
        info_layout.setContentsMargins(10, 8, 10, 8)
        info_layout.setSpacing(2)
        self.kokoro_python_status_label = QLabel()
        self.kokoro_python_status_label.setObjectName("helperLabel")
        self.kokoro_python_status_label.setWordWrap(True)
        self.kokoro_python_path_label = QLabel()
        self.kokoro_python_path_label.setObjectName("helperLabel")
        self.kokoro_python_path_label.setWordWrap(True)
        info_layout.addWidget(self.kokoro_python_status_label)
        info_layout.addWidget(self.kokoro_python_path_label)
        layout.addWidget(info_frame)

        self.kokoro_python_preview_frame = QFrame()
        self.kokoro_python_preview_frame.setObjectName("inlineStatusFrame")
        preview_layout = QHBoxLayout(self.kokoro_python_preview_frame)
        preview_layout.setContentsMargins(12, 10, 12, 10)
        preview_layout.setSpacing(10)
        self.kokoro_python_preview_status_label = QLabel()
        self.kokoro_python_preview_status_label.setObjectName("helperLabel")
        self.kokoro_python_preview_bar = QProgressBar()
        self.kokoro_python_preview_bar.setRange(0, 0)
        self.kokoro_python_preview_bar.setTextVisible(False)
        self.kokoro_python_preview_bar.setFixedWidth(140)
        preview_layout.addWidget(self.kokoro_python_preview_status_label, 1)
        preview_layout.addWidget(self.kokoro_python_preview_bar)
        self.kokoro_python_preview_frame.setVisible(False)
        layout.addWidget(self.kokoro_python_preview_frame)

        helper = QLabel(
            self.tr(
                "kokoro_help",
                "Local Kokoro engine. It automatically uses CUDA when the "
                "installed runtime and hardware support it, otherwise it uses CPU.",
            )
        )
        helper.setWordWrap(True)
        helper.setObjectName("helperLabel")
        layout.addWidget(helper)
        self._refresh_kokoro_python_status()
        return panel

    def _refresh_kokoro_python_status(self) -> None:
        if not hasattr(self, "kokoro_python_status_label"):
            return
        model_detected = self._manager_model_detected(self.kokoro_python_manager)
        installed = self.kokoro_python_manager.is_installed()
        runtime_ready = self.kokoro_python_manager.has_runtime()
        operation_running = self.kokoro_python_thread is not None
        status_text = self._local_engine_install_status(
            installed,
            model_detected,
            runtime_ready,
        )
        if installed:
            manifest = self.kokoro_python_manager.runtime_dependency_manifest()
            backend = str(manifest.get("backend", "CPUExecutionProvider"))
            backend_label = "CUDA" if "CUDA" in backend else "CPU"
            model_name = self.kokoro_python_manager.model_path_for_provider(
                "auto"
            ).name
            status_text = f"{status_text} - {backend_label} ({model_name})"
        self.kokoro_python_status_label.setText(
            self.tr(
                "kokoro_status",
                "Kokoro status: {status}",
                status=status_text,
            )
        )
        self.kokoro_python_path_label.setText(
            self.tr(
                "kokoro_model_path",
                "Model path: {path}",
                path=str(self.kokoro_python_manager.install_dir),
            )
        )
        self.kokoro_python_install_button.setText(
            self._local_engine_install_action(
                installed,
                model_detected,
                runtime_ready,
            )
        )
        self.kokoro_python_install_button.setEnabled(not operation_running)
        self.kokoro_python_remove_button.setEnabled(
            self.kokoro_python_manager.install_dir.exists() and not operation_running
        )
        self.kokoro_python_test_button.setEnabled(
            installed
            and runtime_ready
            and self.kokoro_python_preview_thread is None
            and not operation_running
        )
        self._configure_preload_button(
            self.kokoro_python_load_button,
            "kokoro",
            installed and runtime_ready and not operation_running,
        )
        self.kokoro_python_cancel_button.setVisible(operation_running)
        self.kokoro_python_cancel_button.setEnabled(operation_running)
        self._refresh_tts_engine_table()

    def _install_kokoro_python(self) -> None:
        self._show_tts_engine_install_dialog("kokoro")

    def _remove_kokoro_python(self) -> None:
        if self.preloaded_tts_engine_id == "kokoro":
            self._unload_preloaded_tts_engine()
        self._start_kokoro_python_operation("remove")

    def _cancel_kokoro_python_operation(self) -> None:
        if self.kokoro_python_worker is None:
            return
        self.kokoro_python_cancel_button.setEnabled(False)
        self.log_view.append_event(self.tr("cancelling", "Cancelling generation..."))
        self.kokoro_python_worker.request_cancel()

    def _start_kokoro_python_operation(self, operation: str) -> None:
        if self.kokoro_python_thread is not None:
            return
        self.kokoro_python_progress_bar.setVisible(True)
        self.kokoro_python_progress_bar.setValue(0)
        self.log_view.append_event(
            self.tr(
                "kokoro_installing",
                "Kokoro operation started: {operation}",
                operation=operation,
            )
        )
        thread = QThread(self)
        worker = KokoroInstallWorker(KokoroPythonManager(), operation)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_kokoro_python_progress)
        worker.finished.connect(self._on_kokoro_python_finished)
        worker.failed.connect(self._on_kokoro_python_failed)
        worker.cancelled.connect(self._on_kokoro_python_cancelled)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_kokoro_python_worker)
        self.kokoro_python_thread = thread
        self.kokoro_python_worker = worker
        self._refresh_kokoro_python_status()
        thread.start()

    def _on_kokoro_python_progress(
        self,
        current: int,
        total: int,
        message: str,
    ) -> None:
        if is_install_detail(message):
            self._update_tts_engine_install_dialog("kokoro", current, total, message)
            self.log_view.append_event(install_detail_text(message))
            return
        percentage = int((current / total) * 100) if total else 0
        self.kokoro_python_progress_bar.setValue(max(0, min(100, percentage)))
        self.kokoro_python_status_label.setText(message)
        self._update_tts_engine_install_dialog("kokoro", current, total, message)
        self.log_view.append_event(message)

    def _on_kokoro_python_finished(self, path: str) -> None:
        self.kokoro_python_manager = KokoroPythonManager()
        self._select_tts_engine("kokoro")
        self.kokoro_python_progress_bar.setValue(100)
        self._finish_tts_engine_install_dialog(
            "kokoro",
            True,
            self.tr(
                "engine_install_complete",
                "{engine} installation completed.",
                engine=self._tts_engine_label("kokoro"),
            ),
        )
        self.log_view.append_event(
            self.tr("kokoro_ready", "Kokoro ready: {path}", path=path)
        )

    def _on_kokoro_python_failed(self, message: str) -> None:
        self.kokoro_python_progress_bar.setVisible(False)
        self._finish_tts_engine_install_dialog("kokoro", False, message)
        self._hide_voice_preview_status()
        if (
            hasattr(self, "kokoro_python_preview_frame")
            and self.kokoro_python_preview_thread is not None
        ):
            self._hide_kokoro_python_preview_status()
        self.log_view.append_event(message)
        self._show_error(self.tr("generation_failed", "Generation failed"), message)

    def _on_kokoro_python_cancelled(self) -> None:
        self.kokoro_python_progress_bar.setVisible(False)
        self._finish_tts_engine_install_dialog(
            "kokoro",
            False,
            self.tr("engine_install_cancelled", "Installation cancelled."),
        )
        self.log_view.append_event(
            self.tr(
                "kokoro_cancelled",
                "Kokoro installation cancelled.",
            )
        )

    def _clear_kokoro_python_worker(self) -> None:
        self.kokoro_python_worker = None
        self.kokoro_python_thread = None
        self.kokoro_python_progress_bar.setVisible(False)
        self.kokoro_python_manager = KokoroPythonManager()
        self._refresh_kokoro_python_status()

    def _test_kokoro_python_voice(self) -> None:
        if self.kokoro_python_preview_thread is not None:
            return
        if not self.kokoro_python_manager.is_installed():
            self._show_error(
                self.tr("missing_voice", "No voice selected"),
                self.tr(
                    "kokoro_not_installed",
                    "Kokoro is not installed yet.",
                ),
            )
            return
        voice_id = str(self.kokoro_python_voice_combo.currentData() or "af_heart")
        lang = self._kokoro_python_language_for_voice(voice_id)
        thread = QThread(self)
        worker = KokoroPreviewWorker(
            KokoroPythonManager(),
            voice_id,
            lang,
            self.speed_spin.value(),
            kokoro_preview_text_for_language(lang),
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_kokoro_python_preview_ready)
        worker.failed.connect(self._on_kokoro_python_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_kokoro_python_preview_worker)
        self.kokoro_python_preview_thread = thread
        self.kokoro_python_preview_worker = worker
        self.loaded_tts_engine_id = "kokoro"
        self._update_header_engine_label()
        self._refresh_kokoro_python_status()
        self._show_kokoro_python_preview_status(
            self.tr(
                "kokoro_preview_generating",
                "Generating Kokoro preview...",
            ),
            busy=True,
        )
        self.log_view.append_event(
            self.tr(
                "kokoro_preview_generating",
                "Generating Kokoro preview...",
            )
        )
        thread.start()

    def _on_kokoro_python_preview_ready(self, path: str) -> None:
        self._show_voice_preview_status(
            self.tr("voice_preview_playing", "Playing voice preview."),
            busy=False,
        )
        self._show_kokoro_python_preview_status(
            self.tr(
                "kokoro_preview_ready",
                "Playing Kokoro preview.",
            ),
            busy=False,
        )
        self.kokoro_sample_player.setSource(QUrl.fromLocalFile(path))
        self.kokoro_sample_player.play()
        self.log_view.append_event(
            self.tr(
                "kokoro_preview_ready",
                "Playing Kokoro preview.",
            )
        )

    def _show_kokoro_python_preview_status(self, message: str, busy: bool) -> None:
        if not hasattr(self, "kokoro_python_preview_frame"):
            return
        self.kokoro_python_preview_status_label.setText(message)
        self.kokoro_python_preview_bar.setRange(0, 0 if busy else 100)
        if not busy:
            self.kokoro_python_preview_bar.setValue(100)
        self.kokoro_python_preview_frame.setVisible(True)

    def _hide_kokoro_python_preview_status(self) -> None:
        if not hasattr(self, "kokoro_python_preview_frame"):
            return
        self.kokoro_python_preview_frame.setVisible(False)

    def _clear_kokoro_python_preview_worker(self) -> None:
        self.kokoro_python_preview_worker = None
        self.kokoro_python_preview_thread = None
        self.loaded_tts_engine_id = self.preloaded_tts_engine_id
        self._update_header_engine_label()
        if (
            hasattr(self, "kokoro_python_preview_frame")
            and self.kokoro_sample_player.playbackState()
            == QMediaPlayer.PlaybackState.StoppedState
        ):
            QTimer.singleShot(800, self._hide_kokoro_python_preview_status)
        self._refresh_kokoro_python_status()

    def _kokoro_python_language_for_voice(self, voice_id: str) -> str:
        voice = next(
            (
                candidate
                for candidate in self.kokoro_python_manager.list_voices()
                if candidate.voice_id == voice_id
            ),
            None,
        )
        return voice.language if voice is not None else "en-us"

    def _build_chatterbox_engine_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setSpacing(10)

        self.chatterbox_status_label = QLabel()
        self.chatterbox_status_label.setObjectName("helperLabel")
        self.chatterbox_path_label = QLabel()
        self.chatterbox_path_label.setObjectName("helperLabel")
        self.chatterbox_path_label.setWordWrap(True)
        self.chatterbox_runtime_label = QLabel()
        self.chatterbox_runtime_label.setObjectName("helperLabel")
        self.chatterbox_runtime_label.setWordWrap(True)

        hardware_frame = QFrame()
        hardware_frame.setObjectName("inlineStatusFrame")
        hardware_layout = QVBoxLayout(hardware_frame)
        hardware_layout.setContentsMargins(12, 10, 12, 10)
        hardware_title_row = QHBoxLayout()
        hardware_title = QLabel(
            self.tr("hardware_acceleration", "Hardware acceleration")
        )
        hardware_title.setObjectName("sectionLabel")
        self.chatterbox_detect_gpu_button = QPushButton(
            self.tr("detect_gpu", "Detect GPU")
        )
        self.chatterbox_detect_gpu_button.setIcon(ui_icon("refresh"))
        self.chatterbox_detect_gpu_button.clicked.connect(
            self._detect_chatterbox_hardware
        )
        hardware_title_row.addWidget(hardware_title)
        hardware_title_row.addStretch(1)
        hardware_title_row.addWidget(self.chatterbox_detect_gpu_button)
        self.chatterbox_hardware_label = QLabel()
        self.chatterbox_hardware_label.setObjectName("helperLabel")
        self.chatterbox_hardware_label.setWordWrap(True)
        hardware_layout.addLayout(hardware_title_row)
        hardware_layout.addWidget(self.chatterbox_hardware_label)

        self.chatterbox_progress_bar = QProgressBar()
        self.chatterbox_progress_bar.setRange(0, 100)
        self.chatterbox_progress_bar.setValue(0)
        self.chatterbox_progress_bar.setVisible(False)

        form = QFormLayout()
        form.setSpacing(10)
        self.chatterbox_model_combo = QComboBox()
        for model in self.chatterbox_manager.list_models():
            self.chatterbox_model_combo.addItem(model.display_name, model.model_id)
        self.chatterbox_language_combo = QComboBox()
        for language in self.chatterbox_manager.list_languages():
            self.chatterbox_language_combo.addItem(
                language.display_name,
                language.language_id,
            )
        self.chatterbox_device_combo = QComboBox()
        self.chatterbox_device_combo.addItem("Auto (recommended)", "auto")
        self.chatterbox_device_combo.addItem("CUDA / NVIDIA GPU", "cuda")
        self.chatterbox_device_combo.addItem("CPU only", "cpu")
        self.chatterbox_device_combo.addItem("Apple MPS", "mps")
        self.chatterbox_reference_picker = FilePicker(
            self.tr("browse", "Browse"),
            self.tr(
                "audio_files_filter",
                "Audio files (*.wav *.mp3 *.flac *.m4a);;All files (*.*)",
            ),
        )
        self.chatterbox_exaggeration_spin = self._ratio_spin(0.5)
        self.chatterbox_cfg_spin = self._ratio_spin(0.5)
        form.addRow(
            self.tr("chatterbox_model", "Chatterbox model"),
            self.chatterbox_model_combo,
        )
        form.addRow(
            self.tr("chatterbox_language", "Language"),
            self.chatterbox_language_combo,
        )
        form.addRow(
            self.tr("chatterbox_device", "Compute device"),
            self.chatterbox_device_combo,
        )
        form.addRow(
            self.tr("reference_audio", "Reference audio"),
            self.chatterbox_reference_picker,
        )
        form.addRow(
            self.tr("exaggeration", "Emotion exaggeration"),
            self.chatterbox_exaggeration_spin,
        )
        form.addRow(self.tr("cfg_weight", "CFG weight"), self.chatterbox_cfg_spin)

        actions = QHBoxLayout()
        self.chatterbox_install_button = QPushButton(self.tr("install", "Install"))
        self.chatterbox_install_button.setIcon(ui_icon("apply"))
        self.chatterbox_install_button.clicked.connect(self._install_chatterbox)
        self.chatterbox_remove_button = QPushButton(self.tr("remove", "Remove"))
        self.chatterbox_remove_button.setIcon(ui_icon("delete"))
        self.chatterbox_remove_button.clicked.connect(self._remove_chatterbox)
        self.chatterbox_test_button = QPushButton(self.tr("test_voice", "Test voice"))
        self.chatterbox_test_button.setIcon(ui_icon("preview"))
        self.chatterbox_test_button.clicked.connect(self._test_chatterbox_voice)
        self.chatterbox_load_button = QPushButton(
            self.tr("load_into_memory", "Load into memory")
        )
        self.chatterbox_load_button.setIcon(ui_icon("open"))
        self.chatterbox_load_button.clicked.connect(
            lambda _checked=False: self._toggle_preloaded_tts_engine("chatterbox")
        )
        self.chatterbox_load_button.setToolTip(
            self.tr(
                "load_into_memory_help",
                "Prepared for a persistent Chatterbox runtime. The current engine "
                "runs as an external process per job.",
            )
        )
        self.chatterbox_cancel_button = QPushButton(self.tr("cancel", "Cancel"))
        self.chatterbox_cancel_button.setIcon(ui_icon("cancel"))
        self.chatterbox_cancel_button.setObjectName("secondaryButton")
        self.chatterbox_cancel_button.clicked.connect(
            self._cancel_chatterbox_operation
        )
        actions.addWidget(self.chatterbox_install_button)
        actions.addWidget(self.chatterbox_remove_button)
        actions.addWidget(self.chatterbox_test_button)
        actions.addWidget(self.chatterbox_load_button)
        actions.addWidget(self.chatterbox_cancel_button)
        actions.addStretch(1)

        self.chatterbox_preview_frame = QFrame()
        self.chatterbox_preview_frame.setObjectName("inlineStatusFrame")
        preview_layout = QHBoxLayout(self.chatterbox_preview_frame)
        preview_layout.setContentsMargins(12, 10, 12, 10)
        preview_layout.setSpacing(10)
        self.chatterbox_preview_status_label = QLabel()
        self.chatterbox_preview_status_label.setObjectName("helperLabel")
        self.chatterbox_preview_bar = QProgressBar()
        self.chatterbox_preview_bar.setRange(0, 0)
        self.chatterbox_preview_bar.setTextVisible(False)
        self.chatterbox_preview_bar.setFixedWidth(140)
        preview_layout.addWidget(self.chatterbox_preview_status_label, 1)
        preview_layout.addWidget(self.chatterbox_preview_bar)
        self.chatterbox_preview_frame.setVisible(False)

        helper = QLabel(
            self.tr(
                "chatterbox_help",
                "Advanced local engine. Auto uses CUDA when available and "
                "falls back to CPU on normal PCs. CUDA/NVIDIA is recommended "
                "for speed, but not required.",
            )
        )
        helper.setWordWrap(True)
        helper.setObjectName("helperLabel")
        layout.addLayout(form)
        layout.addWidget(self.chatterbox_progress_bar)
        layout.addWidget(self.chatterbox_preview_frame)
        layout.addWidget(helper)
        layout.addWidget(self.chatterbox_status_label)
        layout.addWidget(self.chatterbox_path_label)
        layout.addWidget(self.chatterbox_runtime_label)
        layout.addWidget(hardware_frame)
        self._refresh_chatterbox_hardware_status()
        self._refresh_chatterbox_status()
        return panel

    def _refresh_chatterbox_hardware_status(self) -> None:
        if not hasattr(self, "chatterbox_hardware_label"):
            return
        self.chatterbox_hardware_label.setText(format_gpu_detection(detect_gpus()))

    def _detect_chatterbox_hardware(self) -> None:
        if self.chatterbox_hardware_thread is not None:
            return
        self.chatterbox_detect_gpu_button.setEnabled(False)
        self.chatterbox_hardware_label.setText(
            self.tr("detecting_gpu", "Detecting GPU and CUDA runtime...")
        )
        thread = QThread(self)
        worker = ChatterboxHardwareWorker(
            ChatterboxManager(),
            include_runtime=True,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_chatterbox_hardware_ready)
        worker.failed.connect(self._on_chatterbox_hardware_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_chatterbox_hardware_worker)
        self.chatterbox_hardware_thread = thread
        self.chatterbox_hardware_worker = worker
        self._refresh_chatterbox_status()
        thread.start()

    def _on_chatterbox_hardware_ready(self, message: str) -> None:
        self.chatterbox_hardware_label.setText(message)
        self.log_view.append_event(message.replace("\n", " | "))

    def _on_chatterbox_hardware_failed(self, message: str) -> None:
        self.chatterbox_hardware_label.setText(message)
        self.log_view.append_event(message)

    def _clear_chatterbox_hardware_worker(self) -> None:
        self.chatterbox_hardware_worker = None
        self.chatterbox_hardware_thread = None
        self._refresh_chatterbox_status()

    def _refresh_chatterbox_status(self) -> None:
        if not hasattr(self, "chatterbox_status_label"):
            return
        model_detected = self._manager_model_detected(self.chatterbox_manager)
        runtime_ready = self.chatterbox_manager.has_runtime()
        runtime_current = self.chatterbox_manager.runtime_is_current()
        ready = self.chatterbox_manager.is_installed()
        operation_running = self.chatterbox_thread is not None
        status_text = self._local_engine_install_status(
            ready,
            model_detected,
            runtime_ready,
        )
        runtime_status = (
            self.tr("installed", "Installed")
            if runtime_ready and runtime_current
            else self.tr("update_available", "Update available")
            if runtime_ready
            else self.tr("not_installed", "Not installed")
        )
        self.chatterbox_status_label.setText(
            self.tr(
                "chatterbox_status",
                "Chatterbox status: {status}",
                status=status_text,
            )
        )
        self.chatterbox_path_label.setText(
            self.tr(
                "chatterbox_model_path",
                "Model cache: {path}",
                path=str(self.chatterbox_manager.cache_dir),
            )
        )
        self.chatterbox_runtime_label.setText(
            self.tr(
                "chatterbox_runtime_status",
                "Runtime: {status} ({path})",
                status=runtime_status,
                path=str(self.chatterbox_manager.runtime_path),
            )
        )
        self.chatterbox_install_button.setText(
            self._local_engine_install_action(
                ready,
                model_detected,
                runtime_ready,
            )
        )
        self.chatterbox_install_button.setEnabled(not operation_running)
        self.chatterbox_remove_button.setEnabled(
            (runtime_ready or model_detected) and not operation_running
        )
        self.chatterbox_test_button.setEnabled(
            ready
            and self.chatterbox_preview_thread is None
            and not operation_running
        )
        self.chatterbox_detect_gpu_button.setEnabled(
            self.chatterbox_hardware_thread is None and not operation_running
        )
        self.chatterbox_cancel_button.setVisible(operation_running)
        self.chatterbox_cancel_button.setEnabled(operation_running)
        if hasattr(self, "chatterbox_load_button"):
            self._configure_preload_button(
                self.chatterbox_load_button,
                "chatterbox",
                ready and not operation_running,
            )
            self.chatterbox_load_button.setToolTip(
                self.tr(
                    "load_into_memory_help",
                    "Load Chatterbox now and keep it waiting for generation jobs.",
                )
            )
        self._refresh_tts_engine_table()

    def _install_chatterbox(self) -> None:
        self._show_tts_engine_install_dialog("chatterbox")

    def _remove_chatterbox(self) -> None:
        if self.preloaded_tts_engine_id == "chatterbox":
            self._unload_preloaded_tts_engine()
        self._start_chatterbox_operation("remove")

    def _cancel_chatterbox_operation(self) -> None:
        if self.chatterbox_worker is None:
            return
        self.chatterbox_cancel_button.setEnabled(False)
        self.log_view.append_event(self.tr("cancelling", "Cancelling generation..."))
        self.chatterbox_worker.request_cancel()

    def _start_chatterbox_operation(self, operation: str) -> None:
        if self.chatterbox_thread is not None:
            return
        self.chatterbox_progress_bar.setVisible(True)
        self.chatterbox_progress_bar.setRange(0, 0 if operation == "install" else 100)
        self.chatterbox_progress_bar.setValue(0)
        self.log_view.append_event(
            self.tr(
                "chatterbox_installing",
                "Chatterbox operation started: {operation}",
                operation=operation,
            )
        )
        thread = QThread(self)
        worker = ChatterboxInstallWorker(
            ChatterboxManager(),
            operation,
            str(self.chatterbox_model_combo.currentData() or "multilingual_v3"),
            str(self.chatterbox_device_combo.currentData() or "auto"),
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_chatterbox_progress)
        worker.finished.connect(self._on_chatterbox_finished)
        worker.failed.connect(self._on_chatterbox_failed)
        worker.cancelled.connect(self._on_chatterbox_cancelled)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_chatterbox_worker)
        self.chatterbox_thread = thread
        self.chatterbox_worker = worker
        self._refresh_chatterbox_status()
        thread.start()

    def _on_chatterbox_progress(self, current: int, total: int, message: str) -> None:
        if is_install_detail(message):
            self._update_tts_engine_install_dialog(
                "chatterbox", current, total, message
            )
            self.log_view.append_event(install_detail_text(message))
            return
        if total:
            self.chatterbox_progress_bar.setRange(0, 100)
            percentage = int((current / total) * 100)
            self.chatterbox_progress_bar.setValue(max(0, min(100, percentage)))
        self.chatterbox_status_label.setText(message)
        self._update_tts_engine_install_dialog(
            "chatterbox", current, total, message
        )
        self.log_view.append_event(message)

    def _on_chatterbox_finished(self, path: str) -> None:
        self.chatterbox_manager = ChatterboxManager()
        self._select_tts_engine("chatterbox")
        self.chatterbox_progress_bar.setRange(0, 100)
        self.chatterbox_progress_bar.setValue(100)
        self._finish_tts_engine_install_dialog(
            "chatterbox",
            True,
            self.tr(
                "engine_install_complete",
                "{engine} installation completed.",
                engine=self._tts_engine_label("chatterbox"),
            ),
        )
        self.log_view.append_event(
            self.tr("chatterbox_ready", "Chatterbox ready: {path}", path=path)
        )

    def _on_chatterbox_failed(self, message: str) -> None:
        self.chatterbox_progress_bar.setVisible(False)
        self._finish_tts_engine_install_dialog("chatterbox", False, message)
        self._hide_voice_preview_status()
        if (
            hasattr(self, "chatterbox_preview_frame")
            and self.chatterbox_preview_thread is not None
        ):
            self._hide_chatterbox_preview_status()
        self.log_view.append_event(message)
        self._show_error(self.tr("generation_failed", "Generation failed"), message)

    def _on_chatterbox_cancelled(self) -> None:
        self.chatterbox_progress_bar.setVisible(False)
        self._finish_tts_engine_install_dialog(
            "chatterbox",
            False,
            self.tr("engine_install_cancelled", "Installation cancelled."),
        )
        self.log_view.append_event(
            self.tr("chatterbox_cancelled", "Chatterbox operation cancelled.")
        )

    def _clear_chatterbox_worker(self) -> None:
        self.chatterbox_worker = None
        self.chatterbox_thread = None
        self.chatterbox_progress_bar.setVisible(False)
        self.chatterbox_manager = ChatterboxManager()
        self._refresh_chatterbox_status()

    def _test_chatterbox_voice(self) -> None:
        if self.chatterbox_preview_thread is not None:
            return
        voice_config = self._chatterbox_voice_config_for_ui()
        if voice_config is None:
            return
        thread = QThread(self)
        worker = ChatterboxPreviewWorker(
            ChatterboxManager(),
            voice_config,
            self._chatterbox_preview_text(
                str(voice_config.get("language", "en"))
            ),
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_chatterbox_preview_ready)
        worker.failed.connect(self._on_chatterbox_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_chatterbox_preview_worker)
        self.chatterbox_preview_thread = thread
        self.chatterbox_preview_worker = worker
        self.loaded_tts_engine_id = "chatterbox"
        self._update_header_engine_label()
        self._refresh_chatterbox_status()
        self._show_chatterbox_preview_status(
            self.tr(
                "chatterbox_preview_generating",
                "Generating Chatterbox preview...",
            ),
            busy=True,
        )
        self.log_view.append_event(
            self.tr(
                "chatterbox_preview_generating",
                "Generating Chatterbox preview...",
            )
        )
        thread.start()

    def _on_chatterbox_preview_ready(self, path: str) -> None:
        self._show_voice_preview_status(
            self.tr("voice_preview_playing", "Playing voice preview."),
            busy=False,
        )
        self._show_chatterbox_preview_status(
            self.tr("chatterbox_preview_ready", "Playing Chatterbox preview."),
            busy=False,
        )
        self.chatterbox_sample_player.setSource(QUrl.fromLocalFile(path))
        self.chatterbox_sample_player.play()
        self.log_view.append_event(
            self.tr("chatterbox_preview_ready", "Playing Chatterbox preview.")
        )

    def _show_chatterbox_preview_status(self, message: str, busy: bool) -> None:
        if not hasattr(self, "chatterbox_preview_frame"):
            return
        self.chatterbox_preview_status_label.setText(message)
        self.chatterbox_preview_bar.setRange(0, 0 if busy else 100)
        if not busy:
            self.chatterbox_preview_bar.setValue(100)
        self.chatterbox_preview_frame.setVisible(True)

    def _hide_chatterbox_preview_status(self) -> None:
        if not hasattr(self, "chatterbox_preview_frame"):
            return
        self.chatterbox_preview_frame.setVisible(False)

    def _on_chatterbox_playback_state_changed(
        self,
        state: QMediaPlayer.PlaybackState,
    ) -> None:
        if not hasattr(self, "chatterbox_preview_frame"):
            return
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self._show_chatterbox_preview_status(
                self.tr("chatterbox_preview_ready", "Playing Chatterbox preview."),
                busy=False,
            )
        elif (
            state == QMediaPlayer.PlaybackState.StoppedState
            and self.chatterbox_preview_thread is None
        ):
            QTimer.singleShot(800, self._hide_chatterbox_preview_status)

    def _clear_chatterbox_preview_worker(self) -> None:
        self.chatterbox_preview_worker = None
        self.chatterbox_preview_thread = None
        self.loaded_tts_engine_id = self.preloaded_tts_engine_id
        self._update_header_engine_label()
        if (
            hasattr(self, "chatterbox_preview_frame")
            and self.chatterbox_sample_player.playbackState()
            == QMediaPlayer.PlaybackState.StoppedState
        ):
            QTimer.singleShot(800, self._hide_chatterbox_preview_status)
        self._refresh_chatterbox_status()

    def _chatterbox_voice_config_for_ui(self) -> dict[str, object] | None:
        if not self.chatterbox_manager.has_runtime():
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                self.tr(
                    "chatterbox_runtime_missing",
                    "Chatterbox Python dependencies are not installed yet. "
                    "Open Settings > TTS Engines and click Install.",
                ),
            )
            return None
        reference_path = self.chatterbox_reference_picker.path()
        reference_text = str(reference_path or "")
        if reference_path is not None and not reference_path.is_file():
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                self.tr(
                    "reference_audio_missing",
                    "Reference audio file not found: {path}",
                    path=reference_text,
                ),
            )
            return None
        model = str(self.chatterbox_model_combo.currentData() or "multilingual_v3")
        if model == "turbo" and reference_path is None:
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                self.tr(
                    "chatterbox_turbo_reference_required",
                    "Chatterbox Turbo requires a 5-20 second reference audio file.",
                ),
            )
            return None
        return {
            "engine": "chatterbox",
            "speed": self.speed_spin.value(),
            "model": model,
            "language": self.chatterbox_language_combo.currentData() or "en",
            "device": self.chatterbox_device_combo.currentData() or "auto",
            "reference_audio_path": reference_text,
            "exaggeration": self.chatterbox_exaggeration_spin.value(),
            "cfg_weight": self.chatterbox_cfg_spin.value(),
            "cache_dir": str(self.chatterbox_manager.cache_dir),
        }

    @staticmethod
    def _chatterbox_preview_text(language: str) -> str:
        texts = {
            "de": "Der Mond ist heute Nacht wunderschon.",
            "en": "The moon looks beautiful tonight.",
            "es": "La luna esta preciosa esta noche.",
            "fr": "La lune est magnifique ce soir.",
            "it": "La luna e bellissima stasera.",
            "ja": "今夜の月はとてもきれいです。",
            "pt": "A lua esta linda esta noite.",
            "zh": "今晚的月亮很美。",
        }
        return texts.get(language.lower(), texts["en"])

    def _build_qwen_engine_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setSpacing(10)

        self.qwen_status_label = QLabel()
        self.qwen_status_label.setObjectName("helperLabel")
        self.qwen_path_label = QLabel()
        self.qwen_path_label.setObjectName("helperLabel")
        self.qwen_path_label.setWordWrap(True)
        self.qwen_runtime_label = QLabel()
        self.qwen_runtime_label.setObjectName("helperLabel")
        self.qwen_runtime_label.setWordWrap(True)

        hardware_frame = QFrame()
        hardware_frame.setObjectName("inlineStatusFrame")
        hardware_layout = QVBoxLayout(hardware_frame)
        hardware_layout.setContentsMargins(12, 10, 12, 10)
        hardware_title_row = QHBoxLayout()
        hardware_title = QLabel(
            self.tr("hardware_acceleration", "Hardware acceleration")
        )
        hardware_title.setObjectName("sectionLabel")
        self.qwen_detect_gpu_button = QPushButton(self.tr("detect_gpu", "Detect GPU"))
        self.qwen_detect_gpu_button.setIcon(ui_icon("refresh"))
        self.qwen_detect_gpu_button.clicked.connect(self._detect_qwen_hardware)
        hardware_title_row.addWidget(hardware_title)
        hardware_title_row.addStretch(1)
        hardware_title_row.addWidget(self.qwen_detect_gpu_button)
        self.qwen_hardware_label = QLabel()
        self.qwen_hardware_label.setObjectName("helperLabel")
        self.qwen_hardware_label.setWordWrap(True)
        hardware_layout.addLayout(hardware_title_row)
        hardware_layout.addWidget(self.qwen_hardware_label)

        self.qwen_progress_bar = QProgressBar()
        self.qwen_progress_bar.setRange(0, 100)
        self.qwen_progress_bar.setValue(0)
        self.qwen_progress_bar.setVisible(False)

        form = QFormLayout()
        form.setSpacing(10)
        self.qwen_model_combo = QComboBox()
        for model in self.qwen_manager.list_models():
            self.qwen_model_combo.addItem(model.display_name, model.model_id)
        self.qwen_language_combo = QComboBox()
        for language in self.qwen_manager.list_languages():
            self.qwen_language_combo.addItem(
                language.display_name,
                language.language_id,
            )
        self.qwen_speaker_combo = QComboBox()
        for voice in self.qwen_manager.list_voices():
            self.qwen_speaker_combo.addItem(voice.display_name, voice.voice_id)
        self.qwen_reference_picker = FilePicker(
            self.tr("browse", "Browse"),
            self.tr(
                "audio_files_filter",
                "Audio files (*.wav *.mp3 *.flac *.m4a);;All files (*.*)",
            ),
        )
        self.qwen_reference_text_edit = QTextEdit()
        self.qwen_reference_text_edit.setFixedHeight(72)
        self.qwen_reference_text_edit.setPlaceholderText(
            self.tr(
                "qwen_reference_text_placeholder",
                "Exact transcript of the reference audio (required for best cloning).",
            )
        )
        self.qwen_device_combo = QComboBox()
        self.qwen_device_combo.addItem("Auto (recommended)", "auto")
        self.qwen_device_combo.addItem("CUDA / NVIDIA GPU", "cuda")
        self.qwen_device_combo.addItem("CPU only", "cpu")
        self.qwen_dtype_combo = QComboBox()
        self.qwen_dtype_combo.addItem("Auto", "auto")
        self.qwen_dtype_combo.addItem("bfloat16", "bfloat16")
        self.qwen_dtype_combo.addItem("float16", "float16")
        self.qwen_dtype_combo.addItem("float32", "float32")
        self.qwen_instruct_edit = QLineEdit()
        self.qwen_instruct_edit.setPlaceholderText(
            self.tr(
                "qwen_instruct_placeholder",
                "Optional style/emotion (experimental with Base 1.7B)...",
            )
        )
        form.addRow(self.tr("qwen_model", "Qwen3 model"), self.qwen_model_combo)
        form.addRow(self.tr("qwen_language", "Language"), self.qwen_language_combo)
        self.qwen_speaker_label = QLabel(self.tr("qwen_speaker", "Speaker"))
        form.addRow(self.qwen_speaker_label, self.qwen_speaker_combo)
        self.qwen_reference_audio_label = QLabel(
            self.tr("qwen_reference_audio", "Reference audio")
        )
        form.addRow(self.qwen_reference_audio_label, self.qwen_reference_picker)
        self.qwen_reference_text_label = QLabel(
            self.tr("qwen_reference_text", "Reference transcript")
        )
        form.addRow(
            self.qwen_reference_text_label,
            self.qwen_reference_text_edit,
        )
        form.addRow(self.tr("qwen_device", "Compute device"), self.qwen_device_combo)
        form.addRow(self.tr("qwen_dtype", "Precision"), self.qwen_dtype_combo)
        self.qwen_instruct_label = QLabel(
            self.tr("qwen_instruct", "Voice instruction")
        )
        form.addRow(self.qwen_instruct_label, self.qwen_instruct_edit)

        actions = QHBoxLayout()
        self.qwen_install_button = QPushButton(self.tr("install", "Install"))
        self.qwen_install_button.setIcon(ui_icon("apply"))
        self.qwen_install_button.clicked.connect(self._install_qwen)
        self.qwen_download_settings_button = QPushButton(
            self.tr("qwen_download_settings", "Qwen Download settings")
        )
        self.qwen_download_settings_button.clicked.connect(self._configure_qwen_downloads)
        self.qwen_remove_button = QPushButton(self.tr("remove", "Remove"))
        self.qwen_remove_button.setIcon(ui_icon("delete"))
        self.qwen_remove_button.clicked.connect(self._remove_qwen)
        self.qwen_test_button = QPushButton(self.tr("test_voice", "Test voice"))
        self.qwen_test_button.setIcon(ui_icon("preview"))
        self.qwen_test_button.clicked.connect(self._test_qwen_voice)
        self.qwen_load_button = QPushButton(
            self.tr("load_into_memory", "Load into memory")
        )
        self.qwen_load_button.setIcon(ui_icon("open"))
        self.qwen_load_button.clicked.connect(
            lambda _checked=False: self._toggle_preloaded_tts_engine("qwen")
        )
        self.qwen_load_button.setToolTip(
            self.tr(
                "qwen_load_into_memory_help",
                "Qwen3 TTS loads once at the start of a generation job and "
                "stays in memory while blocks are rendered.",
            )
        )
        self.qwen_cancel_button = QPushButton(self.tr("cancel", "Cancel"))
        self.qwen_cancel_button.setIcon(ui_icon("cancel"))
        self.qwen_cancel_button.setObjectName("secondaryButton")
        self.qwen_cancel_button.clicked.connect(self._cancel_qwen_operation)
        actions.addWidget(self.qwen_install_button)
        actions.addWidget(self.qwen_remove_button)
        actions.addWidget(self.qwen_test_button)
        actions.addWidget(self.qwen_load_button)
        actions.addWidget(self.qwen_cancel_button)
        actions.addStretch(1)

        self.qwen_preview_frame = QFrame()
        self.qwen_preview_frame.setObjectName("inlineStatusFrame")
        preview_layout = QHBoxLayout(self.qwen_preview_frame)
        preview_layout.setContentsMargins(12, 10, 12, 10)
        preview_layout.setSpacing(10)
        self.qwen_preview_status_label = QLabel()
        self.qwen_preview_status_label.setObjectName("helperLabel")
        self.qwen_preview_bar = QProgressBar()
        self.qwen_preview_bar.setRange(0, 0)
        self.qwen_preview_bar.setTextVisible(False)
        self.qwen_preview_bar.setFixedWidth(140)
        preview_layout.addWidget(self.qwen_preview_status_label, 1)
        preview_layout.addWidget(self.qwen_preview_bar)
        self.qwen_preview_frame.setVisible(False)

        self.qwen_model_help_label = QLabel()
        self.qwen_model_help_label.setWordWrap(True)
        self.qwen_model_help_label.setObjectName("helperLabel")
        helper = QLabel(
            self.tr(
                "qwen_help",
                "Choose CustomVoice 0.6B for fast preset voices or Base 1.7B "
                "for high-fidelity cloning from your own reference recording.",
            )
        )
        helper.setWordWrap(True)
        helper.setObjectName("helperLabel")
        layout.addLayout(form)
        layout.addLayout(actions)
        layout.addWidget(self.qwen_model_help_label)
        layout.addWidget(self.qwen_download_settings_button)
        layout.addWidget(self.qwen_progress_bar)
        layout.addWidget(self.qwen_preview_frame)
        layout.addWidget(helper)
        layout.addWidget(self.qwen_status_label)
        layout.addWidget(self.qwen_path_label)
        layout.addWidget(self.qwen_runtime_label)
        layout.addWidget(hardware_frame)
        self.qwen_model_combo.currentIndexChanged.connect(
            self._on_qwen_model_changed
        )
        self._refresh_qwen_model_fields()
        self._refresh_qwen_hardware_status()
        self._refresh_qwen_status()
        return panel

    def _selected_qwen_model_id(self) -> str:
        return str(
            self.qwen_model_combo.currentData() or "custom_voice_0_6b"
        )

    def _qwen_model_kind(self, model_id: str | None = None) -> str:
        selected = model_id or self._selected_qwen_model_id()
        return self.qwen_manager.model_kind(selected)

    def _qwen_model_files_detected(self, model_id: str) -> bool:
        try:
            return bool(self.qwen_manager.has_model_files(model_id))
        except TypeError:
            return bool(self.qwen_manager.has_model_files())

    def _qwen_model_is_installed(self, model_id: str) -> bool:
        try:
            return bool(self.qwen_manager.is_installed(model_id))
        except TypeError:
            return bool(self.qwen_manager.is_installed())

    def _on_qwen_model_changed(self, _index: int = -1) -> None:
        self._refresh_qwen_model_fields()
        if self._qwen_model_kind() == "voice_clone":
            self._ensure_default_qwen_reference(allow_sync=False)
        self._refresh_qwen_status()

    def _refresh_qwen_model_fields(self) -> None:
        if not hasattr(self, "qwen_reference_picker"):
            return
        cloning = self._qwen_model_kind() == "voice_clone"
        for widget in (self.qwen_speaker_label, self.qwen_speaker_combo):
            widget.setVisible(not cloning)
        for widget in (self.qwen_instruct_label, self.qwen_instruct_edit):
            widget.setVisible(cloning)
        for widget in (
            self.qwen_reference_audio_label,
            self.qwen_reference_picker,
            self.qwen_reference_text_label,
            self.qwen_reference_text_edit,
        ):
            widget.setVisible(cloning)
        if cloning:
            self.qwen_model_help_label.setText(
                self.tr(
                    "qwen_base_1_7b_help",
                    "Base 1.7B uses full ICL cloning: provide a clean reference "
                    "recording and its exact transcript. It preserves timbre and "
                    "expression; style/emotion instructions are experimental and "
                    "work through the accelerated CUDA backend.",
                )
            )
        else:
            self.qwen_model_help_label.setText(
                self.tr(
                    "qwen_customvoice_0_6b_help",
                    "CustomVoice 0.6B is the fast preset-speaker model. Select "
                    "one of the built-in voices; it does not clone reference audio.",
                )
            )

    def _ensure_default_qwen_reference(
        self,
        *,
        allow_sync: bool = False,
    ) -> bool:
        """Reuse OmniVoice's default gallery reference for Qwen Base cloning."""
        if (
            not hasattr(self, "qwen_reference_picker")
            or self._qwen_model_kind() != "voice_clone"
        ):
            return False
        current_path = self.qwen_reference_picker.path()
        current_text = self.qwen_reference_text_edit.toPlainText().strip()
        if current_path is not None and current_path.is_file():
            # A custom recording needs its own exact transcript, so never replace it.
            return bool(current_text)

        omnivoice = self.settings.get("omnivoice", {})
        if isinstance(omnivoice, dict):
            shared_path = Path(
                str(omnivoice.get("reference_audio_path", "") or "")
            ).expanduser()
            shared_text = str(omnivoice.get("reference_text", "") or "").strip()
            if shared_path.is_file() and shared_text:
                self.qwen_reference_picker.set_path(shared_path)
                self.qwen_reference_text_edit.setPlainText(shared_text)
                return True

        voice = self.voice_gallery_manager.get_voice(
            DEFAULT_OMNIVOICE_REFERENCE_VOICE_ID
        )
        if voice is None and allow_sync:
            try:
                self.voice_gallery_manager.sync()
                voice = self.voice_gallery_manager.get_voice(
                    DEFAULT_OMNIVOICE_REFERENCE_VOICE_ID
                )
            except Exception as exc:
                self.log_view.append_event(
                    "Could not sync the Qwen Base default reference voice: "
                    f"{exc}"
                )
        if voice is None:
            return False

        installed_path = Path(str(getattr(voice, "installed_path", "") or ""))
        if installed_path.is_file():
            audio_path = installed_path
        elif not allow_sync:
            # Browsing settings and restoring a project must not start a network
            # transfer. Installation/generation may materialize the shared asset.
            return False
        else:
            try:
                audio_path = self.voice_gallery_manager.ensure_voice_audio(voice)
            except Exception as exc:
                self.log_view.append_event(
                    "Could not prepare the Qwen Base default reference voice: "
                    f"{exc}"
                )
                return False
        if audio_path is None or not audio_path.is_file():
            return False

        self.qwen_reference_picker.set_path(audio_path)
        self.qwen_reference_text_edit.setPlainText(voice.ref_text)
        self.log_view.append_event(
            "Qwen Base default reference voice ready: "
            f"{voice.name} ({audio_path})"
        )
        return True

    def _refresh_qwen_hardware_status(self) -> None:
        if not hasattr(self, "qwen_hardware_label"):
            return
        self.qwen_hardware_label.setText(format_gpu_detection(detect_gpus()))

    def _detect_qwen_hardware(self) -> None:
        if self.qwen_hardware_thread is not None:
            return
        self.qwen_detect_gpu_button.setEnabled(False)
        self.qwen_hardware_label.setText(
            self.tr("detecting_gpu", "Detecting GPU and CUDA runtime...")
        )
        thread = QThread(self)
        worker = QwenHardwareWorker(
            QwenManager(),
            include_runtime=True,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_qwen_hardware_ready)
        worker.failed.connect(self._on_qwen_hardware_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_qwen_hardware_worker)
        self.qwen_hardware_thread = thread
        self.qwen_hardware_worker = worker
        self._refresh_qwen_status()
        thread.start()

    def _on_qwen_hardware_ready(self, message: str) -> None:
        self.qwen_hardware_label.setText(message)
        self.log_view.append_event(message.replace("\n", " | "))

    def _on_qwen_hardware_failed(self, message: str) -> None:
        self.qwen_hardware_label.setText(message)
        self.log_view.append_event(message)

    def _clear_qwen_hardware_worker(self) -> None:
        self.qwen_hardware_worker = None
        self.qwen_hardware_thread = None
        self._refresh_qwen_status()

    def _refresh_qwen_status(self) -> None:
        if not hasattr(self, "qwen_status_label"):
            return
        model_id = self._selected_qwen_model_id()
        model_detected = self._qwen_model_files_detected(model_id)
        installed = self._qwen_model_is_installed(model_id)
        runtime_ready = self.qwen_manager.has_runtime()
        operation_running = self.qwen_thread is not None
        status_text = self._local_engine_install_status(
            installed,
            model_detected,
            runtime_ready,
        )
        runtime_status = (
            self.tr("installed", "Installed")
            if runtime_ready
            else self.tr("not_installed", "Not installed")
        )
        self.qwen_status_label.setText(
            self.tr("qwen_status", "Qwen3 TTS status: {status}", status=status_text)
        )
        self.qwen_path_label.setText(
            self.tr(
                "qwen_model_path",
                "Model cache: {path}",
                path=str(self.qwen_manager.cache_dir),
            )
        )
        self.qwen_runtime_label.setText(
            self.tr(
                "qwen_runtime_status",
                "Runtime: {status}",
                status=runtime_status,
            )
        )
        self.qwen_install_button.setText(
            self._local_engine_install_action(
                installed,
                model_detected,
                runtime_ready,
            )
        )
        self.qwen_install_button.setEnabled(not operation_running)
        self.qwen_download_settings_button.setEnabled(not operation_running)
        self.qwen_remove_button.setEnabled(
            (runtime_ready or self.qwen_manager.install_dir.exists())
            and not operation_running
        )
        self.qwen_test_button.setEnabled(
            installed
            and self.qwen_preview_thread is None
            and not operation_running
        )
        self.qwen_detect_gpu_button.setEnabled(
            self.qwen_hardware_thread is None and not operation_running
        )
        self.qwen_cancel_button.setVisible(operation_running)
        self.qwen_cancel_button.setEnabled(operation_running)
        if hasattr(self, "qwen_load_button"):
            self._configure_preload_button(
                self.qwen_load_button,
                "qwen",
                installed and runtime_ready and not operation_running,
            )
        self._refresh_tts_engine_table()

    def _install_qwen(self) -> None:
        self._show_tts_engine_install_dialog("qwen")

    def _configure_qwen_downloads(self) -> None:
        dialog = QwenDownloadSettingsDialog(
            self.settings.get("qwen_downloads", {}), self.qwen_manager.cache_dir,
            self.tr, self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.settings["qwen_downloads"] = dialog.values()
            self.settings_manager.save(self.settings)

    def _remove_qwen(self) -> None:
        if self.preloaded_tts_engine_id == "qwen":
            self._unload_preloaded_tts_engine()
        self._start_qwen_operation("remove")

    def _cancel_qwen_operation(self) -> None:
        if self.qwen_worker is None:
            return
        self.qwen_cancel_button.setEnabled(False)
        self.log_view.append_event(self.tr("cancelling", "Cancelling generation..."))
        self.qwen_worker.request_cancel()

    def _start_qwen_operation(self, operation: str) -> None:
        if self.qwen_thread is not None:
            return
        self.qwen_progress_bar.setVisible(True)
        self.qwen_progress_bar.setRange(0, 0 if operation == "install" else 100)
        self.qwen_progress_bar.setValue(0)
        self.log_view.append_event(
            self.tr(
                "qwen_installing",
                "Qwen3 TTS operation started: {operation}",
                operation=operation,
            )
        )
        thread = QThread(self)
        worker = QwenInstallWorker(
            QwenManager(),
            operation,
            self._selected_qwen_model_id(),
            str(self.qwen_device_combo.currentData() or "auto"),
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_qwen_progress)
        worker.finished.connect(self._on_qwen_finished)
        worker.failed.connect(self._on_qwen_failed)
        worker.cancelled.connect(self._on_qwen_cancelled)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_qwen_worker)
        self.qwen_thread = thread
        self.qwen_worker = worker
        self._refresh_qwen_status()
        thread.start()

    def _on_qwen_progress(self, current: int, total: int, message: str) -> None:
        if is_install_detail(message):
            self._update_tts_engine_install_dialog("qwen", current, total, message)
            self.log_view.append_event(install_detail_text(message))
            return
        if total:
            self.qwen_progress_bar.setRange(0, 100)
            percentage = int((current / total) * 100)
            self.qwen_progress_bar.setValue(max(0, min(100, percentage)))
        self.qwen_status_label.setText(message)
        self._update_tts_engine_install_dialog("qwen", current, total, message)
        self.log_view.append_event(message)

    def _on_qwen_finished(self, path: str) -> None:
        self.qwen_manager = QwenManager()
        self._select_tts_engine("qwen")
        self.qwen_progress_bar.setRange(0, 100)
        self.qwen_progress_bar.setValue(100)
        self._finish_tts_engine_install_dialog(
            "qwen",
            True,
            self.tr(
                "engine_install_complete",
                "{engine} installation completed.",
                engine=self._tts_engine_label("qwen"),
            ),
        )
        self.log_view.append_event(
            self.tr("qwen_ready", "Qwen3 TTS ready: {path}", path=path)
        )
        if self._ensure_default_qwen_reference(allow_sync=True):
            self._save_settings()

    def _on_qwen_failed(self, message: str) -> None:
        self.qwen_progress_bar.setVisible(False)
        self._finish_tts_engine_install_dialog("qwen", False, message)
        self._hide_voice_preview_status()
        if (
            hasattr(self, "qwen_preview_frame")
            and self.qwen_preview_thread is not None
        ):
            self._hide_qwen_preview_status()
        self.log_view.append_event(message)
        self._show_error(self.tr("generation_failed", "Generation failed"), message)

    def _on_qwen_cancelled(self) -> None:
        self.qwen_progress_bar.setVisible(False)
        self._finish_tts_engine_install_dialog(
            "qwen",
            False,
            self.tr("engine_install_cancelled", "Installation cancelled."),
        )
        self.log_view.append_event(
            self.tr("qwen_cancelled", "Qwen3 TTS operation cancelled.")
        )

    def _clear_qwen_worker(self) -> None:
        self.qwen_worker = None
        self.qwen_thread = None
        self.qwen_progress_bar.setVisible(False)
        self.qwen_manager = QwenManager()
        self._refresh_qwen_status()

    def _test_qwen_voice(self) -> None:
        if self.qwen_preview_thread is not None:
            return
        voice_config = self._qwen_voice_config_for_ui()
        if voice_config is None:
            return
        self.qwen_temporary_preview.release()
        thread = QThread(self)
        worker = QwenPreviewWorker(
            QwenManager(),
            voice_config,
            self._qwen_preview_text(str(voice_config.get("language", "Spanish"))),
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_qwen_preview_ready)
        worker.failed.connect(self._on_qwen_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_qwen_preview_worker)
        self.qwen_preview_thread = thread
        self.qwen_preview_worker = worker
        self.loaded_tts_engine_id = "qwen"
        self._update_header_engine_label()
        self._refresh_qwen_status()
        self._show_qwen_preview_status(
            self.tr("qwen_preview_generating", "Generating Qwen3 TTS preview..."),
            busy=True,
        )
        self.log_view.append_event(
            self.tr("qwen_preview_generating", "Generating Qwen3 TTS preview...")
        )
        thread.start()

    def _on_qwen_preview_ready(self, path: str) -> None:
        self._show_voice_preview_status(
            self.tr("voice_preview_playing", "Playing voice preview."),
            busy=False,
        )
        self._show_qwen_preview_status(
            self.tr("qwen_preview_ready", "Playing Qwen3 TTS preview."),
            busy=False,
        )
        self.qwen_temporary_preview.play(path)
        self.log_view.append_event(
            self.tr("qwen_preview_ready", "Playing Qwen3 TTS preview.")
        )

    def _show_qwen_preview_status(self, message: str, busy: bool) -> None:
        if not hasattr(self, "qwen_preview_frame"):
            return
        self.qwen_preview_status_label.setText(message)
        self.qwen_preview_bar.setRange(0, 0 if busy else 100)
        if not busy:
            self.qwen_preview_bar.setValue(100)
        self.qwen_preview_frame.setVisible(True)

    def _hide_qwen_preview_status(self) -> None:
        if not hasattr(self, "qwen_preview_frame"):
            return
        self.qwen_preview_frame.setVisible(False)

    def _on_qwen_playback_state_changed(
        self,
        state: QMediaPlayer.PlaybackState,
    ) -> None:
        if not hasattr(self, "qwen_preview_frame"):
            return
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self._show_qwen_preview_status(
                self.tr("qwen_preview_ready", "Playing Qwen3 TTS preview."),
                busy=False,
            )
        elif (
            state == QMediaPlayer.PlaybackState.StoppedState
            and self.qwen_preview_thread is None
        ):
            QTimer.singleShot(800, self._hide_qwen_preview_status)

    def _clear_qwen_preview_worker(self) -> None:
        self.qwen_preview_worker = None
        self.qwen_preview_thread = None
        self.loaded_tts_engine_id = self.preloaded_tts_engine_id
        self._update_header_engine_label()
        if (
            hasattr(self, "qwen_preview_frame")
            and self.qwen_sample_player.playbackState()
            == QMediaPlayer.PlaybackState.StoppedState
        ):
            QTimer.singleShot(800, self._hide_qwen_preview_status)
        self._refresh_qwen_status()

    def _qwen_voice_config_for_ui(self) -> dict[str, object] | None:
        model = self._selected_qwen_model_id()
        if not self._qwen_model_is_installed(model):
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                self.tr(
                    "qwen_runtime_missing",
                    "The selected Qwen3 TTS model is not installed yet. Open "
                    "Settings > TTS Engines and click Install.",
                ),
            )
            return None
        generation_mode = self._qwen_model_kind(model)
        if generation_mode == "voice_clone":
            self._ensure_default_qwen_reference(allow_sync=True)
        reference_path = self.qwen_reference_picker.path()
        reference_text = self.qwen_reference_text_edit.toPlainText().strip()
        if generation_mode == "voice_clone":
            if reference_path is None or not reference_path.is_file():
                self._show_error(
                    self.tr("generation_failed", "Generation failed"),
                    self.tr(
                        "qwen_reference_required",
                        "Qwen3 TTS Base 1.7B voice cloning requires an existing "
                        "reference audio file.",
                    ),
                )
                return None
            if not reference_text:
                self._show_error(
                    self.tr("generation_failed", "Generation failed"),
                    self.tr(
                        "qwen_reference_text_required",
                        "Enter the exact transcript of the reference audio for "
                        "high-quality Base 1.7B cloning.",
                    ),
                )
                return None
        return {
            "engine": "qwen",
            "speed": self.speed_spin.value(),
            "model": model,
            "model_repo": self.qwen_manager.model_repo(model),
            "generation_mode": generation_mode,
            "language": self.qwen_language_combo.currentData() or "Spanish",
            "speaker": self.qwen_speaker_combo.currentData() or "Serena",
            "device": self.qwen_device_combo.currentData() or "auto",
            "dtype": self.qwen_dtype_combo.currentData() or "auto",
            "instruct": self.qwen_instruct_edit.text().strip(),
            "reference_audio_path": str(reference_path or ""),
            "reference_text": reference_text,
            "cache_dir": str(self.qwen_manager.cache_dir),
        }

    @staticmethod
    def _qwen_preview_text(language: str) -> str:
        texts = {
            "Chinese": "今晚的月亮很美。",
            "English": "The moon looks beautiful tonight.",
            "French": "La lune est magnifique ce soir.",
            "German": "Der Mond ist heute Nacht wunderschon.",
            "Italian": "La luna e bellissima stasera.",
            "Japanese": "今夜の月はとてもきれいです。",
            "Korean": "오늘 밤 달이 정말 아름다워요.",
            "Portuguese": "A lua esta linda esta noite.",
            "Russian": "Луна сегодня ночью прекрасна.",
            "Spanish": "La luna esta preciosa esta noche.",
        }
        return texts.get(language, texts["English"])

    def _build_omnivoice_engine_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setSpacing(10)

        self.omnivoice_status_label = QLabel()
        self.omnivoice_status_label.setObjectName("helperLabel")
        self.omnivoice_path_label = QLabel()
        self.omnivoice_path_label.setObjectName("helperLabel")
        self.omnivoice_path_label.setWordWrap(True)
        self.omnivoice_runtime_label = QLabel()
        self.omnivoice_runtime_label.setObjectName("helperLabel")
        self.omnivoice_runtime_label.setWordWrap(True)

        hardware_frame = QFrame()
        hardware_frame.setObjectName("inlineStatusFrame")
        hardware_layout = QVBoxLayout(hardware_frame)
        hardware_layout.setContentsMargins(12, 10, 12, 10)
        hardware_title_row = QHBoxLayout()
        hardware_title = QLabel(
            self.tr("hardware_acceleration", "Hardware acceleration")
        )
        hardware_title.setObjectName("sectionLabel")
        self.omnivoice_detect_gpu_button = QPushButton(
            self.tr("detect_gpu", "Detect GPU")
        )
        self.omnivoice_detect_gpu_button.setIcon(ui_icon("refresh"))
        self.omnivoice_detect_gpu_button.clicked.connect(
            self._detect_omnivoice_hardware
        )
        hardware_title_row.addWidget(hardware_title)
        hardware_title_row.addStretch(1)
        hardware_title_row.addWidget(self.omnivoice_detect_gpu_button)
        self.omnivoice_hardware_label = QLabel()
        self.omnivoice_hardware_label.setObjectName("helperLabel")
        self.omnivoice_hardware_label.setWordWrap(True)
        hardware_layout.addLayout(hardware_title_row)
        hardware_layout.addWidget(self.omnivoice_hardware_label)

        self.omnivoice_progress_bar = QProgressBar()
        self.omnivoice_progress_bar.setRange(0, 100)
        self.omnivoice_progress_bar.setValue(0)
        self.omnivoice_progress_bar.setVisible(False)

        form = QFormLayout()
        form.setSpacing(10)
        self.omnivoice_model_combo = QComboBox()
        for model in self.omnivoice_manager.list_models():
            self.omnivoice_model_combo.addItem(model.display_name, model.model_id)
        self.omnivoice_mode_combo = QComboBox()
        self.omnivoice_mode_combo.addItem("Voice cloning", "clone")
        self.omnivoice_mode_combo.currentIndexChanged.connect(
            lambda _index: (
                self._refresh_generation_voice_combo(),
                self._refresh_voices_page()
                if hasattr(self, "page_stack") and self.page_stack.currentIndex() == 5
                else None,
            )
        )
        self.omnivoice_language_combo = QComboBox()
        self.omnivoice_language_combo.setEditable(True)
        self.omnivoice_language_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        for label, value in (
            ("Auto", "auto"),
            ("English", "English"),
            ("Spanish", "Spanish"),
            ("French", "French"),
            ("German", "German"),
            ("Italian", "Italian"),
            ("Portuguese", "Portuguese"),
            ("Chinese", "Chinese"),
            ("Japanese", "Japanese"),
            ("Korean", "Korean"),
            ("Hindi", "Hindi"),
        ):
            self.omnivoice_language_combo.addItem(label, value)
        if self.omnivoice_language_combo.lineEdit() is not None:
            self.omnivoice_language_combo.lineEdit().setPlaceholderText(
                self.tr(
                    "omnivoice_language_placeholder",
                    "Type any language name or ISO code",
                )
            )
        self.omnivoice_device_combo = QComboBox()
        self.omnivoice_device_combo.addItem("Auto (recommended)", "auto")
        self.omnivoice_device_combo.addItem("CUDA / NVIDIA GPU", "cuda")
        self.omnivoice_device_combo.addItem("CPU only", "cpu")
        self.omnivoice_dtype_combo = QComboBox()
        self.omnivoice_dtype_combo.addItem("Auto", "auto")
        self.omnivoice_dtype_combo.addItem("float16", "float16")
        self.omnivoice_dtype_combo.addItem("bfloat16", "bfloat16")
        self.omnivoice_dtype_combo.addItem("float32", "float32")
        self.omnivoice_instruct_edit = QLineEdit()
        self.omnivoice_instruct_edit.setPlaceholderText(
            self.tr(
                "omnivoice_instruct_placeholder",
                "Example: female, young adult, moderate pitch",
            )
        )
        self.omnivoice_reference_picker = FilePicker(
            self.tr("browse", "Browse"),
            "Audio files (*.wav *.mp3 *.flac *.m4a);;All files (*.*)",
        )
        self.omnivoice_reference_text_edit = QTextEdit()
        self.omnivoice_reference_text_edit.setMaximumHeight(70)
        self.omnivoice_reference_text_edit.setPlaceholderText(
            self.tr(
                "omnivoice_reference_text_placeholder",
                "Optional transcript for the reference audio.",
            )
        )
        self.omnivoice_num_step_spin = QSpinBox()
        self.omnivoice_num_step_spin.setRange(8, 64)
        self.omnivoice_num_step_spin.setSingleStep(4)
        self.omnivoice_num_step_spin.setValue(32)
        self.omnivoice_engine_speed_spin = QDoubleSpinBox()
        self.omnivoice_engine_speed_spin.setRange(0.25, 4.0)
        self.omnivoice_engine_speed_spin.setSingleStep(0.05)
        self.omnivoice_engine_speed_spin.setDecimals(2)
        self.omnivoice_engine_speed_spin.setValue(1.0)
        self.omnivoice_duration_spin = QDoubleSpinBox()
        self.omnivoice_duration_spin.setRange(0.0, 180.0)
        self.omnivoice_duration_spin.setSingleStep(0.5)
        self.omnivoice_duration_spin.setDecimals(1)
        self.omnivoice_duration_spin.setSuffix(" s")
        self.omnivoice_duration_spin.setValue(0.0)
        form.addRow(
            self.tr("omnivoice_model", "OmniVoice model"),
            self.omnivoice_model_combo,
        )
        form.addRow(self.tr("language", "Language"), self.omnivoice_language_combo)
        form.addRow(
            self.tr("omnivoice_device", "Compute device"),
            self.omnivoice_device_combo,
        )
        form.addRow(
            self.tr("omnivoice_dtype", "Precision"),
            self.omnivoice_dtype_combo,
        )
        form.addRow(
            self.tr("omnivoice_reference_audio", "Reference audio"),
            self.omnivoice_reference_picker,
        )
        form.addRow(
            self.tr("omnivoice_reference_text", "Reference transcript"),
            self.omnivoice_reference_text_edit,
        )
        form.addRow(
            self.tr("omnivoice_num_step", "Diffusion steps"),
            self.omnivoice_num_step_spin,
        )
        form.addRow(
            self.tr("omnivoice_speed", "Engine speed"),
            self.omnivoice_engine_speed_spin,
        )
        form.addRow(
            self.tr("omnivoice_duration", "Fixed duration"),
            self.omnivoice_duration_spin,
        )

        actions = QHBoxLayout()
        self.omnivoice_install_button = QPushButton(self.tr("install", "Install"))
        self.omnivoice_install_button.setIcon(ui_icon("apply"))
        self.omnivoice_install_button.clicked.connect(self._install_omnivoice)
        self.omnivoice_remove_button = QPushButton(self.tr("remove", "Remove"))
        self.omnivoice_remove_button.setIcon(ui_icon("delete"))
        self.omnivoice_remove_button.clicked.connect(self._remove_omnivoice)
        self.omnivoice_test_button = QPushButton(self.tr("test_voice", "Test voice"))
        self.omnivoice_test_button.setIcon(ui_icon("preview"))
        self.omnivoice_test_button.clicked.connect(self._test_omnivoice_voice)
        self.omnivoice_load_button = QPushButton(
            self.tr("load_into_memory", "Load into memory")
        )
        self.omnivoice_load_button.setIcon(ui_icon("open"))
        self.omnivoice_load_button.clicked.connect(
            lambda _checked=False: self._toggle_preloaded_tts_engine("omnivoice")
        )
        self.omnivoice_cancel_button = QPushButton(self.tr("cancel", "Cancel"))
        self.omnivoice_cancel_button.setIcon(ui_icon("cancel"))
        self.omnivoice_cancel_button.setObjectName("secondaryButton")
        self.omnivoice_cancel_button.clicked.connect(self._cancel_omnivoice_operation)
        actions.addWidget(self.omnivoice_install_button)
        actions.addWidget(self.omnivoice_remove_button)
        actions.addWidget(self.omnivoice_test_button)
        actions.addWidget(self.omnivoice_load_button)
        actions.addWidget(self.omnivoice_cancel_button)
        actions.addStretch(1)

        self.omnivoice_preview_frame = QFrame()
        self.omnivoice_preview_frame.setObjectName("inlineStatusFrame")
        preview_layout = QHBoxLayout(self.omnivoice_preview_frame)
        preview_layout.setContentsMargins(12, 10, 12, 10)
        preview_layout.setSpacing(10)
        self.omnivoice_preview_status_label = QLabel()
        self.omnivoice_preview_status_label.setObjectName("helperLabel")
        self.omnivoice_preview_bar = QProgressBar()
        self.omnivoice_preview_bar.setRange(0, 0)
        self.omnivoice_preview_bar.setTextVisible(False)
        self.omnivoice_preview_bar.setFixedWidth(140)
        preview_layout.addWidget(self.omnivoice_preview_status_label, 1)
        preview_layout.addWidget(self.omnivoice_preview_bar)
        self.omnivoice_preview_frame.setVisible(False)

        helper = QLabel(
            self.tr(
                "omnivoice_help",
                "OmniVoice is a multilingual local TTS engine. LocalText2Voice "
                "uses it in voice cloning mode with a reference voice from the "
                "voice gallery.",
            )
        )
        helper.setWordWrap(True)
        helper.setObjectName("helperLabel")
        layout.addLayout(form)
        layout.addWidget(self.omnivoice_progress_bar)
        layout.addWidget(self.omnivoice_preview_frame)
        layout.addWidget(helper)
        layout.addWidget(self.omnivoice_status_label)
        layout.addWidget(self.omnivoice_path_label)
        layout.addWidget(self.omnivoice_runtime_label)
        layout.addWidget(hardware_frame)
        self._refresh_omnivoice_hardware_status()
        self._refresh_omnivoice_status()
        return panel

    def _refresh_omnivoice_hardware_status(self) -> None:
        if not hasattr(self, "omnivoice_hardware_label"):
            return
        self.omnivoice_hardware_label.setText(format_gpu_detection(detect_gpus()))

    def _detect_omnivoice_hardware(self) -> None:
        if self.omnivoice_hardware_thread is not None:
            return
        self.omnivoice_detect_gpu_button.setEnabled(False)
        self.omnivoice_hardware_label.setText(
            self.tr("detecting_gpu", "Detecting GPU and CUDA runtime...")
        )
        thread = QThread(self)
        worker = OmniVoiceHardwareWorker(
            OmniVoiceManager(),
            include_runtime=True,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_omnivoice_hardware_ready)
        worker.failed.connect(self._on_omnivoice_hardware_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_omnivoice_hardware_worker)
        self.omnivoice_hardware_thread = thread
        self.omnivoice_hardware_worker = worker
        self._refresh_omnivoice_status()
        thread.start()

    def _on_omnivoice_hardware_ready(self, message: str) -> None:
        self.omnivoice_hardware_label.setText(message)
        self.log_view.append_event(message.replace("\n", " | "))

    def _on_omnivoice_hardware_failed(self, message: str) -> None:
        self.omnivoice_hardware_label.setText(message)
        self.log_view.append_event(message)

    def _clear_omnivoice_hardware_worker(self) -> None:
        self.omnivoice_hardware_worker = None
        self.omnivoice_hardware_thread = None
        self._refresh_omnivoice_status()

    def _refresh_omnivoice_status(self) -> None:
        if not hasattr(self, "omnivoice_status_label"):
            return
        model_detected = self._manager_model_detected(self.omnivoice_manager)
        installed = self.omnivoice_manager.is_installed()
        runtime_ready = self.omnivoice_manager.has_runtime()
        operation_running = self.omnivoice_thread is not None
        status_text = self._local_engine_install_status(
            installed,
            model_detected,
            runtime_ready,
        )
        runtime_status = (
            self.tr("installed", "Installed")
            if runtime_ready
            else self.tr("not_installed", "Not installed")
        )
        self.omnivoice_status_label.setText(
            self.tr(
                "omnivoice_status",
                "OmniVoice status: {status}",
                status=status_text,
            )
        )
        self.omnivoice_path_label.setText(
            self.tr(
                "omnivoice_model_path",
                "Model cache: {path}",
                path=str(self.omnivoice_manager.cache_dir),
            )
        )
        self.omnivoice_runtime_label.setText(
            self.tr(
                "omnivoice_runtime_status",
                "Runtime: {status}",
                status=runtime_status,
            )
        )
        self.omnivoice_install_button.setText(
            self._local_engine_install_action(
                installed,
                model_detected,
                runtime_ready,
            )
        )
        self.omnivoice_install_button.setEnabled(not operation_running)
        self.omnivoice_remove_button.setEnabled(
            (runtime_ready or self.omnivoice_manager.install_dir.exists())
            and not operation_running
        )
        self.omnivoice_test_button.setEnabled(
            installed
            and self.omnivoice_preview_thread is None
            and not operation_running
        )
        self.omnivoice_detect_gpu_button.setEnabled(
            self.omnivoice_hardware_thread is None and not operation_running
        )
        self.omnivoice_cancel_button.setVisible(operation_running)
        self.omnivoice_cancel_button.setEnabled(operation_running)
        self._configure_preload_button(
            self.omnivoice_load_button,
            "omnivoice",
            installed and runtime_ready and not operation_running,
        )
        self._refresh_tts_engine_table()

    def _ensure_default_omnivoice_reference(
        self,
        *,
        allow_sync: bool = False,
    ) -> bool:
        if not hasattr(self, "omnivoice_reference_picker"):
            return False
        current_path = self.omnivoice_reference_picker.path()
        if current_path is not None and current_path.is_file():
            return True

        voice_id = DEFAULT_OMNIVOICE_REFERENCE_VOICE_ID
        voice = self.voice_gallery_manager.get_voice(voice_id)
        if voice is None and allow_sync:
            try:
                self.voice_gallery_manager.sync()
                voice = self.voice_gallery_manager.get_voice(voice_id)
            except Exception as exc:
                self.log_view.append_event(
                    "Could not sync OmniVoice default reference voice: "
                    f"{exc}"
                )
        if voice is None:
            return False

        try:
            audio_path = self.voice_gallery_manager.ensure_voice_audio(voice)
        except Exception as exc:
            self.log_view.append_event(
                f"Could not prepare OmniVoice default reference voice: {exc}"
            )
            return False
        if audio_path is None or not audio_path.is_file():
            return False

        self.omnivoice_reference_picker.set_path(audio_path)
        self.omnivoice_reference_text_edit.setPlainText(voice.ref_text)
        self._select_combo_data(self.omnivoice_mode_combo, "clone")
        self.log_view.append_event(
            "OmniVoice default reference voice ready: "
            f"{voice.name} ({audio_path})"
        )
        return True

    def _install_omnivoice(self) -> None:
        self._show_tts_engine_install_dialog("omnivoice")

    def _remove_omnivoice(self) -> None:
        if self.preloaded_tts_engine_id == "omnivoice":
            self._unload_preloaded_tts_engine()
        self._start_omnivoice_operation("remove")

    def _cancel_omnivoice_operation(self) -> None:
        if self.omnivoice_worker is None:
            return
        self.omnivoice_cancel_button.setEnabled(False)
        self.log_view.append_event(self.tr("cancelling", "Cancelling generation..."))
        self.omnivoice_worker.request_cancel()

    def _start_omnivoice_operation(self, operation: str) -> None:
        if self.omnivoice_thread is not None:
            return
        self.omnivoice_progress_bar.setVisible(True)
        self.omnivoice_progress_bar.setRange(0, 0 if operation == "install" else 100)
        self.omnivoice_progress_bar.setValue(0)
        self.log_view.append_event(
            self.tr(
                "omnivoice_installing",
                "OmniVoice operation started: {operation}",
                operation=operation,
            )
        )
        thread = QThread(self)
        worker = OmniVoiceInstallWorker(
            OmniVoiceManager(),
            operation,
            str(self.omnivoice_model_combo.currentData() or "omnivoice"),
            str(self.omnivoice_device_combo.currentData() or "auto"),
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_omnivoice_progress)
        worker.finished.connect(self._on_omnivoice_finished)
        worker.failed.connect(self._on_omnivoice_failed)
        worker.cancelled.connect(self._on_omnivoice_cancelled)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_omnivoice_worker)
        self.omnivoice_thread = thread
        self.omnivoice_worker = worker
        self._refresh_omnivoice_status()
        thread.start()

    def _on_omnivoice_progress(self, current: int, total: int, message: str) -> None:
        if is_install_detail(message):
            self._update_tts_engine_install_dialog(
                "omnivoice", current, total, message
            )
            self.log_view.append_event(install_detail_text(message))
            return
        if total:
            self.omnivoice_progress_bar.setRange(0, 100)
            percentage = int((current / total) * 100)
            self.omnivoice_progress_bar.setValue(max(0, min(100, percentage)))
        self.omnivoice_status_label.setText(message)
        self._update_tts_engine_install_dialog(
            "omnivoice", current, total, message
        )
        self.log_view.append_event(message)

    def _on_omnivoice_finished(self, path: str) -> None:
        self.omnivoice_manager = OmniVoiceManager()
        self._select_tts_engine("omnivoice")
        self.omnivoice_progress_bar.setRange(0, 100)
        self.omnivoice_progress_bar.setValue(100)
        self._finish_tts_engine_install_dialog(
            "omnivoice",
            True,
            self.tr(
                "engine_install_complete",
                "{engine} installation completed.",
                engine=self._tts_engine_label("omnivoice"),
            ),
        )
        self.log_view.append_event(
            self.tr("omnivoice_ready", "OmniVoice ready: {path}", path=path)
        )
        if self._ensure_default_omnivoice_reference(allow_sync=True):
            self._save_settings()
        self._continue_pending_installer_setup()

    def _on_omnivoice_failed(self, message: str) -> None:
        self.omnivoice_progress_bar.setVisible(False)
        self._finish_tts_engine_install_dialog("omnivoice", False, message)
        self._hide_voice_preview_status()
        if (
            hasattr(self, "omnivoice_preview_frame")
            and self.omnivoice_preview_thread is not None
        ):
            self._hide_omnivoice_preview_status()
        self.log_view.append_event(message)
        self._abort_pending_installer_setup(message)
        self._show_error(self.tr("generation_failed", "Generation failed"), message)

    def _on_omnivoice_cancelled(self) -> None:
        self.omnivoice_progress_bar.setVisible(False)
        self._finish_tts_engine_install_dialog(
            "omnivoice",
            False,
            self.tr("engine_install_cancelled", "Installation cancelled."),
        )
        self.log_view.append_event(
            self.tr("omnivoice_cancelled", "OmniVoice operation cancelled.")
        )
        self._abort_pending_installer_setup("OmniVoice operation cancelled.")

    def _clear_omnivoice_worker(self) -> None:
        self.omnivoice_worker = None
        self.omnivoice_thread = None
        self.omnivoice_progress_bar.setVisible(False)
        self.omnivoice_manager = OmniVoiceManager()
        self._refresh_omnivoice_status()

    def _test_omnivoice_voice(self) -> None:
        if self.omnivoice_preview_thread is not None:
            return
        voice_config = self._omnivoice_voice_config_for_ui()
        if voice_config is None:
            return
        thread = QThread(self)
        worker = OmniVoicePreviewWorker(
            OmniVoiceManager(),
            voice_config,
            "The moon looks beautiful tonight.",
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_omnivoice_preview_ready)
        worker.failed.connect(self._on_omnivoice_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_omnivoice_preview_worker)
        self.omnivoice_preview_thread = thread
        self.omnivoice_preview_worker = worker
        self.loaded_tts_engine_id = "omnivoice"
        self._update_header_engine_label()
        self._refresh_omnivoice_status()
        self._show_omnivoice_preview_status(
            self.tr("omnivoice_preview_generating", "Generating OmniVoice preview..."),
            busy=True,
        )
        self.log_view.append_event(
            self.tr("omnivoice_preview_generating", "Generating OmniVoice preview...")
        )
        thread.start()

    def _on_omnivoice_preview_ready(self, path: str) -> None:
        self._show_voice_preview_status(
            self.tr("voice_preview_playing", "Playing voice preview."),
            busy=False,
        )
        self._show_omnivoice_preview_status(
            self.tr("omnivoice_preview_ready", "Playing OmniVoice preview."),
            busy=False,
        )
        self.omnivoice_sample_player.setSource(QUrl.fromLocalFile(path))
        self.omnivoice_sample_player.play()
        self.log_view.append_event(
            self.tr("omnivoice_preview_ready", "Playing OmniVoice preview.")
        )

    def _show_omnivoice_preview_status(self, message: str, busy: bool) -> None:
        if not hasattr(self, "omnivoice_preview_frame"):
            return
        self.omnivoice_preview_status_label.setText(message)
        self.omnivoice_preview_bar.setRange(0, 0 if busy else 100)
        if not busy:
            self.omnivoice_preview_bar.setValue(100)
        self.omnivoice_preview_frame.setVisible(True)

    def _hide_omnivoice_preview_status(self) -> None:
        if not hasattr(self, "omnivoice_preview_frame"):
            return
        self.omnivoice_preview_frame.setVisible(False)

    def _on_omnivoice_playback_state_changed(
        self,
        state: QMediaPlayer.PlaybackState,
    ) -> None:
        if not hasattr(self, "omnivoice_preview_frame"):
            return
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self._show_omnivoice_preview_status(
                self.tr("omnivoice_preview_ready", "Playing OmniVoice preview."),
                busy=False,
            )
        elif (
            state == QMediaPlayer.PlaybackState.StoppedState
            and self.omnivoice_preview_thread is None
        ):
            QTimer.singleShot(800, self._hide_omnivoice_preview_status)

    def _clear_omnivoice_preview_worker(self) -> None:
        self.omnivoice_preview_worker = None
        self.omnivoice_preview_thread = None
        self.loaded_tts_engine_id = self.preloaded_tts_engine_id
        self._update_header_engine_label()
        if (
            hasattr(self, "omnivoice_preview_frame")
            and self.omnivoice_sample_player.playbackState()
            == QMediaPlayer.PlaybackState.StoppedState
        ):
            QTimer.singleShot(800, self._hide_omnivoice_preview_status)
        self._refresh_omnivoice_status()

    def _omnivoice_voice_config_for_ui(self) -> dict[str, object] | None:
        if not self.omnivoice_manager.is_installed():
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                self.tr(
                    "omnivoice_runtime_missing",
                    "OmniVoice is not installed yet. Open Settings > TTS Engines "
                    "and click Install.",
                ),
            )
            return None
        self._ensure_default_omnivoice_reference(allow_sync=True)
        mode = "clone"
        reference_path = self.omnivoice_reference_picker.path()
        if reference_path is None or not reference_path.is_file():
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                self.tr(
                    "omnivoice_reference_required",
                    "OmniVoice voice cloning requires a reference audio file.",
                ),
            )
            return None
        model = str(self.omnivoice_model_combo.currentData() or "omnivoice")
        return {
            "engine": "omnivoice",
            "speed": self.speed_spin.value(),
            "model": model,
            "model_repo": self.omnivoice_manager.model_repo(model),
            "mode": mode,
            "language": self._omnivoice_language_value(),
            "device": self.omnivoice_device_combo.currentData() or "auto",
            "dtype": self.omnivoice_dtype_combo.currentData() or "auto",
            "instruct": "",
            "reference_audio_path": str(reference_path or ""),
            "reference_text": self.omnivoice_reference_text_edit.toPlainText().strip(),
            "num_step": self.omnivoice_num_step_spin.value(),
            "engine_speed": self.omnivoice_engine_speed_spin.value(),
            "duration": self.omnivoice_duration_spin.value(),
            "cache_dir": str(self.omnivoice_manager.cache_dir),
        }

    def _build_f5_russian_engine_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setSpacing(10)

        license_notice = QLabel(
            self.tr(
                "f5_russian_noncommercial_notice",
                "Non-commercial engine: F5-TTS Russian is licensed under "
                '<a href="https://creativecommons.org/licenses/by-nc/4.0/">'
                "CC BY-NC 4.0</a>. Voice cloning and generated audio must not "
                "be used commercially. Model by Misha24-10; based on F5-TTS.",
            )
        )
        license_notice.setObjectName("warningLabel")
        license_notice.setWordWrap(True)
        license_notice.setOpenExternalLinks(True)
        layout.addWidget(license_notice)

        form = QFormLayout()
        form.setSpacing(10)
        self.f5_russian_model_combo = QComboBox()
        for model in self.f5_russian_manager.list_models():
            self.f5_russian_model_combo.addItem(model.display_name, model.model_id)
        self.f5_russian_device_combo = QComboBox()
        self.f5_russian_device_combo.addItem(
            self.tr("automatic_recommended", "Auto (recommended)"), "auto"
        )
        self.f5_russian_device_combo.addItem("CUDA / NVIDIA GPU", "cuda")
        self.f5_russian_device_combo.addItem(
            self.tr("cpu_only", "CPU only"), "cpu"
        )
        self.f5_russian_reference_picker = FilePicker(
            self.tr("browse", "Browse"),
            "Audio files (*.wav *.mp3 *.flac *.m4a);;All files (*.*)",
        )
        self.f5_russian_reference_text_edit = QTextEdit()
        self.f5_russian_reference_text_edit.setMaximumHeight(82)
        self.f5_russian_reference_text_edit.setPlaceholderText(
            self.tr(
                "f5_russian_reference_text_placeholder",
                "Required: exact Russian transcript of the reference audio.",
            )
        )
        self.f5_russian_stress_checkbox = QCheckBox(
            self.tr(
                "f5_russian_use_silero_stress",
                "Automatic Russian stress marks (Silero Stress)",
            )
        )
        self.f5_russian_stress_checkbox.setChecked(True)
        self.f5_russian_stress_checkbox.setToolTip(
            self.tr(
                "f5_russian_silero_scope_tooltip",
                "Silero Stress belongs only to the optional F5-TTS Russian runtime "
                "and is loaded only when this option is enabled.",
            )
        )
        self.f5_russian_nfe_spin = QSpinBox()
        self.f5_russian_nfe_spin.setRange(8, 64)
        self.f5_russian_nfe_spin.setSingleStep(4)
        self.f5_russian_nfe_spin.setValue(32)
        self.f5_russian_speed_spin = QDoubleSpinBox()
        self.f5_russian_speed_spin.setRange(0.5, 2.0)
        self.f5_russian_speed_spin.setSingleStep(0.05)
        self.f5_russian_speed_spin.setDecimals(2)
        self.f5_russian_speed_spin.setValue(1.0)
        self.f5_russian_remove_silence_checkbox = QCheckBox(
            self.tr(
                "f5_russian_remove_silence",
                "Remove long silences (official F5-TTS trimming)",
            )
        )
        self.f5_russian_remove_silence_checkbox.setChecked(True)
        self.f5_russian_remove_silence_checkbox.setToolTip(
            self.tr(
                "f5_russian_remove_silence_tooltip",
                "Shortens detected long silences, including internal pauses, while "
                "keeping about 500 ms at each side.",
            )
        )
        form.addRow(
            self.tr("f5_russian_model", "Russian model"),
            self.f5_russian_model_combo,
        )
        form.addRow(
            self.tr("compute_device", "Compute device"),
            self.f5_russian_device_combo,
        )
        form.addRow(
            self.tr("reference_audio", "Reference audio"),
            self.f5_russian_reference_picker,
        )
        form.addRow(
            self.tr("reference_transcript", "Reference transcript"),
            self.f5_russian_reference_text_edit,
        )
        form.addRow("", self.f5_russian_stress_checkbox)
        form.addRow(
            self.tr("f5_russian_inference_steps", "Inference steps"),
            self.f5_russian_nfe_spin,
        )
        form.addRow(
            self.tr("engine_speed", "Engine speed"),
            self.f5_russian_speed_spin,
        )
        form.addRow("", self.f5_russian_remove_silence_checkbox)
        layout.addLayout(form)

        actions = QHBoxLayout()
        self.f5_russian_install_button = QPushButton(self.tr("install", "Install"))
        self.f5_russian_install_button.setIcon(ui_icon("apply"))
        self.f5_russian_install_button.clicked.connect(self._install_f5_russian)
        self.f5_russian_remove_button = QPushButton(self.tr("uninstall", "Uninstall"))
        self.f5_russian_remove_button.setIcon(ui_icon("delete"))
        self.f5_russian_remove_button.clicked.connect(self._remove_f5_russian)
        self.f5_russian_test_button = QPushButton(self.tr("test_voice", "Test voice"))
        self.f5_russian_test_button.setIcon(ui_icon("play"))
        self.f5_russian_test_button.clicked.connect(self._test_f5_russian_voice)
        self.f5_russian_load_button = QPushButton()
        self.f5_russian_load_button.clicked.connect(
            lambda _checked=False: self._toggle_preloaded_tts_engine("f5_russian")
        )
        self.f5_russian_cancel_button = QPushButton(self.tr("cancel", "Cancel"))
        self.f5_russian_cancel_button.clicked.connect(
            self._cancel_f5_russian_operation
        )
        actions.addWidget(self.f5_russian_install_button)
        actions.addWidget(self.f5_russian_remove_button)
        actions.addWidget(self.f5_russian_test_button)
        actions.addWidget(self.f5_russian_load_button)
        actions.addWidget(self.f5_russian_cancel_button)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.f5_russian_progress_bar = QProgressBar()
        self.f5_russian_progress_bar.setRange(0, 100)
        self.f5_russian_progress_bar.setVisible(False)
        layout.addWidget(self.f5_russian_progress_bar)
        self.f5_russian_status_label = QLabel()
        self.f5_russian_status_label.setObjectName("helperLabel")
        self.f5_russian_status_label.setWordWrap(True)
        self.f5_russian_path_label = QLabel()
        self.f5_russian_path_label.setObjectName("helperLabel")
        self.f5_russian_path_label.setWordWrap(True)
        layout.addWidget(self.f5_russian_status_label)
        layout.addWidget(self.f5_russian_path_label)
        helper = QLabel(
            self.tr(
                "f5_russian_help",
                "Use a clean Russian reference recording of about 3–12 seconds. "
                "Its exact transcript is mandatory. You can preserve a manual "
                "stress by writing + immediately before the stressed vowel.",
            )
        )
        helper.setObjectName("helperLabel")
        helper.setWordWrap(True)
        layout.addWidget(helper)
        self._refresh_f5_russian_status()
        return panel

    def _refresh_f5_russian_status(self) -> None:
        if not hasattr(self, "f5_russian_status_label"):
            return
        model_detected = self._manager_model_detected(self.f5_russian_manager)
        runtime_ready = self.f5_russian_manager.has_runtime()
        installed = self.f5_russian_manager.is_installed()
        running = self.f5_russian_thread is not None
        status = self._local_engine_install_status(
            installed, model_detected, runtime_ready
        )
        self.f5_russian_status_label.setText(
            self.tr(
                "f5_russian_status",
                "F5-TTS Russian: {status}. Silero Stress is contained only in "
                "this optional runtime.",
                status=status,
            )
        )
        self.f5_russian_path_label.setText(
            self.tr(
                "f5_russian_model_path",
                "Model cache: {path}",
                path=str(self.f5_russian_manager.cache_dir),
            )
        )
        self.f5_russian_install_button.setText(
            self._local_engine_install_action(
                installed, model_detected, runtime_ready
            )
        )
        self.f5_russian_install_button.setEnabled(not running)
        self.f5_russian_remove_button.setEnabled(
            (runtime_ready or self.f5_russian_manager.install_dir.exists())
            and not running
        )
        self.f5_russian_test_button.setEnabled(
            installed and self.f5_russian_preview_thread is None and not running
        )
        self.f5_russian_cancel_button.setVisible(running)
        self._configure_preload_button(
            self.f5_russian_load_button,
            "f5_russian",
            installed and not running,
        )
        self._refresh_tts_engine_table()

    def _ensure_default_f5_russian_reference(
        self,
        *,
        allow_sync: bool = False,
    ) -> bool:
        if not hasattr(self, "f5_russian_reference_picker"):
            return False
        current_path = self.f5_russian_reference_picker.path()
        current_text = self.f5_russian_reference_text_edit.toPlainText().strip()
        if current_path is not None and current_path.is_file() and current_text:
            return True
        if current_path is not None or current_text:
            # A partial manual configuration still represents user intent. Do not
            # replace it silently with the bundled gallery default.
            return False

        voice_id = VoiceGalleryManager.F5_RUSSIAN_REFERENCE_VOICE_IDS[0]
        voice = self.voice_gallery_manager.get_voice(voice_id)
        if voice is None and allow_sync:
            try:
                self.voice_gallery_manager.sync()
                voice = self.voice_gallery_manager.get_voice(voice_id)
            except Exception as exc:
                self.log_view.append_event(
                    "Could not sync the F5-TTS Russian default reference voice: "
                    f"{exc}"
                )
        if voice is None or not voice.ref_text.strip():
            return False

        try:
            audio_path = self.voice_gallery_manager.ensure_voice_audio(voice)
        except Exception as exc:
            self.log_view.append_event(
                "Could not prepare the F5-TTS Russian default reference voice: "
                f"{exc}"
            )
            return False
        if audio_path is None or not audio_path.is_file():
            return False

        self.f5_russian_reference_picker.set_path(audio_path)
        self.f5_russian_reference_text_edit.setPlainText(voice.ref_text)
        self.log_view.append_event(
            "F5-TTS Russian default reference voice ready: "
            f"{voice.name} ({audio_path})"
        )
        return True

    def _install_f5_russian(self) -> None:
        self._show_tts_engine_install_dialog("f5_russian")

    def _remove_f5_russian(self) -> None:
        if self.preloaded_tts_engine_id == "f5_russian":
            self._unload_preloaded_tts_engine()
        self._start_f5_russian_operation("remove")

    def _cancel_f5_russian_operation(self) -> None:
        if self.f5_russian_worker is not None:
            self.f5_russian_cancel_button.setEnabled(False)
            self.f5_russian_worker.request_cancel()

    def _start_f5_russian_operation(self, operation: str) -> None:
        if self.f5_russian_thread is not None:
            return
        self.f5_russian_progress_bar.setVisible(True)
        self.f5_russian_progress_bar.setRange(0, 0 if operation == "install" else 100)
        thread = QThread(self)
        worker = F5RussianInstallWorker(
            F5RussianManager(),
            operation,
            str(self.f5_russian_model_combo.currentData() or "f5tts_v1_base_v2"),
            str(self.f5_russian_device_combo.currentData() or "auto"),
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_f5_russian_progress)
        worker.finished.connect(self._on_f5_russian_finished)
        worker.failed.connect(self._on_f5_russian_failed)
        worker.cancelled.connect(self._on_f5_russian_cancelled)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_f5_russian_worker)
        self.f5_russian_thread = thread
        self.f5_russian_worker = worker
        self._refresh_f5_russian_status()
        thread.start()

    def _on_f5_russian_progress(self, current: int, total: int, message: str) -> None:
        if is_install_detail(message):
            self._update_tts_engine_install_dialog("f5_russian", current, total, message)
            self.log_view.append_event(install_detail_text(message))
            return
        if total:
            self.f5_russian_progress_bar.setRange(0, 100)
            self.f5_russian_progress_bar.setValue(
                max(0, min(100, int((current / total) * 100)))
            )
        self.f5_russian_status_label.setText(message)
        self._update_tts_engine_install_dialog("f5_russian", current, total, message)
        self.log_view.append_event(message)

    def _on_f5_russian_finished(self, path: str) -> None:
        self.f5_russian_manager = F5RussianManager()
        self._select_tts_engine("f5_russian")
        self.f5_russian_progress_bar.setRange(0, 100)
        self.f5_russian_progress_bar.setValue(100)
        self._finish_tts_engine_install_dialog(
            "f5_russian", True,
            self.tr("engine_install_complete", "{engine} installation completed.", engine="F5-TTS Russian"),
        )
        self.log_view.append_event(f"F5-TTS Russian ready: {path}")
        if self._ensure_default_f5_russian_reference(allow_sync=True):
            self._save_settings()
        self._continue_pending_installer_setup()

    def _on_f5_russian_failed(self, message: str) -> None:
        self.f5_russian_progress_bar.setVisible(False)
        self._finish_tts_engine_install_dialog("f5_russian", False, message)
        self.log_view.append_event(message)
        self._abort_pending_installer_setup(message)
        self._show_error(self.tr("generation_failed", "Generation failed"), message)

    def _on_f5_russian_cancelled(self) -> None:
        message = self.tr("engine_install_cancelled", "Installation cancelled.")
        self._finish_tts_engine_install_dialog("f5_russian", False, message)
        self.log_view.append_event(message)
        self._abort_pending_installer_setup(message)

    def _clear_f5_russian_worker(self) -> None:
        self.f5_russian_worker = None
        self.f5_russian_thread = None
        self.f5_russian_progress_bar.setVisible(False)
        self.f5_russian_manager = F5RussianManager()
        self._refresh_f5_russian_status()

    def _test_f5_russian_voice(self) -> None:
        if self.f5_russian_preview_thread is not None:
            return
        voice_config = self._f5_russian_voice_config_for_ui()
        if voice_config is None:
            return
        thread = QThread(self)
        worker = F5RussianPreviewWorker(
            F5RussianManager(),
            voice_config,
            "Сегодня прекрасный день для создания русской аудиокниги.",
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_f5_russian_preview_ready)
        worker.failed.connect(self._on_f5_russian_preview_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_f5_russian_preview_worker)
        self.f5_russian_preview_thread = thread
        self.f5_russian_preview_worker = worker
        self.f5_russian_status_label.setText(
            self.tr("f5_russian_preview_generating", "Generating Russian preview...")
        )
        thread.start()

    def _on_f5_russian_preview_ready(self, path: str) -> None:
        self.f5_russian_sample_player.setSource(QUrl.fromLocalFile(path))
        self.f5_russian_sample_player.play()
        self.log_view.append_event(
            self.tr("f5_russian_preview_ready", "Playing F5-TTS Russian preview.")
        )

    def _on_f5_russian_preview_failed(self, message: str) -> None:
        self.log_view.append_event(message)
        self._show_error(self.tr("generation_failed", "Generation failed"), message)

    def _clear_f5_russian_preview_worker(self) -> None:
        self.f5_russian_preview_worker = None
        self.f5_russian_preview_thread = None
        self._refresh_f5_russian_status()

    def _f5_russian_voice_config_for_ui(self) -> dict[str, object] | None:
        if not self.f5_russian_manager.is_installed():
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                self.tr(
                    "f5_russian_runtime_missing",
                    "F5-TTS Russian is not installed. Open Settings > TTS "
                    "Engines and click Install.",
                ),
            )
            return None
        self._ensure_default_f5_russian_reference(allow_sync=True)
        reference_path = self.f5_russian_reference_picker.path()
        reference_text = self.f5_russian_reference_text_edit.toPlainText().strip()
        if reference_path is None or not reference_path.is_file() or not reference_text:
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                self.tr(
                    "f5_russian_reference_required",
                    "F5-TTS Russian requires a reference audio file and its exact transcript.",
                ),
            )
            return None
        return {
            "engine": "f5_russian",
            "speed": self.speed_spin.value(),
            "model": self.f5_russian_model_combo.currentData() or "f5tts_v1_base_v2",
            "device": self.f5_russian_device_combo.currentData() or "auto",
            "language": "ru",
            "reference_audio_path": str(reference_path),
            "reference_text": reference_text,
            "use_stress": self.f5_russian_stress_checkbox.isChecked(),
            "nfe_step": self.f5_russian_nfe_spin.value(),
            "engine_speed": self.f5_russian_speed_spin.value(),
            "remove_silence": self.f5_russian_remove_silence_checkbox.isChecked(),
            "license": "CC BY-NC 4.0",
            "commercial_use": False,
        }

    def _build_openai_engine_panel(self) -> QWidget:
        panel = QWidget()
        form = QFormLayout(panel)
        form.setSpacing(10)
        self.openai_api_key_edit = self._password_edit()
        self.openai_model_combo = QComboBox()
        for model in ("gpt-4o-mini-tts", "tts-1", "tts-1-hd"):
            self.openai_model_combo.addItem(model, model)
        self.openai_voice_combo = QComboBox()
        for voice in (
            "marin",
            "cedar",
            "alloy",
            "ash",
            "ballad",
            "coral",
            "echo",
            "fable",
            "nova",
            "onyx",
            "sage",
            "shimmer",
            "verse",
        ):
            self.openai_voice_combo.addItem(voice, voice)
        self.openai_instructions_edit = QLineEdit()
        self.openai_instructions_edit.setPlaceholderText(
            self.tr(
                "openai_instructions_placeholder",
                "Optional: calm narrator, energetic course teacher...",
            )
        )

        form.addRow(self.tr("api_key", "API key"), self.openai_api_key_edit)
        form.addRow(self.tr("openai_model", "Model"), self.openai_model_combo)
        form.addRow(self.tr("openai_voice", "Voice"), self.openai_voice_combo)
        form.addRow(
            self.tr("openai_instructions", "Style instructions"),
            self.openai_instructions_edit,
        )
        return panel

    def _build_elevenlabs_engine_panel(self) -> QWidget:
        panel = QWidget()
        form = QFormLayout(panel)
        form.setSpacing(10)
        self.elevenlabs_api_key_edit = self._password_edit()
        self.elevenlabs_voice_id_edit = QLineEdit()
        self.elevenlabs_voice_id_edit.setPlaceholderText(
            self.tr(
                "elevenlabs_voice_id_placeholder",
                "Paste a voice_id from your ElevenLabs account",
            )
        )
        self.elevenlabs_model_combo = QComboBox()
        for model in (
            "eleven_flash_v2_5",
            "eleven_multilingual_v2",
            "eleven_v3",
        ):
            self.elevenlabs_model_combo.addItem(model, model)
        self.elevenlabs_output_combo = QComboBox()
        self.elevenlabs_output_combo.addItem(
            self.tr("elevenlabs_pcm_24000", "PCM 24 kHz (recommended)"),
            "pcm_24000",
        )
        self.elevenlabs_output_combo.addItem(
            self.tr("elevenlabs_pcm_44100", "PCM 44.1 kHz"),
            "pcm_44100",
        )
        self.elevenlabs_output_combo.addItem(
            self.tr("elevenlabs_wav_44100", "WAV 44.1 kHz (Pro tier)"),
            "wav_44100",
        )
        self.elevenlabs_stability_spin = self._ratio_spin(0.5)
        self.elevenlabs_similarity_spin = self._ratio_spin(0.75)
        self.elevenlabs_style_spin = self._ratio_spin(0.0)
        self.elevenlabs_speaker_boost_checkbox = QCheckBox(
            self.tr("speaker_boost", "Speaker boost")
        )

        form.addRow(self.tr("api_key", "API key"), self.elevenlabs_api_key_edit)
        form.addRow(
            self.tr("elevenlabs_voice_id", "Voice ID"),
            self.elevenlabs_voice_id_edit,
        )
        form.addRow(
            self.tr("elevenlabs_model", "Model"),
            self.elevenlabs_model_combo,
        )
        form.addRow(
            self.tr("elevenlabs_output_format", "Output format"),
            self.elevenlabs_output_combo,
        )
        form.addRow(
            self.tr("stability", "Stability"),
            self.elevenlabs_stability_spin,
        )
        form.addRow(
            self.tr("similarity", "Similarity"),
            self.elevenlabs_similarity_spin,
        )
        form.addRow(
            self.tr("style_exaggeration", "Style exaggeration"),
            self.elevenlabs_style_spin,
        )
        form.addRow("", self.elevenlabs_speaker_boost_checkbox)
        return panel

    def _build_gemini_engine_panel(self) -> QWidget:
        panel = QWidget()
        form = QFormLayout(panel)
        form.setSpacing(10)
        self.gemini_api_key_edit = self._password_edit()
        self.gemini_model_combo = QComboBox()
        for model in (
            "gemini-3.1-flash-tts-preview",
            "gemini-2.5-flash-tts",
            "gemini-2.5-flash-lite-preview-tts",
            "gemini-2.5-pro-tts",
        ):
            self.gemini_model_combo.addItem(model, model)
        self.gemini_voice_combo = QComboBox()
        for voice in (
            "Kore",
            "Puck",
            "Charon",
            "Zephyr",
            "Fenrir",
            "Leda",
            "Orus",
            "Aoede",
            "Callirrhoe",
            "Autonoe",
            "Enceladus",
            "Iapetus",
            "Umbriel",
            "Algieba",
            "Despina",
            "Erinome",
            "Algenib",
            "Rasalgethi",
            "Laomedeia",
            "Achernar",
            "Alnilam",
            "Schedar",
            "Gacrux",
            "Pulcherrima",
            "Achird",
            "Zubenelgenubi",
            "Vindemiatrix",
            "Sadachbia",
            "Sadaltager",
            "Sulafat",
        ):
            self.gemini_voice_combo.addItem(voice, voice)
        self.gemini_prompt_edit = QLineEdit()
        self.gemini_prompt_edit.setPlaceholderText(
            self.tr(
                "gemini_prompt_placeholder",
                "Optional: Say this as a warm podcast narrator.",
            )
        )

        form.addRow(self.tr("api_key", "API key"), self.gemini_api_key_edit)
        form.addRow(self.tr("gemini_model", "Gemini model"), self.gemini_model_combo)
        form.addRow(self.tr("gemini_voice", "Voice"), self.gemini_voice_combo)
        form.addRow(
            self.tr("gemini_prompt", "Style prompt"),
            self.gemini_prompt_edit,
        )
        helper = QLabel(
            self.tr(
                "gemini_help",
                "Remote Gemini TTS via Google AI Studio API key. Output is "
                "wrapped as WAV so it can use the same MP3 pipeline.",
            )
        )
        helper.setWordWrap(True)
        helper.setObjectName("helperLabel")
        form.addRow("", helper)
        return panel

    def _build_azure_engine_panel(self) -> QWidget:
        panel = QWidget()
        form = QFormLayout(panel)
        form.setSpacing(10)
        self.azure_api_key_edit = self._password_edit()
        self.azure_region_edit = QLineEdit()
        self.azure_region_edit.setPlaceholderText(
            self.tr("azure_region_placeholder", "Example: westeurope")
        )
        self.azure_voice_edit = QLineEdit()
        self.azure_voice_edit.setPlaceholderText("en-US-JennyNeural")
        self.azure_output_combo = QComboBox()
        self.azure_output_combo.addItem(
            "RIFF 24 kHz mono PCM",
            "riff-24khz-16bit-mono-pcm",
        )
        self.azure_output_combo.addItem(
            "RIFF 48 kHz mono PCM",
            "riff-48khz-16bit-mono-pcm",
        )
        self.azure_style_edit = QLineEdit()
        self.azure_style_edit.setPlaceholderText(
            self.tr("azure_style_placeholder", "Optional: cheerful, sad, calm...")
        )
        form.addRow(self.tr("api_key", "API key"), self.azure_api_key_edit)
        form.addRow(self.tr("azure_region", "Region"), self.azure_region_edit)
        form.addRow(self.tr("azure_voice", "Voice name"), self.azure_voice_edit)
        form.addRow(
            self.tr("azure_output_format", "Output format"),
            self.azure_output_combo,
        )
        form.addRow(self.tr("azure_style", "Style"), self.azure_style_edit)
        return panel

    def _build_custom_engine_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setSpacing(8)

        self.custom_engine_status_label = QLabel()
        self.custom_engine_status_label.setObjectName("helperLabel")
        self.custom_engine_status_label.setWordWrap(True)
        self.custom_engine_endpoint_label = QLabel()
        self.custom_engine_endpoint_label.setObjectName("helperLabel")
        self.custom_engine_endpoint_label.setWordWrap(True)
        layout.addWidget(self.custom_engine_status_label)
        layout.addWidget(self.custom_engine_endpoint_label)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.custom_engine_configure_button = QPushButton(
            self.tr("configure", "Configure")
        )
        self.custom_engine_configure_button.setIcon(ui_icon("settings"))
        self.custom_engine_configure_button.clicked.connect(
            self._edit_selected_custom_tts_engine
        )
        self.custom_engine_delete_button = QPushButton(self.tr("remove", "Remove"))
        self.custom_engine_delete_button.setIcon(ui_icon("delete"))
        self.custom_engine_delete_button.clicked.connect(
            self._delete_selected_custom_tts_engine
        )
        actions.addWidget(self.custom_engine_configure_button)
        actions.addWidget(self.custom_engine_delete_button)
        actions.addStretch(1)
        layout.addLayout(actions)

        helper = QLabel(
            self.tr(
                "custom_engine_help",
                "Custom engines call an HTTP endpoint that returns WAV/PCM audio "
                "or JSON containing audio. Use placeholders like {{text}}, "
                "{{voice}}, {{language}}, {{speed}}, {{api_key}}, and {{output_path}}.",
            )
        )
        helper.setObjectName("helperLabel")
        helper.setWordWrap(True)
        layout.addWidget(helper)
        self._refresh_custom_engine_panel()
        return panel

    def _add_custom_tts_engine(self) -> None:
        self._open_custom_tts_engine_dialog(None)

    def _edit_selected_custom_tts_engine(self) -> None:
        engine = self._custom_engine_by_key(
            str(self.tts_engine_combo.currentData() or "")
        )
        if engine is not None:
            self._open_custom_tts_engine_dialog(engine)

    def _delete_selected_custom_tts_engine(self) -> None:
        engine_key = str(self.tts_engine_combo.currentData() or "")
        engine = self._custom_engine_by_key(engine_key)
        if engine is None:
            return
        choice = QMessageBox.question(
            self,
            self.tr("remove", "Remove"),
            self.tr(
                "custom_engine_delete_confirm",
                "Remove custom engine '{name}'?",
                name=str(engine.get("name", "")),
            ),
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        engine_id = str(engine.get("id", ""))
        self.settings["custom_tts_engines"] = [
            item
            for item in self._custom_tts_engines()
            if str(item.get("id", "")) != engine_id
        ]
        if str(self.settings.get("tts_engine", "")) == engine_key:
            self.settings["tts_engine"] = "piper"
        self._populate_tts_engine_combo("piper")
        self._select_tts_engine("piper")
        self._save_settings()
        self.log_view.append_event(
            self.tr(
                "custom_engine_deleted",
                "Custom TTS engine removed: {name}",
                name=str(engine.get("name", "")),
            )
        )

    def _open_custom_tts_engine_dialog(
        self,
        engine: dict[str, object] | None,
    ) -> None:
        data = self._custom_tts_engine_defaults()
        editing_id = ""
        if engine is not None:
            data.update(engine)
            editing_id = str(engine.get("id", ""))

        dialog = QDialog(self)
        dialog.setWindowTitle(
            self.tr("custom_engine_dialog_title", "Custom TTS Engine")
        )
        dialog.setMinimumWidth(720)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        form.setSpacing(8)

        name_edit = QLineEdit(str(data.get("name", "")))
        name_edit.setPlaceholderText("AllTalk local, My Studio TTS...")
        location_combo = QComboBox()
        location_combo.addItem(
            self.tr("custom_engine_local_http", "Local HTTP endpoint"),
            "local_http",
        )
        location_combo.addItem(
            self.tr("custom_engine_remote_http", "Remote HTTP API"),
            "remote_http",
        )
        self._select_combo_data(location_combo, data.get("location", "local_http"))

        url_edit = QLineEdit(str(data.get("url", "")))
        url_edit.setPlaceholderText("http://127.0.0.1:7851/api/tts-generate")
        method_combo = QComboBox()
        for method in ("POST", "GET"):
            method_combo.addItem(method, method)
        self._select_combo_data(method_combo, data.get("method", "POST"))

        voice_edit = QLineEdit(str(data.get("voice", "")))
        language_edit = QLineEdit(str(data.get("language", "")))
        api_key_edit = self._password_edit()
        api_key_edit.setText(str(data.get("api_key", "")))
        auth_header_edit = QLineEdit(str(data.get("auth_header", "")))
        auth_header_edit.setPlaceholderText("Authorization: Bearer {{api_key}}")

        headers_edit = QTextEdit()
        headers_edit.setPlainText(str(data.get("headers_json", "")))
        headers_edit.setFixedHeight(72)
        body_edit = QTextEdit()
        body_edit.setPlainText(str(data.get("body_template", "")))
        body_edit.setFixedHeight(128)

        response_combo = QComboBox()
        for label, value in (
            (
                self.tr("custom_engine_response_wav", "HTTP response is WAV audio"),
                "audio_wav",
            ),
            (
                self.tr(
                    "custom_engine_response_pcm",
                    "HTTP response is raw PCM 16-bit mono",
                ),
                "audio_pcm",
            ),
            (
                self.tr(
                    "custom_engine_response_json_base64",
                    "JSON field contains base64 audio",
                ),
                "json_base64",
            ),
            (
                self.tr(
                    "custom_engine_response_json_url",
                    "JSON field contains audio URL",
                ),
                "json_url",
            ),
            (
                self.tr(
                    "custom_engine_response_json_path",
                    "JSON field contains local audio file path",
                ),
                "json_path",
            ),
        ):
            response_combo.addItem(label, value)
        self._select_combo_data(
            response_combo,
            data.get("response_mode", "audio_wav"),
        )

        json_path_edit = QLineEdit(str(data.get("json_audio_path", "")))
        json_path_edit.setPlaceholderText("audio.data / output.url / file_path")
        sample_rate_spin = QSpinBox()
        sample_rate_spin.setRange(8000, 192000)
        sample_rate_spin.setValue(int(data.get("sample_rate", 24000) or 24000))
        timeout_spin = QSpinBox()
        timeout_spin.setRange(10, 1800)
        timeout_spin.setSuffix(" s")
        timeout_spin.setValue(int(data.get("timeout_seconds", 120) or 120))

        form.addRow(self.tr("custom_engine_name", "Name"), name_edit)
        form.addRow(self.tr("custom_engine_location", "Location"), location_combo)
        form.addRow(self.tr("custom_engine_url", "Endpoint URL"), url_edit)
        form.addRow(self.tr("custom_engine_method", "HTTP method"), method_combo)
        form.addRow(self.tr("custom_engine_default_voice", "Default voice"), voice_edit)
        form.addRow(
            self.tr("custom_engine_default_language", "Default language"),
            language_edit,
        )
        form.addRow(self.tr("api_key", "API key"), api_key_edit)
        form.addRow(
            self.tr("custom_engine_auth_header", "Auth header template"),
            auth_header_edit,
        )
        form.addRow(
            self.tr("custom_engine_headers_json", "Headers JSON"),
            headers_edit,
        )
        form.addRow(
            self.tr("custom_engine_body_template", "Body template"),
            body_edit,
        )
        form.addRow(
            self.tr("custom_engine_response_mode", "Response mode"),
            response_combo,
        )
        form.addRow(
            self.tr("custom_engine_json_field", "JSON audio field"),
            json_path_edit,
        )
        form.addRow(
            self.tr("custom_engine_sample_rate", "PCM sample rate"),
            sample_rate_spin,
        )
        form.addRow(self.tr("custom_engine_timeout", "Timeout"), timeout_spin)
        layout.addLayout(form)

        help_label = QLabel(
            self.tr(
                "custom_engine_template_help",
                "Templates can use {{text}}, {{voice}}, {{language}}, {{speed}}, "
                "{{model}}, {{api_key}}, and {{output_path}}. For JSON responses, "
                "use dot paths like audio.data or result.file.",
            )
        )
        help_label.setObjectName("helperLabel")
        help_label.setWordWrap(True)
        layout.addWidget(help_label)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel_button = QPushButton(self.tr("cancel", "Cancel"))
        save_button = QPushButton(self.tr("save", "Save"))
        save_button.setIcon(ui_icon("save"))
        cancel_button.clicked.connect(dialog.reject)
        save_button.clicked.connect(dialog.accept)
        buttons.addWidget(cancel_button)
        buttons.addWidget(save_button)
        layout.addLayout(buttons)

        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        name = name_edit.text().strip()
        url = url_edit.text().strip()
        if not name or not url:
            self._show_error(
                self.tr("custom_engine_invalid", "Invalid custom engine"),
                self.tr(
                    "custom_engine_invalid_message",
                    "Custom engines require at least a name and an endpoint URL.",
                ),
            )
            return

        saved_engine = {
            "id": self._unique_custom_engine_id(name, editing_id or None),
            "name": name,
            "location": location_combo.currentData() or "local_http",
            "url": url,
            "method": method_combo.currentData() or "POST",
            "voice": voice_edit.text().strip(),
            "language": language_edit.text().strip(),
            "api_key": api_key_edit.text().strip(),
            "auth_header": auth_header_edit.text().strip(),
            "headers_json": headers_edit.toPlainText().strip(),
            "body_template": body_edit.toPlainText().strip(),
            "response_mode": response_combo.currentData() or "audio_wav",
            "json_audio_path": json_path_edit.text().strip(),
            "sample_rate": sample_rate_spin.value(),
            "timeout_seconds": timeout_spin.value(),
        }

        engines = self._custom_tts_engines()
        if editing_id:
            engines = [
                saved_engine if str(item.get("id", "")) == editing_id else item
                for item in engines
            ]
        else:
            engines.append(saved_engine)
        self.settings["custom_tts_engines"] = engines
        selected_key = self._custom_engine_key(saved_engine["id"])
        self._populate_tts_engine_combo(selected_key)
        self._select_tts_engine(selected_key)
        self._save_settings()
        self.log_view.append_event(
            self.tr(
                "custom_engine_saved",
                "Custom TTS engine saved: {name}",
                name=name,
            )
        )

    def _refresh_custom_engine_panel(self) -> None:
        if not hasattr(self, "custom_engine_status_label"):
            return
        engine_key = str(self.tts_engine_combo.currentData() or "")
        engine = self._custom_engine_by_key(engine_key)
        has_engine = engine is not None
        if not has_engine:
            self.custom_engine_status_label.setText(
                self.tr("custom_engine_missing", "No custom engine is selected.")
            )
            self.custom_engine_endpoint_label.setText("")
        else:
            self.custom_engine_status_label.setText(
                self.tr(
                    "custom_engine_status",
                    "Custom engine: {name} ({type})",
                    name=str(engine.get("name", "")),
                    type=str(engine.get("location", "local_http")),
                )
            )
            self.custom_engine_endpoint_label.setText(
                self.tr(
                    "custom_engine_endpoint",
                    "Endpoint: {url}",
                    url=str(engine.get("url", "")),
                )
            )
        self.custom_engine_configure_button.setEnabled(has_engine)
        self.custom_engine_delete_button.setEnabled(has_engine)

    def _on_tts_engine_changed(self) -> None:
        engine_id = str(self.tts_engine_combo.currentData() or "piper")
        if not self._tts_engine_is_installed(engine_id):
            fallback = self._first_installed_tts_engine()
            if fallback and fallback != engine_id:
                index = self.tts_engine_combo.findData(fallback)
                if index >= 0:
                    signals_were_blocked = self.tts_engine_combo.blockSignals(True)
                    self.tts_engine_combo.setCurrentIndex(index)
                    self.tts_engine_combo.blockSignals(signals_were_blocked)
                    engine_id = fallback
        if not self._restoring_settings:
            self.settings["tts_engine"] = engine_id
            self._skip_pending_omnivoice_setup_if_not_selected(engine_id)
            self.settings_manager.save(self.settings)
        stack_key = "custom" if engine_id.startswith("custom:") else engine_id
        index = self.engine_stack_indexes.get(stack_key, 0)
        self.engine_settings_stack.setCurrentIndex(index)
        self._update_voice_panel_for_engine()
        self._refresh_tts_engine_table(ensure_selected_visible=True)
        self._refresh_custom_engine_panel()
        self._refresh_generation_voice_combo()
        self._update_header_engine_label()
        self._mark_normalization_preview_stale()
        if hasattr(self, "page_stack") and self.page_stack.currentIndex() == 5:
            self._refresh_voices_page()

    def _skip_pending_omnivoice_setup_if_not_selected(
        self, engine_id: str
    ) -> None:
        if engine_id == "omnivoice":
            return
        setup = self.settings.get("installer_setup")
        if not isinstance(setup, dict):
            return
        pending = setup.get("pending_installs", [])
        if not isinstance(pending, list) or "omnivoice" not in pending:
            return
        # The GPU installer profile queues OmniVoice and Faster Whisper as one
        # optional first-run bundle. Selecting another TTS engine opts out of
        # that bundle, matching the existing startup skip behavior.
        setup["pending_installs"] = []
        setup["completed"] = True
        setup["completed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        setup["completion_note"] = (
            "Skipped optional OmniVoice first-run setup because another TTS "
            "engine was selected."
        )

    def _update_header_engine_label(self) -> None:
        if not hasattr(self, "header_engine_label"):
            return
        engine_id = str(self.tts_engine_combo.currentData() or "piper")
        engine_label = self._tts_engine_label(engine_id)
        self.header_engine_label.setText(engine_label)
        if self.preloading_tts_engine_id == engine_id:
            status_text = self._engine_memory_action_text()
        elif self.worker_thread is not None and self.loaded_tts_engine_id == engine_id:
            status_text = self.tr("active", "Active")
        else:
            status_text = self.tr("ready", "Ready")
        if hasattr(self, "sidebar_ready_label"):
            self.sidebar_ready_label.setText(status_text)
        if hasattr(self, "sidebar_engine_detail_label"):
            if self.preloading_tts_engine_id == engine_id:
                memory_text = self._engine_memory_action_text()
            elif (
                self.preloaded_tts_engine_id == engine_id
                or engine_id in self.host_loaded_tts_engine_ids
            ):
                memory_text = self.tr("loaded_in_memory", "Loaded in memory")
            else:
                memory_text = self.tr("not_loaded_in_memory", "Not loaded in memory")
            self.sidebar_engine_detail_label.setText(
                "\n".join(
                    [
                        self.tr(
                            "sidebar_selected_engine",
                            "Engine: {engine}",
                            engine=engine_label,
                        ),
                        self.tr(
                            "sidebar_model_memory",
                            "Model memory: {memory}",
                            memory=memory_text,
                        ),
                        self.tr(
                            "sidebar_hardware_acceleration",
                            "Hardware acceleration: {hardware}",
                            hardware=self._sidebar_hardware_summary(),
                        ),
                    ]
                )
            )

    def _sidebar_hardware_summary(self) -> str:
        result = self.gpu_detection_result
        if result.has_nvidia_gpu:
            gpu = selected_nvidia_gpu(result, self.gpu_device_selection)
            if gpu is None:
                return self.tr("cuda_detected", "CUDA detected")
            parts = [gpu.name]
            if gpu.memory_total_gb is not None:
                parts.append(f"{gpu.memory_total_gb:.1f} GB")
            if gpu.driver_version:
                parts.append(f"driver {gpu.driver_version}")
            return self.tr(
                "cuda_detected_summary",
                "CUDA detected ({details})",
                details=", ".join(parts),
            )
        if result.gpus:
            gpu = result.gpus[0]
            return self.tr(
                "gpu_no_cuda_summary",
                "GPU detected, no CUDA ({name})",
                name=gpu.name,
            )
        return self.tr("no_gpu_detected", "No GPU detected")

    def _update_voice_panel_for_engine(self) -> None:
        if not hasattr(self, "language_combo"):
            return
        engine_id = str(self.tts_engine_combo.currentData() or "piper")
        piper_selected = engine_id == "piper"
        self.language_combo.setEnabled(piper_selected)
        self.voice_combo.setEnabled(piper_selected)
        self.manage_voices_button.setEnabled(piper_selected)
        if piper_selected:
            self.voice_help_label.setText(
                self.tr(
                    "voice_help",
                    "Voices are discovered from voices/**/*.onnx when the matching "
                    ".onnx.json file is present.",
                )
            )
        else:
            self.voice_help_label.setText(
                self.tr(
                    "api_voice_config_help",
                    "This engine uses the voice and credentials configured in Settings > TTS Engines.",
                )
            )

    @staticmethod
    def _password_edit() -> QLineEdit:
        edit = QLineEdit()
        edit.setEchoMode(QLineEdit.EchoMode.Password)
        edit.setPlaceholderText("sk-... / API key")
        return edit

    @staticmethod
    def _ratio_spin(default: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(0.0, 1.0)
        spin.setSingleStep(0.05)
        spin.setDecimals(2)
        spin.setValue(default)
        return spin

    def _tts_engine_label(self, engine_id: str) -> str:
        custom_engine = self._custom_engine_by_key(engine_id)
        if custom_engine is not None:
            return str(custom_engine.get("name", engine_id) or engine_id)
        base_engine_id, qwen_model_id = self._split_tts_engine_row_id(engine_id)
        if base_engine_id == "audiocpp":
            from app.tts.audiocpp_config import MODELS
            return MODELS[qwen_model_id or self._audiocpp_settings()["model"]].name
        if base_engine_id == "qwen" and qwen_model_id:
            return self._qwen_model_display_name(qwen_model_id)
        labels = {
            "piper": self.tr("tts_engine_piper", "Piper"),
            "kokoro": self.tr(
                "tts_engine_kokoro",
                "Kokoro",
            ),
            "chatterbox": self.tr(
                "tts_engine_chatterbox",
                "Chatterbox",
            ),
            "qwen": self.tr("tts_engine_qwen", "Qwen3 TTS"),
            "indextts": "IndexTTS-2.5",
            "omnivoice": self.tr("tts_engine_omnivoice", "OmniVoice"),
            "f5_russian": self.tr("tts_engine_f5_russian", "F5-TTS Russian"),
            "openai": self.tr("tts_engine_openai", "OpenAI TTS (API)"),
            "elevenlabs": self.tr("tts_engine_elevenlabs", "ElevenLabs (API)"),
            "gemini": self.tr("tts_engine_gemini", "Google Gemini TTS (API)"),
            "azure": self.tr("tts_engine_azure", "Azure Speech (API)"),
        }
        return labels.get(base_engine_id, engine_id)

    @staticmethod
    def _split_tts_engine_row_id(engine_id: str) -> tuple[str, str | None]:
        if engine_id.startswith("audiocpp:"):
            return "audiocpp", engine_id.split(":", 1)[1]
        prefix = "qwen:"
        if engine_id.startswith(prefix):
            model_id = engine_id[len(prefix) :].strip()
            return "qwen", model_id or None
        return engine_id, None

    @staticmethod
    def _qwen_tts_engine_row_id(model_id: str) -> str:
        return f"qwen:{model_id}"

    def _active_tts_engine_row_id(self) -> str:
        engine_id = str(self.tts_engine_combo.currentData() or "piper")
        if engine_id == "audiocpp":
            return "audiocpp:" + self._audiocpp_settings()["model"]
        if engine_id == "qwen":
            return self._qwen_tts_engine_row_id(self._selected_qwen_model_id())
        return engine_id

    def _select_qwen_model(self, model_id: str) -> bool:
        index = self.qwen_model_combo.findData(model_id)
        if index < 0:
            return False
        self.qwen_model_combo.setCurrentIndex(index)
        return True

    def _qwen_model_display_name(self, model_id: str) -> str:
        definition_getter = getattr(self.qwen_manager, "model_definition", None)
        if callable(definition_getter):
            return str(definition_getter(model_id).display_name)
        index = self.qwen_model_combo.findData(model_id)
        return self.qwen_model_combo.itemText(index) if index >= 0 else model_id

    def _qwen_table_models(self) -> list[tuple[str, str]]:
        list_models = getattr(self.qwen_manager, "list_models", None)
        if callable(list_models):
            return [
                (str(model.model_id), str(model.display_name))
                for model in list_models()
            ]
        return [
            (
                str(self.qwen_model_combo.itemData(index)),
                self.qwen_model_combo.itemText(index),
            )
            for index in range(self.qwen_model_combo.count())
        ]

    @staticmethod
    def _manager_model_detected(manager: object) -> bool:
        detector = getattr(manager, "has_model_files", None)
        if callable(detector):
            return bool(detector())
        ready_detector = getattr(manager, "is_installed", None)
        return bool(ready_detector()) if callable(ready_detector) else False

    def _local_engine_install_status(
        self,
        ready: bool,
        model_detected: bool,
        runtime_ready: bool,
    ) -> str:
        if ready:
            return self.tr("installed", "Installed")
        if model_detected:
            return self.tr(
                "model_detected_runtime_missing",
                "Model detected · runtime repair needed",
            )
        if runtime_ready:
            return self.tr(
                "runtime_detected_model_missing",
                "Runtime detected · model download needed",
            )
        return self.tr("not_installed", "Not installed")

    def _local_engine_install_action(
        self,
        ready: bool,
        model_detected: bool,
        runtime_ready: bool,
    ) -> str:
        if ready:
            return self.tr("reinstall_update", "Reinstall / Update")
        if model_detected or runtime_ready:
            return self.tr("repair_update", "Repair / Update")
        return self.tr("install", "Install")

    def _tts_engine_model_detected(self, engine_id: str) -> bool:
        engine_id, qwen_model_id = self._split_tts_engine_row_id(engine_id)
        if engine_id == "qwen":
            return self._qwen_model_files_detected(
                qwen_model_id or self._selected_qwen_model_id()
            )
        manager = {
            "kokoro": self.kokoro_python_manager,
            "chatterbox": self.chatterbox_manager,
            "indextts": self.indextts_manager,
            "omnivoice": self.omnivoice_manager,
            "f5_russian": self.f5_russian_manager,
        }.get(engine_id)
        if manager is None:
            return False
        return self._manager_model_detected(manager)

    def _engine_table_rows(self) -> list[dict[str, object]]:
        piper_path_edit = getattr(self, "piper_path_edit", None)
        piper_path_value = (
            piper_path_edit.text().strip()
            if piper_path_edit is not None
            else str(self.settings.get("piper_path", "engines/piper/piper.exe"))
        )
        piper_runtime_ready = resolve_executable(
            piper_path_value or "engines/piper/piper.exe"
        ).exists()
        piper_installed = piper_runtime_ready and bool(self.voices)
        kokoro_model_detected = self._manager_model_detected(
            self.kokoro_python_manager
        )
        kokoro_runtime_ready = self.kokoro_python_manager.has_runtime()
        kokoro_installed = self.kokoro_python_manager.is_installed()
        chatterbox_model_detected = self._manager_model_detected(
            self.chatterbox_manager
        )
        chatterbox_runtime_ready = self.chatterbox_manager.has_runtime()
        chatterbox_ready = self.chatterbox_manager.is_installed()
        qwen_runtime_ready = self.qwen_manager.has_runtime()
        qwen_rows: list[dict[str, object]] = []
        for qwen_model_id, qwen_model_name in self._qwen_table_models():
            model_detected = self._qwen_model_files_detected(qwen_model_id)
            model_ready = model_detected and qwen_runtime_ready
            qwen_rows.append(
                {
                    "engine_id": self._qwen_tts_engine_row_id(qwen_model_id),
                    "type": self.tr("engine_type_local", "Local"),
                    "name": qwen_model_name,
                    "speed": (
                        self.tr("engine_speed_medium", "Medium")
                        if qwen_model_id == "custom_voice_0_6b"
                        else self.tr("engine_speed_slow", "Slow")
                    ),
                    "quality": self.tr("engine_quality_high", "High"),
                    "gpu": self.tr("recommended", "Recommended"),
                    "installed": self._local_engine_install_status(
                        model_ready,
                        model_detected,
                        qwen_runtime_ready,
                    ),
                    "_selectable": model_ready,
                    "_model_detected": model_detected,
                    "_runtime_ready": qwen_runtime_ready,
                }
            )
        omnivoice_model_detected = self._manager_model_detected(
            self.omnivoice_manager
        )
        omnivoice_runtime_ready = self.omnivoice_manager.has_runtime()
        omnivoice_ready = self.omnivoice_manager.is_installed()
        indextts_model_detected = self._manager_model_detected(
            self.indextts_manager
        )
        indextts_runtime_ready = self.indextts_manager.has_runtime()
        indextts_ready = self.indextts_manager.is_installed()
        f5_russian_model_detected = self._manager_model_detected(
            self.f5_russian_manager
        )
        f5_russian_runtime_ready = self.f5_russian_manager.has_runtime()
        f5_russian_ready = self.f5_russian_manager.is_installed()

        local_type = self.tr("engine_type_local", "Local")
        remote_type = self.tr("engine_type_remote", "Remote")
        installed = self.tr("installed", "Installed")
        not_installed = self.tr("not_installed", "Not installed")

        rows = [
            {
                "engine_id": "piper",
                "type": local_type,
                "name": self._tts_engine_label("piper"),
                "speed": self.tr("engine_speed_fast", "Fast"),
                "quality": self.tr("engine_quality_good", "Good"),
                "gpu": self.tr("no", "No"),
                "installed": installed if piper_installed else not_installed,
                "_selectable": piper_runtime_ready,
            },
            {
                "engine_id": "kokoro",
                "type": local_type,
                "name": self._tts_engine_label("kokoro"),
                "speed": self.tr("engine_speed_medium", "Medium"),
                "quality": self.tr("engine_quality_better", "Better"),
                "gpu": self.tr("automatic", "Automatic"),
                "installed": self._local_engine_install_status(
                    kokoro_installed,
                    kokoro_model_detected,
                    kokoro_runtime_ready,
                ),
                "_selectable": kokoro_installed,
                "_model_detected": kokoro_model_detected,
                "_runtime_ready": kokoro_runtime_ready,
            },
            {
                "engine_id": "chatterbox",
                "type": local_type,
                "name": self._tts_engine_label("chatterbox"),
                "speed": self.tr("engine_speed_slow", "Slow"),
                "quality": self.tr("engine_quality_high", "High"),
                "gpu": self.tr("recommended", "Recommended"),
                "installed": self._local_engine_install_status(
                    chatterbox_ready,
                    chatterbox_model_detected,
                    chatterbox_runtime_ready,
                ),
                "_selectable": chatterbox_ready,
                "_model_detected": chatterbox_model_detected,
                "_runtime_ready": chatterbox_runtime_ready,
            },
            *qwen_rows,
            {
                "engine_id": "omnivoice",
                "type": local_type,
                "name": self._tts_engine_label("omnivoice"),
                "speed": self.tr("engine_speed_medium", "Medium"),
                "quality": self.tr("engine_quality_high", "High"),
                "gpu": self.tr("recommended", "Recommended"),
                "installed": self._local_engine_install_status(
                    omnivoice_ready,
                    omnivoice_model_detected,
                    omnivoice_runtime_ready,
                ),
                "_selectable": omnivoice_ready,
                "_model_detected": omnivoice_model_detected,
                "_runtime_ready": omnivoice_runtime_ready,
            },
            {
                "engine_id": "indextts",
                "type": local_type,
                "name": self._tts_engine_label("indextts"),
                "speed": self.tr("engine_speed_slow", "Slow"),
                "quality": self.tr("engine_quality_high", "High"),
                "gpu": self.tr("recommended", "Recommended"),
                "installed": self._local_engine_install_status(
                    indextts_ready,
                    indextts_model_detected,
                    indextts_runtime_ready,
                ),
                "_selectable": indextts_ready,
                "_model_detected": indextts_model_detected,
                "_runtime_ready": indextts_runtime_ready,
            },
            {
                "engine_id": "f5_russian",
                "type": local_type,
                "name": self._tts_engine_label("f5_russian"),
                "speed": self.tr("engine_speed_slow", "Slow"),
                "quality": self.tr("engine_quality_high", "High"),
                "gpu": self.tr("recommended", "Recommended"),
                "installed": self._local_engine_install_status(
                    f5_russian_ready,
                    f5_russian_model_detected,
                    f5_russian_runtime_ready,
                ),
                "_selectable": f5_russian_ready,
                "_model_detected": f5_russian_model_detected,
                "_runtime_ready": f5_russian_runtime_ready,
            },
            {
                "engine_id": "openai",
                "type": remote_type,
                "name": self._tts_engine_label("openai"),
                "speed": self.tr("engine_speed_fast_network", "Fast, network"),
                "quality": self.tr("engine_quality_high", "High"),
                "gpu": "",
                "installed": "",
                "_selectable": True,
            },
            {
                "engine_id": "elevenlabs",
                "type": remote_type,
                "name": self._tts_engine_label("elevenlabs"),
                "speed": self.tr("engine_speed_fast_network", "Fast, network"),
                "quality": self.tr("engine_quality_high", "High"),
                "gpu": "",
                "installed": "",
                "_selectable": True,
            },
            {
                "engine_id": "gemini",
                "type": remote_type,
                "name": self._tts_engine_label("gemini"),
                "speed": self.tr("engine_speed_fast_network", "Fast, network"),
                "quality": self.tr("engine_quality_high", "High"),
                "gpu": "",
                "installed": "",
                "_selectable": True,
            },
            {
                "engine_id": "azure",
                "type": remote_type,
                "name": self._tts_engine_label("azure"),
                "speed": self.tr("engine_speed_fast_network", "Fast, network"),
                "quality": self.tr("engine_quality_high", "High"),
                "gpu": "",
                "installed": "",
                "_selectable": True,
            },
        ]
        for engine in self._custom_tts_engines():
            engine_id = self._custom_engine_key(engine.get("id", ""))
            is_local = str(engine.get("location", "local_http")) == "local_http"
            rows.append(
                {
                    "engine_id": engine_id,
                    "type": local_type if is_local else remote_type,
                    "name": str(engine.get("name", engine_id)),
                    "speed": self.tr("engine_speed_depends", "Depends"),
                    "quality": self.tr("engine_quality_custom", "Custom"),
                    "gpu": self.tr("depends", "Depends") if is_local else "",
                    "installed": self.tr("configured", "Configured"),
                    "_selectable": True,
                }
            )
        from app.tts.audiocpp_config import MODELS, model_config
        ac_config = self._audiocpp_settings()
        position = next(i for i, row in enumerate(rows) if row["engine_id"] == "f5_russian") + 1
        for offset, spec in enumerate(MODELS.values()):
            config = model_config(ac_config, spec.id)
            ready = self.audiocpp_manager.is_installed(spec.id, config["backend"])
            rows.insert(position + offset, {
                "engine_id": "audiocpp:" + spec.id, "type": local_type, "name": spec.name,
                "speed": self.tr("depends", "Depends"), "quality": self.tr("engine_quality_high", "High"),
                "gpu": self.tr("recommended", "Recommended"),
                "installed": self.tr("installed", "Installed") if ready else self.tr("not_installed", "Not installed"),
                "_selectable": True,
            })
        current_row_id = self._active_tts_engine_row_id()
        for row in rows:
            engine_id = row["engine_id"]
            base_engine_id, _model_id = self._split_tts_engine_row_id(engine_id)
            if engine_id != current_row_id:
                row["selected"] = ""
            elif self.preloading_tts_engine_id == base_engine_id:
                row["selected"] = self.tr(
                    "selected_loading"
                    if self.preload_memory_action_load
                    else "selected_unloading",
                    "Selected / loading"
                    if self.preload_memory_action_load
                    else "Selected / unloading",
                )
            elif (
                self.preloaded_tts_engine_id == base_engine_id
                or (base_engine_id in self.host_loaded_tts_engine_ids
                    and (base_engine_id != "audiocpp" or self._audiocpp_model_loaded(_model_id)))
            ):
                row["selected"] = self.tr("selected_loaded", "Selected / loaded")
            elif base_engine_id in {
                "audiocpp",
                "chatterbox",
                "qwen",
                "omnivoice",
                "indextts",
                "f5_russian",
            }:
                row["selected"] = self.tr(
                    "selected_not_loaded",
                    "Selected / not loaded",
                )
            else:
                row["selected"] = self.tr("selected", "Selected")
        return rows

    def _refresh_tts_engine_table(
        self,
        *,
        ensure_selected_visible: bool = False,
    ) -> None:
        if not hasattr(self, "tts_engine_table"):
            return
        table = self.tts_engine_table
        scroll_bar = table.verticalScrollBar()
        previous_scroll_position = scroll_bar.value()
        signals_were_blocked = table.blockSignals(True)
        table.setRowCount(0)
        current_engine = self._active_tts_engine_row_id()
        selected_item: QTableWidgetItem | None = None
        for row_index, row in enumerate(self._engine_table_rows()):
            table.insertRow(row_index)
            for column, key in enumerate(
                ("type", "name", "speed", "quality", "gpu", "installed", "selected")
            ):
                item = QTableWidgetItem(str(row[key]))
                item.setData(Qt.ItemDataRole.UserRole, row["engine_id"])
                if column in (0, 2, 3, 4, 5, 6):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                table.setItem(row_index, column, item)
                if column == 0 and row["engine_id"] == current_engine:
                    selected_item = item
            table.setCellWidget(
                row_index,
                7,
                self._build_tts_engine_action_widget(
                    str(row["engine_id"]),
                    selectable=bool(row.get("_selectable", True)),
                    installed=bool(row.get("_selectable", False)),
                    model_detected=bool(row.get("_model_detected", False)),
                    runtime_ready=bool(row.get("_runtime_ready", False)),
                ),
            )
            if row["engine_id"] == current_engine:
                table.selectRow(row_index)
        table.resizeRowsToContents()
        if selected_item is not None:
            table.setCurrentItem(selected_item)
        if ensure_selected_visible and selected_item is not None:
            table.scrollToItem(
                selected_item,
                QAbstractItemView.ScrollHint.EnsureVisible,
            )
            # The selected engine panel can change the surrounding layout after
            # this rebuild. Re-apply the minimal scroll once Qt has processed it.
            QTimer.singleShot(
                0,
                lambda engine_id=current_engine: self._ensure_tts_engine_table_row_visible(
                    engine_id
                ),
            )
        else:
            scroll_bar.setValue(
                min(previous_scroll_position, scroll_bar.maximum())
            )
        table.blockSignals(signals_were_blocked)

    def _ensure_tts_engine_table_row_visible(self, engine_id: str) -> None:
        if not hasattr(self, "tts_engine_table"):
            return
        if self._active_tts_engine_row_id() != engine_id:
            return
        table = self.tts_engine_table
        for row_index in range(table.rowCount()):
            item = table.item(row_index, 0)
            if item is None:
                continue
            if str(item.data(Qt.ItemDataRole.UserRole) or "") != engine_id:
                continue
            signals_were_blocked = table.blockSignals(True)
            table.setCurrentItem(item)
            table.selectRow(row_index)
            table.scrollToItem(
                item,
                QAbstractItemView.ScrollHint.EnsureVisible,
            )
            table.blockSignals(signals_were_blocked)
            return

    def _build_tts_engine_action_widget(
        self,
        engine_id: str,
        *,
        selectable: bool | None = None,
        installed: bool | None = None,
        model_detected: bool | None = None,
        runtime_ready: bool | None = None,
    ) -> QWidget:
        base_engine_id, qwen_model_id = self._split_tts_engine_row_id(engine_id)
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(6)

        select_button = QPushButton(self.tr("select", "Select"))
        select_button.setIcon(ui_icon("apply"))
        select_button.clicked.connect(
            lambda _checked=False, selected=engine_id: self._select_tts_engine(selected)
        )
        engine_selectable = (
            self._tts_engine_is_installed(engine_id)
            if selectable is None
            else selectable
        )
        select_button.setEnabled(engine_selectable)
        if not engine_selectable:
            select_button.setToolTip(
                self.tr(
                    "engine_must_be_installed",
                    "Install this engine before selecting it.",
                )
            )
        layout.addWidget(select_button)

        if base_engine_id == "audiocpp":
            from app.tts.audiocpp_config import model_config
            config = model_config(self._audiocpp_settings(), qwen_model_id)
            model = config["model"]
            ready = self.audiocpp_manager.is_installed(model, config["backend"])
            detected = self.audiocpp_manager.model_path(model).is_file()
            busy = getattr(self, "audiocpp_thread", None) is not None or self.preload_thread is not None or self.worker_thread is not None
            install_button = QPushButton(self._local_engine_install_action(ready, detected, False))
            install_button.setIcon(ui_icon("apply"))
            install_button.clicked.connect(lambda _=False, m=model: self._audiocpp_row_action(m, "install"))
            install_button.setEnabled(not busy and "audiocpp" not in self.host_loaded_tts_engine_ids)
            layout.addWidget(install_button)
            if ready or detected:
                remove_button = QPushButton(self.tr("uninstall", "Uninstall"))
                remove_button.setIcon(ui_icon("delete"))
                remove_button.clicked.connect(lambda _=False, m=model: self._audiocpp_row_action(m, "remove"))
                remove_button.setEnabled(not busy and "audiocpp" not in self.host_loaded_tts_engine_ids)
                layout.addWidget(remove_button)
            if ready:
                load_button = QPushButton()
                load_button.clicked.connect(lambda _=False, m=model: self._audiocpp_row_action(m, "load"))
                self._configure_preload_button(load_button, engine_id, not busy)
                layout.addWidget(load_button)
        elif engine_id == "piper":
            manage_button = QPushButton(self.tr("manage_voices", "Manage voices"))
            manage_button.setIcon(ui_icon("voice"))
            manage_button.clicked.connect(self._open_voice_manager)
            layout.addWidget(manage_button)
        elif engine_id == "kokoro":
            if model_detected is None:
                model_detected = self._manager_model_detected(
                    self.kokoro_python_manager
                )
            if runtime_ready is None:
                runtime_ready = self.kokoro_python_manager.has_runtime()
            if installed is None:
                installed = self.kokoro_python_manager.is_installed()
            if installed:
                reinstall_button = QPushButton(
                    self._local_engine_install_action(
                        installed,
                        model_detected,
                        runtime_ready,
                    )
                )
                reinstall_button.setIcon(ui_icon("apply"))
                reinstall_button.clicked.connect(
                    lambda _checked=False: self._select_and_install_engine("kokoro")
                )
                reinstall_button.setEnabled(self.kokoro_python_thread is None)
                layout.addWidget(reinstall_button)
                remove_button = QPushButton(self.tr("uninstall", "Uninstall"))
                remove_button.setIcon(ui_icon("delete"))
                remove_button.clicked.connect(self._remove_kokoro_python)
                remove_button.setEnabled(self.kokoro_python_thread is None)
                layout.addWidget(remove_button)
                load_button = QPushButton()
                load_button.clicked.connect(
                    lambda _checked=False: self._toggle_preloaded_tts_engine("kokoro")
                )
                self._configure_preload_button(load_button, "kokoro", True)
                layout.addWidget(load_button)
            else:
                install_button = QPushButton(
                    self._local_engine_install_action(
                        installed,
                        model_detected,
                        runtime_ready,
                    )
                )
                install_button.setIcon(ui_icon("apply"))
                install_button.clicked.connect(
                    lambda _checked=False: self._select_and_install_engine("kokoro")
                )
                install_button.setEnabled(self.kokoro_python_thread is None)
                layout.addWidget(install_button)
        elif engine_id == "chatterbox":
            if model_detected is None:
                model_detected = self._manager_model_detected(self.chatterbox_manager)
            if runtime_ready is None:
                runtime_ready = self.chatterbox_manager.has_runtime()
            if installed is None:
                installed = self.chatterbox_manager.is_installed()
            if installed:
                reinstall_button = QPushButton(
                    self._local_engine_install_action(
                        installed,
                        model_detected,
                        runtime_ready,
                    )
                )
                reinstall_button.setIcon(ui_icon("apply"))
                reinstall_button.clicked.connect(
                    lambda _checked=False: self._select_and_install_engine(
                        "chatterbox"
                    )
                )
                reinstall_button.setEnabled(self.chatterbox_thread is None)
                layout.addWidget(reinstall_button)
                remove_button = QPushButton(self.tr("uninstall", "Uninstall"))
                remove_button.setIcon(ui_icon("delete"))
                remove_button.clicked.connect(self._remove_chatterbox)
                remove_button.setEnabled(self.chatterbox_thread is None)
                layout.addWidget(remove_button)
                load_button = QPushButton()
                load_button.clicked.connect(
                    lambda _checked=False: self._toggle_preloaded_tts_engine(
                        "chatterbox"
                    )
                )
                self._configure_preload_button(load_button, "chatterbox", True)
                layout.addWidget(load_button)
            else:
                install_button = QPushButton(
                    self._local_engine_install_action(
                        installed,
                        model_detected,
                        runtime_ready,
                    )
                )
                install_button.setIcon(ui_icon("apply"))
                install_button.clicked.connect(
                    lambda _checked=False: self._select_and_install_engine("chatterbox")
                )
                install_button.setEnabled(self.chatterbox_thread is None)
                layout.addWidget(install_button)
        elif base_engine_id == "qwen" and qwen_model_id:
            if model_detected is None:
                model_detected = self._qwen_model_files_detected(qwen_model_id)
            if runtime_ready is None:
                runtime_ready = self.qwen_manager.has_runtime()
            if installed is None:
                installed = self._qwen_model_is_installed(qwen_model_id)
            if installed:
                reinstall_button = QPushButton(
                    self._local_engine_install_action(
                        installed,
                        model_detected,
                        runtime_ready,
                    )
                )
                reinstall_button.setIcon(ui_icon("apply"))
                reinstall_button.clicked.connect(
                    lambda _checked=False, selected=engine_id: (
                        self._select_and_install_engine(selected)
                    )
                )
                reinstall_button.setEnabled(self.qwen_thread is None)
                layout.addWidget(reinstall_button)
                load_button = QPushButton()
                load_button.clicked.connect(
                    lambda _checked=False, model_id=qwen_model_id: (
                        self._select_qwen_model(model_id),
                        self._toggle_preloaded_tts_engine("qwen"),
                    )
                )
                self._configure_preload_button(load_button, "qwen", True)
                layout.addWidget(load_button)
            else:
                install_button = QPushButton(
                    self._local_engine_install_action(
                        installed,
                        model_detected,
                        runtime_ready,
                    )
                )
                install_button.setIcon(ui_icon("apply"))
                install_button.clicked.connect(
                    lambda _checked=False, selected=engine_id: (
                        self._select_and_install_engine(selected)
                    )
                )
                install_button.setEnabled(self.qwen_thread is None)
                layout.addWidget(install_button)
        elif engine_id == "omnivoice":
            if model_detected is None:
                model_detected = self._manager_model_detected(self.omnivoice_manager)
            if runtime_ready is None:
                runtime_ready = self.omnivoice_manager.has_runtime()
            if installed is None:
                installed = self.omnivoice_manager.is_installed()
            if installed:
                reinstall_button = QPushButton(
                    self._local_engine_install_action(
                        installed,
                        model_detected,
                        runtime_ready,
                    )
                )
                reinstall_button.setIcon(ui_icon("apply"))
                reinstall_button.clicked.connect(
                    lambda _checked=False: self._select_and_install_engine(
                        "omnivoice"
                    )
                )
                reinstall_button.setEnabled(self.omnivoice_thread is None)
                layout.addWidget(reinstall_button)
                remove_button = QPushButton(self.tr("uninstall", "Uninstall"))
                remove_button.setIcon(ui_icon("delete"))
                remove_button.clicked.connect(self._remove_omnivoice)
                remove_button.setEnabled(self.omnivoice_thread is None)
                layout.addWidget(remove_button)
                load_button = QPushButton()
                load_button.clicked.connect(
                    lambda _checked=False: self._toggle_preloaded_tts_engine(
                        "omnivoice"
                    )
                )
                self._configure_preload_button(load_button, "omnivoice", True)
                layout.addWidget(load_button)
            else:
                install_button = QPushButton(
                    self._local_engine_install_action(
                        installed,
                        model_detected,
                        runtime_ready,
                    )
                )
                install_button.setIcon(ui_icon("apply"))
                install_button.clicked.connect(
                    lambda _checked=False: self._select_and_install_engine(
                        "omnivoice"
                    )
                )
                install_button.setEnabled(self.omnivoice_thread is None)
                layout.addWidget(install_button)
        elif engine_id == "indextts":
            if model_detected is None:
                model_detected = self._manager_model_detected(self.indextts_manager)
            if runtime_ready is None:
                runtime_ready = self.indextts_manager.has_runtime()
            if installed is None:
                installed = self.indextts_manager.is_installed()
            install_button = QPushButton(
                self._local_engine_install_action(
                    installed, model_detected, runtime_ready
                )
            )
            install_button.setIcon(ui_icon("apply"))
            install_button.clicked.connect(
                lambda _checked=False: self._select_and_install_engine("indextts")
            )
            install_button.setEnabled(self.indextts_thread is None)
            layout.addWidget(install_button)
            if installed:
                remove_button = QPushButton(self.tr("uninstall", "Uninstall"))
                remove_button.setIcon(ui_icon("delete"))
                remove_button.clicked.connect(lambda: self._start_indextts_operation("remove"))
                remove_button.setEnabled(self.indextts_thread is None)
                layout.addWidget(remove_button)
                load_button = QPushButton()
                load_button.clicked.connect(
                    lambda _checked=False: self._toggle_preloaded_tts_engine(
                        "indextts"
                    )
                )
                self._configure_preload_button(load_button, "indextts", True)
                layout.addWidget(load_button)
        elif engine_id == "f5_russian":
            if model_detected is None:
                model_detected = self._manager_model_detected(self.f5_russian_manager)
            if runtime_ready is None:
                runtime_ready = self.f5_russian_manager.has_runtime()
            if installed is None:
                installed = self.f5_russian_manager.is_installed()
            install_button = QPushButton(
                self._local_engine_install_action(
                    installed, model_detected, runtime_ready
                )
            )
            install_button.setIcon(ui_icon("apply"))
            install_button.clicked.connect(
                lambda _checked=False: self._select_and_install_engine("f5_russian")
            )
            install_button.setEnabled(self.f5_russian_thread is None)
            layout.addWidget(install_button)
            if installed:
                remove_button = QPushButton(self.tr("uninstall", "Uninstall"))
                remove_button.setIcon(ui_icon("delete"))
                remove_button.clicked.connect(self._remove_f5_russian)
                remove_button.setEnabled(self.f5_russian_thread is None)
                layout.addWidget(remove_button)
                load_button = QPushButton()
                load_button.clicked.connect(
                    lambda _checked=False: self._toggle_preloaded_tts_engine(
                        "f5_russian"
                    )
                )
                self._configure_preload_button(load_button, "f5_russian", True)
                layout.addWidget(load_button)
        elif engine_id.startswith("custom:"):
            configure_button = QPushButton(self.tr("configure", "Configure"))
            configure_button.setIcon(ui_icon("settings"))
            configure_button.clicked.connect(
                lambda _checked=False, selected=engine_id: (
                    self._select_tts_engine(selected),
                    self._edit_selected_custom_tts_engine(),
                )
            )
            layout.addWidget(configure_button)
            remove_button = QPushButton(self.tr("remove", "Remove"))
            remove_button.setIcon(ui_icon("delete"))
            remove_button.clicked.connect(
                lambda _checked=False, selected=engine_id: (
                    self._select_tts_engine(selected),
                    self._delete_selected_custom_tts_engine(),
                )
            )
            layout.addWidget(remove_button)

        layout.addStretch(1)
        return widget

    def _on_tts_engine_table_clicked(self, row: int, _column: int) -> None:
        item = self.tts_engine_table.item(row, 0)
        if item is None:
            return
        engine_id = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if engine_id:
            self._select_tts_engine(engine_id)

    def _tts_engine_is_installed(self, engine_id: str) -> bool:
        engine_id, qwen_model_id = self._split_tts_engine_row_id(engine_id)
        if engine_id == "piper":
            executable = resolve_executable(
                self.piper_path_edit.text().strip() or "engines/piper/piper.exe"
            )
            return executable.exists()
        if engine_id == "qwen":
            return self._qwen_model_is_installed(
                qwen_model_id or self._selected_qwen_model_id()
            )
        manager = {
            "kokoro": self.kokoro_python_manager,
            "chatterbox": self.chatterbox_manager,
            "indextts": self.indextts_manager,
            "omnivoice": self.omnivoice_manager,
            "f5_russian": self.f5_russian_manager,
        }.get(engine_id)
        if manager is None:
            return True
        return bool(manager.is_installed())

    def _first_installed_tts_engine(self) -> str | None:
        for index in range(self.tts_engine_combo.count()):
            candidate = str(self.tts_engine_combo.itemData(index) or "")
            if candidate == "audiocpp":
                config = self._audiocpp_settings()
                if not self.audiocpp_manager.is_installed(config["model"], config["backend"]):
                    continue
            if candidate and self._tts_engine_is_installed(candidate):
                return candidate
        return None

    def _select_tts_engine(self, engine_id: str) -> bool:
        if not self._tts_engine_is_installed(engine_id):
            self.log_view.append_event(
                f"Cannot select {self._tts_engine_label(engine_id)}: engine is not installed."
            )
            self._show_error(
                self.tr("engine_not_installed", "Engine not installed"),
                self.tr(
                    "engine_must_be_installed",
                    "Install this engine before selecting it.",
                ),
            )
            return False
        engine_id, qwen_model_id = self._split_tts_engine_row_id(engine_id)
        if engine_id == "audiocpp" and qwen_model_id:
            self._select_audiocpp_model(qwen_model_id)
        if engine_id == "qwen" and qwen_model_id and not self._select_qwen_model(qwen_model_id):
            return False
        index = self.tts_engine_combo.findData(engine_id)
        if index < 0:
            return False
        if index == self.tts_engine_combo.currentIndex():
            self._on_tts_engine_changed()
            return True
        self.tts_engine_combo.setCurrentIndex(index)
        if self.tts_engine_combo.signalsBlocked():
            self._on_tts_engine_changed()
        return True

    def _select_and_install_engine(self, engine_id: str) -> None:
        if engine_id == "audiocpp" or engine_id.startswith("audiocpp:"):
            self._select_tts_engine(engine_id)
            self._install_audiocpp()
            return
        engine_id, qwen_model_id = self._split_tts_engine_row_id(engine_id)
        if engine_id == "qwen" and qwen_model_id and not self._select_qwen_model(qwen_model_id):
            return
        if engine_id == "kokoro":
            self._install_kokoro_python()
        elif engine_id == "chatterbox":
            self._install_chatterbox()
        elif engine_id == "qwen":
            self._install_qwen()
        elif engine_id == "indextts":
            self._show_tts_engine_install_dialog("indextts")
        elif engine_id == "omnivoice":
            self._install_omnivoice()
        elif engine_id == "f5_russian":
            self._install_f5_russian()

    def _show_tts_engine_install_dialog(self, engine_id: str) -> None:
        requirement = ENGINE_INSTALL_REQUIREMENTS.get(engine_id)
        if requirement is None:
            return
        existing = self.engine_install_dialogs.get(engine_id)
        if existing is not None:
            existing.show()
            existing.raise_()
            existing.activateWindow()
            return
        if self._tts_engine_install_thread(engine_id) is not None:
            return

        manager = {
            "kokoro": self.kokoro_python_manager,
            "chatterbox": self.chatterbox_manager,
            "qwen": self.qwen_manager,
            "indextts": self.indextts_manager,
            "omnivoice": self.omnivoice_manager,
            "f5_russian": self.f5_russian_manager,
        }.get(engine_id)
        install_path = Path(
            getattr(manager, "install_dir", app_data_root())
        ).expanduser().resolve()
        free_gb, volume = available_disk_space_gb(install_path)
        engine_display_name = self._tts_engine_label(engine_id)
        if engine_id == "qwen":
            engine_display_name = self._tts_engine_label(
                self._qwen_tts_engine_row_id(self._selected_qwen_model_id())
            )
        dialog = EngineInstallDialog(
            engine_display_name,
            requirement,
            free_gb,
            volume,
            self.tr,
            self,
            install_path=install_path,
            existing_model_detected=self._tts_engine_model_detected(engine_id),
            license_notice=(
                self.tr("indextts_license", INDEXTTS_LICENSE_NOTICE) if engine_id == "indextts" else
                self.tr(
                    "f5_russian_install_license_notice",
                    "F5-TTS Russian is an optional non-commercial model. "
                    "Installing it also installs Silero Stress inside the same "
                    "isolated runtime; neither component is loaded by other engines.",
                )
                if engine_id == "f5_russian"
                else ""
            ),
            license_url=(
                INDEXTTS_LICENSE_URL if engine_id == "indextts" else
                "https://creativecommons.org/licenses/by-nc/4.0/"
                if engine_id == "f5_russian"
                else ""
            ),
        )
        if engine_id == "indextts":
            self._configure_indextts_install_dialog(dialog)
        self.engine_install_dialogs[engine_id] = dialog
        dialog.install_requested.connect(
            lambda selected=engine_id: self._start_tts_engine_install(selected)
        )
        dialog.cancel_requested.connect(
            lambda selected=engine_id: self._cancel_tts_engine_install(selected)
        )
        dialog.rejected.connect(
            lambda selected=engine_id, opened=dialog: self._defer_tts_engine_install(
                selected, opened
            )
        )
        dialog.finished.connect(
            lambda _result, selected=engine_id, opened=dialog: (
                self._forget_tts_engine_install_dialog(selected, opened)
            )
        )
        dialog.open()

    def _tts_engine_install_thread(self, engine_id: str) -> QThread | None:
        return {
            "kokoro": self.kokoro_python_thread,
            "chatterbox": self.chatterbox_thread,
            "qwen": self.qwen_thread,
            "indextts": self.indextts_thread,
            "omnivoice": self.omnivoice_thread,
            "f5_russian": self.f5_russian_thread,
        }.get(engine_id)

    def _start_tts_engine_install(self, engine_id: str) -> None:
        if self._tts_engine_install_thread(engine_id) is not None:
            return
        if engine_id == "kokoro":
            self._start_kokoro_python_operation("install")
        elif engine_id == "chatterbox":
            self._start_chatterbox_operation("install")
        elif engine_id == "qwen":
            self._start_qwen_operation("install")
        elif engine_id == "indextts":
            self._start_indextts_operation("install")
        elif engine_id == "omnivoice":
            self._start_omnivoice_operation("install")
        elif engine_id == "f5_russian":
            self._start_f5_russian_operation("install")

    def _cancel_tts_engine_install(self, engine_id: str) -> None:
        if engine_id == "kokoro":
            self._cancel_kokoro_python_operation()
        elif engine_id == "chatterbox":
            self._cancel_chatterbox_operation()
        elif engine_id == "qwen":
            self._cancel_qwen_operation()
        elif engine_id == "indextts":
            self._cancel_indextts_operation()
        elif engine_id == "omnivoice":
            self._cancel_omnivoice_operation()
        elif engine_id == "f5_russian":
            self._cancel_f5_russian_operation()

    def _update_tts_engine_install_dialog(
        self,
        engine_id: str,
        current: int,
        total: int,
        message: str,
    ) -> None:
        dialog = self.engine_install_dialogs.get(engine_id)
        if dialog is not None:
            dialog.update_progress(current, total, message)

    def _finish_tts_engine_install_dialog(
        self,
        engine_id: str,
        success: bool,
        message: str,
    ) -> None:
        dialog = self.engine_install_dialogs.get(engine_id)
        if dialog is not None:
            dialog.finish(success, message)

    def _defer_tts_engine_install(
        self,
        engine_id: str,
        dialog: EngineInstallDialog,
    ) -> None:
        if dialog.installation_started:
            return
        self.log_view.append_event(
            self.tr(
                "engine_install_deferred",
                "{engine} installation postponed.",
                engine=self._tts_engine_label(engine_id),
            )
        )
        if self.installer_setup_running:
            if engine_id not in self.installer_setup_queue:
                self.installer_setup_queue.insert(0, engine_id)
            self._abort_pending_installer_setup(
                self.tr(
                    "engine_install_deferred",
                    "{engine} installation postponed.",
                    engine=self._tts_engine_label(engine_id),
                )
            )

    def _forget_tts_engine_install_dialog(
        self,
        engine_id: str,
        dialog: EngineInstallDialog,
    ) -> None:
        if self.engine_install_dialogs.get(engine_id) is dialog:
            self.engine_install_dialogs.pop(engine_id, None)
        dialog.deleteLater()

    def _tts_engine_install_in_progress(self) -> bool:
        tts_install_active = any(
            dialog.installation_active
            for dialog in self.engine_install_dialogs.values()
        )
        russian_dialog = self.russian_normalization_install_dialog
        return (
            tts_install_active
            or getattr(self, "audiocpp_thread", None) is not None
            or self.indextts_thread is not None
            or self.russian_normalization_thread is not None
            or (
                russian_dialog is not None
                and russian_dialog.installation_active
            )
        )

    def _configure_preload_button(
        self,
        button: QPushButton,
        engine_id: str,
        can_load: bool,
    ) -> None:
        base_engine, model = self._split_tts_engine_row_id(engine_id)
        action_in_progress = self.preloading_tts_engine_id == base_engine
        loaded = (
            engine_id in self.host_loaded_tts_engine_ids
            or (
                self.preloaded_tts_engine is not None
                and self.preloaded_tts_engine_id == engine_id
            )
        )
        if base_engine == "audiocpp":
            loaded = self._audiocpp_model_loaded(model or self._audiocpp_settings()["model"])
        if action_in_progress:
            is_loading = self.preload_memory_action_load is not False
            button.setText(
                self.tr(
                    "loading_into_memory" if is_loading else "unloading_from_memory",
                    "Loading into memory..."
                    if is_loading
                    else "Unloading from memory...",
                )
            )
            button.setIcon(ui_icon("refresh"))
            button.setEnabled(False)
        elif loaded:
            button.setText(self.tr("unload_from_memory", "Unload from memory"))
            button.setIcon(ui_icon("delete"))
            button.setEnabled(self.preload_thread is None and self.worker_thread is None)
        else:
            button.setText(self.tr("load_into_memory", "Load into memory"))
            button.setIcon(ui_icon("open"))
            button.setEnabled(
                can_load and self.preload_thread is None and self.worker_thread is None
            )

    def _toggle_preloaded_tts_engine(self, engine_id: str) -> None:
        if engine_id in self.host_loaded_tts_engine_ids:
            self._start_engine_host_memory_action(engine_id, load=False)
            return
        self._start_preload_tts_engine(engine_id)

    def _start_preload_tts_engine(self, engine_id: str) -> None:
        if self.preload_thread is not None:
            return
        if engine_id not in {"kokoro", "chatterbox", "qwen", "omnivoice", "indextts", "f5_russian", "audiocpp"}:
            return
        # Show a visible acknowledgement before doing any local preparation.
        # Some model configurations take noticeable time to assemble.
        self._show_engine_memory_progress_dialog(engine_id, load=True)
        QApplication.processEvents()
        if not self._select_tts_engine(engine_id):
            self._close_engine_memory_progress_dialog()
            return
        voice_config = self._current_voice_config()
        if voice_config is None:
            self._close_engine_memory_progress_dialog()
            return
        self._unload_preloaded_tts_engine(log_message=False)
        self._save_settings()
        self._start_engine_host_memory_action(
            engine_id,
            load=True,
            voice_config=voice_config,
        )

    def _start_engine_host_memory_action(
        self,
        engine_id: str,
        load: bool,
        voice_config: dict[str, object] | None = None,
    ) -> None:
        if self.preload_thread is not None:
            return
        if engine_id == "audiocpp" and load and voice_config:
            self._audiocpp_loading_model = voice_config["model"]
        self.preloading_tts_engine_id = engine_id
        self.preload_memory_action_load = load
        if self.engine_memory_progress_dialog is None:
            self._show_engine_memory_progress_dialog(engine_id, load)
        QApplication.processEvents()
        self.log_view.append_event(
            self.tr(
                "preloading_engine" if load else "unloading_engine",
                "Loading {engine} into memory..."
                if load
                else "Unloading {engine} from memory...",
                engine=self._tts_engine_label(engine_id),
            )
        )
        self._refresh_all_engine_status()

        thread = QThread(self)
        worker = EngineHostMemoryWorker(
            self.engine_host_client,
            engine_id,
            load,
            voice_config,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.log.connect(self.log_view.append_event)
        worker.log.connect(self._update_engine_memory_progress_dialog)
        worker.finished.connect(self._on_tts_engine_preloaded)
        worker.failed.connect(self._on_tts_engine_preload_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_preload_worker)
        self.preload_thread = thread
        self.preload_worker = worker
        thread.start()

    def _on_tts_engine_preloaded(
        self,
        engine_id: str,
        loaded: bool,
    ) -> None:
        if engine_id == "audiocpp":
            self._audiocpp_loaded_model = getattr(self, "_audiocpp_loading_model", None) if loaded else None
        if loaded:
            self.host_loaded_tts_engine_ids.add(engine_id)
            self.loaded_tts_engine_id = engine_id
        else:
            self.host_loaded_tts_engine_ids.discard(engine_id)
            if self.loaded_tts_engine_id == engine_id:
                self.loaded_tts_engine_id = None
        self.log_view.append_event(
            self.tr(
                "engine_loaded_in_memory" if loaded else "engine_unloaded_from_memory",
                "{engine} loaded in memory and waiting for requests."
                if loaded
                else "{engine} unloaded from memory.",
                engine=self._tts_engine_label(engine_id),
            )
        )
        # Update the visible state first.  Waiting for QThread.finished made
        # the modal disappear a few seconds before the sidebar caught up.
        self.preloading_tts_engine_id = None
        self.preload_memory_action_load = None
        self._refresh_all_engine_status()
        self._close_engine_memory_progress_dialog()

    def _on_tts_engine_preload_failed(self, message: str) -> None:
        self.preloading_tts_engine_id = None
        self.preload_memory_action_load = None
        self._refresh_all_engine_status()
        self._close_engine_memory_progress_dialog()
        self.log_view.append_event(message)
        self._show_error(self.tr("generation_failed", "Generation failed"), message)
        self._unload_preloaded_tts_engine(log_message=False)

    def _clear_preload_worker(self) -> None:
        self.preload_worker = None
        self.preload_thread = None
        self.preloading_tts_engine_id = None
        self.preload_memory_action_load = None
        self._close_engine_memory_progress_dialog()
        self._refresh_all_engine_status()

    def _engine_memory_action_text(self) -> str:
        if self.preload_memory_action_load is False:
            return self.tr("unloading_from_memory", "Unloading from memory...")
        return self.tr("loading_into_memory", "Loading into memory...")

    def _show_engine_memory_progress_dialog(self, engine_id: str, load: bool) -> None:
        self._close_engine_memory_progress_dialog()
        dialog = QProgressDialog(
            self.tr(
                "loading_engine_memory_modal" if load else "unloading_engine_memory_modal",
                "Loading {engine} into memory. Please wait..."
                if load
                else "Unloading {engine} from memory. Please wait...",
                engine=self._tts_engine_label(engine_id),
            ),
            "",
            0,
            0,
            self,
        )
        dialog.setWindowTitle(
            self.tr(
                "loading_into_memory" if load else "unloading_from_memory",
                "Loading into memory" if load else "Unloading from memory",
            )
        )
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.setCancelButton(None)
        dialog.setMinimumDuration(0)
        dialog.show()
        self.engine_memory_progress_dialog = dialog
        QApplication.processEvents()

    def _update_engine_memory_progress_dialog(self, message: str) -> None:
        dialog = self.engine_memory_progress_dialog
        if dialog is not None:
            dialog.setLabelText(message)
            QApplication.processEvents()

    def _close_engine_memory_progress_dialog(self) -> None:
        dialog = self.engine_memory_progress_dialog
        self.engine_memory_progress_dialog = None
        if dialog is not None:
            dialog.close()
            dialog.deleteLater()

    def _unload_preloaded_tts_engine(self, log_message: bool = True) -> None:
        if self.preload_worker is not None:
            cancel = getattr(self.preload_worker, "request_cancel", None)
            if callable(cancel):
                cancel()
        engine_id = self.preloaded_tts_engine_id
        engine = self.preloaded_tts_engine
        self.preloaded_tts_engine = None
        self.preloaded_tts_engine_id = None
        if self.loaded_tts_engine_id == engine_id:
            self.loaded_tts_engine_id = None
        if engine is not None:
            try:
                engine.close()
            except Exception as exc:
                self.log_view.append_event(f"TTS engine unload warning: {exc}")
        if log_message and engine_id:
            self.log_view.append_event(
                self.tr(
                    "engine_unloaded_from_memory",
                    "{engine} unloaded from memory.",
                    engine=self._tts_engine_label(engine_id),
                )
            )
        self._refresh_all_engine_status()

    def _refresh_all_engine_status(self) -> None:
        self._refresh_audiocpp_status()
        self._update_header_engine_label()
        self._refresh_tts_engine_table()
        self._refresh_generation_voice_combo()
        self._refresh_kokoro_python_status()
        self._refresh_chatterbox_status()
        self._refresh_qwen_status()
        self._refresh_indextts_status()
        self._refresh_omnivoice_status()
        self._refresh_f5_russian_status()
        self._refresh_custom_engine_panel()

    def _sync_engine_host_memory_state(self) -> None:
        if not self.engine_host_client.health(timeout=0.25):
            return
        try:
            status = self.engine_host_client.request_json(
                "GET",
                "/engines/memory",
                timeout=3.0,
            )
        except Exception as exc:
            self.log_view.append_event(f"Engine host status warning: {exc}")
            return
        if not isinstance(status, dict):
            return
        self._audiocpp_loaded_model = status.get("audiocpp", {}).get("model")
        self.host_loaded_tts_engine_ids = {
            str(engine_id)
            for engine_id, details in status.items()
            if isinstance(details, dict) and bool(details.get("loaded", False))
        }
        selected_engine = str(self.tts_engine_combo.currentData() or "piper")
        if selected_engine in self.host_loaded_tts_engine_ids:
            self.loaded_tts_engine_id = selected_engine
        self._refresh_all_engine_status()

    def _build_general_settings(self) -> QWidget:
        widget = QWidget()
        grid = QGridLayout(widget)
        grid.setContentsMargins(16, 16, 16, 16)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(10)

        narration_group = QGroupBox(
            self.tr("narration_settings", "Narration and export")
        )
        narration_form = QFormLayout(narration_group)
        narration_form.setSpacing(10)

        editor_group = QGroupBox(
            self.tr("text_editor_settings", "Text Editor")
        )
        editor_form = QFormLayout(editor_group)
        editor_form.setSpacing(10)

        self.gpu_settings_group = QGroupBox(
            self.tr("gpu_settings", "Graphics processor (GPU)")
        )
        gpu_layout = QVBoxLayout(self.gpu_settings_group)
        gpu_layout.setSpacing(8)
        gpu_help = QLabel(
            self.tr(
                "gpu_settings_help",
                "Choose the NVIDIA GPU used by CUDA-based TTS and speech review models. "
                "Changing it releases loaded models before the next use.",
            )
        )
        gpu_help.setObjectName("helperLabel")
        gpu_help.setWordWrap(True)
        gpu_form = QFormLayout()
        self.gpu_device_combo = QComboBox()
        self.gpu_device_combo.setAccessibleName(
            self.tr("gpu_device", "GPU device")
        )
        self.gpu_device_combo.addItem(
            self.tr("gpu_automatic", "Automatic (first available GPU)"),
            AUTO_GPU_DEVICE,
        )
        selectable_gpus = selectable_nvidia_gpus(self.gpu_detection_result)
        for gpu in selectable_gpus:
            parts = [f"GPU {gpu.index}: {gpu.name}"]
            if gpu.memory_total_gb is not None:
                parts.append(f"{gpu.memory_total_gb:.1f} GB VRAM")
            self.gpu_device_combo.addItem(" · ".join(parts), str(gpu.index))
        if (
            self.gpu_device_selection != AUTO_GPU_DEVICE
            and self.gpu_device_combo.findData(self.gpu_device_selection) < 0
        ):
            self.gpu_device_combo.addItem(
                self.tr(
                    "gpu_not_detected",
                    "GPU {index} (not detected)",
                    index=self.gpu_device_selection,
                ),
                self.gpu_device_selection,
            )
        self._select_combo_data(self.gpu_device_combo, self.gpu_device_selection)
        self.gpu_device_combo.setEnabled(
            bool(selectable_gpus)
            or self.gpu_device_selection != AUTO_GPU_DEVICE
        )
        gpu_form.addRow(self.tr("gpu_device", "GPU device"), self.gpu_device_combo)
        gpu_layout.addWidget(gpu_help)
        gpu_layout.addLayout(gpu_form)
        if not selectable_gpus:
            unavailable = QLabel(
                self.tr(
                    "gpu_selection_unavailable",
                    "No selectable NVIDIA CUDA GPU was detected. Automatic mode remains active.",
                )
            )
            unavailable.setObjectName("helperLabel")
            unavailable.setWordWrap(True)
            gpu_layout.addWidget(unavailable)
        self.gpu_device_combo.currentIndexChanged.connect(
            self._on_gpu_device_changed
        )

        self.speed_spin = QDoubleSpinBox()
        self.speed_spin.setRange(0.5, 2.0)
        self.speed_spin.setSingleStep(0.05)
        self.speed_spin.setDecimals(2)
        self.speed_spin.setSuffix("x")

        self.split_combo = QComboBox()
        self.split_combo.addItem(
            ui_icon("file"),
            self.tr("split_safe", "Split by safe chunks"),
            "safe_chunks",
        )

        self.audio_format_combo = QComboBox()
        for format_spec in AUDIO_FORMATS.values():
            self.audio_format_combo.addItem(
                ui_icon("save"),
                format_spec.label,
                format_spec.id,
            )
        self.audio_quality_combo = QComboBox()
        self.audio_format_combo.currentIndexChanged.connect(
            self._refresh_audio_quality_choices
        )
        self._refresh_audio_quality_choices()

        self.editor_highlighting_checkbox = QCheckBox(
            self.tr("editor_syntax_highlighting", "Highlight markup commands in editor")
        )
        self.editor_highlighting_checkbox.toggled.connect(
            self._set_editor_highlighting_enabled
        )
        self.markup_toolbar_checkbox = QCheckBox(
            self.tr("show_markup_toolbar", "Show markup toolbar")
        )
        self.markup_toolbar_checkbox.toggled.connect(self._set_markup_toolbar_visible)
        self.markup_corrector_checkbox = QCheckBox(
            self.tr("markup_corrector_enabled", "Markup corrector enabled")
        )
        self.markup_corrector_checkbox.toggled.connect(
            self._set_markup_corrector_enabled
        )

        preferences = output_preferences(self.settings)
        output_path = preferences["output_dir"]
        self.output_mode_combo = QComboBox()
        self.output_mode_combo.addItem(self.tr("output_relative", "Relative to project folder"), "relative")
        self.output_mode_combo.addItem(self.tr("output_absolute", "Absolute folder"), "absolute")
        self.output_mode_combo.setCurrentIndex(0 if preferences["output_dir_mode"] == "relative" else 1)
        self.output_picker = PathPicker(
            self.tr("browse", "Browse"),
            output_path,
        )
        self.output_picker.browse_button.clicked.disconnect()
        self.output_picker.browse_button.clicked.connect(self._browse_output_folder)
        self.output_mode_combo.currentIndexChanged.connect(self._on_output_mode_changed)
        self.output_picker.path_edit.editingFinished.connect(self._commit_output_preferences)
        self.save_next_to_source_checkbox = QCheckBox(
            self.tr("save_next_to_source", "Save audio next to the imported document")
        )
        self.use_source_filename_checkbox = QCheckBox(
            self.tr("use_source_filename", "Use the imported filename as the audio base name")
        )
        self.normalize_checkbox = QCheckBox(
            self.tr("normalize_clean_audio", "Normalize clean narration")
        )
        normalize_help = QLabel(
            self.tr(
                "normalize_clean_audio_help",
                "Uses FFmpeg loudness normalization (-16 LUFS) when encoding the clean narration. "
                "It helps segments feel more even in perceived volume, but it is not a full studio compressor.",
            )
        )
        normalize_help.setObjectName("helperLabel")
        normalize_help.setWordWrap(True)
        self.open_folder_checkbox = QCheckBox(
            self.tr("open_output", "Open output folder when finished")
        )
        self.podcast_enabled_checkbox = QCheckBox(
            self.tr("create_podcast_mix", "Create podcast mix")
        )
        self.background_enabled_checkbox = QCheckBox(
            self.tr("background_music", "Background music")
        )
        self.background_picker = FilePicker(
            self.tr("browse", "Browse"),
            self.tr("audio_files", "Audio files (*.mp3 *.wav)"),
        )

        narration_form.addRow(self.tr("voice_speed", "Voice speed"), self.speed_spin)
        narration_form.addRow(
            self.tr("audio_format", "Audio format"),
            self.audio_format_combo,
        )
        narration_form.addRow(
            self.tr("audio_quality", "Quality"),
            self.audio_quality_combo,
        )
        narration_form.addRow(
            self.tr("output_folder", "Output folder"),
            self.output_picker,
        )
        narration_form.insertRow(narration_form.rowCount() - 1,
            self.tr("output_folder_mode", "Output folder mode"), self.output_mode_combo)
        output_help = QLabel(self.tr(
            "output_folder_help", "Relative paths (for example exports or audio/final) follow the project when it is renamed."))
        output_help.setWordWrap(True)
        output_help.setObjectName("helperLabel")
        narration_form.addRow("", output_help)
        narration_form.addRow("", self.save_next_to_source_checkbox)
        narration_form.addRow("", self.use_source_filename_checkbox)
        narration_form.addRow("", self.normalize_checkbox)
        narration_form.addRow("", normalize_help)

        editor_form.addRow("", self.editor_highlighting_checkbox)
        editor_form.addRow("", self.markup_toolbar_checkbox)
        editor_form.addRow("", self.markup_corrector_checkbox)

        cache_group = QGroupBox(
            self.tr("temporary_audio_cache", "Temporary audio cache")
        )
        cache_layout = QVBoxLayout(cache_group)
        cache_layout.setSpacing(8)
        cache_help = QLabel(
            self.tr(
                "temporary_audio_cache_help",
                "Segment WAV files are kept for review and regeneration. "
                "You can delete them after the final mix to free disk space.",
            )
        )
        cache_help.setObjectName("helperLabel")
        cache_help.setWordWrap(True)
        self.auto_delete_segment_wavs_checkbox = QCheckBox(
            self.tr(
                "auto_delete_segment_wavs_after_mix",
                "Delete segment WAV cache after rendering the full mix",
            )
        )
        self.wav_cache_stats_label = QLabel("")
        self.wav_cache_stats_label.setObjectName("helperLabel")
        cleanup_buttons = QHBoxLayout()
        self.cleanup_current_wavs_button = QPushButton(
            self.tr("cleanup_current_project_wavs", "Clean current project WAVs")
        )
        self.cleanup_current_wavs_button.setIcon(ui_icon("delete"))
        self.cleanup_current_wavs_button.clicked.connect(
            self._cleanup_current_project_wavs
        )
        self.cleanup_all_wavs_button = QPushButton(
            self.tr("cleanup_all_project_wavs", "Clean all project WAVs")
        )
        self.cleanup_all_wavs_button.setIcon(ui_icon("delete"))
        self.cleanup_all_wavs_button.clicked.connect(self._cleanup_all_project_wavs)
        self.cleanup_temp_audio_button = QPushButton(
            self.tr("cleanup_abandoned_temp_audio", "Clean abandoned temp audio")
        )
        self.cleanup_temp_audio_button.setIcon(ui_icon("delete"))
        self.cleanup_temp_audio_button.clicked.connect(
            self._cleanup_abandoned_temp_audio
        )
        cleanup_buttons.addWidget(self.cleanup_current_wavs_button)
        cleanup_buttons.addWidget(self.cleanup_all_wavs_button)
        cleanup_buttons.addWidget(self.cleanup_temp_audio_button)
        cleanup_buttons.addStretch(1)
        cache_layout.addWidget(cache_help)
        cache_layout.addWidget(self.auto_delete_segment_wavs_checkbox)
        cache_layout.addWidget(self.wav_cache_stats_label)
        cache_layout.addLayout(cleanup_buttons)

        storage_group = QGroupBox(
            self.tr("ai_asset_storage", "AI model storage")
        )
        storage_layout = QVBoxLayout(storage_group)
        storage_layout.setSpacing(8)
        storage_help = QLabel(
            self.tr(
                "ai_asset_storage_help",
                "Downloaded models, engine dependencies, voice files, and caches are kept here. "
                "Choose a folder on another drive to keep large AI assets off the system drive.",
            )
        )
        storage_help.setObjectName("helperLabel")
        storage_help.setWordWrap(True)
        self.ai_asset_location_edit = QLineEdit()
        self.ai_asset_location_edit.setReadOnly(True)
        self.ai_asset_location_edit.setText(str(large_assets_root()))
        storage_buttons = QHBoxLayout()
        self.change_ai_asset_location_button = QPushButton(
            self.tr("change_location", "Change location")
        )
        self.change_ai_asset_location_button.setIcon(ui_icon("folder"))
        self.change_ai_asset_location_button.clicked.connect(
            self._change_ai_asset_location
        )
        self.open_ai_asset_location_button = QPushButton(
            self.tr("open_folder", "Open folder")
        )
        self.open_ai_asset_location_button.setIcon(ui_icon("folder"))
        self.open_ai_asset_location_button.clicked.connect(
            self._open_ai_asset_location
        )
        storage_buttons.addWidget(self.change_ai_asset_location_button)
        storage_buttons.addWidget(self.open_ai_asset_location_button)
        storage_buttons.addStretch(1)
        storage_layout.addWidget(storage_help)
        storage_layout.addWidget(self.ai_asset_location_edit)
        storage_layout.addLayout(storage_buttons)

        projects_group = QGroupBox(self.tr("projects_folder", "Projects folder"))
        projects_layout = QVBoxLayout(projects_group)
        projects_help = QLabel(self.tr(
            "projects_folder_help",
            "New projects are saved automatically in a subfolder here. "
            "Use Save As to choose another location.",
        ))
        projects_help.setObjectName("helperLabel")
        projects_help.setWordWrap(True)
        self.projects_picker = PathPicker(
            self.tr("browse", "Browse"), str(self._default_project_parent())
        )
        self.projects_picker.path_changed.connect(self._on_projects_folder_changed)
        projects_layout.addWidget(projects_help)
        projects_layout.addWidget(self.projects_picker)

        reset_group = QGroupBox(
            self.tr("reset_settings_group", "Reset settings")
        )
        reset_layout = QHBoxLayout(reset_group)
        reset_help = QLabel(
            self.tr(
                "reset_settings_description",
                "Restore application preferences to their safe defaults. "
                "Downloaded models, voices, projects, music, and generated audio are not deleted.",
            )
        )
        reset_help.setObjectName("helperLabel")
        reset_help.setWordWrap(True)
        self.reset_settings_button = QPushButton(
            self.tr("reset_settings_button", "Restore defaults")
        )
        self.reset_settings_button.setIcon(ui_icon("refresh"))
        self.reset_settings_button.clicked.connect(self._reset_settings_to_defaults)
        reset_layout.addWidget(reset_help, 1)
        reset_layout.addWidget(self.reset_settings_button)

        grid.addWidget(self.gpu_settings_group, 0, 0, 1, 2)
        grid.addWidget(narration_group, 1, 0)
        grid.addWidget(editor_group, 1, 1)
        grid.addWidget(cache_group, 2, 0, 1, 2)
        grid.addWidget(storage_group, 3, 0, 1, 2)
        grid.addWidget(projects_group, 4, 0, 1, 2)
        grid.addWidget(reset_group, 5, 0, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(widget)
        self.general_settings_scroll = scroll
        return scroll

    def _on_gpu_device_changed(self, _index: int) -> None:
        if self._restoring_settings:
            return
        selection = normalize_gpu_device(self.gpu_device_combo.currentData())
        if selection == self.gpu_device_selection:
            return
        if self._gpu_change_in_progress():
            self.gpu_device_combo.blockSignals(True)
            self._select_combo_data(self.gpu_device_combo, self.gpu_device_selection)
            self.gpu_device_combo.blockSignals(False)
            QMessageBox.warning(
                self,
                self.tr("gpu_change_busy_title", "GPU is busy"),
                self.tr(
                    "gpu_change_busy_message",
                    "Wait for generation, installation, preview, or verification to finish before changing GPU.",
                ),
            )
            return

        previous_selection = self.gpu_device_selection
        server_was_running = self.engine_host_client.health(timeout=0.25)
        self._unload_faster_whisper()
        self._unload_preloaded_tts_engine(log_message=False)
        if server_was_running and not self.engine_host_client.shutdown():
            self.gpu_device_combo.blockSignals(True)
            self._select_combo_data(self.gpu_device_combo, previous_selection)
            self.gpu_device_combo.blockSignals(False)
            QMessageBox.warning(
                self,
                self.tr("gpu_change_failed_title", "Could not change GPU"),
                self.tr(
                    "gpu_change_failed_message",
                    "The shared engine host could not be stopped. Close active MCP clients and try again.",
                ),
            )
            return

        self.host_loaded_tts_engine_ids.clear()
        self.loaded_tts_engine_id = None
        self.gpu_device_selection = configure_gpu_device(
            selection,
            self.gpu_detection_result,
        )
        self.settings["gpu_device_index"] = self.gpu_device_selection
        self.settings_manager.save()
        if server_was_running:
            try:
                self.local_server_controller.start()
            except Exception as exc:
                self.log_view.append_event(f"Local server restart warning: {exc}")
        self._refresh_all_engine_status()
        selected_gpu = selected_nvidia_gpu(
            self.gpu_detection_result,
            self.gpu_device_selection,
        )
        selected_name = (
            selected_gpu.name
            if selected_gpu is not None
            else self.tr(
                "gpu_not_detected",
                "GPU {index} (not detected)",
                index=self.gpu_device_selection,
            )
        )
        message = self.tr(
            "gpu_changed",
            "GPU changed to {gpu}. It will be used the next time a model is loaded.",
            gpu=selected_name,
        )
        self.statusBar().showMessage(message, 6000)
        self.log_view.append_event(message)

    def _gpu_change_in_progress(self) -> bool:
        thread_names = (
            "worker_thread",
            "preload_thread",
            "whisper_preload_thread",
            "verification_thread",
            "segment_regeneration_thread",
            "kokoro_python_thread",
            "kokoro_python_preview_thread",
            "chatterbox_thread",
            "chatterbox_preview_thread",
            "qwen_thread",
            "qwen_preview_thread",
            "indextts_thread",
            "audiocpp_thread",
            "omnivoice_thread",
            "omnivoice_preview_thread",
            "f5_russian_thread",
            "f5_russian_preview_thread",
            "russian_normalization_thread",
            "russian_normalization_preview_thread",
        )
        return any(getattr(self, name, None) is not None for name in thread_names)

    def _set_editor_highlighting_enabled(self, enabled: bool) -> None:
        if hasattr(self, "markup_highlighter"):
            self.markup_highlighter.set_enabled(enabled)
        if hasattr(self, "normalized_markup_highlighter"):
            self.normalized_markup_highlighter.set_enabled(enabled)

    def _change_ai_asset_location(self) -> None:
        if self.asset_storage_thread is not None:
            return
        if (
            self.worker_thread is not None
            or self._tts_engine_install_in_progress()
            or (hasattr(self, "video_storyboard_settings") and self.video_storyboard_settings.installation_active())
        ):
            QMessageBox.warning(
                self,
                self.tr("storage_busy_title", "AI assets are busy"),
                self.tr(
                    "storage_busy_message",
                    "Wait for generation or engine installation to finish before changing the storage location.",
                ),
            )
            return
        current_root = large_assets_root().resolve()
        initial_base = current_root.parent
        selected = QFileDialog.getExistingDirectory(
            self,
            self.tr("select_storage_folder", "Select LocalText2Voice storage folder"),
            str(initial_base),
        )
        if not selected:
            return
        selected_base = Path(selected).expanduser().resolve()
        destination = AssetStorageManager.assets_root_for(selected_base)
        if destination == current_root:
            return
        answer = QMessageBox.question(
            self,
            self.tr("move_ai_assets_title", "Move AI assets"),
            self.tr(
                "move_ai_assets_message",
                "LocalText2Voice will copy installed models, engine dependencies, voices, and download caches to:\n\n"
                "{destination}\n\nThe shared engine host will stop and loaded AI models will be released first. "
                "The old copies are removed only after the new location is verified. Continue?",
                destination=str(destination),
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return

        self._unload_faster_whisper()
        self._unload_preloaded_tts_engine(log_message=False)
        if not self.engine_host_client.shutdown():
            self._show_error(
                self.tr("storage_move_failed", "Storage move failed"),
                self.tr(
                    "storage_host_stop_failed",
                    "The shared engine host could not be stopped. Close MCP clients and try again.",
                ),
            )
            return
        self.host_loaded_tts_engine_ids.clear()
        self.loaded_tts_engine_id = None

        manager = AssetStorageManager()
        thread = QThread(self)
        worker = AssetStorageMoveWorker(manager, selected_base)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_ai_asset_move_progress)
        worker.finished.connect(self._on_ai_asset_move_finished)
        worker.failed.connect(self._on_ai_asset_move_failed)
        worker.cancelled.connect(self._on_ai_asset_move_cancelled)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_ai_asset_move_worker)

        dialog = QProgressDialog(
            self.tr("preparing_storage_move", "Preparing AI asset move..."),
            self.tr("cancel", "Cancel"),
            0,
            100,
            self,
        )
        dialog.setWindowTitle(self.tr("move_ai_assets_title", "Move AI assets"))
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.setMinimumDuration(0)
        dialog.canceled.connect(worker.request_cancel)
        self.asset_storage_manager = manager
        self.asset_storage_worker = worker
        self.asset_storage_thread = thread
        self.asset_storage_progress_dialog = dialog
        dialog.show()
        thread.start()

    def _on_ai_asset_move_progress(
        self,
        current: int,
        total: int,
        message: str,
    ) -> None:
        dialog = self.asset_storage_progress_dialog
        if dialog is None:
            return
        percent = int((current / total) * 100) if total else 0
        dialog.setValue(max(0, min(100, percent)))
        dialog.setLabelText(message)

    def _on_ai_asset_move_finished(self, result: object) -> None:
        if not isinstance(result, AssetTransferResult):
            self._on_ai_asset_move_failed("The storage worker returned an invalid result.")
            return
        committed = False
        settings_before_move = deepcopy(self.settings)
        try:
            storage = self.settings.setdefault("storage", {})
            if not isinstance(storage, dict):
                storage = {}
                self.settings["storage"] = storage
            previous_roots = storage.get("previous_roots", [])
            if not isinstance(previous_roots, list):
                previous_roots = []
            previous_roots.append(str(result.previous_assets_root))
            storage["previous_roots"] = list(dict.fromkeys(previous_roots))[-8:]
            storage["base_dir"] = str(result.base_dir)
            self._relocate_selected_asset_paths(
                result.previous_assets_root,
                result.assets_root,
            )
            self.settings_manager.save(self.settings)
            committed = True
            self._reload_asset_managers()
            AssetStorageManager.cleanup_sources(result)
        except Exception as exc:
            if not committed:
                self.settings.clear()
                self.settings.update(settings_before_move)
                marker = result.assets_root / ".localtext2voice-assets.json"
                if marker.is_file():
                    shutil.rmtree(result.assets_root, ignore_errors=True)
            self._on_ai_asset_move_failed(str(exc))
            return
        if self.asset_storage_progress_dialog is not None:
            self.asset_storage_progress_dialog.setValue(100)
            self.asset_storage_progress_dialog.close()
        self.ai_asset_location_edit.setText(str(result.assets_root))
        self.log_view.append_event(
            self.tr(
                "ai_assets_moved",
                "AI assets now use: {path}",
                path=str(result.assets_root),
            )
        )
        QMessageBox.information(
            self,
            self.tr("move_ai_assets_title", "Move AI assets"),
            self.tr(
                "ai_assets_move_complete",
                "The AI asset location was changed successfully. Future engine and voice downloads will use the new folder.",
            ),
        )

    def _on_ai_asset_move_failed(self, message: str) -> None:
        if self.asset_storage_progress_dialog is not None:
            self.asset_storage_progress_dialog.close()
        self.log_view.append_event(f"AI asset storage failed: {message}")
        self._show_error(
            self.tr("storage_move_failed", "Storage move failed"),
            message,
        )

    def _on_ai_asset_move_cancelled(self) -> None:
        if self.asset_storage_progress_dialog is not None:
            self.asset_storage_progress_dialog.close()
        self.log_view.append_event(
            self.tr("storage_move_cancelled", "AI asset move cancelled.")
        )

    def _clear_ai_asset_move_worker(self) -> None:
        self.asset_storage_worker = None
        self.asset_storage_thread = None
        self.asset_storage_progress_dialog = None

    def _reload_asset_managers(self) -> None:
        self.audiocpp_manager = AudioCppManager()
        self.kokoro_python_manager = KokoroPythonManager()
        self.chatterbox_manager = ChatterboxManager()
        self.chatterbox_reference_voice_manager = ChatterboxReferenceVoiceManager()
        self.qwen_manager = QwenManager()
        self.indextts_manager = IndexTTSManager()
        self.omnivoice_manager = OmniVoiceManager()
        self.f5_russian_manager = F5RussianManager()
        self.faster_whisper_manager = FasterWhisperManager()
        gallery_settings = self.settings.get("voice_gallery", {})
        self.voice_gallery_manager = VoiceGalleryManager(
            catalog_url=str(
                gallery_settings.get("catalog_url") or DEFAULT_GALLERY_CATALOG_URL
            ),
            local_catalog_path=str(gallery_settings.get("local_catalog_path", "")),
        )
        self.voice_gallery_manager.ensure_seed_loaded()
        self._refresh_all_engine_status()
        self._refresh_whisper_status()
        self._refresh_voices_page()

    def _migrate_legacy_duplicate_asset_root(self) -> None:
        """Recover models and imported voices saved by older ``data\\data`` builds."""
        assets_root = large_assets_root()
        legacy_root = AssetStorageManager.legacy_duplicate_root(assets_root)
        if legacy_root is None:
            return
        dialog = QProgressDialog(
            self.tr(
                "legacy_assets_migration_start",
                "Migrating assets from a previous LocalText2Voice installation...",
            ),
            self.tr("cancel", "Cancel"),
            0,
            100,
            self,
        )
        dialog.setWindowTitle(
            self.tr("legacy_assets_migration_title", "Migrating previous installation")
        )
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.setAutoClose(False)
        dialog.setMinimumDuration(0)
        dialog.show()
        cancel_token = threading.Event()
        dialog.canceled.connect(cancel_token.set)
        last_message = ""

        def progress(current: int, total: int, message: str) -> None:
            nonlocal last_message
            percentage = int((current / total) * 100) if total else 0
            dialog.setValue(max(0, min(100, percentage)))
            dialog.setLabelText(message)
            if message != last_message:
                self.log_view.append_event(f"Legacy asset migration: {message}")
                last_message = message
            QApplication.processEvents()

        try:
            result = AssetStorageManager.migrate_legacy_duplicate_root(
                assets_root,
                progress_callback=progress,
                cancel_token=cancel_token,
            )
        except AssetStorageCancelled:
            dialog.close()
            self.log_view.append_event("Legacy asset migration cancelled.")
            return
        except Exception as exc:
            dialog.close()
            self.log_view.append_event(f"Legacy asset migration failed: {exc}")
            self._show_error(
                self.tr("legacy_assets_migration_title", "Migrating previous installation"),
                str(exc),
            )
            return
        dialog.setValue(100)
        dialog.close()
        if result is None:
            return
        self._relocate_selected_asset_paths(result.source_root, result.assets_root)
        self._reload_asset_managers()
        relocated_rows = self.voice_gallery_manager.relocate_paths(
            result.source_root,
            result.assets_root,
        )
        self._save_settings()
        self._refresh_voices_page()
        self.log_view.append_event(
            "Legacy asset migration completed: "
            f"{result.copied_files} file(s) copied, {relocated_rows} gallery voice(s) updated. "
            "The original data\\data folder was kept as a backup."
        )

    def _relocate_selected_asset_paths(
        self,
        previous_root: Path,
        assets_root: Path,
    ) -> None:
        for section_name, field_name in (
            ("chatterbox", "reference_audio_path"),
            ("qwen", "reference_audio_path"),
            ("indextts", "reference_audio_path"),
            ("indextts", "emo_audio_prompt"),
            ("omnivoice", "reference_audio_path"),
            ("f5_russian", "reference_audio_path"),
            ("voice_gallery", "local_catalog_path"),
        ):
            section = self.settings.get(section_name)
            if not isinstance(section, dict):
                continue
            value = str(section.get(field_name, "") or "").strip()
            if not value:
                continue
            try:
                relative = Path(value).expanduser().resolve().relative_to(
                    previous_root.resolve()
                )
            except (OSError, ValueError):
                continue
            relocated = str(assets_root / relative)
            section[field_name] = relocated
            if section_name == "chatterbox":
                self.chatterbox_reference_picker.set_path(relocated)
            elif section_name == "qwen":
                self.qwen_reference_picker.set_path(relocated)
            elif section_name == "indextts" and field_name in self.indextts_fields:
                self.indextts_fields[field_name].set_path(relocated)
            elif section_name == "omnivoice":
                self.omnivoice_reference_picker.set_path(relocated)
            elif section_name == "f5_russian":
                self.f5_russian_reference_picker.set_path(relocated)

    def _open_ai_asset_location(self) -> None:
        root = large_assets_root()
        try:
            root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._show_error(
                self.tr("open_folder", "Open folder"),
                str(exc),
            )
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(root.resolve())))

    def _set_markup_corrector_enabled(self, enabled: bool) -> None:
        if hasattr(self, "markup_highlighter"):
            self.markup_highlighter.set_corrector_enabled(enabled)

    def _set_markup_toolbar_visible(self, visible: bool) -> None:
        self.settings["show_markup_toolbar"] = bool(visible)
        if hasattr(self, "markup_toolbar"):
            self.markup_toolbar.setVisible(bool(visible))
        if hasattr(self, "markup_toolbar_checkbox"):
            self.markup_toolbar_checkbox.blockSignals(True)
            self.markup_toolbar_checkbox.setChecked(bool(visible))
            self.markup_toolbar_checkbox.blockSignals(False)
        if hasattr(self, "markup_toolbar_action"):
            self.markup_toolbar_action.blockSignals(True)
            self.markup_toolbar_action.setChecked(bool(visible))
            self.markup_toolbar_action.blockSignals(False)

    def _build_advanced_settings(self) -> QWidget:
        widget = QWidget()
        grid = QGridLayout(widget)
        grid.setContentsMargins(16, 16, 16, 16)
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(12)

        pause_group = QGroupBox(
            self.tr("natural_pauses", "Natural paragraph pauses")
        )
        pause_form = QFormLayout(pause_group)
        self.adaptive_pause_checkbox = QCheckBox(
            self.tr(
                "adaptive_pause",
                "Adapt pause to paragraph length and reading rhythm",
            )
        )
        pause_form.addRow("", self.adaptive_pause_checkbox)
        self.group_short_dialogue_checkbox = QCheckBox(
            self.tr("group_short_dialogue", "Group short dialogue turns")
        )
        self.group_short_dialogue_checkbox.setToolTip(self.tr(
            "group_short_dialogue_help",
            "Group short dialogue turns and suppress added silence before and after "
            "quoted or dash-led speech, including voice changes. This takes priority over pause settings and markup pauses.",
        ))
        pause_form.addRow("", self.group_short_dialogue_checkbox)

        paragraph_pause_row = QWidget()
        paragraph_pause_layout = QHBoxLayout(paragraph_pause_row)
        paragraph_pause_layout.setContentsMargins(0, 0, 0, 0)
        paragraph_pause_layout.setSpacing(6)
        self.paragraph_pause_min_spin = self._seconds_spin(0.45)
        self.paragraph_pause_max_spin = self._seconds_spin(0.90)
        self.paragraph_pause_min_spin.valueChanged.connect(
            self.paragraph_pause_max_spin.setMinimum
        )
        paragraph_pause_layout.addWidget(self.paragraph_pause_min_spin)
        paragraph_pause_layout.addWidget(QLabel(self.tr("to", "to")))
        paragraph_pause_layout.addWidget(self.paragraph_pause_max_spin)
        pause_form.addRow(
            self.tr("base_paragraph_pause", "Base paragraph pause"),
            paragraph_pause_row,
        )

        self.paragraph_length_reference_spin = QSpinBox()
        self.paragraph_length_reference_spin.setRange(50, 5000)
        self.paragraph_length_reference_spin.setSuffix(
            self.tr("characters_suffix", " chars")
        )
        self.paragraph_length_extra_spin = self._seconds_spin(0.65)
        pause_form.addRow(
            self.tr("long_paragraph_reference", "Long paragraph reference"),
            self.paragraph_length_reference_spin,
        )
        pause_form.addRow(
            self.tr("long_paragraph_extra", "Extra pause after long paragraph"),
            self.paragraph_length_extra_spin,
        )

        self.periodic_pause_every_spin = QSpinBox()
        self.periodic_pause_every_spin.setRange(0, 100)
        self.periodic_pause_every_spin.setSpecialValueText(
            self.tr("disabled", "Disabled")
        )
        periodic_pause_row = QWidget()
        periodic_pause_layout = QHBoxLayout(periodic_pause_row)
        periodic_pause_layout.setContentsMargins(0, 0, 0, 0)
        periodic_pause_layout.setSpacing(6)
        self.periodic_pause_min_spin = self._seconds_spin(0.35)
        self.periodic_pause_max_spin = self._seconds_spin(0.75)
        self.periodic_pause_min_spin.valueChanged.connect(
            self.periodic_pause_max_spin.setMinimum
        )
        periodic_pause_layout.addWidget(self.periodic_pause_min_spin)
        periodic_pause_layout.addWidget(QLabel(self.tr("to", "to")))
        periodic_pause_layout.addWidget(self.periodic_pause_max_spin)
        pause_form.addRow(
            self.tr("periodic_pause_every", "Extra pause every N paragraphs"),
            self.periodic_pause_every_spin,
        )
        pause_form.addRow(
            self.tr("periodic_pause_duration", "Periodic extra pause"),
            periodic_pause_row,
        )

        podcast_group = QGroupBox(
            self.tr("podcast_mix_settings", "Podcast mix")
        )
        podcast_form = QFormLayout(podcast_group)
        self.background_loop_checkbox = QCheckBox(
            self.tr("loop_background", "Loop background during narration")
        )
        self.voice_volume_db_spin = self._db_spin(-12.0, 6.0, 0.0)
        self.background_volume_spin = self._db_spin(-36.0, 0.0, -7.0)
        self.voice_start_offset_spin = self._milliseconds_spin(
            -300000,
            300000,
            2000,
        )
        self.music_tail_spin = self._milliseconds_spin(0, 600000, 2000)
        self.fade_in_spin = self._seconds_spin(1.0)
        self.fade_out_spin = self._seconds_spin(1.0)
        self.podcast_gap_spin = self._seconds_spin(0.5)
        self.podcast_normalize_checkbox = QCheckBox(
            self.tr("normalize_podcast", "Normalize podcast output to -16 LUFS")
        )
        self.podcast_ducking_checkbox = QCheckBox(
            self.tr(
                "enable_ducking",
                "Lower background music while narration is speaking",
            )
        )
        self.ducking_strength_combo = QComboBox()
        self.ducking_strength_combo.addItem(self.tr("ducking_low", "Low"), "low")
        self.ducking_strength_combo.addItem(
            self.tr("ducking_medium", "Medium"),
            "medium",
        )
        self.ducking_strength_combo.addItem(self.tr("ducking_high", "High"), "high")
        podcast_form.addRow("", self.background_loop_checkbox)
        podcast_form.addRow(
            self.tr("voice_volume", "Voice volume"),
            self.voice_volume_db_spin,
        )
        podcast_form.addRow(
            self.tr("music_volume", "Music volume"),
            self.background_volume_spin,
        )
        podcast_form.addRow(
            self.tr("voice_start_offset", "Voice start offset"),
            self.voice_start_offset_spin,
        )
        podcast_form.addRow(
            self.tr("music_tail", "Music after voice"),
            self.music_tail_spin,
        )
        podcast_form.addRow(
            self.tr("music_fade_in", "Music fade in"),
            self.fade_in_spin,
        )
        podcast_form.addRow(
            self.tr("music_fade_out", "Music fade out"),
            self.fade_out_spin,
        )
        podcast_form.addRow(
            self.tr("podcast_gap", "Silence between sections"),
            self.podcast_gap_spin,
        )
        podcast_form.addRow("", self.podcast_normalize_checkbox)
        podcast_form.addRow("", self.podcast_ducking_checkbox)
        podcast_form.addRow(
            self.tr("ducking_strength", "Ducking strength"),
            self.ducking_strength_combo,
        )

        splitting_group = QGroupBox(
            self.tr("text_splitting_settings", "Text splitting")
        )
        splitting_form = QFormLayout(splitting_group)
        splitting_form.setSpacing(10)
        self.chunk_size_spin = QSpinBox()
        self.chunk_size_spin.setRange(MIN_CHUNK_SIZE, MAX_CHUNK_SIZE)
        self.chunk_size_spin.setSingleStep(20)
        self.chunk_size_spin.setSuffix(self.tr("characters_suffix", " chars"))
        self.chatterbox_chunk_size_spin = self._engine_chunk_spin()
        self.qwen_chunk_size_spin = self._engine_chunk_spin()
        self.omnivoice_chunk_size_spin = self._engine_chunk_spin()
        self.kokoro_chunk_size_spin = self._engine_chunk_spin()
        self.piper_chunk_size_spin = self._engine_chunk_spin()
        self.indextts_chunk_size_spin = self._engine_chunk_spin()
        self.audiocpp_chunk_size_spin = self._engine_chunk_spin()
        self.breeze_chunk_size_spin = self._engine_chunk_spin()
        self.cosyvoice3_chunk_size_spin = self._engine_chunk_spin()
        self.voxcpm_chunk_size_spin = self._engine_chunk_spin()
        self.fish_chunk_size_spin = self._engine_chunk_spin()
        self.f5_russian_chunk_size_spin = self._engine_chunk_spin()
        splitting_form.addRow(
            self.tr("default_chunk_size", "Default chunk size"),
            self.chunk_size_spin,
        )
        splitting_form.addRow(
            self.tr("piper_chunk_size", "Piper maximum"),
            self.piper_chunk_size_spin,
        )
        splitting_form.addRow(
            self.tr("kokoro_chunk_size", "Kokoro maximum"),
            self.kokoro_chunk_size_spin,
        )
        splitting_form.addRow(
            self.tr("chatterbox_chunk_size", "Chatterbox maximum"),
            self.chatterbox_chunk_size_spin,
        )
        splitting_form.addRow(
            self.tr("qwen_chunk_size", "Qwen maximum"),
            self.qwen_chunk_size_spin,
        )
        splitting_form.addRow(
            self.tr("omnivoice_chunk_size", "OmniVoice maximum"),
            self.omnivoice_chunk_size_spin,
        )
        splitting_form.addRow(
            self.tr("f5_russian_chunk_size", "F5-TTS Russian maximum"),
            self.f5_russian_chunk_size_spin,
        )
        splitting_form.addRow("IndexTTS-2.5", self.indextts_chunk_size_spin)
        splitting_form.addRow("Higgs Audio v3", self.audiocpp_chunk_size_spin)
        splitting_form.addRow("Fish Audio S2 Pro", self.fish_chunk_size_spin)
        splitting_form.addRow("Breeze TTS 2", self.breeze_chunk_size_spin)
        splitting_form.addRow("CosyVoice3", self.cosyvoice3_chunk_size_spin)
        splitting_form.addRow("VoxCPM 2", self.voxcpm_chunk_size_spin)

        libraries_group = QGroupBox(
            self.tr("audio_library_folders", "Audio library folders")
        )
        libraries_form = QFormLayout(libraries_group)
        self.music_library_picker = PathPicker(self.tr("browse", "Browse"))
        self.sfx_library_picker = PathPicker(self.tr("browse", "Browse"))
        libraries_form.addRow(
            self.tr("background_music_folder", "Background music folder"),
            self.music_library_picker,
        )
        libraries_form.addRow(
            self.tr("sfx_folder", "Sound effects folder"),
            self.sfx_library_picker,
        )
        libraries_help = QLabel(
            self.tr(
                "audio_library_folders_help",
                "Relative paths are resolved from the application folder. PLAY searches both folders recursively when only a filename is given.",
            )
        )
        libraries_help.setObjectName("helperLabel")
        libraries_help.setWordWrap(True)
        libraries_form.addRow("", libraries_help)

        huggingface_group = QGroupBox("Hugging Face")
        huggingface_form = QFormLayout(huggingface_group)
        self.hf_token_edit = self._password_edit()
        self.hf_token_edit.setPlaceholderText("hf_...")
        self.hf_token_edit.editingFinished.connect(self._save_settings)
        huggingface_form.addRow(
            self.tr("hf_token_label", "Access token (optional)"), self.hf_token_edit
        )
        huggingface_help = QLabel(self.tr(
            "hf_token_help",
            "Use a read token for Hugging Face model downloads. Saved locally in config.json; "
            "applies to new download processes. Leave empty to use HF_TOKEN or an existing "
            "Hugging Face login in the engine's cache folder.",
        ))
        huggingface_help.setObjectName("helperLabel")
        huggingface_help.setWordWrap(True)
        huggingface_form.addRow(huggingface_help)

        grid.addWidget(huggingface_group, 0, 0, 1, 2)
        grid.addWidget(pause_group, 1, 0)
        grid.addWidget(podcast_group, 1, 1)
        grid.addWidget(splitting_group, 2, 0, 1, 2)
        grid.addWidget(libraries_group, 3, 0, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(widget)
        return scroll

    @staticmethod
    def _seconds_spin(value: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(0.0, 30.0)
        spin.setSingleStep(0.05)
        spin.setDecimals(2)
        spin.setSuffix(" s")
        spin.setValue(value)
        return spin

    def _engine_chunk_spin(self) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(MIN_CHUNK_SIZE, MAX_CHUNK_SIZE)
        spin.setSingleStep(20)
        spin.setSuffix(self.tr("characters_suffix", " chars"))
        return spin

    def _current_chunk_size(self, engine_id: str | None = None) -> int:
        default_size = sanitize_chunk_size(
            self.chunk_size_spin.value()
            if hasattr(self, "chunk_size_spin")
            else self.settings.get("chunk_size", DEFAULT_SETTINGS["chunk_size"])
        )
        engine = str(
            engine_id
            or (
                self.tts_engine_combo.currentData()
                if hasattr(self, "tts_engine_combo")
                else self.settings.get("tts_engine", "piper")
            )
            or "piper"
        )
        if engine == "audiocpp" and self._audiocpp_settings()["model"] != "higgs_audio_tts_4b_q8_0":
            engine = "audiocpp:" + self._audiocpp_settings()["model"]
        if engine.removeprefix("audiocpp:") in VOXCPM_MODELS:
            engine = "audiocpp:voxcpm2_q8_0"
        spin_map = {
            "piper": getattr(self, "piper_chunk_size_spin", None),
            "kokoro": getattr(self, "kokoro_chunk_size_spin", None),
            "chatterbox": getattr(self, "chatterbox_chunk_size_spin", None),
            "qwen": getattr(self, "qwen_chunk_size_spin", None),
            "omnivoice": getattr(self, "omnivoice_chunk_size_spin", None),
            "indextts": getattr(self, "indextts_chunk_size_spin", None),
            "audiocpp": getattr(self, "audiocpp_chunk_size_spin", None),
            "audiocpp:fish_audio_s2_pro_q8_0": getattr(self, "fish_chunk_size_spin", None),
            "audiocpp:breeze_tts_2_q8_0": getattr(self, "breeze_chunk_size_spin", None),
            "audiocpp:cosyvoice3_q8_0": getattr(self, "cosyvoice3_chunk_size_spin", None),
            "audiocpp:voxcpm2_q8_0": getattr(self, "voxcpm_chunk_size_spin", None),
            "f5_russian": getattr(self, "f5_russian_chunk_size_spin", None),
        }
        override = 0
        spin = spin_map.get(engine)
        if spin is not None:
            override = int(spin.value())
        else:
            overrides = self.settings.get("engine_chunk_sizes", {})
            if isinstance(overrides, dict):
                try:
                    override = int(overrides.get(engine, 0) or 0)
                except (TypeError, ValueError):
                    override = 0
        return sanitize_chunk_size(override, default_size) if override > 0 else default_size

    @staticmethod
    def _db_spin(
        minimum: float,
        maximum: float,
        value: float,
    ) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(minimum, maximum)
        spin.setSingleStep(0.5)
        spin.setDecimals(1)
        spin.setSuffix(" dB")
        spin.setValue(value)
        return spin

    @staticmethod
    def _milliseconds_spin(
        minimum: int,
        maximum: int,
        value: int,
    ) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setSingleStep(100)
        spin.setSuffix(" ms")
        spin.setValue(value)
        return spin

    def _build_log_panel(self) -> QWidget:
        widget = QFrame()
        widget.setObjectName("card")
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(16, 14, 16, 14)
        title = QLabel(self.tr("log", "Log"))
        title.setObjectName("sectionLabel")
        layout.addWidget(title)
        self.log_view = LogView()
        layout.addWidget(self.log_view)
        return widget

    def _apply_style(self) -> None:
        self.setPalette(theme_palette(self.ui_theme))
        style_sheet = """
            QMainWindow {
                background: #f8fafc;
            }
            QWidget {
                background: #f8fafc;
                color: #111827;
                font-family: "Segoe UI";
                font-size: 10pt;
            }
            QWidget#rootWidget {
                background: #f8fafc;
            }
            QWidget#contentArea {
                background: #f8fafc;
            }
            QWidget#appBody {
                background: #f8fafc;
            }
            QMenuBar#appMenuBar {
                background: #ffffff;
                border: none;
                border-bottom: 1px solid #e5eaf3;
                color: #374151;
                spacing: 2px;
                padding: 2px 8px;
                margin: 0;
            }
            QMenuBar#appMenuBar::item {
                background: transparent;
                border-radius: 6px;
                padding: 6px 10px;
                margin: 0 1px;
            }
            QMenuBar#appMenuBar::item:selected {
                background: #eef2f7;
                color: #111827;
            }
            QMenu {
                background: #ffffff;
                border: 1px solid #dbe3ef;
                border-radius: 8px;
                padding: 6px;
            }
            QMenu::item {
                padding: 7px 28px 7px 12px;
                border-radius: 6px;
            }
            QMenu::item:selected {
                background: #eef5ff;
                color: #1769ff;
            }
            QFrame#sidebar {
                background: #ffffff;
                border-right: 1px solid #e5e7eb;
            }
            QWidget#sidebarBrand,
            QFrame#sidebar QLabel {
                background: transparent;
            }
            QLabel#closeDot, QLabel#minDot, QLabel#maxDot {
                border-radius: 6px;
            }
            QLabel#closeDot { background: #ff5f57; }
            QLabel#minDot { background: #ffbd2e; }
            QLabel#maxDot { background: #28c840; }
            QLabel#sidebarTitleLabel {
                color: #111827;
                font-size: 13pt;
                font-weight: 700;
            }
            QLabel#sidebarSubtitleLabel {
                color: #7c8798;
                font-size: 8.5pt;
            }
            QPushButton#navButton {
                background: transparent;
                border: 1px solid transparent;
                border-radius: 8px;
                color: #1f2937;
                text-align: left;
                padding: 10px 12px;
                font-weight: 500;
            }
            QPushButton#navButton:hover {
                background: #f3f6fb;
            }
            QPushButton#navButton[active="true"] {
                background: #eef5ff;
                border-color: #cfe0ff;
                color: #1769ff;
                font-weight: 700;
            }
            QFrame#sidebarStatusCard {
                background: #ffffff;
                border: 1px solid #e5eaf3;
                border-radius: 10px;
            }
            QFrame#sidebar QLabel#engineStatusIcon {
                background: #1769ff;
                border-radius: 8px;
                padding: 6px;
            }
            QLabel#sidebarStatusTitle {
                color: #111827;
                font-weight: 700;
            }
            QLabel#sidebarStatusText, QLabel#sidebarReadyText {
                color: #6b7280;
                font-size: 8.5pt;
            }
            QLabel#sidebarReadyText {
                color: #16a34a;
            }
            QLabel#pageIconLabel {
                background: #1769ff;
                border-radius: 12px;
                padding: 8px;
            }
            QLabel#pageTitleLabel {
                color: #111827;
                font-size: 20pt;
                font-weight: 800;
            }
            QFrame#card, QTabWidget::pane {
                background: white;
                border: 1px solid #e5eaf3;
                border-radius: 12px;
            }
            QFrame#card QLabel, QTabWidget::pane QLabel {
                background: transparent;
                border: none;
            }
            QLabel#titleLabel {
                color: #162033;
                font-size: 24pt;
                font-weight: 700;
                background: transparent;
            }
            QLabel#subtitleLabel, QLabel#helperLabel {
                color: #667085;
                background: transparent;
            }
            QLabel#authorCreditLabel {
                color: #657084;
                font-size: 9pt;
            }
            QLabel#authorCreditLabel a {
                color: #3859d9;
                text-decoration: none;
            }
            QLabel#sectionLabel {
                font-size: 12pt;
                font-weight: 700;
                background: transparent;
                border: none;
            }
            QFrame#inlineStatusFrame {
                background: #f7f9fd;
                border: 1px solid #dfe4ec;
                border-radius: 8px;
            }
            QFrame#whisperMissingFrame {
                background: #fff7ed;
                border: 1px solid #fb923c;
                border-radius: 10px;
            }
            QFrame#whisperMissingFrame QLabel {
                color: #7c2d12;
            }
            QLabel#engineInstallDestination {
                background: #f4f6f8;
                border: 1px solid #d0d5dd;
                border-radius: 6px;
                padding: 10px;
                font-family: monospace;
            }
            QLabel#engineInstallSpaceAvailable[spaceAvailable="true"] {
                color: #18794e;
                font-weight: 600;
            }
            QLabel#engineInstallSpaceAvailable[spaceAvailable="false"] {
                color: #b42318;
                font-weight: 700;
            }
            QLabel#engineInstallSpaceWarning {
                background: #fff1f0;
                border: 1px solid #fda29b;
                border-radius: 6px;
                color: #912018;
                padding: 10px;
            }
            QLabel#engineInstallCloseWarning {
                background: #fffaeb;
                border: 1px solid #fedf89;
                border-radius: 6px;
                color: #7a2e0e;
                padding: 10px;
                font-weight: 600;
            }
            QTextEdit, QPlainTextEdit, QLineEdit, QComboBox, QDoubleSpinBox {
                background: #ffffff;
                border: 1px solid #dbe2ec;
                border-radius: 8px;
                padding: 8px;
                selection-background-color: #1769ff;
            }
            QTextEdit:focus, QPlainTextEdit:focus, QLineEdit:focus,
            QComboBox:focus, QDoubleSpinBox:focus {
                border: 1px solid #1769ff;
            }
            QPlainTextEdit#timelineTextPanel {
                background: #f8fafc;
                color: #64748b;
                border-radius: 6px;
                font-family: Consolas, monospace;
                font-size: 9.5pt;
            }
            QPlainTextEdit#segmentTextPanel {
                background: #ffffff;
                color: #111827;
                border-radius: 6px;
                font-family: Consolas, monospace;
                font-size: 9.5pt;
            }
            QListWidget#sfxEventPanel {
                background: #fff7ed;
                border: 1px solid #fed7aa;
                border-radius: 6px;
                padding: 6px;
            }
            QListWidget#sfxEventPanel::item {
                color: #9a3412;
                padding: 7px;
                border-radius: 5px;
            }
            QListWidget#sfxEventPanel::item:selected {
                background: #ffedd5;
                color: #7c2d12;
            }
            QListWidget#sfxEventPanel[audioTrack="music"] {
                background: #eff6ff;
                border-color: #bfdbfe;
            }
            QListWidget#sfxEventPanel[audioTrack="music"]::item:selected {
                background: #dbeafe;
                color: #1e3a8a;
            }
            QListWidget#sfxEventPanel[audioTrack="ambient"] {
                background: #ecfdf5;
                border-color: #a7f3d0;
            }
            QListWidget#sfxEventPanel[audioTrack="ambient"]::item:selected {
                background: #d1fae5;
                color: #064e3b;
            }
            QFrame#eventDetailsPanel {
                background: #f8fafc;
                border: 1px solid #dbe2ec;
                border-radius: 8px;
            }
            QTabBar#eventDetailTabs::tab {
                padding: 6px 12px;
            }
            QPushButton {
                background: #ffffff;
                border: 1px solid #dbe2ec;
                border-radius: 8px;
                padding: 9px 14px;
                color: #1f2937;
            }
            QPushButton:hover {
                background: #f6f8fb;
            }
            QPushButton#cloneModeButton:checked {
                background: #e8f1ff;
                border-color: #1769ff;
                color: #1769ff;
                font-weight: 700;
            }
            QPushButton#themeToggleButton {
                padding: 8px;
            }
            QPushButton#inlineActionButton {
                background: transparent;
                border: 1px solid #dbe2ec;
                border-radius: 6px;
                padding: 3px 8px;
                color: #1769ff;
                font-size: 8.5pt;
                font-weight: 600;
            }
            QPushButton#inlineActionButton:hover {
                background: #eef5ff;
                border-color: #cfe0ff;
            }
            QPushButton#primaryButton {
                background: #1769ff;
                border-color: #1769ff;
                color: white;
                font-weight: 700;
                padding: 9px 18px;
            }
            QPushButton#primaryButton:hover {
                background: #0f58dd;
            }
            QPushButton#dangerButton {
                border-color: #ffb4b4;
                color: #dc2626;
                background: #fffafa;
                font-weight: 600;
            }
            QPushButton:disabled {
                background: #f1f5f9;
                color: #98a2b3;
                border-color: #e5e7eb;
            }
            QProgressBar {
                border: 1px solid #dbe2ec;
                border-radius: 8px;
                background: #f1f5f9;
                text-align: center;
                min-height: 18px;
            }
            QProgressBar::chunk {
                background: #1769ff;
                border-radius: 7px;
            }
            QTabBar::tab {
                background: #f3f6fb;
                border: 1px solid #e0e6ef;
                padding: 8px 18px;
            }
            QTabBar::tab:selected {
                background: white;
                color: #1769ff;
                font-weight: 700;
            }
            QSlider::groove:horizontal {
                height: 4px;
                background: #dbeafe;
                border-radius: 2px;
            }
            QSlider::handle:horizontal {
                background: #ffffff;
                border: 1px solid #cbd5e1;
                width: 16px;
                height: 16px;
                margin: -7px 0;
                border-radius: 8px;
            }
            QSlider::sub-page:horizontal {
                background: #1769ff;
                border-radius: 2px;
            }
            QScrollBar:horizontal {
                background: #eef2f7;
                height: 12px;
                border-radius: 6px;
            }
            QScrollBar::handle:horizontal {
                background: #94a3b8;
                border-radius: 6px;
            }
            """
        if self.ui_theme == DARK_THEME:
            style_sheet += DARK_THEME_STYLESHEET
        self.setStyleSheet(style_sheet)
        self._refresh_markup_command_button_styles()
        for highlighter in (
            getattr(self, "markup_highlighter", None),
            getattr(self, "normalized_markup_highlighter", None),
        ):
            if highlighter is not None:
                highlighter.set_dark_mode(self.ui_theme == DARK_THEME)
        if hasattr(self, "review_table"):
            self._set_review_table_visible_rows(15)

    def _set_review_table_visible_rows(self, row_count: int) -> None:
        visible_rows = max(1, int(row_count))
        vertical_header = self.review_table.verticalHeader()
        row_height = max(28, vertical_header.defaultSectionSize())
        vertical_header.setDefaultSectionSize(row_height)
        header_height = self.review_table.horizontalHeader().sizeHint().height()
        table_height = (
            header_height
            + visible_rows * row_height
            + self.review_table.frameWidth() * 2
            + 1
        )
        self.review_visible_row_count = visible_rows
        self.review_table.setFixedHeight(table_height)

    def _load_voices(self) -> None:
        self.voices = VoiceManager(application_root() / "voices").discover()
        current_language = self.language_combo.currentData()
        self.language_combo.blockSignals(True)
        self.language_combo.clear()
        self.language_combo.addItem(
            ui_icon("language"),
            self.tr("all_languages", "All languages"),
            "",
        )
        for language in sorted({voice.language for voice in self.voices}):
            self.language_combo.addItem(ui_icon("language"), language, language)
        self.language_combo.blockSignals(False)
        self._select_combo_data(self.language_combo, current_language or "")
        self._filter_voices()
        self._refresh_tts_engine_table()

    def _refresh_voices(self) -> None:
        selected_voice = self.voice_combo.currentData()
        self._load_voices()
        self._select_combo_data(self.voice_combo, selected_voice)
        self.log_view.append_event(
            self.tr(
                "voices_found",
                "Discovered {count} valid Piper voice(s).",
                count=len(self.voices),
            )
        )
        self._refresh_generation_voice_combo()

    def _open_voice_manager(self) -> None:
        dialog = VoiceManagerDialog(
            application_root() / "voices",
            self.translator,
            self,
        )
        dialog.voices_changed.connect(self._refresh_voices)
        dialog.exec()
        self._refresh_voices()

    def _filter_voices(self) -> None:
        language = self.language_combo.currentData() or ""
        selected_voice = self.voice_combo.currentData()
        self.voice_combo.clear()
        matching = [
            voice for voice in self.voices if not language or voice.language == language
        ]
        for voice in matching:
            self.voice_combo.addItem(
                ui_icon("voice"),
                voice.display_name,
                voice.voice_id,
            )
        self._select_combo_data(self.voice_combo, selected_voice)
        if not matching:
            self.voice_combo.addItem(
                ui_icon("info"),
                self.tr("no_voices", "No valid Piper voices found"),
                None,
            )
        self._refresh_generation_voice_combo()

    def _refresh_generation_voice_combo(self) -> None:
        self._refresh_generation_voice_combo_from_rows()

    def _refresh_generation_voice_combo_from_rows(
        self,
        source_rows: list[dict[str, object]] | None = None,
        *,
        engine_ready: bool | None = None,
    ) -> None:
        if not hasattr(self, "generation_voice_combo"):
            return
        engine_id = str(self.tts_engine_combo.currentData() or "piper")
        if source_rows is None:
            rows = self._generation_voice_rows(engine_id)
        else:
            ready = (
                self._voice_engine_is_ready(engine_id)
                if engine_ready is None
                else engine_ready
            )
            rows = (
                self._usable_generation_voice_rows(engine_id, source_rows)
                if ready
                else []
            )
        selected_index = 0
        self.generation_voice_combo.blockSignals(True)
        self.generation_voice_combo.clear()
        for index, row in enumerate(rows):
            label = str(row.get("name", ""))
            language = str(row.get("language", ""))
            if language and language not in label and engine_id not in {"qwen"}:
                label = f"{label} - {language}"
            self.generation_voice_combo.addItem(ui_icon("voice"), label, row)
            if bool(row.get("selected")):
                selected_index = index
        if rows:
            self.generation_voice_combo.setCurrentIndex(selected_index)
            self.generation_voice_combo.setEnabled(True)
        else:
            self.generation_voice_combo.addItem(
                ui_icon("info"),
                self.tr("no_voices", "No voices available"),
                None,
            )
            self.generation_voice_combo.setEnabled(False)
        self.generation_voice_combo.blockSignals(False)

    def _generation_voice_rows(self, engine_id: str) -> list[dict[str, object]]:
        if not self._voice_engine_is_ready(engine_id):
            return []
        return self._usable_generation_voice_rows(
            engine_id,
            self._voice_page_rows(engine_id, engine_ready=True),
        )

    @staticmethod
    def _usable_generation_voice_rows(
        engine_id: str,
        rows: list[dict[str, object]],
    ) -> list[dict[str, object]]:
        usable_rows: list[dict[str, object]] = []
        for row in rows:
            gallery_voice = row.get("gallery_voice")
            if engine_id == "chatterbox" and not bool(row.get("installed")):
                continue
            if (
                isinstance(gallery_voice, GalleryVoice)
                and gallery_voice.is_reference_audio
                and not bool(row.get("installed"))
            ):
                continue
            usable_rows.append(row)
        return usable_rows

    def _on_generation_voice_selected(self, index: int) -> None:
        if index < 0 or not hasattr(self, "generation_voice_combo"):
            return
        row = self.generation_voice_combo.itemData(index)
        if not isinstance(row, dict):
            return
        self._select_voice_page_row_data(row, refresh=False)
        self._mark_normalization_preview_stale()
        if hasattr(self, "page_stack") and self.page_stack.currentIndex() == 5:
            self._refresh_voices_page()

    def _refresh_voices_page(self) -> None:
        if not hasattr(self, "voices_table"):
            return
        engine_id = str(self.tts_engine_combo.currentData() or "piper")
        qwen_cloning = (
            engine_id == "qwen" and self._qwen_model_kind() == "voice_clone"
        )
        engine_label = self._tts_engine_label(engine_id)
        self.voices_engine_label.setText(
            self.tr(
                "voices_for_selected_engine",
                "Showing voices compatible with the selected engine: {engine}",
                engine=engine_label,
            )
        )
        self.voices_manage_button.setText(self._voices_manage_button_text(engine_id))
        self.voices_manage_button.setIcon(
            ui_icon(
                "voice"
                if engine_id in {"chatterbox", "omnivoice", "indextts", "f5_russian", "audiocpp"}
                or qwen_cloning
                else "settings"
            )
        )
        self.voices_manage_button.setEnabled(
            engine_id in {"piper", "chatterbox", "omnivoice", "indextts", "f5_russian", "audiocpp"}
            or qwen_cloning
        )
        self.voices_external_libraries_button.setVisible(True)
        breeze_design = engine_id == "audiocpp" and self._audiocpp_settings()["model"] in {"breeze_tts_2_q8_0", *VOXCPM_MODELS}
        self.voices_design_button.setVisible(engine_id == "omnivoice" or breeze_design)
        self.voices_design_button.setEnabled(
            (engine_id == "omnivoice" and self.omnivoice_manager.is_installed())
            or (breeze_design and self._voice_engine_is_ready(engine_id))
        )
        engine_ready = self._voice_engine_is_ready(engine_id)
        source_rows = self._voice_page_rows(
            engine_id,
            engine_ready=engine_ready,
        )
        self.voice_page_rows = self._filter_voice_page_rows(source_rows)
        self.voices_table.setUpdatesEnabled(False)
        self.voices_table.setSortingEnabled(False)
        self.voices_table.setRowCount(len(self.voice_page_rows))
        for row_index, row in enumerate(self.voice_page_rows):
            selected = bool(row.get("selected"))
            values = (
                self.tr("selected", "Selected") if selected else "",
                str(row.get("name", "")),
                str(row.get("short_description", "")),
                str(row.get("language", "")),
                str(row.get("gender", "")),
                str(row.get("age_style", "")),
                str(row.get("voice_style", "")),
                str(row.get("type", "")),
                str(row.get("status", "")),
            )
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, row)
                if column == 0:
                    if selected:
                        item.setIcon(ui_icon("apply", active=True))
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                elif column in {3, 4, 5, 6, 7, 8}:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.voices_table.setItem(row_index, column, item)
            self.voices_table.setCellWidget(
                row_index,
                9,
                self._voice_actions_widget(row, engine_ready=engine_ready),
            )
            self.voices_table.setRowHeight(row_index, 42)
        self.voices_status_label.setText(
            self._voices_status_text(engine_id, engine_ready=engine_ready)
        )
        self.voices_table.setSortingEnabled(True)
        self.voices_table.sortItems(1, Qt.SortOrder.AscendingOrder)
        self.voices_table.setUpdatesEnabled(True)
        self._refresh_generation_voice_combo_from_rows(
            source_rows,
            engine_ready=engine_ready,
        )

    def _filter_voice_page_rows(
        self,
        rows: list[dict[str, object]],
    ) -> list[dict[str, object]]:
        if not hasattr(self, "voices_filter_edit"):
            return rows
        query = self.voices_filter_edit.text().strip().casefold()
        if not query:
            return rows
        field = str(self.voices_filter_field_combo.currentData() or "all")
        field_map = {
            "name": ("name",),
            "short_description": ("short_description",),
            "language": ("language",),
            "gender": ("gender",),
            "age_style": ("age_style",),
            "voice_style": ("voice_style",),
            "tags": ("tags",),
            "all": (
                "name",
                "short_description",
                "language",
                "gender",
                "age_style",
                "voice_style",
                "type",
                "status",
                "tags",
            ),
        }
        keys = field_map.get(field, field_map["all"])
        filtered: list[dict[str, object]] = []
        for row in rows:
            haystack = " ".join(str(row.get(key, "")) for key in keys).casefold()
            if query in haystack:
                filtered.append(row)
        return filtered

    def _voices_manage_button_text(self, engine_id: str) -> str:
        if engine_id == "piper":
            return self.tr("download_piper_voices", "Download Piper voices")
        if engine_id == "chatterbox":
            return self.tr("clone_voice", "Clone Voice")
        if engine_id in {"omnivoice", "indextts", "audiocpp"}:
            return self.tr("clone_voice", "Clone Voice")
        if engine_id == "f5_russian":
            return self.tr("clone_voice", "Clone Voice")
        if engine_id == "qwen" and self._qwen_model_kind() == "voice_clone":
            return self.tr("clone_voice", "Clone Voice")
        return self.tr("manage", "Manage")

    def _voices_status_text(
        self,
        engine_id: str,
        *,
        engine_ready: bool | None = None,
    ) -> str:
        ready = (
            self._voice_engine_is_ready(engine_id)
            if engine_ready is None
            else engine_ready
        )
        if not ready:
            return self.tr(
                "voices_engine_not_installed_help",
                "This engine is not installed. The listed voices are catalog entries "
                "only and cannot be selected or tested until the engine is installed.",
            )
        if engine_id == "piper":
            return self.tr(
                "piper_voices_page_help",
                "Piper voices are local .onnx models. Use Manage to browse and download from rhasspy/piper-voices.",
            )
        if engine_id == "kokoro":
            return self.tr(
                "kokoro_voices_page_help",
                "Kokoro voices are included in the Kokoro voice asset downloaded with the engine.",
            )
        if engine_id == "qwen":
            return self.tr(
                "qwen_voices_page_help",
                "Qwen speakers are built into the selected Qwen3 TTS model.",
            )
        if engine_id == "omnivoice":
            return self.tr(
                "omnivoice_voices_page_help",
                "OmniVoice uses gallery voices as cloning references. Selecting a voice downloads its preview/reference audio when needed.",
            )
        if engine_id == "f5_russian":
            return self.tr(
                "f5_russian_voices_page_help",
                "F5-TTS Russian uses Russian gallery voices as cloning references. "
                "Each voice needs reference audio and an exact transcript.",
            )
        if engine_id == "chatterbox":
            return self.tr(
                "chatterbox_voices_page_help",
                "Chatterbox uses the same gallery reference voices as OmniVoice. Selecting a voice downloads its preview/reference audio when needed.",
            )
        return self.tr(
            "api_voices_page_help",
            "API voices are configured locally and used only when that provider is selected.",
        )

    def _voice_engine_is_ready(self, engine_id: str) -> bool:
        if engine_id == "audiocpp":
            config = self._audiocpp_settings()
            return self.audiocpp_manager.is_installed(config["model"], config["backend"])
        if engine_id == "qwen":
            # The default manager check targets CustomVoice, not the selected
            # model. A Base-only installation must also support library voices.
            return self._qwen_model_is_installed(self._selected_qwen_model_id())
        if engine_id == "piper":
            executable = resolve_executable(
                self.piper_path_edit.text().strip()
                or "engines/piper/piper.exe"
            )
            return executable.exists() and bool(self.voices)
        manager = {
            "kokoro": self.kokoro_python_manager,
            "chatterbox": self.chatterbox_manager,
            "indextts": self.indextts_manager,
            "omnivoice": self.omnivoice_manager,
            "f5_russian": self.f5_russian_manager,
        }.get(engine_id)
        if manager is None:
            return True
        checker = getattr(manager, "is_installed", None)
        return bool(checker()) if callable(checker) else False

    def _voice_page_rows(
        self,
        engine_id: str,
        *,
        engine_ready: bool | None = None,
    ) -> list[dict[str, object]]:
        if engine_id == "audiocpp":
            config = self._audiocpp_settings()
            rows = [{"engine": "audiocpp", "id": name, "name": value.get("name", name), "language": "auto",
                     "type": "Reference WAV", "status": self.tr("installed", "Installed"),
                     "selected": value["reference_audio_path"] == config["reference_audio_path"],
                     "installed": True}
                    for name, value in self.audiocpp_voices.items()
                    if resolve_large_asset_path(value["reference_audio_path"]).is_file()]
            return self._merge_voice_gallery_rows(engine_id, rows)
        if engine_id == "piper":
            selected_id = self.voice_combo.currentData()
            rows = [
                {
                    "engine": "piper",
                    "id": voice.voice_id,
                    "name": voice.display_name,
                    "language": voice.language,
                    "type": self.tr("local_model", "Local model"),
                    "status": self.tr("installed", "Installed"),
                    "selected": voice.voice_id == selected_id,
                    "voice": voice,
                }
                for voice in self.voices
            ]
            return self._merge_voice_gallery_rows(engine_id, rows)
        if engine_id == "kokoro":
            selected_id = self.kokoro_python_voice_combo.currentData()
            status = (
                self.tr("installed", "Installed")
                if (
                    self.kokoro_python_manager.is_installed()
                    if engine_ready is None
                    else engine_ready
                )
                else self.tr("not_installed", "Not installed")
            )
            rows = [
                {
                    "engine": "kokoro",
                    "id": voice.voice_id,
                    "name": voice.display_name,
                    "language": voice.language,
                    "type": self.tr("local_voice", "Local voice"),
                    "status": status,
                    "selected": voice.voice_id == selected_id,
                    "voice": voice,
                }
                for voice in self.kokoro_python_manager.list_voices()
            ]
            return self._merge_voice_gallery_rows(engine_id, rows)
        if engine_id == "qwen":
            if self._qwen_model_kind() == "voice_clone":
                reference_path = self.qwen_reference_picker.path()
                rows: list[dict[str, object]] = []
                represented_paths: set[Path] = set()
                for gallery_voice in self.voice_gallery_manager.list_voices("qwen"):
                    if not gallery_voice.is_reference_audio:
                        continue
                    rows.append(self._gallery_voice_row(engine_id, gallery_voice))
                    if gallery_voice.installed_path:
                        represented_paths.add(
                            Path(gallery_voice.installed_path).resolve()
                        )
                if (
                    reference_path is not None
                    and reference_path.is_file()
                    and reference_path.resolve() not in represented_paths
                ):
                    rows.append(
                        {
                            "engine": "qwen",
                            "id": str(reference_path),
                            "name": reference_path.stem,
                            "language": str(
                                self.qwen_language_combo.currentData() or ""
                            ),
                            "type": self.tr("reference_voice", "Reference voice"),
                            "status": self.tr("configured", "Configured"),
                            "selected": True,
                            "installed": True,
                            "path": reference_path,
                        }
                    )
                return rows
            selected_speaker = self.qwen_speaker_combo.currentData()
            selected_language = self.qwen_language_combo.currentData()
            status = (
                self.tr("installed", "Installed")
                if (
                    self._voice_engine_is_ready("qwen")
                    if engine_ready is None
                    else engine_ready
                )
                else self.tr("not_installed", "Not installed")
            )
            rows: list[dict[str, object]] = []
            for language in self.qwen_manager.list_languages():
                for voice in self.qwen_manager.list_voices():
                    rows.append(
                        {
                            "engine": "qwen",
                            "id": f"{language.language_id}:{voice.voice_id}",
                            "speaker_id": voice.voice_id,
                            "language_id": language.language_id,
                            "name": f"{voice.display_name} - {language.display_name}",
                            "language": language.display_name,
                            "type": self.tr("model_speaker", "Model speaker"),
                            "status": status,
                            "selected": (
                                voice.voice_id == selected_speaker
                                and language.language_id == selected_language
                            ),
                            "voice": voice,
                        }
                    )
            return self._merge_voice_gallery_rows(engine_id, rows)
        if engine_id in {"omnivoice", "indextts"}:
            return self._merge_voice_gallery_rows(engine_id, [])
        if engine_id == "f5_russian":
            rows: list[dict[str, object]] = []
            reference_path = self.f5_russian_reference_picker.path()
            if reference_path is not None and reference_path.is_file():
                rows.append(
                    {
                        "engine": "f5_russian",
                        "id": str(reference_path),
                        "name": reference_path.stem,
                        "language": "Русский",
                        "type": self.tr("reference_voice", "Reference voice"),
                        "status": self.tr("configured", "Configured"),
                        "selected": True,
                        "installed": True,
                        "path": reference_path,
                    }
                )
            return self._merge_voice_gallery_rows(engine_id, rows)
        if engine_id == "chatterbox":
            return self._merge_voice_gallery_rows(engine_id, [])
        if engine_id == "openai":
            selected = self.openai_voice_combo.currentData()
            return [
                {
                    "engine": "openai",
                    "id": self.openai_voice_combo.itemData(index),
                    "name": self.openai_voice_combo.itemText(index),
                    "language": self.tr("multi_language", "Multilingual"),
                    "type": self.tr("api_voice", "API voice"),
                    "status": self.tr("ready", "Ready"),
                    "selected": self.openai_voice_combo.itemData(index) == selected,
                }
                for index in range(self.openai_voice_combo.count())
            ]
        if engine_id == "gemini":
            selected = self.gemini_voice_combo.currentData()
            return [
                {
                    "engine": "gemini",
                    "id": self.gemini_voice_combo.itemData(index),
                    "name": self.gemini_voice_combo.itemText(index),
                    "language": self.tr("multi_language", "Multilingual"),
                    "type": self.tr("api_voice", "API voice"),
                    "status": self.tr("ready", "Ready"),
                    "selected": self.gemini_voice_combo.itemData(index) == selected,
                }
                for index in range(self.gemini_voice_combo.count())
            ]
        if engine_id == "elevenlabs":
            voice_id = self.elevenlabs_voice_id_edit.text().strip()
            return [
                {
                    "engine": "elevenlabs",
                    "id": voice_id,
                    "name": voice_id or self.tr("not_configured", "Not configured"),
                    "language": self.tr("depends_on_voice", "Depends on voice"),
                    "type": self.tr("api_voice_id", "API voice ID"),
                    "status": (
                        self.tr("configured", "Configured")
                        if voice_id
                        else self.tr("not_configured", "Not configured")
                    ),
                    "selected": bool(voice_id),
                }
            ]
        if engine_id == "azure":
            voice = self.azure_voice_edit.text().strip()
            return [
                {
                    "engine": "azure",
                    "id": voice,
                    "name": voice or self.tr("not_configured", "Not configured"),
                    "language": voice.split("-", 2)[0] if "-" in voice else "",
                    "type": self.tr("api_voice_name", "API voice name"),
                    "status": (
                        self.tr("configured", "Configured")
                        if voice
                        else self.tr("not_configured", "Not configured")
                    ),
                    "selected": bool(voice),
                }
            ]
        if engine_id.startswith("custom:"):
            engine = self._custom_engine_by_key(engine_id)
            if engine is None:
                return []
            voice = str(engine.get("voice", "")).strip()
            language = str(engine.get("language", "")).strip()
            return [
                {
                    "engine": engine_id,
                    "id": voice or str(engine.get("id", "")),
                    "name": voice or str(engine.get("name", "")),
                    "language": language or self.tr("depends_on_engine", "Depends on engine"),
                    "type": self.tr("custom_engine_voice", "Custom engine voice"),
                    "status": self.tr("configured", "Configured"),
                    "selected": True,
                }
            ]
        return []

    def _merge_voice_gallery_rows(
        self,
        engine_id: str,
        rows: list[dict[str, object]],
    ) -> list[dict[str, object]]:
        gallery_voices = self.voice_gallery_manager.list_voices(engine_id)
        if engine_id == "qwen" and self._qwen_model_kind() != "voice_clone":
            gallery_voices = [voice for voice in gallery_voices if not voice.is_reference_audio]
        matched: set[str] = set()
        merged: list[dict[str, object]] = []
        for row in rows:
            gallery_voice = self._matching_gallery_voice(engine_id, row, gallery_voices)
            if gallery_voice is not None:
                row = dict(row)
                if engine_id in {"f5_russian", "audiocpp"}:
                    row["id"] = gallery_voice.voice_id
                    row["name"] = gallery_voice.name
                    row["language"] = (
                        gallery_voice.language_name or gallery_voice.language
                    )
                row["gallery_voice"] = gallery_voice
                row["preview_source"] = self.voice_gallery_manager.preview_source(gallery_voice)
                row["short_description"] = gallery_voice.short_description
                row["gender"] = gallery_voice.gender
                row["age_style"] = gallery_voice.age_style
                row["voice_style"] = gallery_voice.voice_style
                row["tags"] = ", ".join(gallery_voice.tags)
                if gallery_voice.voice_type:
                    row["type"] = gallery_voice.voice_type
                if gallery_voice.is_builtin:
                    row["status"] = self.tr("built_in", "Built in")
                elif self.voice_gallery_manager.is_installed(gallery_voice):
                    row["status"] = self.tr("installed", "Installed")
                    row["installed"] = True
                    if gallery_voice.installed_path:
                        row["path"] = Path(gallery_voice.installed_path)
                else:
                    row["status"] = self.tr("available", "Available")
                    row["installed"] = False
                matched.add(gallery_voice.voice_id)
            merged.append(row)

        for gallery_voice in gallery_voices:
            if gallery_voice.voice_id in matched:
                continue
            merged.append(self._gallery_voice_row(engine_id, gallery_voice))
        return merged

    def _matching_gallery_voice(
        self,
        engine_id: str,
        row: dict[str, object],
        gallery_voices: list[GalleryVoice],
    ) -> GalleryVoice | None:
        for voice in gallery_voices:
            if engine_id == "audiocpp":
                if row.get("id") == voice.voice_id:
                    return voice
            elif engine_id == "qwen":
                if (
                    str(row.get("speaker_id", "")).casefold()
                    == (voice.speaker_id or voice.engine_voice_id).casefold()
                    and str(row.get("language_id", "")).casefold()
                    == (voice.language_name or voice.language).casefold()
                ):
                    return voice
            elif engine_id == "kokoro":
                if str(row.get("id", "")).casefold() == (
                    voice.engine_voice_id or voice.voice_id
                ).casefold():
                    return voice
            elif engine_id == "chatterbox":
                if str(row.get("name", "")).casefold() == voice.name.casefold():
                    return voice
            elif engine_id == "omnivoice":
                if str(row.get("id", "")).casefold() == (
                    voice.engine_voice_id or voice.voice_id
                ).casefold():
                    return voice
            elif engine_id == "f5_russian":
                row_path = row.get("path")
                if (
                    isinstance(row_path, Path)
                    and voice.installed_path
                    and row_path.resolve() == Path(voice.installed_path).resolve()
                ):
                    return voice
                if str(row.get("id", "")).casefold() == (
                    voice.engine_voice_id or voice.voice_id
                ).casefold():
                    return voice
            elif engine_id == "piper":
                if str(row.get("id", "")).casefold() == (
                    voice.engine_voice_id or voice.voice_id
                ).casefold():
                    return voice
        return None

    def _gallery_voice_row(
        self,
        engine_id: str,
        voice: GalleryVoice,
    ) -> dict[str, object]:
        installed = self.voice_gallery_manager.is_installed(voice)
        status = (
            self.tr("built_in", "Built in")
            if voice.is_builtin
            else self.tr("installed", "Installed")
            if installed
            else self.tr("available", "Available")
        )
        row: dict[str, object] = {
            "engine": engine_id,
            "id": voice.voice_id,
            "name": voice.name,
            "language": voice.language_name or voice.language,
            "short_description": voice.short_description,
            "gender": voice.gender,
            "age_style": voice.age_style,
            "voice_style": voice.voice_style,
            "tags": ", ".join(voice.tags),
            "type": voice.voice_type,
            "status": status,
            "selected": self._is_gallery_voice_selected(engine_id, voice),
            "gallery_voice": voice,
            "preview_source": self.voice_gallery_manager.preview_source(voice),
            "installed": installed,
        }
        if voice.installed_path:
            row["path"] = Path(voice.installed_path)
        if engine_id == "qwen":
            row["speaker_id"] = voice.speaker_id or voice.engine_voice_id
            row["language_id"] = voice.language_name or voice.language
        elif engine_id == "kokoro":
            row["id"] = voice.engine_voice_id or voice.voice_id
        return row

    def _is_gallery_voice_selected(self, engine_id: str, voice: GalleryVoice) -> bool:
        if engine_id == "audiocpp":
            selected = self.audiocpp_fields["reference_audio_path"].path()
            return bool(selected and voice.installed_path
                        and resolve_large_asset_path(voice.installed_path).resolve() == selected.resolve())
        if engine_id == "qwen":
            if self._qwen_model_kind() == "voice_clone":
                selected = self.qwen_reference_picker.path()
                return bool(
                    selected
                    and voice.installed_path
                    and Path(voice.installed_path).resolve() == selected.resolve()
                )
            return (
                str(self.qwen_speaker_combo.currentData() or "").casefold()
                == (voice.speaker_id or voice.engine_voice_id).casefold()
                and str(self.qwen_language_combo.currentData() or "").casefold()
                == (voice.language_name or voice.language).casefold()
            )
        if engine_id == "kokoro":
            return str(self.kokoro_python_voice_combo.currentData() or "").casefold() == (
                voice.engine_voice_id or voice.voice_id
            ).casefold()
        if engine_id == "chatterbox":
            path = Path(voice.installed_path) if voice.installed_path else None
            selected = self.chatterbox_reference_picker.path()
            return bool(path and selected and path.resolve() == selected.resolve())
        if engine_id == "indextts":
            selected = self.indextts_fields["reference_audio_path"].path()
            return bool(selected and voice.installed_path and Path(voice.installed_path).resolve() == selected.resolve())
        if engine_id == "omnivoice":
            selected = self.omnivoice_reference_picker.path()
            return bool(
                selected
                and voice.installed_path
                and Path(voice.installed_path).resolve() == selected.resolve()
            )
        if engine_id == "f5_russian":
            selected = self.f5_russian_reference_picker.path()
            return bool(
                selected
                and voice.installed_path
                and Path(voice.installed_path).resolve() == selected.resolve()
            )
        if engine_id == "piper":
            return str(self.voice_combo.currentData() or "").casefold() == (
                voice.engine_voice_id or voice.voice_id
            ).casefold()
        return False

    def _chatterbox_voice_page_rows(self) -> list[dict[str, object]]:
        selected_path = self.chatterbox_reference_picker.path()
        selected_resolved = selected_path.resolve() if selected_path else None
        rows: list[dict[str, object]] = []
        installed_by_name = {
            voice.file_name.lower(): voice
            for voice in self.chatterbox_reference_voice_manager.list_installed_voices()
        }
        for voice in self.chatterbox_reference_voice_manager.list_remote_voices():
            installed = self.chatterbox_reference_voice_manager.is_installed(voice)
            path = self.chatterbox_reference_voice_manager.path_for(voice)
            rows.append(
                {
                    "engine": "chatterbox",
                    "id": voice.voice_id,
                    "name": voice.display_name,
                    "language": "Reference",
                    "type": self.tr("reference_voice", "Reference voice"),
                    "status": (
                        self.tr("installed", "Installed")
                        if installed
                        else self.tr("available", "Available")
                    ),
                    "selected": (
                        installed
                        and selected_resolved is not None
                        and selected_resolved == path.resolve()
                    ),
                    "voice": voice,
                    "installed": installed,
                    "path": path,
                }
            )
        remote_names = {
            voice.file_name.lower()
            for voice in self.chatterbox_reference_voice_manager.list_remote_voices()
        }
        for voice in installed_by_name.values():
            if voice.file_name.lower() in remote_names:
                continue
            path = self.chatterbox_reference_voice_manager.path_for(voice)
            rows.append(
                {
                    "engine": "chatterbox",
                    "id": voice.voice_id,
                    "name": voice.display_name,
                    "language": "Reference",
                    "type": self.tr("imported_reference", "Imported reference"),
                    "status": self.tr("installed", "Installed"),
                    "selected": (
                        selected_resolved is not None
                        and selected_resolved == path.resolve()
                    ),
                    "voice": voice,
                    "installed": True,
                    "path": path,
                }
            )
        return rows

    def _voice_actions_widget(
        self,
        row: dict[str, object],
        *,
        engine_ready: bool | None = None,
    ) -> QWidget:
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        engine_id = str(row.get("engine", ""))
        if engine_ready is None:
            engine_ready = self._voice_engine_is_ready(engine_id)

        select_button = self._small_icon_button(
            "apply",
            self.tr("select", "Select"),
            lambda _checked=False, voice_row=row: self._select_voice_page_row_data(
                voice_row
            ),
        )
        select_button.setEnabled(engine_ready)
        layout.addWidget(select_button)

        gallery_voice = row.get("gallery_voice")
        preview_source = str(row.get("preview_source", ""))
        if isinstance(gallery_voice, GalleryVoice) and preview_source:
            play_button = self._small_icon_button(
                "play",
                self.tr("play_sample", "Play sample"),
                lambda _checked=False, voice_row=row: self._play_voice_page_sample_data(
                    voice_row
                ),
            )
            layout.addWidget(play_button)
            if gallery_voice.is_reference_audio:
                if self.voice_gallery_manager.is_installed(gallery_voice):
                    remove_button = self._small_icon_button(
                        "delete",
                        self.tr("remove", "Remove"),
                        lambda _checked=False, voice_row=row: self._remove_gallery_voice_data(
                            voice_row
                        ),
                    )
                    remove_button.setObjectName("dangerButton")
                    layout.addWidget(remove_button)
                else:
                    install_button = self._small_icon_button(
                        "save",
                        self.tr("install", "Install"),
                        lambda _checked=False, voice_row=row: self._install_gallery_voice_data(
                            voice_row
                        ),
                    )
                    install_button.setEnabled(engine_ready)
                    layout.addWidget(install_button)
        if isinstance(gallery_voice, GalleryVoice) and gallery_voice.is_user_import:
            edit_button = self._small_icon_button(
                "edit",
                self.tr("edit", "Edit"),
                lambda _checked=False, voice_row=row: self._edit_gallery_reference_voice_data(
                    voice_row
                ),
            )
            layout.addWidget(edit_button)

        if engine_id in {"piper", "kokoro", "qwen", "omnivoice", "indextts", "chatterbox", "f5_russian"}:
            test_button = self._small_icon_button(
                "preview",
                self.tr("test_voice", "Test voice"),
                lambda _checked=False, voice_row=row: self._test_voice_page_row_data(
                    voice_row
                ),
            )
            test_button.setEnabled(
                engine_ready
                and (engine_id != "chatterbox" or bool(row.get("installed")))
                and not (
                    isinstance(gallery_voice, GalleryVoice)
                    and gallery_voice.is_reference_audio
                    and not bool(row.get("installed"))
                )
            )
            layout.addWidget(test_button)
        if engine_id == "chatterbox" and not isinstance(gallery_voice, GalleryVoice):
            if bool(row.get("installed")):
                play_button = self._small_icon_button(
                    "play",
                    self.tr("play_sample", "Play sample"),
                    lambda _checked=False, voice_row=row: self._play_voice_page_sample_data(
                        voice_row
                    ),
                )
                remove_button = self._small_icon_button(
                    "delete",
                    self.tr("remove", "Remove"),
                    lambda _checked=False, voice_row=row: self._remove_chatterbox_reference_voice_data(
                        voice_row
                    ),
                )
                remove_button.setObjectName("dangerButton")
                layout.addWidget(play_button)
                layout.addWidget(remove_button)
            else:
                play_button = self._small_icon_button(
                    "play",
                    self.tr("play_sample", "Play sample"),
                    lambda _checked=False, voice_row=row: self._play_voice_page_sample_data(
                        voice_row
                    ),
                )
                install_button = self._small_icon_button(
                    "save",
                    self.tr("install", "Install"),
                    lambda _checked=False, voice_row=row: self._install_chatterbox_reference_voice_data(
                        voice_row
                    ),
                )
                layout.addWidget(play_button)
                layout.addWidget(install_button)
        if engine_id == "piper":
            manage_button = self._small_icon_button(
                "settings",
                self.tr("manage_voices", "Manage voices"),
                lambda _checked=False: self._open_voice_manager(),
            )
            layout.addWidget(manage_button)
        layout.addStretch(1)
        return widget

    def _small_icon_button(
        self,
        icon_name: str,
        tooltip: str,
        callback: object,
    ) -> QPushButton:
        button = QPushButton()
        button.setIcon(ui_icon(icon_name))
        button.setIconSize(QSize(16, 16))
        button.setToolTip(tooltip)
        button.setFixedSize(32, 30)
        button.clicked.connect(callback)  # type: ignore[arg-type]
        return button

    def _select_voice_page_row(self, row_index: int) -> None:
        if not 0 <= row_index < len(self.voice_page_rows):
            return
        row = self.voice_page_rows[row_index]
        self._select_voice_page_row_data(row)

    def _on_voice_page_cell_clicked(self, row_index: int, _column: int) -> None:
        """Select the voice represented by a Voice Library table row."""
        item = self.voices_table.item(row_index, 0)
        row = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if isinstance(row, dict):
            self._select_voice_page_row_data(row)

    def _select_voice_page_row_data(
        self,
        row: dict[str, object],
        refresh: bool = True,
    ) -> None:
        engine_id = str(row.get("engine", ""))
        if not self._voice_engine_is_ready(engine_id):
            self._show_error(
                self.tr("engine_not_installed", "Engine not installed"),
                self.tr(
                    "voice_selection_engine_not_installed",
                    "Install {engine} before selecting one of its voices.",
                    engine=self._tts_engine_label(engine_id),
                ),
            )
            return
        voice_id = row.get("id")
        if engine_id == "audiocpp" and not isinstance(row.get("gallery_voice"), GalleryVoice):
            self.audiocpp_voice_combo.setCurrentIndex(self.audiocpp_voice_combo.findData(voice_id))
            self._audiocpp_choose_voice()
            self._save_settings()
            if refresh:
                self._refresh_voices_page()
            else:
                self._refresh_generation_voice_combo()
            return
        gallery_voice = row.get("gallery_voice")
        if isinstance(gallery_voice, GalleryVoice):
            if (
                gallery_voice.is_reference_audio
                and not self.voice_gallery_manager.is_installed(gallery_voice)
            ):
                if engine_id == "f5_russian":
                    self.pending_f5_russian_gallery_voice_id = (
                        gallery_voice.voice_id
                    )
                elif engine_id == "indextts":
                    self.pending_indextts_gallery_voice_id = gallery_voice.voice_id
                elif engine_id == "audiocpp":
                    self.pending_audiocpp_gallery_voice_id = gallery_voice.voice_id
                elif (
                    engine_id == "qwen"
                    and self._qwen_model_kind() == "voice_clone"
                ):
                    self.pending_qwen_gallery_voice_id = gallery_voice.voice_id
                self._start_voice_gallery_operation("install", gallery_voice)
                return
            installed_path = (
                Path(gallery_voice.installed_path)
                if gallery_voice.installed_path
                else None
            )
            if engine_id == "chatterbox" and installed_path is not None:
                self.chatterbox_reference_picker.set_path(installed_path)
            elif (
                engine_id == "qwen"
                and self._qwen_model_kind() == "voice_clone"
            ):
                self._apply_qwen_gallery_reference(gallery_voice)
            elif engine_id == "indextts":
                self._apply_indextts_gallery_reference(gallery_voice)
            elif engine_id == "audiocpp":
                self._apply_audiocpp_gallery_reference(gallery_voice)
            elif engine_id == "omnivoice":
                self._apply_omnivoice_gallery_reference(gallery_voice)
            elif engine_id == "f5_russian":
                self._apply_f5_russian_gallery_reference(gallery_voice)
        if engine_id == "piper":
            voice = row.get("voice")
            if isinstance(voice, VoiceInfo):
                self._select_combo_data(self.language_combo, voice.language)
                self._filter_voices()
                self._select_combo_data(self.voice_combo, voice.voice_id)
            elif isinstance(gallery_voice, GalleryVoice):
                self._select_combo_data(
                    self.voice_combo,
                    gallery_voice.engine_voice_id or gallery_voice.voice_id,
                )
        elif engine_id == "kokoro":
            self._select_combo_data(self.kokoro_python_voice_combo, voice_id)
        elif engine_id == "qwen":
            if self._qwen_model_kind() != "voice_clone":
                self._select_combo_data(
                    self.qwen_language_combo,
                    row.get("language_id", self.qwen_language_combo.currentData()),
                )
                self._select_combo_data(
                    self.qwen_speaker_combo,
                    row.get("speaker_id", voice_id),
                )
        elif engine_id == "omnivoice":
            if not isinstance(gallery_voice, GalleryVoice):
                self._select_combo_data(self.omnivoice_mode_combo, voice_id)
        elif engine_id == "f5_russian":
            pass
        elif engine_id == "chatterbox":
            if not bool(row.get("installed")):
                self._install_chatterbox_reference_voice_data(row)
                return
            path = row.get("path")
            if isinstance(path, Path):
                self.chatterbox_reference_picker.set_path(path)
        elif engine_id == "openai":
            self._select_combo_data(self.openai_voice_combo, voice_id)
        elif engine_id == "gemini":
            self._select_combo_data(self.gemini_voice_combo, voice_id)
        elif engine_id.startswith("custom:"):
            pass
        self._save_settings()
        if refresh:
            self._refresh_voices_page()
        else:
            self._refresh_generation_voice_combo()

    def _apply_qwen_gallery_reference(self, voice: GalleryVoice) -> bool:
        try:
            audio_path = self.voice_gallery_manager.ensure_voice_audio(voice)
        except Exception as exc:
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                f"Could not prepare Qwen Base reference voice: {exc}",
            )
            return False
        if audio_path is None or not audio_path.is_file() or not voice.ref_text.strip():
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                self.tr(
                    "qwen_reference_text_required",
                    "Qwen Base requires a reference audio file and its exact transcript.",
                ),
            )
            return False
        self.qwen_reference_picker.set_path(audio_path)
        self.qwen_reference_text_edit.setPlainText(voice.ref_text)
        if voice.language_name:
            self._select_combo_data(
                self.qwen_language_combo,
                voice.language_name,
            )
        self.log_view.append_event(
            f"Selected Qwen Base reference voice: {voice.name}"
        )
        return True

    def _apply_omnivoice_gallery_reference(self, voice: GalleryVoice) -> bool:
        try:
            audio_path = self.voice_gallery_manager.ensure_voice_audio(voice)
        except Exception as exc:
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                f"Could not prepare OmniVoice reference voice: {exc}",
            )
            return False
        if audio_path is None or not audio_path.is_file():
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                f"OmniVoice voice does not provide reference audio: {voice.name}",
            )
            return False
        self._select_combo_data(self.omnivoice_mode_combo, "clone")
        self.omnivoice_reference_picker.set_path(audio_path)
        self.omnivoice_reference_text_edit.setPlainText(voice.ref_text)
        self.log_view.append_event(
            f"OmniVoice reference voice selected: {voice.name}"
        )
        return True

    def _apply_f5_russian_gallery_reference(self, voice: GalleryVoice) -> bool:
        try:
            audio_path = self.voice_gallery_manager.ensure_voice_audio(voice)
        except Exception as exc:
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                f"Could not prepare F5-TTS Russian reference voice: {exc}",
            )
            return False
        if audio_path is None or not audio_path.is_file() or not voice.ref_text.strip():
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                "F5-TTS Russian reference voices require audio and an exact transcript.",
            )
            return False
        self.f5_russian_reference_picker.set_path(audio_path)
        self.f5_russian_reference_text_edit.setPlainText(voice.ref_text)
        self.log_view.append_event(
            f"F5-TTS Russian reference voice selected: {voice.name}"
        )
        return True

    def _test_voice_page_row(self, row_index: int) -> None:
        if not 0 <= row_index < len(self.voice_page_rows):
            return
        self._test_voice_page_row_data(self.voice_page_rows[row_index])

    def _test_voice_page_row_data(self, row: dict[str, object]) -> None:
        engine_id = str(row.get("engine", ""))
        if not self._voice_engine_is_ready(engine_id):
            self._show_error(
                self.tr("engine_not_installed", "Engine not installed"),
                self.tr(
                    "voice_selection_engine_not_installed",
                    "Install {engine} before selecting one of its voices.",
                    engine=self._tts_engine_label(engine_id),
                ),
            )
            return
        self._show_voice_preview_status(
            self.tr(
                "voice_preview_preparing",
                "Preparing {engine} voice preview. Loading the engine may take a moment...",
                engine=self._tts_engine_label(engine_id),
            ),
            busy=True,
        )
        self._select_voice_page_row_data(row)
        row_index = self._voice_page_row_index(row)
        if engine_id == "piper":
            if row_index is not None:
                self._test_piper_voice_page_row(row_index)
        elif engine_id == "kokoro":
            self._test_kokoro_python_voice()
        elif engine_id == "qwen":
            self._test_qwen_voice()
        elif engine_id == "indextts":
            self._start_indextts_operation("preview")
        elif engine_id == "omnivoice":
            self._test_omnivoice_voice()
        elif engine_id == "f5_russian":
            self._test_f5_russian_voice()
        elif engine_id == "chatterbox":
            self._test_chatterbox_voice()

    def _voice_page_row_index(self, row: dict[str, object]) -> int | None:
        row_id = row.get("id")
        row_engine = row.get("engine")
        for index, candidate in enumerate(self.voice_page_rows):
            if candidate.get("engine") == row_engine and candidate.get("id") == row_id:
                return index
        return None

    def _test_piper_voice_page_row(self, row_index: int) -> None:
        row = self.voice_page_rows[row_index]
        voice = row.get("voice")
        if not isinstance(voice, VoiceInfo):
            return
        output_path = Path(tempfile.gettempdir()) / "localtext2voice_piper_preview.wav"
        config = voice.as_config(self.speed_spin.value())
        config["engine"] = "piper"
        config["piper_path"] = str(self.piper_path_edit.text().strip())
        try:
            PiperTTSEngine(
                resolve_executable(
                    self.piper_path_edit.text().strip()
                    or "engines/piper/piper.exe"
                )
            ).synthesize_to_wav(
                self._preview_text_for_voice_language(voice.voice_id, voice.language),
                output_path,
                config,
            )
        except TTSEngineError as exc:
            self._hide_voice_preview_status()
            self._show_error(self.tr("generation_failed", "Generation failed"), str(exc))
            return
        self._show_voice_preview_status(
            self.tr("voice_preview_playing", "Playing voice preview."),
            busy=False,
        )
        self.voices_player.setSource(QUrl.fromLocalFile(str(output_path)))
        self.voices_player.play()

    @staticmethod
    def _preview_text_for_voice_language(voice_id: str, language: str = "") -> str:
        normalized = f"{voice_id} {language}".strip().lower().replace("-", "_")
        candidates = (
            ("es_", "La luna esta preciosa esta noche."),
            ("it_", "La luna e bellissima stasera."),
            ("fr_", "La lune est magnifique ce soir."),
            ("de_", "Der Mond ist heute Nacht wunderschoen."),
            ("pt_", "A lua esta linda esta noite."),
            ("ru_", "Сегодня луна особенно прекрасна."),
            ("en_", "The moon looks beautiful tonight."),
            ("zh_", "今晚的月亮很美。"),
            ("ja_", "今夜の月はとてもきれいです。"),
        )
        for prefix, text in candidates:
            if normalized.startswith(prefix) or f" {prefix}" in normalized:
                return text
        if normalized.startswith("es") or " es" in normalized:
            return "La luna esta preciosa esta noche."
        if normalized.startswith("it") or " it" in normalized:
            return "La luna e bellissima stasera."
        return "The moon looks beautiful tonight."

    def _show_voice_preview_status(self, message: str, busy: bool) -> None:
        if not hasattr(self, "voice_preview_frame"):
            return
        self.voice_preview_status_label.setText(message)
        self.voice_preview_bar.setRange(0, 0 if busy else 100)
        if not busy:
            self.voice_preview_bar.setValue(100)
        self.voice_preview_frame.setVisible(True)

    def _hide_voice_preview_status(self) -> None:
        if hasattr(self, "voice_preview_frame"):
            self.voice_preview_frame.setVisible(False)

    def _refresh_voice_preview_controls(self) -> None:
        if not hasattr(self, "voice_preview_pause_button"):
            return
        state = self.voices_player.playbackState()
        has_source = not self.voices_player.source().isEmpty()
        self.voice_preview_pause_button.setEnabled(
            state == QMediaPlayer.PlaybackState.PlayingState
        )
        self.voice_preview_stop_button.setEnabled(
            state != QMediaPlayer.PlaybackState.StoppedState
        )
        self.voice_preview_restart_button.setEnabled(has_source)

    def _pause_voice_preview(self) -> None:
        if self.voices_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.voices_player.pause()

    def _stop_voice_preview(self) -> None:
        self.voices_player.stop()
        self.voices_player.setPosition(0)

    def _restart_voice_preview(self) -> None:
        if self.voices_player.source().isEmpty():
            return
        self.voices_player.setPosition(0)
        self.voices_player.play()

    def _on_voice_preview_playback_state_changed(
        self,
        state: QMediaPlayer.PlaybackState,
    ) -> None:
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self._show_voice_preview_status(
                self.tr("voice_preview_playing", "Playing voice preview."),
                busy=False,
            )
        elif state == QMediaPlayer.PlaybackState.StoppedState:
            QTimer.singleShot(900, self._hide_voice_preview_status)
        elif state == QMediaPlayer.PlaybackState.PausedState:
            self._show_voice_preview_status(
                self.tr("voice_preview_paused", "Voice preview paused."),
                busy=False,
            )
        self._refresh_voice_preview_controls()

    def _play_voice_page_sample(self, row_index: int) -> None:
        if not 0 <= row_index < len(self.voice_page_rows):
            return
        row = self.voice_page_rows[row_index]
        self._play_voice_page_sample_data(row)

    def _play_voice_page_sample_data(self, row: dict[str, object]) -> None:
        gallery_voice = row.get("gallery_voice")
        if isinstance(gallery_voice, GalleryVoice):
            source = self.voice_gallery_manager.preview_source(gallery_voice)
            if source:
                if source.startswith("http://") or source.startswith("https://"):
                    self.voices_player.setSource(QUrl(source))
                else:
                    self.voices_player.setSource(QUrl.fromLocalFile(str(Path(source))))
                self.voices_player.play()
                return
        voice = row.get("voice")
        path = row.get("path")
        if isinstance(path, Path) and path.is_file():
            self.voices_player.setSource(QUrl.fromLocalFile(str(path)))
            self.voices_player.play()
            return
        if isinstance(voice, ChatterboxReferenceVoice) and voice.source_url:
            self.voices_player.setSource(QUrl(voice.source_url))
            self.voices_player.play()

    def _sync_voice_gallery(self) -> None:
        self._start_voice_gallery_operation("sync")

    def _install_gallery_voice_data(self, row: dict[str, object]) -> None:
        gallery_voice = row.get("gallery_voice")
        if isinstance(gallery_voice, GalleryVoice):
            self._start_voice_gallery_operation("install", gallery_voice)

    def _remove_gallery_voice_data(self, row: dict[str, object]) -> None:
        gallery_voice = row.get("gallery_voice")
        if not isinstance(gallery_voice, GalleryVoice):
            return
        choice = QMessageBox.question(
            self,
            self.tr("remove_voice", "Remove voice"),
            self.tr(
                "remove_voice_confirm",
                "Remove {voice} from this computer?",
                voice=gallery_voice.name,
            ),
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        if gallery_voice.is_user_import:
            self.pending_removed_gallery_voice = (
                str(row.get("engine", gallery_voice.engine)),
                gallery_voice,
            )
        self._start_voice_gallery_operation("remove", gallery_voice)

    def _edit_gallery_reference_voice_data(self, row: dict[str, object]) -> None:
        gallery_voice = row.get("gallery_voice")
        if not isinstance(gallery_voice, GalleryVoice) or not gallery_voice.is_user_import:
            return
        source = Path(
            gallery_voice.installed_path
            or gallery_voice.ref_audio_path
            or gallery_voice.preview_path
        )
        if not source.is_file():
            self._show_error(
                self.tr("import_failed", "Import failed"),
                f"Reference audio file not found: {source}",
            )
            return
        dialog = ReferenceVoiceImportDialog(source, self, gallery_voice)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        engine_id = str(row.get("engine", gallery_voice.engine))
        if engine_id == "f5_russian" and not str(values["ref_text"]).strip():
            self._show_error(
                self.tr("import_failed", "Import failed"),
                self.tr(
                    "f5_russian_reference_required",
                    "F5-TTS Russian requires a reference audio file and its exact transcript.",
                ),
            )
            return
        replacement = values.get("source")
        try:
            voice = self.voice_gallery_manager.update_reference_voice(
                gallery_voice.voice_id,
                source=replacement if isinstance(replacement, Path) else None,
                name=str(values["name"]),
                language=str(values["language"]),
                language_name=str(values["language_name"]),
                ref_text=str(values["ref_text"]),
                short_description=str(values["short_description"]),
                gender=str(values["gender"]),
                age_style=str(values["age_style"]),
                voice_style=str(values["voice_style"]),
                tags=list(values["tags"]),
                ffmpeg_path=self.settings.get("ffmpeg_path", "ffmpeg/ffmpeg.exe"),
            )
        except Exception as exc:
            self._show_error(self.tr("import_failed", "Import failed"), str(exc))
            return
        if self._is_gallery_voice_selected(engine_id, gallery_voice):
            if engine_id == "audiocpp":
                self._apply_audiocpp_gallery_reference(voice)
            elif engine_id == "indextts":
                self._apply_indextts_gallery_reference(voice)
            elif engine_id == "omnivoice":
                self._apply_omnivoice_gallery_reference(voice)
            elif engine_id == "f5_russian":
                self._apply_f5_russian_gallery_reference(voice)
            elif engine_id == "chatterbox" and voice.installed_path:
                self.chatterbox_reference_picker.set_path(Path(voice.installed_path))
            self._save_settings()
        self.log_view.append_event(f"Updated {engine_id} reference voice: {voice.name}")
        self._refresh_voices_page()

    def _start_voice_gallery_operation(
        self,
        operation: str,
        voice: GalleryVoice | None = None,
    ) -> None:
        if self.voice_gallery_thread is not None:
            return
        self.voices_progress_bar.setVisible(True)
        self.voices_progress_bar.setRange(0, 0 if operation == "sync" else 100)
        self.voices_progress_bar.setValue(0)
        self.voices_status_label.setText(
            self.tr("voice_gallery_working", "Updating voice gallery...")
        )
        self.voices_sync_button.setEnabled(False)
        self.voices_manage_button.setEnabled(False)
        thread = QThread(self)
        gallery_settings = self.settings.get("voice_gallery", {})
        manager = VoiceGalleryManager(
            catalog_url=str(
                gallery_settings.get("catalog_url") or DEFAULT_GALLERY_CATALOG_URL
            ),
            local_catalog_path=str(gallery_settings.get("local_catalog_path", "")),
        )
        worker = VoiceGalleryWorker(manager, operation, voice)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_voice_gallery_progress)
        worker.finished.connect(self._on_voice_gallery_finished)
        worker.failed.connect(self._on_voice_gallery_failed)
        worker.cancelled.connect(self._on_voice_gallery_cancelled)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_voice_gallery_worker)
        self.voice_gallery_worker = worker
        self.voice_gallery_thread = thread
        thread.start()

    def _on_voice_gallery_progress(
        self,
        current: int,
        total: int,
        message: str,
    ) -> None:
        if total:
            self.voices_progress_bar.setRange(0, 100)
            self.voices_progress_bar.setValue(max(0, min(100, int(current / total * 100))))
        self.voices_status_label.setText(message)
        self.log_view.append_event(message)

    def _on_voice_gallery_finished(self, message: str) -> None:
        self.voices_progress_bar.setVisible(False)
        gallery_settings = self.settings.setdefault("voice_gallery", {})
        if isinstance(gallery_settings, dict):
            gallery_settings["last_sync_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            self.settings_manager.save(self.settings)
        self.voice_gallery_manager = VoiceGalleryManager(
            catalog_url=str(
                gallery_settings.get("catalog_url") or DEFAULT_GALLERY_CATALOG_URL
            ),
            local_catalog_path=str(gallery_settings.get("local_catalog_path", "")),
        )
        pending_f5_voice_id = self.pending_f5_russian_gallery_voice_id
        self.pending_f5_russian_gallery_voice_id = None
        pending_qwen_voice_id = self.pending_qwen_gallery_voice_id
        self.pending_qwen_gallery_voice_id = None
        pending_indextts_voice_id = self.pending_indextts_gallery_voice_id
        pending_audiocpp_voice_id = getattr(self, "pending_audiocpp_gallery_voice_id", None)
        self.pending_audiocpp_gallery_voice_id = None
        if pending_audiocpp_voice_id:
            pending_voice = self.voice_gallery_manager.get_voice(pending_audiocpp_voice_id)
            if pending_voice is not None and self._apply_audiocpp_gallery_reference(pending_voice):
                self._save_settings()
        self.pending_indextts_gallery_voice_id = None
        if pending_indextts_voice_id:
            pending_voice = self.voice_gallery_manager.get_voice(pending_indextts_voice_id)
            if pending_voice is not None and self._apply_indextts_gallery_reference(pending_voice):
                self._save_settings()
        if pending_qwen_voice_id:
            pending_voice = self.voice_gallery_manager.get_voice(
                pending_qwen_voice_id
            )
            if (
                pending_voice is not None
                and self._apply_qwen_gallery_reference(pending_voice)
            ):
                self._save_settings()
        if pending_f5_voice_id:
            pending_voice = self.voice_gallery_manager.get_voice(
                pending_f5_voice_id
            )
            if (
                pending_voice is not None
                and self._apply_f5_russian_gallery_reference(pending_voice)
            ):
                self._save_settings()
        pending_removed = self.pending_removed_gallery_voice
        self.pending_removed_gallery_voice = None
        if pending_removed is not None:
            _source_engine, _voice = pending_removed
            self.audiocpp_voices.pop(_voice.voice_id, None)
            index = self.audiocpp_voice_combo.findData(_voice.voice_id)
            if index >= 0:
                blocked = self.audiocpp_voice_combo.blockSignals(True)
                self.audiocpp_voice_combo.removeItem(index)
                self.audiocpp_voice_combo.blockSignals(blocked)
            for engine_id in VoiceGalleryManager.REFERENCE_ENGINES:
                if not self._is_gallery_voice_selected(engine_id, _voice):
                    continue
                if engine_id == "audiocpp":
                    self.audiocpp_fields["reference_audio_path"].set_path(None)
                    self.audiocpp_fields["reference_text"].clear()
                elif engine_id == "indextts":
                    self.indextts_fields["reference_audio_path"].set_path(None)
                elif engine_id == "omnivoice":
                    self.omnivoice_reference_picker.set_path(None)
                    self.omnivoice_reference_text_edit.clear()
                elif engine_id == "qwen":
                    self.qwen_reference_picker.set_path(None)
                    self.qwen_reference_text_edit.clear()
                elif engine_id == "f5_russian":
                    self.f5_russian_reference_picker.set_path(None)
                    self.f5_russian_reference_text_edit.clear()
                elif engine_id == "chatterbox":
                    self.chatterbox_reference_picker.set_path(None)
            self._save_settings()
        self.log_view.append_event(message)
        self._refresh_voices_page()

    def _on_voice_gallery_failed(self, message: str) -> None:
        self.pending_audiocpp_gallery_voice_id = None
        self.voices_progress_bar.setVisible(False)
        self.pending_indextts_gallery_voice_id = None
        self.pending_qwen_gallery_voice_id = None
        self.pending_f5_russian_gallery_voice_id = None
        self.pending_removed_gallery_voice = None
        self.log_view.append_event(message)
        self._show_error(self.tr("generation_failed", "Generation failed"), message)

    def _on_voice_gallery_cancelled(self) -> None:
        self.pending_audiocpp_gallery_voice_id = None
        self.voices_progress_bar.setVisible(False)
        self.pending_indextts_gallery_voice_id = None
        self.pending_qwen_gallery_voice_id = None
        self.pending_f5_russian_gallery_voice_id = None
        self.pending_removed_gallery_voice = None
        self.log_view.append_event(
            self.tr("voice_gallery_cancelled", "Voice gallery operation cancelled.")
        )

    def _clear_voice_gallery_worker(self) -> None:
        self.voice_gallery_worker = None
        self.voice_gallery_thread = None
        self.voices_progress_bar.setVisible(False)
        if hasattr(self, "voices_sync_button"):
            self.voices_sync_button.setEnabled(True)
        self._refresh_voices_page()

    def _voices_primary_manage_action(self) -> None:
        engine_id = str(self.tts_engine_combo.currentData() or "piper")
        if engine_id == "audiocpp":
            self._import_gallery_reference_voice("audiocpp")
            return
        if engine_id == "piper":
            self._open_voice_manager()
            self._refresh_voices_page()
            return
        if engine_id == "chatterbox":
            self._import_gallery_reference_voice("chatterbox")
            return
        if engine_id == "indextts":
            self._import_gallery_reference_voice("indextts")
            return
        if engine_id == "omnivoice":
            self._import_gallery_reference_voice("omnivoice")
            return
        if engine_id == "qwen" and self._qwen_model_kind() == "voice_clone":
            self._import_gallery_reference_voice("qwen")
            return
        if engine_id == "f5_russian":
            self._import_gallery_reference_voice("f5_russian")

    def _show_chatterbox_voice_manage_menu(self) -> None:
        self._import_chatterbox_reference_voice()

    def _import_chatterbox_reference_voice(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("import_reference_voice", "Import reference voice"),
            "",
            self.tr("audio_files", "Audio files (*.mp3 *.wav)"),
        )
        if not selected:
            return
        try:
            destination = self.chatterbox_reference_voice_manager.import_voice(
                Path(selected)
            )
        except Exception as exc:
            self._show_error(self.tr("import_failed", "Import failed"), str(exc))
            return
        self.log_view.append_event(f"Imported Chatterbox reference voice: {destination.name}")
        self._refresh_voices_page()

    def _import_gallery_reference_voice(self, engine_id: str) -> None:
        review = self.settings.get("review", {})
        if not isinstance(review, dict):
            review = {}
        with tempfile.TemporaryDirectory(prefix="ltv_clone_voice_") as temporary:
            dialog = CloneVoiceDialog(
                self,
                whisper_manager=self.faster_whisper_manager,
                whisper_device=str(review.get("device", "cpu")),
                whisper_compute_type=str(review.get("compute_type", "int8")),
                ffmpeg_path=self.settings.get("ffmpeg_path", "ffmpeg/ffmpeg.exe"),
                recording_directory=Path(temporary),
                translate=self.tr,
            )
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            values = dialog.values()
            source = Path(values["source"])
            if (
                engine_id in {"f5_russian", "qwen", "audiocpp"}
                and not str(values["ref_text"]).strip()
            ):
                self._show_error(
                    self.tr("import_failed", "Import failed"),
                    self.tr(
                        "reference_transcript_required",
                        "This cloning engine requires a reference audio file and its exact transcript.",
                    ),
                )
                return
            try:
                voice = self.voice_gallery_manager.import_reference_voice(
                    engine_id,
                    source,
                    name=str(values["name"]),
                    language=str(values["language"]),
                    language_name=str(values["language_name"]),
                    ref_text=str(values["ref_text"]),
                    short_description=str(values["short_description"]),
                    gender=str(values["gender"]),
                    age_style=str(values["age_style"]),
                    voice_style=str(values["voice_style"]),
                    tags=list(values["tags"]),
                    ffmpeg_path=self.settings.get("ffmpeg_path", "ffmpeg/ffmpeg.exe"),
                )
            except Exception as exc:
                self._show_error(self.tr("import_failed", "Import failed"), str(exc))
                return
        self.log_view.append_event(f"Imported {engine_id} reference voice: {voice.name}")
        if engine_id == "audiocpp":
            self._apply_audiocpp_gallery_reference(voice)
            self._save_settings()
        if engine_id == "indextts":
            self._apply_indextts_gallery_reference(voice)
            self._save_settings()
        if engine_id == "qwen":
            self._apply_qwen_gallery_reference(voice)
            self._save_settings()
        self._refresh_voices_page()

    def _open_voice_design_dialog(self) -> None:
        if self.tts_engine_combo.currentData() == "omnivoice":
            self._open_omnivoice_design_dialog()
            return
        config = self._audiocpp_settings()
        if self.tts_engine_combo.currentData() != "audiocpp" or config["model"] not in {"breeze_tts_2_q8_0", *VOXCPM_MODELS}:
            return
        if not self.audiocpp_manager.is_installed(config["model"], config["backend"]):
            return
        from app.ui.breeze_voice_design_dialog import BreezeVoiceDesignDialog
        self.voices_player.stop()
        from app.ui.voxcpm_voice_design_dialog import VoxCPMVoiceDesignDialog
        designer = VoxCPMVoiceDesignDialog if config["model"] in VOXCPM_MODELS else BreezeVoiceDesignDialog
        dialog = designer(
            self.engine_host_client, self.voice_gallery_manager, config,
            self.settings.get("ffmpeg_path", "ffmpeg/ffmpeg.exe"), self.tr, self,
        )
        dialog.voice_saved.connect(self._on_breeze_designed_voice_saved)
        self.breeze_design_dialog = dialog
        try:
            dialog.exec()
        finally:
            self.breeze_design_dialog = None
            dialog.deleteLater()

    def _on_breeze_designed_voice_saved(self, voice) -> None:
        self._apply_audiocpp_gallery_reference(voice)
        self._refresh_voices_page()

    def _open_omnivoice_design_dialog(self) -> None:
        if not self.omnivoice_manager.is_installed():
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                self.tr(
                    "omnivoice_runtime_missing",
                    "OmniVoice is not installed yet. Open Settings > TTS Engines "
                    "and click Install.",
                ),
            )
            return
        dialog = OmniVoiceDesignDialog(self, self.tr)
        dialog.generate_button.clicked.connect(
            lambda _checked=False: self._start_omnivoice_design_preview(dialog)
        )
        dialog.play_button.clicked.connect(
            lambda _checked=False: self._play_omnivoice_design_preview(dialog)
        )
        dialog.save_button.clicked.connect(
            lambda _checked=False: self._save_omnivoice_design_voice(dialog)
        )
        self.omnivoice_design_dialog = dialog
        dialog.exec()
        if self.omnivoice_design_dialog is dialog:
            self.omnivoice_design_dialog = None

    def _start_omnivoice_design_preview(
        self,
        dialog: OmniVoiceDesignDialog,
    ) -> None:
        if self.omnivoice_design_thread is not None:
            return
        sample_text = dialog.sample_text_edit.toPlainText().strip()
        if not sample_text:
            self._show_error(
                self.tr("missing_text", "Missing text"),
                self.tr(
                    "omnivoice_design_missing_sample",
                    "Add sample text before generating a preview.",
                ),
            )
            return
        design_instruct = dialog.instruction()
        voice_config = {
            "engine": "omnivoice",
            "model": self.omnivoice_model_combo.currentData() or "omnivoice",
            "mode": "design",
            "language": dialog.language_combo.currentData() or "auto",
            "device": self.omnivoice_device_combo.currentData() or "auto",
            "dtype": self.omnivoice_dtype_combo.currentData() or "auto",
            "instruct": design_instruct,
            "num_step": self.omnivoice_num_step_spin.value(),
            "speed": self.omnivoice_engine_speed_spin.value(),
            "duration": self.omnivoice_duration_spin.value(),
        }
        thread = QThread(self)
        from app.ui.voice_design_client import ServerDesignPreviewWorker
        dialog._design_snapshot = (sample_text, design_instruct, dialog.language_combo.currentData())
        dialog._design_busy = True
        dialog.preview_path = None
        dialog.setEnabled(False)
        worker = ServerDesignPreviewWorker(self.engine_host_client, voice_config, sample_text)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(lambda path: self._on_omnivoice_design_preview_ready(dialog, path))
        worker.failed.connect(lambda message: self._on_omnivoice_design_preview_failed(dialog, message))
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_omnivoice_design_worker)
        self.omnivoice_design_worker = worker
        self.omnivoice_design_thread = thread
        dialog.generate_button.setEnabled(False)
        dialog.save_button.setEnabled(False)
        dialog.status_label.setText(
            self.tr(
                "omnivoice_design_generating",
                "Generating preview with OmniVoice...",
            )
        )
        self.log_view.append_event(
            self.tr(
                "omnivoice_design_log_generating",
                "Generating OmniVoice designed voice preview...",
            )
        )
        self.log_view.append_event(f"OmniVoice design instruct: {design_instruct}")
        thread.start()

    def _on_omnivoice_design_preview_ready(
        self,
        dialog: OmniVoiceDesignDialog,
        path: str,
    ) -> None:
        dialog._design_draft_id = self.omnivoice_design_worker.result["draft_id"]
        preview_path = Path(path)
        self.omnivoice_design_preview_path = preview_path
        dialog.preview_path = preview_path
        dialog.status_label.setText(
            self.tr(
                "omnivoice_design_preview_ready",
                "Preview ready. Listen, then save it as a reusable voice.",
            )
        )
        dialog.play_button.setEnabled(True)
        dialog.save_button.setEnabled(True)
        self._play_omnivoice_design_preview(dialog)
        self.log_view.append_event(
            self.tr(
                "omnivoice_design_log_preview_ready",
                "OmniVoice designed voice preview ready.",
            )
        )

    def _on_omnivoice_design_preview_failed(
        self,
        dialog: OmniVoiceDesignDialog,
        message: str,
    ) -> None:
        first_line = message.splitlines()[0] if message else "Unknown error"
        dialog.status_label.setText(
            self.tr(
                "omnivoice_design_preview_failed",
                "Preview failed: {message}",
                message=first_line,
            )
        )
        self.log_view.append_event(message)
        visible_message = message if len(message) <= 1200 else message[:1200] + "\n..."
        self._show_error(self.tr("generation_failed", "Generation failed"), visible_message)

    def _clear_omnivoice_design_worker(self) -> None:
        self.omnivoice_design_worker = None
        self.omnivoice_design_thread = None
        if self.omnivoice_design_dialog is not None:
            self.omnivoice_design_dialog._design_busy = False
            self.omnivoice_design_dialog.setEnabled(True)
            self.omnivoice_design_dialog.generate_button.setEnabled(True)

    def _play_omnivoice_design_preview(self, dialog: OmniVoiceDesignDialog) -> None:
        if dialog.preview_path is None or not dialog.preview_path.is_file():
            return
        self.voices_player.setSource(QUrl.fromLocalFile(str(dialog.preview_path)))
        self.voices_player.play()

    def _save_omnivoice_design_voice(self, dialog: OmniVoiceDesignDialog) -> None:
        if dialog.preview_path is None or not dialog.preview_path.is_file():
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                self.tr(
                    "omnivoice_design_generate_before_save",
                    "Generate a preview before saving the designed voice.",
                ),
            )
            return
        snapshot = (dialog.sample_text_edit.toPlainText().strip(), dialog.instruction(), dialog.language_combo.currentData())
        if snapshot != getattr(dialog, "_design_snapshot", None):
            self._show_error(self.tr("generation_failed", "Generation failed"),
                             self.tr("breeze_design_changed", "The design has changed. Generate a new preview before saving."))
            return
        metadata = dialog.voice_metadata()
        try:
            from .save_reference_voice import save_designed_voice
            from .voice_design_client import ServerDesignGallery
            gallery = ServerDesignGallery(self.engine_host_client, self.voice_gallery_manager, dialog._design_draft_id)
            voice = save_designed_voice(
                dialog, gallery,
                "omnivoice",
                dialog.preview_path,
                translate=self.tr,
                name=str(metadata["name"]),
                language=str(metadata["language"]),
                language_name=str(metadata["language_name"]),
                ref_text=str(metadata["ref_text"]),
                short_description=str(metadata["short_description"]),
                gender=str(metadata["gender"]),
                age_style=str(metadata["age_style"]),
                voice_style=str(metadata["voice_style"]),
                tags=list(metadata["tags"]),
                ffmpeg_path=self.settings.get("ffmpeg_path", "ffmpeg/ffmpeg.exe"),
                min_duration_seconds=1.0,
                max_duration_seconds=60.0,
            )
        except Exception as exc:
            self._show_error(self.tr("import_failed", "Import failed"), str(exc))
            return
        if voice is None:
            return
        dialog.status_label.setText(
            self.tr("omnivoice_design_saved_voice", "Saved voice: {name}", name=voice.name)
        )
        self.log_view.append_event(
            self.tr(
                "omnivoice_design_log_saved_voice",
                "Saved OmniVoice designed voice: {name}",
                name=voice.name,
            )
        )
        self._refresh_voices_page()

    def _install_chatterbox_reference_voice(self, row_index: int) -> None:
        if not 0 <= row_index < len(self.voice_page_rows):
            return
        self._install_chatterbox_reference_voice_data(self.voice_page_rows[row_index])

    def _install_chatterbox_reference_voice_data(
        self,
        row: dict[str, object],
    ) -> None:
        voice = row.get("voice")
        if isinstance(voice, ChatterboxReferenceVoice):
            self._start_chatterbox_voice_operation("install", voice)

    def _remove_chatterbox_reference_voice(self, row_index: int) -> None:
        if not 0 <= row_index < len(self.voice_page_rows):
            return
        self._remove_chatterbox_reference_voice_data(self.voice_page_rows[row_index])

    def _remove_chatterbox_reference_voice_data(
        self,
        row: dict[str, object],
    ) -> None:
        voice = row.get("voice")
        if not isinstance(voice, ChatterboxReferenceVoice):
            return
        choice = QMessageBox.question(
            self,
            self.tr("remove_voice", "Remove voice"),
            self.tr(
                "remove_voice_confirm",
                "Remove {voice} from this computer?",
                voice=voice.display_name,
            ),
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        self._start_chatterbox_voice_operation("remove", voice)

    def _start_chatterbox_voice_operation(
        self,
        operation: str,
        voice: ChatterboxReferenceVoice | None = None,
    ) -> None:
        if self.chatterbox_voice_thread is not None:
            return
        self.voices_progress_bar.setVisible(True)
        self.voices_progress_bar.setRange(0, 0 if operation == "install_pack" else 100)
        self.voices_progress_bar.setValue(0)
        thread = QThread(self)
        worker = ChatterboxVoiceWorker(
            ChatterboxReferenceVoiceManager(),
            operation,
            voice,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_chatterbox_voice_progress)
        worker.finished.connect(self._on_chatterbox_voice_finished)
        worker.failed.connect(self._on_chatterbox_voice_failed)
        worker.cancelled.connect(self._on_chatterbox_voice_cancelled)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_chatterbox_voice_worker)
        self.chatterbox_voice_worker = worker
        self.chatterbox_voice_thread = thread
        thread.start()

    def _on_chatterbox_voice_progress(
        self,
        current: int,
        total: int,
        message: str,
    ) -> None:
        if total:
            self.voices_progress_bar.setRange(0, 100)
            self.voices_progress_bar.setValue(max(0, min(100, int(current / total * 100))))
        self.voices_status_label.setText(message)
        self.log_view.append_event(message)

    def _on_chatterbox_voice_finished(self, message: str) -> None:
        self.voices_progress_bar.setVisible(False)
        self.chatterbox_reference_voice_manager = ChatterboxReferenceVoiceManager()
        self.log_view.append_event(f"Chatterbox reference voices updated: {message}")
        self._refresh_voices_page()

    def _on_chatterbox_voice_failed(self, message: str) -> None:
        self.voices_progress_bar.setVisible(False)
        self.log_view.append_event(message)
        self._show_error(self.tr("generation_failed", "Generation failed"), message)

    def _on_chatterbox_voice_cancelled(self) -> None:
        self.voices_progress_bar.setVisible(False)
        self.log_view.append_event(
            self.tr("voice_download_cancelled", "Voice download cancelled")
        )

    def _clear_chatterbox_voice_worker(self) -> None:
        self.chatterbox_voice_worker = None
        self.chatterbox_voice_thread = None
        self.voices_progress_bar.setVisible(False)
        self._refresh_voices_page()

    def _restore_settings(self) -> None:
        previous = self._restoring_settings
        self._restoring_settings = True
        try:
            self._restore_settings_widgets()
        finally:
            self._restoring_settings = previous
        self._update_text_normalization_editor_state()
        self._mark_normalization_preview_stale()

    def _restore_settings_widgets(self) -> None:
        self.hf_token_edit.setText(str(self.settings.get("hf_token") or ""))
        preferences = output_preferences(self.settings)
        with QSignalBlocker(self.output_mode_combo), QSignalBlocker(self.output_picker):
            self.output_mode_combo.setCurrentIndex(0 if preferences["output_dir_mode"] == "relative" else 1)
            self.output_picker.set_path(preferences["output_dir"])
        self.projects_picker.set_path(self._default_project_parent())
        self._ensure_default_music_selection()
        self.gpu_device_selection = configure_gpu_device(
            self.settings.get("gpu_device_index", AUTO_GPU_DEVICE),
            self.gpu_detection_result,
        )
        self._select_combo_data(
            self.gpu_device_combo,
            self.gpu_device_selection,
        )
        selected_engine = self.settings.get("tts_engine", "piper")
        if selected_engine == "kokoro_python":
            selected_engine = "kokoro"
        self._populate_tts_engine_combo(selected_engine)
        self._select_combo_data(
            self.tts_engine_combo,
            selected_engine,
        )
        self.piper_path_edit.setText(
            str(self.settings.get("piper_path", "engines/piper/piper.exe"))
        )
        api_tts = self._api_tts_settings()
        openai = api_tts.get("openai", {})
        self.openai_api_key_edit.setText(str(openai.get("api_key", "")))
        self._select_combo_data(
            self.openai_model_combo,
            openai.get("model", "gpt-4o-mini-tts"),
        )
        self._select_combo_data(self.openai_voice_combo, openai.get("voice", "marin"))
        self.openai_instructions_edit.setText(
            str(openai.get("instructions", ""))
        )

        kokoro = self.settings.get("kokoro", {})
        if not isinstance(kokoro, dict):
            kokoro = {}
        self._select_combo_data(
            self.kokoro_python_voice_combo,
            kokoro.get("voice", "af_heart"),
        )

        chatterbox = self.settings.get("chatterbox", {})
        if not isinstance(chatterbox, dict):
            chatterbox = {}
        self._select_combo_data(
            self.chatterbox_model_combo,
            chatterbox.get("model", "multilingual_v3"),
        )
        self._select_combo_data(
            self.chatterbox_language_combo,
            chatterbox.get("language", "en"),
        )
        self._select_combo_data(
            self.chatterbox_device_combo,
            chatterbox.get("device", "auto"),
        )
        self.chatterbox_reference_picker.set_path(
            str(chatterbox.get("reference_audio_path", ""))
        )
        self.chatterbox_exaggeration_spin.setValue(
            float(chatterbox.get("exaggeration", 0.5))
        )
        self.chatterbox_cfg_spin.setValue(
            float(chatterbox.get("cfg_weight", 0.5))
        )

        qwen = self.settings.get("qwen", {})
        if not isinstance(qwen, dict):
            qwen = {}
        self._select_combo_data(
            self.qwen_model_combo,
            qwen.get("model", "custom_voice_0_6b"),
        )
        self._select_combo_data(
            self.qwen_language_combo,
            qwen.get("language", "Spanish"),
        )
        self._select_combo_data(
            self.qwen_speaker_combo,
            qwen.get("speaker", "Serena"),
        )
        self._select_combo_data(
            self.qwen_device_combo,
            qwen.get("device", "auto"),
        )
        self._select_combo_data(
            self.qwen_dtype_combo,
            qwen.get("dtype", "auto"),
        )
        self.qwen_instruct_edit.setText(str(qwen.get("instruct", "")))
        self.qwen_reference_picker.set_path(
            str(qwen.get("reference_audio_path", ""))
        )
        self.qwen_reference_text_edit.setPlainText(
            str(qwen.get("reference_text", ""))
        )
        self._refresh_qwen_model_fields()
        self._ensure_default_qwen_reference(allow_sync=False)

        self._load_indextts_settings()
        self._load_audiocpp_settings()
        omnivoice = self.settings.get("omnivoice", {})
        if not isinstance(omnivoice, dict):
            omnivoice = {}
        self._select_combo_data(
            self.omnivoice_model_combo,
            omnivoice.get("model", "omnivoice"),
        )
        self._select_combo_data(
            self.omnivoice_mode_combo,
            "clone",
        )
        self._select_combo_data(
            self.omnivoice_language_combo,
            omnivoice.get("language", "auto"),
        )
        self._select_combo_data(
            self.omnivoice_device_combo,
            omnivoice.get("device", "auto"),
        )
        self._select_combo_data(
            self.omnivoice_dtype_combo,
            omnivoice.get("dtype", "auto"),
        )
        self.omnivoice_instruct_edit.setText(
            str(
                omnivoice.get(
                    "instruct",
                    "female, young adult, moderate pitch",
                )
            )
        )
        self.omnivoice_reference_picker.set_path(
            str(omnivoice.get("reference_audio_path", ""))
        )
        self.omnivoice_reference_text_edit.setPlainText(
            str(omnivoice.get("reference_text", ""))
        )
        self._ensure_default_omnivoice_reference(allow_sync=False)
        self.omnivoice_num_step_spin.setValue(
            int(omnivoice.get("num_step", 32))
        )
        self.omnivoice_engine_speed_spin.setValue(
            float(omnivoice.get("speed", 1.0))
        )
        self.omnivoice_duration_spin.setValue(
            float(omnivoice.get("duration", 0.0))
        )

        f5_russian = self.settings.get("f5_russian", {})
        if not isinstance(f5_russian, dict):
            f5_russian = {}
        self._select_combo_data(
            self.f5_russian_model_combo,
            f5_russian.get("model", "f5tts_v1_base_v2"),
        )
        self._select_combo_data(
            self.f5_russian_device_combo,
            f5_russian.get("device", "auto"),
        )
        self.f5_russian_reference_picker.set_path(
            str(f5_russian.get("reference_audio_path", ""))
        )
        self.f5_russian_reference_text_edit.setPlainText(
            str(f5_russian.get("reference_text", ""))
        )
        if self.f5_russian_manager.is_installed():
            self._ensure_default_f5_russian_reference(allow_sync=False)
        self.f5_russian_stress_checkbox.setChecked(
            bool(f5_russian.get("use_stress", True))
        )
        self.f5_russian_nfe_spin.setValue(int(f5_russian.get("nfe_step", 32)))
        self.f5_russian_speed_spin.setValue(float(f5_russian.get("speed", 1.0)))
        self.f5_russian_remove_silence_checkbox.setChecked(
            bool(f5_russian.get("remove_silence", True))
        )

        review = self.settings.get("review", {})
        if not isinstance(review, dict):
            review = {}
        self.review_enabled_checkbox.setChecked(bool(review.get("enabled", False)))
        self.review_auto_checkbox.setChecked(
            bool(review.get("auto_verify_after_generation", False))
        )
        self._select_combo_data(self.review_model_combo, review.get("model", "small"))
        self._select_combo_data(self.review_device_combo, review.get("device", "cpu"))
        self._select_combo_data(
            self.review_compute_combo,
            review.get("compute_type", "int8"),
        )
        self._select_combo_data(
            self.review_language_combo,
            review.get("language", "auto"),
        )
        self.review_beam_spin.setValue(int(review.get("beam_size", 1)))
        self.review_threshold_spin.setValue(
            float(review.get("approve_threshold", 92.0))
        )
        self.review_max_retries_spin.setValue(int(review.get("max_retries", 0)))
        self.review_empty_audio_retries_spin.setValue(int(review.get("empty_audio_retries", 3)))
        self.review_tail_enabled_checkbox.setChecked(
            bool(review.get("tail_analysis_enabled", False))
        )
        self.review_tail_autocut_checkbox.setChecked(
            bool(review.get("tail_autocut_enabled", False))
        )
        self.review_tail_safety_spin.setValue(
            float(review.get("tail_safety_margin_seconds", 0.40))
        )
        self.review_tail_warning_spin.setValue(
            float(review.get("tail_warning_threshold_seconds", 0.50))
        )
        self.review_tail_failure_spin.setValue(
            float(review.get("tail_failure_threshold_seconds", 1.00))
        )
        self._update_review_tail_controls_state()
        self._refresh_whisper_status()
        self._restore_local_server_settings()
        self.text_normalization_panel.set_configuration(
            self.settings.get("text_normalization", {})
        )
        self._refresh_russian_silero_status()

        elevenlabs = api_tts.get("elevenlabs", {})
        self.elevenlabs_api_key_edit.setText(str(elevenlabs.get("api_key", "")))
        self.elevenlabs_voice_id_edit.setText(
            str(elevenlabs.get("voice_id", ""))
        )
        self._select_combo_data(
            self.elevenlabs_model_combo,
            elevenlabs.get("model_id", "eleven_flash_v2_5"),
        )
        self._select_combo_data(
            self.elevenlabs_output_combo,
            elevenlabs.get("output_format", "pcm_24000"),
        )
        self.elevenlabs_stability_spin.setValue(
            float(elevenlabs.get("stability", 0.5))
        )
        self.elevenlabs_similarity_spin.setValue(
            float(elevenlabs.get("similarity_boost", 0.75))
        )
        self.elevenlabs_style_spin.setValue(float(elevenlabs.get("style", 0.0)))
        self.elevenlabs_speaker_boost_checkbox.setChecked(
            bool(elevenlabs.get("use_speaker_boost", True))
        )

        gemini = api_tts.get("gemini", {})
        self.gemini_api_key_edit.setText(str(gemini.get("api_key", "")))
        self._select_combo_data(
            self.gemini_model_combo,
            gemini.get("model", "gemini-3.1-flash-tts-preview"),
        )
        self._select_combo_data(
            self.gemini_voice_combo,
            gemini.get("voice", "Kore"),
        )
        self.gemini_prompt_edit.setText(str(gemini.get("prompt", "")))

        azure = api_tts.get("azure", {})
        self.azure_api_key_edit.setText(str(azure.get("api_key", "")))
        self.azure_region_edit.setText(str(azure.get("region", "")))
        self.azure_voice_edit.setText(
            str(azure.get("voice", "en-US-JennyNeural"))
        )
        self._select_combo_data(
            self.azure_output_combo,
            azure.get("output_format", "riff-24khz-16bit-mono-pcm"),
        )
        self.azure_style_edit.setText(str(azure.get("style", "")))
        self._on_tts_engine_changed()

        self.speed_spin.setValue(float(self.settings.get("speed", 1.0)))
        paragraph_min = max(
            0,
            int(self.settings.get("paragraph_pause_min_ms", 450)),
        )
        paragraph_max = max(
            paragraph_min,
            int(self.settings.get("paragraph_pause_max_ms", 900)),
        )
        self.paragraph_pause_min_spin.setValue(paragraph_min / 1000)
        self.paragraph_pause_max_spin.setValue(paragraph_max / 1000)
        self.adaptive_pause_checkbox.setChecked(
            bool(self.settings.get("adaptive_paragraph_pause", True))
        )
        self.group_short_dialogue_checkbox.setChecked(
            bool(self.settings.get("group_short_dialogue", True))
        )
        self.paragraph_length_reference_spin.setValue(
            int(self.settings.get("paragraph_length_reference_chars", 600))
        )
        self.paragraph_length_extra_spin.setValue(
            int(self.settings.get("paragraph_length_extra_ms", 650)) / 1000
        )
        self.periodic_pause_every_spin.setValue(
            int(self.settings.get("periodic_pause_every_paragraphs", 5))
        )
        periodic_min = max(
            0,
            int(self.settings.get("periodic_pause_min_ms", 350)),
        )
        periodic_max = max(
            periodic_min,
            int(self.settings.get("periodic_pause_max_ms", 750)),
        )
        self.periodic_pause_min_spin.setValue(periodic_min / 1000)
        self.periodic_pause_max_spin.setValue(periodic_max / 1000)
        self._select_combo_data(
            self.split_combo,
            "safe_chunks",
        )
        try:
            default_chunk_size = int(self.settings.get("chunk_size", 300))
        except (TypeError, ValueError):
            default_chunk_size = 300
        self.chunk_size_spin.setValue(default_chunk_size)
        engine_chunk_sizes = self.settings.get("engine_chunk_sizes", {})
        if not isinstance(engine_chunk_sizes, dict):
            engine_chunk_sizes = {}

        def chunk_size_for(engine: str) -> int:
            try:
                value = int(engine_chunk_sizes.get(engine, 0) or 0)
            except (TypeError, ValueError):
                value = 0
            default = int(DEFAULT_SETTINGS["engine_chunk_sizes"].get(engine, 300))
            return value if value >= MIN_CHUNK_SIZE else default

        self.piper_chunk_size_spin.setValue(chunk_size_for("piper"))
        self.kokoro_chunk_size_spin.setValue(chunk_size_for("kokoro"))
        self.chatterbox_chunk_size_spin.setValue(chunk_size_for("chatterbox"))
        self.qwen_chunk_size_spin.setValue(chunk_size_for("qwen"))
        self.omnivoice_chunk_size_spin.setValue(chunk_size_for("omnivoice"))
        self.indextts_chunk_size_spin.setValue(chunk_size_for("indextts"))
        self.audiocpp_chunk_size_spin.setValue(chunk_size_for("audiocpp"))
        self.breeze_chunk_size_spin.setValue(chunk_size_for("audiocpp:breeze_tts_2_q8_0"))
        self.cosyvoice3_chunk_size_spin.setValue(chunk_size_for("audiocpp:cosyvoice3_q8_0"))
        self.voxcpm_chunk_size_spin.setValue(chunk_size_for("audiocpp:voxcpm2_q8_0"))
        self.fish_chunk_size_spin.setValue(chunk_size_for("audiocpp:fish_audio_s2_pro_q8_0"))
        self.f5_russian_chunk_size_spin.setValue(chunk_size_for("f5_russian"))
        self._select_combo_data(
            self.audio_format_combo,
            self.settings.get("audio_format", "mp3"),
        )
        self._refresh_audio_quality_choices(
            preferred=self.settings.get("audio_quality", "standard")
        )
        self.normalize_checkbox.setChecked(
            bool(self.settings.get("normalize_audio", False))
        )
        self.ai_asset_location_edit.setText(str(large_assets_root()))
        self.auto_delete_segment_wavs_checkbox.setChecked(
            bool(self.settings.get("auto_delete_segment_wavs_after_mix", False))
        )
        self._refresh_wav_cache_stats()
        self.editor_highlighting_checkbox.setChecked(
            bool(self.settings.get("editor_syntax_highlighting", True))
        )
        self._set_editor_highlighting_enabled(
            self.editor_highlighting_checkbox.isChecked()
        )
        self._set_markup_toolbar_visible(
            bool(self.settings.get("show_markup_toolbar", True))
        )
        self.markup_corrector_checkbox.setChecked(
            bool(self.settings.get("markup_corrector_enabled", True))
        )
        self._set_markup_corrector_enabled(
            self.markup_corrector_checkbox.isChecked()
        )
        self.podcast_enabled_checkbox.setChecked(
            bool(self.settings.get("podcast_enabled", False))
        )
        self.background_enabled_checkbox.setChecked(
            bool(self.settings.get("background_enabled", False))
        )
        self.background_picker.set_path(self.settings.get("background_path", ""))
        self.music_library_picker.set_path(
            self.settings.get("music_library_dir", "music/background")
        )
        self.sfx_library_picker.set_path(
            self.settings.get("sfx_library_dir", "music/sfx")
        )
        self.background_loop_checkbox.setChecked(
            bool(self.settings.get("background_loop", True))
        )
        self.voice_volume_db_spin.setValue(
            float(self.settings.get("voice_volume_db", 0.0))
        )
        self.background_volume_spin.setValue(
            float(
                self.settings.get(
                    "music_volume_db",
                    self._percent_to_db(
                        int(self.settings.get("background_volume_percent", 45))
                    ),
                )
            )
        )
        self.voice_start_offset_spin.setValue(
            int(self.settings.get("voice_start_offset_ms", 2000))
        )
        self.music_tail_spin.setValue(
            int(self.settings.get("music_tail_ms", 2000))
        )
        self.fade_in_spin.setValue(
            float(self.settings.get("music_fade_in_seconds", 1.0))
        )
        self.fade_out_spin.setValue(
            float(self.settings.get("music_fade_out_seconds", 1.0))
        )
        self.podcast_gap_spin.setValue(
            int(self.settings.get("podcast_gap_ms", 500)) / 1000
        )
        self.podcast_normalize_checkbox.setChecked(
            bool(self.settings.get("podcast_normalize", True))
        )
        self.podcast_ducking_checkbox.setChecked(
            bool(self.settings.get("podcast_ducking", True))
        )
        self._select_combo_data(
            self.ducking_strength_combo,
            self.settings.get("ducking_strength", "low"),
        )
        self.open_folder_checkbox.setChecked(
            bool(self.settings.get("open_output_on_finish", True))
        )
        self.save_next_to_source_checkbox.setChecked(bool(self.settings.get("save_next_to_source", False)))
        self.use_source_filename_checkbox.setChecked(bool(self.settings.get("use_source_filename", False)))
        self.ui_language_combo.blockSignals(True)
        self._select_combo_data(
            self.ui_language_combo,
            self.settings.get("ui_language", "en"),
        )
        self.ui_language_combo.blockSignals(False)
        saved_language = str(self.settings.get("language", ""))
        self._select_combo_data(self.language_combo, saved_language)
        self._filter_voices()
        self._select_combo_data(
            self.voice_combo,
            self.settings.get("voice_id", ""),
        )
        self.video_storyboard_settings.set_configuration(
            self.settings.get("video_storyboard", {})
        )
        self.continuity_analysis_settings.set_configuration(
            self.settings.get("video_storyboard", {}).get("continuity_analysis", {})
        )
        self.video_storyboard_page.set_configuration(
            self.settings.get("video_storyboard", {})
        )
        self.log_view.append_event(
            self.tr(
                "voices_found",
                "Discovered {count} valid Piper voice(s).",
                count=len(self.voices),
            )
        )

    def _api_tts_settings(self) -> dict[str, dict[str, object]]:
        value = self.settings.get("api_tts", {})
        if not isinstance(value, dict):
            return {}
        return {
            str(key): dict(item) if isinstance(item, dict) else {}
            for key, item in value.items()
        }

    def _change_ui_language(self) -> None:
        language = str(self.ui_language_combo.currentData() or "en")
        if language == self.translator.language:
            return
        text = self.text_editor.toPlainText()
        page_index = self.page_stack.currentIndex()
        self._save_settings()
        self.settings["ui_language"] = language
        self.settings_manager.save(self.settings)
        self.translator.set_language(language)

        self._rebuild_interface(text, page_index)

    def _reset_settings_to_defaults(self, _checked: bool = False) -> None:
        choice = QMessageBox.question(
            self,
            self.tr("reset_settings_confirm_title", "Restore default settings"),
            self.tr(
                "reset_settings_confirm_message",
                "All application preferences, engine selections, and saved API keys "
                "will be reset. Downloaded models, voices, projects, music, and generated "
                "audio will not be deleted. Continue?",
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return

        text = self.text_editor.toPlainText()
        page_index = self.page_stack.currentIndex()
        defaults = deepcopy(DEFAULT_SETTINGS)
        defaults["storage"] = deepcopy(self.settings.get("storage", {}))
        previous_gpu_device = self.gpu_device_selection
        self.settings_manager.save(defaults)
        self.settings = self.settings_manager.settings
        default_gpu_device = normalize_gpu_device(
            self.settings.get("gpu_device_index", AUTO_GPU_DEVICE)
        )
        if default_gpu_device != previous_gpu_device:
            self._unload_faster_whisper()
            self._unload_preloaded_tts_engine(log_message=False)
            self.engine_host_client.shutdown()
        self.gpu_device_selection = configure_gpu_device(
            default_gpu_device,
            self.gpu_detection_result,
        )
        self.translator.set_language(str(self.settings["ui_language"]))
        self.ui_theme = normalize_theme(self.settings.get("ui_theme", "light"))
        application = QApplication.instance()
        if application is not None:
            application.setProperty("uiTheme", self.ui_theme)
        self._rebuild_interface(text, page_index)
        self.statusBar().showMessage(
            self.tr("reset_settings_done", "Default settings restored."),
            5000,
        )

    def _rebuild_interface(self, text: str, page_index: int) -> None:
        old_central = self.takeCentralWidget()
        previous = self._restoring_settings
        self._restoring_settings = True
        try:
            self.setWindowTitle(self.tr("app_title", "LocalText2Voice"))
            self._build_ui()
            self._apply_style()
            self._load_voices()
            self._restore_settings()
        finally:
            self._restoring_settings = previous

        self.text_editor.setPlainText(text)
        if page_index == 1:
            self._show_settings_page()
        elif page_index == 2:
            self._show_music_page()
        elif page_index == 3:
            self._show_review_page()
        elif page_index == 4:
            self._show_mix_preview_page()
        elif page_index == 5:
            self._show_voices_page()
        elif page_index == 6:
            self._show_bulk_audiobooks_page()
        elif page_index == 7:
            self._show_video_storyboard_page()
        else:
            self._show_generation()
        self._set_running(False)
        if old_central is not None:
            old_central.deleteLater()

    @staticmethod
    def _select_combo_data(combo: QComboBox, value: object) -> None:
        index = combo.findData(value)
        if index >= 0:
            combo.setCurrentIndex(index)
        elif combo.isEditable() and str(value or "").strip():
            combo.setEditText(str(value).strip())

    def _omnivoice_language_value(self) -> str:
        value = self.omnivoice_language_combo.currentText().strip()
        return "auto" if value.casefold() in {"", "auto", "default"} else value

    def _refresh_audio_quality_choices(
        self,
        _index: int = -1,
        preferred: object | None = None,
    ) -> None:
        if not hasattr(self, "audio_quality_combo"):
            return
        current = (
            preferred
            if preferred is not None
            else self.audio_quality_combo.currentData()
        )
        spec = audio_format_spec(self.audio_format_combo.currentData() or "mp3")
        self.audio_quality_combo.blockSignals(True)
        self.audio_quality_combo.clear()
        for preset in spec.qualities:
            self.audio_quality_combo.addItem(preset.label, preset.id)
        selected = self.audio_quality_combo.findData(current)
        if selected < 0:
            selected = self.audio_quality_combo.findData(spec.default_quality)
        self.audio_quality_combo.setCurrentIndex(max(0, selected))
        self.audio_quality_combo.blockSignals(False)

    def _import_document(self) -> None:
        path_text, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("import_file", "Import file"),
            "",
            self.tr(
                "supported_documents",
                "Supported documents (*.txt *.md *.docx *.epub);;"
                "Text files (*.txt);;Markdown files (*.md);;"
                "Word documents (*.docx);;EPUB files (*.epub)",
            ),
        )
        if not path_text:
            return
        try:
            document = ProjectManager.load_document(Path(path_text))
            if self.current_audiobook_id is None and not self._save_project():
                return
            audiobook = self.audiobook_store.get_audiobook(self.current_audiobook_id)
            self.settings = settings_for_document(
                self.settings, document, Path(path_text), audiobook.title, audiobook.project_dir
            )
            self.text_editor.setPlainText(document.text)
            self._mark_project_dirty()
            self._show_original_text_tab()
            self.log_view.append_event(f"Imported: {path_text}")
        except (DocumentImportError, OSError, ValueError) as exc:
            self._show_error(self.tr("import_failed", "Import failed"), str(exc))

    def _stored_project_id(self) -> int | None:
        try:
            value = self.settings.get("current_project_id")
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    def _mark_project_dirty(self) -> None:
        if not getattr(self, "_loading_project", False):
            self.project_dirty = True

    def _current_audiobook(self):
        audiobook = self.audiobook_store.get_audiobook(self.current_audiobook_id)
        return audiobook or self.audiobook_store.latest_audiobook()

    def _refresh_wav_cache_stats(self, *, force: bool = True) -> None:
        if not hasattr(self, "wav_cache_stats_label"):
            return
        self.wav_cache_stats_controller.request(
            self.audiobook_store,
            self.current_audiobook_id,
            Path(tempfile.gettempdir()),
            self._active_temp_audio_dirs(),
            force=force,
        )

    def _wav_cache_stats_busy(self) -> None:
        self.wav_cache_stats_label.setText(self.tr("calculating", "Calculating..."))
        self.cleanup_current_wavs_button.setEnabled(False)
        self.cleanup_all_wavs_button.setEnabled(False)
        self.cleanup_temp_audio_button.setEnabled(False)

    def _wav_cache_stats_failed(self, message: str) -> None:
        self.wav_cache_stats_label.setText(f'{self.tr("error", "Error")}: {message}')
        self.log_view.append_event(f"Could not calculate WAV cache statistics: {message}")

    def _apply_wav_cache_stats(self, stats: WavCacheStats) -> None:
        current_count, current_bytes = stats.current
        all_count, all_bytes = stats.all_projects
        temp_count, temp_bytes = stats.temporary
        self.wav_cache_stats_label.setText(
            self.tr(
                "wav_cache_stats",
                "Current project: {current_count} WAV(s), {current_size}. "
                "All projects: {all_count} WAV(s), {all_size}. "
                "Abandoned temp: {temp_count} file(s), {temp_size}.",
                current_count=current_count,
                current_size=self._format_bytes(current_bytes),
                all_count=all_count,
                all_size=self._format_bytes(all_bytes),
                temp_count=temp_count,
                temp_size=self._format_bytes(temp_bytes),
            )
        )
        cleanup_allowed = self._can_cleanup_wav_cache()
        self.cleanup_current_wavs_button.setEnabled(
            cleanup_allowed and current_count > 0
        )
        self.cleanup_all_wavs_button.setEnabled(cleanup_allowed and all_count > 0)
        self.cleanup_temp_audio_button.setEnabled(
            cleanup_allowed and temp_count > 0
        )

    def _can_cleanup_wav_cache(self) -> bool:
        return (
            self.worker is None
            and self.verification_thread is None
            and self.segment_regeneration_thread is None
            and self.audiobook_rebuild_thread is None
        )

    def _cleanup_current_project_wavs(self) -> None:
        if not self._can_cleanup_wav_cache():
            QMessageBox.information(
                self,
                self.tr("delete_wav_cache", "Delete WAV cache"),
                self.tr(
                    "cleanup_wavs_busy",
                    "Wait until generation or review work finishes before deleting WAV files.",
                ),
            )
            return
        audiobook = self._current_audiobook()
        if audiobook is None:
            QMessageBox.information(
                self,
                self.tr("delete_wav_cache", "Delete WAV cache"),
                self.tr("no_current_project", "No current project found."),
            )
            return
        choice = QMessageBox.question(
            self,
            self.tr("delete_wav_cache", "Delete WAV cache"),
            self.tr(
                "cleanup_current_wavs_confirm",
                "Delete segment WAV files for the current project? "
                "Final MP3 files will not be deleted.",
            ),
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        self._cleanup_wav_cache(audiobook.id)

    def _cleanup_all_project_wavs(self) -> None:
        if not self._can_cleanup_wav_cache():
            QMessageBox.information(
                self,
                self.tr("delete_wav_cache", "Delete WAV cache"),
                self.tr(
                    "cleanup_wavs_busy",
                    "Wait until generation or review work finishes before deleting WAV files.",
                ),
            )
            return
        choice = QMessageBox.question(
            self,
            self.tr("delete_wav_cache", "Delete WAV cache"),
            self.tr(
                "cleanup_all_wavs_confirm",
                "Delete segment WAV files for all projects? "
                "Final MP3 files will not be deleted.",
            ),
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        self._cleanup_wav_cache(None)

    def _cleanup_abandoned_temp_audio(self) -> None:
        if not self._can_cleanup_wav_cache():
            QMessageBox.information(
                self,
                self.tr("delete_wav_cache", "Delete WAV cache"),
                self.tr(
                    "cleanup_wavs_busy",
                    "Wait until generation or review work finishes before deleting WAV files.",
                ),
            )
            return
        dirs = self._temp_audio_cache_dirs()
        if not dirs:
            QMessageBox.information(
                self,
                self.tr("delete_wav_cache", "Delete WAV cache"),
                self.tr("cleanup_wavs_none", "No segment WAV files found."),
            )
            self._refresh_wav_cache_stats()
            return
        choice = QMessageBox.question(
            self,
            self.tr("delete_wav_cache", "Delete WAV cache"),
            self.tr(
                "cleanup_temp_audio_confirm",
                "Delete abandoned LocalText2Voice temporary audio folders? "
                "Final MP3 files and project files will not be deleted.",
            ),
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        count, size = self._delete_temp_audio_cache_dirs(dirs)
        self._refresh_wav_cache_stats()
        message = self.tr(
            "cleanup_temp_audio_complete",
            "Deleted {count} temporary file(s), freed {size}.",
            count=count,
            size=self._format_bytes(size),
        )
        self.log_view.append_event(message)
        QMessageBox.information(
            self,
            self.tr("delete_wav_cache", "Delete WAV cache"),
            message,
        )

    def _cleanup_wav_cache(self, audiobook_id: int | None) -> None:
        try:
            count, size = self.audiobook_store.cleanup_segment_wav_cache(audiobook_id)
        except OSError as exc:
            self._show_error(
                self.tr("cleanup_wavs_failed", "WAV cleanup failed"),
                str(exc),
            )
            return
        self._refresh_wav_cache_stats()
        if hasattr(self, "review_table"):
            self._refresh_review_page()
        message = (
            self.tr(
                "cleanup_wavs_complete",
                "Deleted {count} WAV file(s), freed {size}.",
                count=count,
                size=self._format_bytes(size),
            )
            if count
            else self.tr("cleanup_wavs_none", "No segment WAV files found.")
        )
        self.log_view.append_event(message)
        QMessageBox.information(
            self,
            self.tr("delete_wav_cache", "Delete WAV cache"),
            message,
        )

    def _temp_audio_cache_stats(self) -> tuple[int, int]:
        count = 0
        size = 0
        for directory in self._temp_audio_cache_dirs():
            directory_count, directory_size = self._directory_file_stats(directory)
            count += directory_count
            size += directory_size
        return count, size

    def _temp_audio_cache_dirs(self) -> list[Path]:
        return temporary_audio_directories(
            Path(tempfile.gettempdir()), self._active_temp_audio_dirs()
        )

    def _active_temp_audio_dirs(self) -> tuple[Path, ...]:
        if hasattr(self, "audio_mix_preview_panel"):
            return (Path(self.audio_mix_preview_panel.temp_dir.name),)
        return ()

    @staticmethod
    def _directory_file_stats(directory: Path) -> tuple[int, int]:
        return directory_file_stats(directory)

    def _delete_temp_audio_cache_dirs(self, directories: list[Path]) -> tuple[int, int]:
        count = 0
        size = 0
        for directory in directories:
            directory_count, directory_size = self._directory_file_stats(directory)
            try:
                shutil.rmtree(directory)
            except OSError:
                continue
            count += directory_count
            size += directory_size
        return count, size

    def _current_project_title(self) -> str:
        audiobook = self.audiobook_store.get_audiobook(self.current_audiobook_id)
        if audiobook is not None and audiobook.title.strip():
            return audiobook.title.strip()
        return str(getattr(self, "_draft_project_title", "Project1")).strip() or "Project1"

    def _refresh_project_title_header(self) -> None:
        if not hasattr(self, "project_title_edit"):
            return
        title = self._current_project_title()
        if self.project_title_edit.text() != title:
            self.project_title_edit.blockSignals(True)
            self.project_title_edit.setText(title)
            self.project_title_edit.blockSignals(False)

    def _start_project_title_edit(self) -> None:
        self.project_title_edit.setFocus()
        self.project_title_edit.selectAll()

    def _commit_project_title(self, *, sync_folder: bool = False) -> None:
        if not hasattr(self, "project_title_edit"):
            return
        previous = self._current_project_title()
        title = self.project_title_edit.text().strip()
        if not title:
            self.project_title_edit.setText(previous)
            return
        current = self.audiobook_store.get_audiobook(self.current_audiobook_id)
        if title == previous:
            if not sync_folder:
                return
            expected = safe_project_folder_name(title)
            if current is None or re.fullmatch(re.escape(expected) + r"(?: \(\d+\))?", current.project_dir.name, re.IGNORECASE):
                return
        original_settings = deepcopy(self.settings)
        try:
            if current is not None:
                self._check_project_rename_idle()
                self._release_audio_previews()
            book = book_metadata_from_settings(self.settings, previous)
            if bool(book.get("title_follows_project", True)):
                book["title"] = title
            self.settings = settings_with_book_metadata(self.settings, book)
            self.settings_manager.settings = self.settings
            if self.current_audiobook_id is not None:
                audiobook = self.audiobook_store.rename_audiobook(
                    self.current_audiobook_id, title
                )
                self._refresh_renamed_project_paths(current.project_dir, audiobook)
                stored_settings = json.loads(audiobook.project_settings_json or "{}")
                if isinstance(stored_settings, dict):
                    stored_book = book_metadata_from_settings(stored_settings, title)
                    stored_book, cover = prepare_project_cover(
                        audiobook.project_dir,
                        str(stored_book.get("title") or title),
                        stored_book,
                    )
                    stored_settings = settings_with_book_metadata(
                        stored_settings, stored_book
                    )
                    audiobook = self.audiobook_store.update_project_settings(
                        audiobook.id, stored_settings
                    )
                    self.settings = settings_with_book_metadata(
                        self.settings, stored_book
                    )
                    self.settings_manager.settings = self.settings
                    for value in (
                        audiobook.clean_audio_path,
                        audiobook.mix_audio_path,
                    ):
                        if value:
                            update_m4b_tags_atomic(Path(value), stored_book, cover)
            else:
                self._draft_project_title = title
                self.project_dirty = True
            self.settings_manager.save(self.settings)
            self._populate_recent_projects_menu()
            self.log_view.append_event(
                self.tr("project_renamed", "Project renamed: {title}", title=title)
            )
        except Exception as exc:
            actual = self.audiobook_store.get_audiobook(self.current_audiobook_id)
            if actual is not None and current is not None and actual.project_dir != current.project_dir:
                self._refresh_renamed_project_paths(current.project_dir, actual)
                self.settings_manager.save(self.settings)
            elif actual is None or actual.title == previous:
                self.settings = original_settings
                self.settings_manager.settings = self.settings
            self.project_title_edit.setText(actual.title if actual else previous)
            self._show_error(self.tr("rename_project", "Rename project"), str(exc))

    def _check_project_rename_idle(self) -> None:
        names = (
            "verification_thread", "asset_storage_thread", "whisper_thread",
            "video_storyboard_planner_thread", "video_storyboard_frame_thread",
            "video_storyboard_image_edit_thread", "video_storyboard_video_thread",
            "video_storyboard_render_thread",
        )
        preview = self.audio_mix_preview_panel
        review_segment = self._selected_review_segment() if hasattr(self, "review_source_detail") else None
        pending_review_text = review_segment is not None and self.review_source_detail.toPlainText().strip() != review_segment.source_text.strip()
        busy = self._project_audio_write_in_progress() or any(
            getattr(self, name, None) is not None for name in names
        ) or any(getattr(preview, name, None) is not None for name in (
            "waveform_thread", "sfx_waveform_thread", "render_thread",
        )) or pending_review_text or bool(preview.dirty_event_uids) or any(dialog.isVisible() for dialog in self.findChildren(QDialog))
        if busy:
            raise RuntimeError(self.tr(
                "project_rename_busy",
                "Finish active tasks, save pending mix or review edits and close project dialogs before renaming the project.",
            ))

    def _refresh_renamed_project_paths(self, old_dir: Path, audiobook) -> None:
        new_dir = audiobook.project_dir
        absolute_output = self.settings.get("output_dir") if self.settings.get("output_dir_mode") == "absolute" else None
        self.settings = relocate_paths(self.settings, old_dir, new_dir)
        if absolute_output is not None:
            self.settings["output_dir"] = absolute_output
        self.settings_manager.settings = self.settings
        for editor in (self.text_editor, self.normalized_text_editor):
            text = editor.toPlainText()
            updated = relocate_markup(text, old_dir, new_dir)
            if updated != text:
                cursor = editor.textCursor()
                position = cursor.position()
                with QSignalBlocker(editor):
                    cursor.beginEditBlock()
                    cursor.select(QTextCursor.SelectionType.Document)
                    cursor.insertText(updated)
                    cursor.endEditBlock()
                    cursor.setPosition(min(position, editor.document().characterCount() - 1))
                    editor.setTextCursor(cursor)
        # Refresh path-bearing views without reloading the source editor: its
        # unsaved text, selection and undo history belong to the current session.
        for picker in self.findChildren(PathPicker) + self.findChildren(FilePicker):
            if picker is self.output_picker and absolute_output is not None:
                continue
            with QSignalBlocker(picker):
                picker.set_path(relocate_paths(picker.path(), old_dir, new_dir))
        self.last_output_folder = relocate_paths(self.last_output_folder, old_dir, new_dir)
        self.review_after_generation_outputs = relocate_paths(self.review_after_generation_outputs, old_dir, new_dir)
        self.audio_mix_preview_panel.clear_context()
        if audiobook.clean_audio_path and Path(audiobook.clean_audio_path).is_file():
            self._set_audio_mix_preview_context(Path(audiobook.clean_audio_path))
        page = self.video_storyboard_page
        state = relocate_paths(page.project_state(), old_dir, new_dir)
        source = state.get("source", {})
        if source.get("project_id") == audiobook.id:
            saved_state = load_storyboard_state(new_dir)
            if saved_state is not None:
                state["_revision"] = saved_state.get("_revision")
            with QSignalBlocker(page):
                page.set_audiobook_source(
                    audiobook.id, audiobook.title, source.get("text", ""),
                    source.get("narration_cues", []), source.get("duration_seconds", 0),
                    source.get("audio_path", ""), source.get("voice_start_offset_seconds") or 0,
                    str(new_dir),
                )
                page.restore_project_state(state)
        self._refresh_review_page()
        self._refresh_wav_cache_stats()
        self.project_title_edit.setToolTip(str(new_dir))
        self.log_view.append_event(self.tr(
            "project_folder_renamed", "Project folder: {path}", path=str(new_dir),
        ))

    def _open_book_properties(self) -> None:
        if str(self.audio_format_combo.currentData() or "mp3") != "m4b":
            choice = QMessageBox.question(
                self,
                self.tr("m4b_required", "M4B required"),
                self.tr(
                    "m4b_properties_required_message",
                    "Book properties and covers are embedded when Audio format is M4B. Switch to M4B now?",
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if choice != QMessageBox.StandardButton.Yes:
                return
            index = self.audio_format_combo.findData("m4b")
            if index >= 0:
                self.audio_format_combo.setCurrentIndex(index)
        self.settings["audio_format"] = "m4b"

        audiobook = self.audiobook_store.get_audiobook(self.current_audiobook_id)
        project_settings = self.settings
        if audiobook is not None:
            try:
                stored = json.loads(audiobook.project_settings_json or "{}")
                if isinstance(stored, dict):
                    project_settings = stored
            except json.JSONDecodeError:
                pass
        title = self._current_project_title()
        old_book = book_metadata_from_settings(project_settings, title)
        dialog = BookPropertiesDialog(
            old_book,
            title,
            self.tr,
            audiobook.project_dir if audiobook is not None else None,
            self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        book = dialog.metadata()
        try:
            if audiobook is not None:
                book, cover = prepare_project_cover(
                    audiobook.project_dir, str(book.get("title") or title), book
                )
                project_settings = settings_with_book_metadata(project_settings, book)
                audiobook = self.audiobook_store.update_project_settings(
                    audiobook.id, project_settings
                )
                for value in (audiobook.clean_audio_path, audiobook.mix_audio_path):
                    if value:
                        update_m4b_tags_atomic(Path(value), book, cover)
            else:
                project_settings = settings_with_book_metadata(project_settings, book)
                self.project_dirty = True
            self.settings = settings_with_book_metadata(self.settings, book)
            self.settings_manager.settings = self.settings
            self.settings_manager.save(self.settings)
            self.log_view.append_event(
                self.tr("book_properties_saved", "M4B book properties saved.")
            )
            if (
                audiobook is not None
                and old_book.get("chapter_mode") != book.get("chapter_mode")
            ):
                segments = self.audiobook_store.list_segments(audiobook.id)
                if segments and all(
                    segment.wav_path and Path(segment.wav_path).is_file()
                    for segment in segments
                ):
                    self.log_view.append_event(
                        self.tr(
                            "m4b_chapters_rebuild",
                            "Chapter settings changed. Rebuilding M4B from cached WAV segments without running TTS again.",
                        )
                    )
                    QTimer.singleShot(0, self._start_review_rebuild)
                elif segments:
                    self.log_view.append_event(
                        self.tr(
                            "m4b_chapters_rebuild_unavailable",
                            "Chapter settings were saved, but cached WAV segments are missing; regenerate audio to apply them.",
                        )
                    )
        except Exception as exc:
            self._show_error(self.tr("book_properties", "M4B book properties"), str(exc))

    def _project_settings_snapshot(self) -> dict[str, object]:
        self._save_settings()
        snapshot = json.loads(json.dumps(self.settings))
        snapshot.pop("projects_dir", None)
        snapshot.pop("sidebar_collapsed", None)
        snapshot.pop("hf_token", None)
        snapshot.pop("qwen_downloads", None)
        snapshot["current_project_id"] = self.current_audiobook_id
        return snapshot

    def _project_voice_config_snapshot(self) -> dict[str, object]:
        voice_config = self._current_voice_config()
        if voice_config is not None:
            return voice_config
        return {"engine": str(self.settings.get("tts_engine", "piper") or "piper")}

    def _default_project_parent(self) -> Path:
        stored = str(self.settings.get("projects_dir", "") or "").strip()
        return resolve_app_path(stored or "projects")

    def _on_projects_folder_changed(self, value: str) -> None:
        if self._restoring_settings:
            return
        self.settings["projects_dir"] = value.strip() or "projects"
        try:
            self.settings_manager.save(self.settings)
        except OSError as exc:
            self._show_error(self.tr("project_save_failed", "Could not save project"), str(exc))

    def _automatic_project_location(self, title: str) -> tuple[str, Path]:
        parent = self._default_project_parent()
        parent.mkdir(parents=True, exist_ok=True)
        while True:
            target = self._unique_bulk_project_dir(parent, title)
            try:
                target.mkdir()
            except FileExistsError:
                continue
            return title, target

    @staticmethod
    def _safe_project_folder_name(title: str) -> str:
        return safe_project_folder_name(title)

    def _bulk_generation_settings_snapshot(self) -> dict[str, object]:
        keys = (
            "ffmpeg_path",
            "pause_between_blocks_ms",
            "pause_between_chapters_ms",
            "paragraph_pause_min_ms",
            "paragraph_pause_max_ms",
            "adaptive_paragraph_pause",
            "group_short_dialogue",
            "paragraph_length_reference_chars",
            "paragraph_length_extra_ms",
            "periodic_pause_every_paragraphs",
            "periodic_pause_min_ms",
            "periodic_pause_max_ms",
            "normalize_audio",
            "background_loop",
            "background_volume_percent",
            "voice_volume_db",
            "music_volume_db",
            "voice_start_offset_ms",
            "music_tail_ms",
            "music_fade_in_seconds",
            "music_fade_out_seconds",
            "podcast_gap_ms",
            "podcast_normalize",
            "podcast_ducking",
            "ducking_strength",
            "audio_format",
            "audio_quality",
            "mp3_bitrate",
            "text_normalization",
            "metadata",
            "review",
            "piper_path",
            "markup_music_volume_db",
            "ambient_volume_db",
            "sfx_volume_db",
            "voice_muted",
            "background_music_muted",
            "markup_music_muted",
            "ambient_muted",
            "sfx_muted",
            "markup_audio_solo_track",
        )
        snapshot = {
            key: deepcopy(self.settings[key])
            for key in keys
            if key in self.settings
        }
        snapshot["background_enabled"] = True
        return snapshot

    @staticmethod
    def _read_bulk_text_file(path: Path) -> tuple[str, str]:
        raw = path.read_bytes()
        if not raw:
            raise ValueError(f"The source file is empty: {path}")
        encodings = (
            ("utf-8-sig",),
            ("utf-16",) if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else (),
            ("cp1252",),
        )
        last_error: UnicodeDecodeError | None = None
        for group in encodings:
            for encoding in group:
                try:
                    text = raw.decode(encoding)
                except UnicodeDecodeError as exc:
                    last_error = exc
                    continue
                if not text.strip():
                    raise ValueError(f"The source file contains no readable text: {path}")
                return text, hashlib.sha256(raw).hexdigest()
        raise ValueError(f"Could not decode text file {path}: {last_error}")

    def _unique_bulk_project_dir(self, parent: Path, title: str) -> Path:
        base_name = self._safe_project_folder_name(title)
        candidate = parent / base_name
        index = 2
        while candidate.exists():
            candidate = parent / f"{base_name} ({index})"
            index += 1
        return candidate

    def _refresh_bulk_audiobooks_page(self) -> None:
        if not hasattr(self, "bulk_audiobooks_page"):
            return
        music_dir = library_directory(self.settings, "music")
        music_files = audio_library_files(music_dir)
        default_music = self._selected_music_path()
        self.bulk_audiobooks_page.set_music_files(music_files, default_music)
        self.bulk_audiobooks_page.set_output_parent(self._default_project_parent())
        review_value = self.settings.get("review", {})
        review_settings = (
            dict(review_value) if isinstance(review_value, dict) else {}
        )
        self.bulk_audiobooks_page.set_creation_flow_context(
            review_settings,
            self.faster_whisper_manager.is_installed(),
        )
        engine_id = str(self.tts_engine_combo.currentData() or "piper")
        voice = str(
            self.generation_voice_combo.currentText()
            or self.tr("default", "Default")
        )
        self.bulk_audiobooks_page.set_frozen_profile_summary(
            self.tr(
                "bulk_profile_summary",
                "The task will freeze the current production profile when it "
                "is created: {engine} · {voice} · {export}.",
                engine=self._tts_engine_label(engine_id),
                voice=voice,
                export=self.audio_format_combo.currentText(),
            )
        )
        selected = self.bulk_audiobooks_page.selected_batch_id()
        self.bulk_audiobooks_page.set_batches(
            self.bulk_audiobook_store.list_batches(),
            selected_batch_id=selected or self.active_bulk_batch_id,
        )

    def _refresh_bulk_audiobook_details(self, batch_id: int) -> None:
        if not hasattr(self, "bulk_audiobooks_page"):
            return
        self.bulk_audiobooks_page.set_batch_details(
            self.bulk_audiobook_store.get_batch(batch_id),
            self.bulk_audiobook_store.list_items(batch_id),
        )

    def _create_bulk_audiobook_task(self, payload: object) -> None:
        if not isinstance(payload, dict):
            return
        create_only = bool(payload.get("create_only", False))
        sources_value = payload.get("sources", [])
        sources = list(sources_value) if isinstance(sources_value, list) else []
        if not sources:
            self._show_error(
                self.tr("bulk_no_sources", "No source books"),
                self.tr("bulk_no_sources_message", "Add at least one TXT file."),
            )
            return
        if self.bulk_audiobook_thread is not None:
            self._show_error(
                self.tr("bulk_already_running", "Bulk task is running"),
                self.tr(
                    "bulk_already_running_message",
                    "Pause or cancel the current bulk task before creating another one.",
                ),
            )
            return
        if not create_only and self.worker_thread is not None:
            self._show_error(
                self.tr("generation_busy", "Generation already in progress"),
                self.tr(
                    "bulk_wait_for_generation",
                    "Finish or cancel the current audiobook before starting a bulk task.",
                ),
            )
            return
        output_text = str(payload.get("output_parent", "")).strip()
        if not output_text:
            self._show_error(
                self.tr("output_error", "Output folder error"),
                self.tr("bulk_choose_parent", "Choose a parent folder for the projects."),
            )
            return
        output_parent = Path(output_text).expanduser().resolve()
        try:
            output_parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._show_error(self.tr("output_error", "Output folder error"), str(exc))
            return

        prepared: list[dict[str, object]] = []
        seen_paths: set[Path] = set()
        try:
            for source in sources:
                if not isinstance(source, dict):
                    continue
                source_path = Path(str(source.get("source_path", ""))).expanduser().resolve()
                if source_path in seen_paths:
                    continue
                if not source_path.is_file() or source_path.suffix.casefold() != ".txt":
                    raise ValueError(f"TXT source file not found: {source_path}")
                text, source_hash = self._read_bulk_text_file(source_path)
                title = str(source.get("title", "")).strip() or source_path.stem
                cover_path = str(source.get("cover_path", "")).strip()
                if cover_path:
                    resolved_cover = Path(cover_path).expanduser().resolve()
                    if not resolved_cover.is_file():
                        raise ValueError(f"Cover image not found: {resolved_cover}")
                    cover_path = str(resolved_cover)
                music_path = str(source.get("music_path", "")).strip()
                if music_path:
                    resolved_music = Path(music_path).expanduser().resolve()
                    if not resolved_music.is_file():
                        raise ValueError(f"Background music file not found: {resolved_music}")
                    music_path = str(resolved_music)
                prepared.append(
                    {
                        "source_path": source_path,
                        "source_sha256": source_hash,
                        "source_text": text,
                        "title": title,
                        "cover_path": cover_path,
                        "music_path": music_path,
                    }
                )
                seen_paths.add(source_path)
        except (OSError, ValueError) as exc:
            self._show_error(self.tr("bulk_validation_failed", "Bulk task validation failed"), str(exc))
            return
        if not prepared:
            return

        self._save_settings()
        voice_config = self._current_voice_config()
        if voice_config is None:
            return
        engine_id = str(voice_config.get("engine", "piper"))
        split_mode = str(self.split_combo.currentData() or "safe_chunks")
        export_mode = "single"
        chunk_size = self._current_chunk_size(engine_id)
        generation_settings = self._bulk_generation_settings_snapshot()
        creation_flow = str(payload.get("creation_flow", "settings") or "settings")
        if creation_flow not in {
            "settings",
            "auto_review",
            "review_only",
            "generation_only",
        }:
            creation_flow = "settings"
        review_value = generation_settings.get("review", {})
        frozen_review = dict(review_value) if isinstance(review_value, dict) else {}
        review_policy = "default"
        if creation_flow == "auto_review":
            frozen_review["enabled"] = True
            frozen_review["auto_verify_after_generation"] = True
            frozen_review["max_retries"] = max(
                1,
                min(5, int(payload.get("flow_max_retries", 1) or 1)),
            )
            review_policy = "on"
        elif creation_flow == "review_only":
            frozen_review["enabled"] = True
            frozen_review["auto_verify_after_generation"] = True
            frozen_review["max_retries"] = 0
            review_policy = "on"
        elif creation_flow == "generation_only":
            review_policy = "off"
        generation_settings["review"] = frozen_review
        settings_review_enabled = bool(frozen_review.get("enabled", False)) and bool(
            frozen_review.get("auto_verify_after_generation", False)
        )
        automatic_review_required = review_policy == "on" or (
            review_policy == "default" and settings_review_enabled
        )
        play_alignment_required = any(
            any(
                event.type == "play"
                for event in LTVMarkupParser.parse(str(entry["source_text"])).events
            )
            for entry in prepared
        )
        if (
            not create_only
            and (automatic_review_required or play_alignment_required)
            and not self.faster_whisper_manager.is_installed()
        ):
            missing_message = (
                self.tr(
                    "bulk_play_whisper_required_message",
                    "At least one source uses PLAY markup, which requires Faster "
                    "Whisper for word-level alignment in every creation flow. Install "
                    "it from Settings > Review.",
                )
                if play_alignment_required
                else self.tr(
                    "bulk_flow_whisper_required_message",
                    "The selected creation flow requires Faster Whisper. Install it "
                    "from Settings > Review or choose Generation only.",
                )
            )
            self._show_error(
                self.tr("whisper_required", "Faster Whisper required"),
                missing_message,
            )
            return
        project_settings = json.loads(json.dumps(self.settings, default=str))
        project_settings.pop("current_project_id", None)
        project_settings.pop("hf_token", None)
        project_settings.pop("qwen_downloads", None)
        task_title = str(payload.get("title", "")).strip() or self.tr(
            "bulk_audiobooks", "Bulk Audiobooks"
        )
        item_rows: list[dict[str, object]] = []
        try:
            for entry in prepared:
                title = str(entry["title"])
                project_dir = self._unique_bulk_project_dir(output_parent, title)
                output_dir = self._project_output_dir(project_dir)
                per_project_settings = deepcopy(project_settings)
                per_project_settings["bulk_task"] = {
                    "title": task_title,
                    "source_path": str(entry["source_path"]),
                }
                book = book_metadata_from_settings(per_project_settings, title)
                book["title"] = title
                book["title_follows_project"] = True
                if str(entry.get("cover_path", "")):
                    book["cover_mode"] = "custom"
                    book["cover_source_path"] = str(entry["cover_path"])
                book, _cover = prepare_project_cover(
                    project_dir, str(book.get("title") or title), book
                )
                per_project_settings = settings_with_book_metadata(
                    per_project_settings, book
                )
                audiobook = self.audiobook_store.create_audiobook(
                    str(entry["source_text"]),
                    dict(voice_config),
                    output_dir,
                    split_mode,
                    export_mode,
                    title,
                    per_project_settings,
                    project_dir,
                )
                item_rows.append(
                    {
                        "source_path": str(entry["source_path"]),
                        "source_sha256": str(entry["source_sha256"]),
                        "title": title,
                        "music_path": str(entry["music_path"]),
                        "audiobook_id": audiobook.id,
                    }
                )
            batch = self.bulk_audiobook_store.create_batch(
                task_title,
                {
                    "voice_config": dict(voice_config),
                    "generation_settings": generation_settings,
                    "split_mode": split_mode,
                    "export_mode": export_mode,
                    "chunk_size": chunk_size,
                    "output_parent": str(output_parent),
                    "creation_flow": creation_flow,
                    "creation_flow_label": str(
                        payload.get("creation_flow_label", "")
                    ).strip(),
                    "creation_flow_summary": str(
                        payload.get("creation_flow_summary", "")
                    ).strip(),
                    "review_policy": review_policy,
                    "profile_summary": self.tr(
                        "bulk_profile_compact",
                        "{engine} · {voice} · {export}",
                        engine=self._tts_engine_label(engine_id),
                        voice=str(
                            self.generation_voice_combo.currentText()
                            or self.tr("default", "Default")
                        ),
                        export=self.audio_format_combo.currentText(),
                    ),
                },
                item_rows,
                task_type="create_projects" if create_only else "txt_to_audiobooks",
            )
        except Exception as exc:
            self._show_error(self.tr("bulk_creation_failed", "Could not create bulk task"), str(exc))
            return

        if create_only:
            for item in self.bulk_audiobook_store.list_items(batch.id):
                self.bulk_audiobook_store.update_item(
                    item.id,
                    status="complete",
                    progress_current=1,
                    progress_total=1,
                    message="Editable project created.",
                )
            self.bulk_audiobook_store.set_batch_status(batch.id, "complete")
        self.bulk_audiobooks_page.clear_sources()
        self._refresh_bulk_audiobooks_page()
        self.bulk_audiobooks_page.show_monitor(batch.id)
        self.log_view.append_event(
            self.tr(
                "bulk_created",
                "Bulk task created: {title} ({count} projects).",
                title=task_title,
                count=len(item_rows),
            )
        )
        if not create_only:
            self._start_bulk_audiobook_task(batch.id)

    def _start_bulk_audiobook_task(self, batch_id: int) -> None:
        if self.bulk_audiobook_thread is not None:
            return
        if self.worker_thread is not None:
            self._show_error(
                self.tr("generation_busy", "Generation already in progress"),
                self.tr(
                    "bulk_wait_for_generation",
                    "Finish or cancel the current audiobook before starting a bulk task.",
                ),
            )
            return
        batch = self.bulk_audiobook_store.get_batch(batch_id)
        if batch is None or not any(
            item.status == "queued"
            for item in self.bulk_audiobook_store.list_items(batch_id)
        ):
            return
        thread = QThread(self)
        worker = BulkAudiobookWorker(
            self.bulk_audiobook_store,
            self.audiobook_store,
            self.engine_host_client,
            batch_id,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.batchUpdated.connect(self._on_bulk_audiobook_updated)
        worker.itemUpdated.connect(self._on_bulk_audiobook_item_updated)
        worker.progress.connect(self._on_bulk_audiobook_progress)
        worker.log.connect(self.log_view.append_event)
        worker.finished.connect(self._on_bulk_audiobook_finished)
        worker.finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_bulk_audiobook_worker)
        self.bulk_audiobook_worker = worker
        self.bulk_audiobook_thread = thread
        self.active_bulk_batch_id = batch_id
        self._update_audio_preview_lock()
        self._refresh_bulk_audiobooks_page()
        thread.start()

    def _pause_bulk_audiobook_task(self, batch_id: int) -> None:
        if self.active_bulk_batch_id != batch_id or self.bulk_audiobook_worker is None:
            return
        self.bulk_audiobook_worker.request_pause()
        self._refresh_bulk_audiobooks_page()

    def _cancel_bulk_audiobook_task(self, batch_id: int) -> None:
        choice = QMessageBox.question(
            self,
            self.tr("cancel_bulk_task", "Cancel bulk task"),
            self.tr(
                "cancel_bulk_task_message",
                "Cancel the current generation and all pending books? Completed "
                "projects and audio will be kept.",
            ),
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        if self.active_bulk_batch_id == batch_id and self.bulk_audiobook_worker is not None:
            self.bulk_audiobook_worker.request_cancel()
        else:
            self.bulk_audiobook_store.cancel_pending(batch_id)
            self.bulk_audiobook_store.set_batch_status(batch_id, "cancelled")
            self._refresh_bulk_audiobooks_page()

    def _retry_bulk_audiobook_task(self, batch_id: int) -> None:
        if self.bulk_audiobook_thread is not None:
            return
        if self.bulk_audiobook_store.retry_failed(batch_id):
            self._refresh_bulk_audiobooks_page()
            self._start_bulk_audiobook_task(batch_id)

    @Slot(int)
    def _on_bulk_audiobook_updated(self, _batch_id: int) -> None:
        self._refresh_bulk_audiobooks_page()

    @Slot(int)
    def _on_bulk_audiobook_item_updated(self, _item_id: int) -> None:
        self._refresh_selected_bulk_audiobook_details()

    def _refresh_selected_bulk_audiobook_details(self) -> None:
        if not hasattr(self, "bulk_audiobooks_page"):
            return
        selected = self.bulk_audiobooks_page.selected_batch_id()
        if selected is not None:
            self._refresh_bulk_audiobook_details(selected)

    @Slot(int, int, str)
    def _on_bulk_audiobook_progress(
        self,
        _current: int,
        _total: int,
        message: str,
    ) -> None:
        self.statusBar().showMessage(message)

    @Slot(int, str)
    def _on_bulk_audiobook_finished(self, _batch_id: int, status: str) -> None:
        self.log_view.append_event(
            self.tr(
                "bulk_finished",
                "Bulk task finished with status: {status}.",
                status=status,
            )
        )
        self._refresh_bulk_audiobooks_page()

    @Slot()
    def _clear_bulk_audiobook_worker(self) -> None:
        self.bulk_audiobook_worker = None
        self.bulk_audiobook_thread = None
        self.active_bulk_batch_id = None
        self._update_audio_preview_lock()
        self._refresh_bulk_audiobooks_page()

    def _open_bulk_audiobook_project(self, audiobook_id: int) -> None:
        if not self._confirm_project_switch():
            return
        self._load_project(audiobook_id)

    def _open_bulk_audiobook_output(self, output_path: str) -> None:
        path = Path(output_path).expanduser()
        folder = path if path.is_dir() else path.parent
        if folder.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder.resolve())))

    def _prompt_project_location(
        self,
        title: str,
        caption: str,
    ) -> tuple[str, Path] | None:
        project_title, accepted = QInputDialog.getText(
            self,
            caption,
            self.tr("project_name_prompt", "Project name"),
            text=title,
        )
        if not accepted:
            return None
        project_title = project_title.strip() or self.tr(
            "untitled_project",
            "Untitled Audiobook",
        )
        parent_text = QFileDialog.getExistingDirectory(
            self,
            self.tr(
                "project_parent_folder_prompt",
                "Choose where to create the project folder",
            ),
            str(self._default_project_parent()),
        )
        if not parent_text:
            return None
        parent = Path(parent_text)
        target = parent / self._safe_project_folder_name(project_title)
        if not self._confirm_project_directory(target):
            return None
        target.mkdir(parents=True, exist_ok=True)
        self.settings["last_project_parent"] = str(parent)
        try:
            self.settings_manager.save(self.settings)
        except OSError:
            pass
        return project_title, target

    def _confirm_project_directory(self, project_dir: Path) -> bool:
        if not project_dir.exists():
            return True
        try:
            has_content = any(project_dir.iterdir())
        except OSError:
            has_content = True
        if not has_content:
            return True
        choice = QMessageBox.question(
            self,
            self.tr("project_folder_exists_title", "Project folder exists"),
            self.tr(
                "project_folder_exists_message",
                "The selected project folder is not empty. Use it anyway?",
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        return choice == QMessageBox.StandardButton.Yes

    @staticmethod
    def _project_manifest_filter() -> str:
        return (
            "LocalText2Voice Project (project.localtext2voice.json project.json "
            "*.lt2vproj *.json);;All files (*.*)"
        )

    def _project_output_dir(self, project_dir: Path) -> Path:
        preferences = self._output_preferences() if hasattr(self, "output_mode_combo") else output_preferences(self.settings)
        output_dir = resolve_project_output(preferences, project_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir

    def _output_preferences(self) -> dict:
        return {"output_dir_mode": self.output_mode_combo.currentData() or "relative",
                "output_dir": self.output_picker.path_edit.text().strip() or "exports"}

    def _output_project_root(self) -> Path:
        if self.current_audiobook_id is not None:
            return self.audiobook_store.project_paths(self.current_audiobook_id).root
        return self._default_project_parent() / safe_project_folder_name(self._current_project_title())

    def _on_output_mode_changed(self) -> None:
        if self._restoring_settings:
            return
        value = self.output_picker.path()
        root = self._output_project_root()
        if self.output_mode_combo.currentData() == "absolute" and not value.is_absolute():
            self.output_picker.set_path(root / value)
        elif self.output_mode_combo.currentData() == "relative" and value.is_absolute():
            try:
                value = value.relative_to(root)
            except ValueError:
                value = Path("exports")
            self.output_picker.set_path(value)
        self._commit_output_preferences()

    def _commit_output_preferences(self) -> None:
        if self._restoring_settings:
            return
        try:
            preferences = self._output_preferences()
            resolve_project_output(preferences, self._output_project_root())
            if self.current_audiobook_id is not None:
                self.audiobook_store.update_project_output(self.current_audiobook_id, preferences)
            self._save_settings()
        except (ValueError, OSError) as exc:
            self._show_error(self.tr("output_folder", "Output folder"), str(exc))

    def _browse_output_folder(self) -> None:
        root = self._output_project_root()
        value = self.output_picker.path()
        initial = value if value.is_absolute() else root / value
        selected = QFileDialog.getExistingDirectory(self, self.tr("output_folder", "Output folder"), str(initial))
        if not selected:
            return
        path = Path(selected)
        if self.output_mode_combo.currentData() == "relative":
            try:
                path = path.relative_to(root)
            except ValueError:
                with QSignalBlocker(self.output_mode_combo):
                    self.output_mode_combo.setCurrentIndex(1)
        self.output_picker.set_path(path)
        self._commit_output_preferences()

    def _materialize_project_book_assets(self, audiobook, settings: dict[str, object]):
        book = book_metadata_from_settings(settings, audiobook.title)
        book, _cover = prepare_project_cover(
            audiobook.project_dir,
            str(book.get("title") or audiobook.title),
            book,
        )
        updated = settings_with_book_metadata(settings, book)
        return self.audiobook_store.update_project_settings(audiobook.id, updated)

    def _save_project(self) -> bool:
        try:
            snapshot = self._project_settings_snapshot()
            voice_config = self._project_voice_config_snapshot()
            if self.current_audiobook_id is None:
                title, project_dir = self._automatic_project_location(
                    self._current_project_title()
                )
                output_dir = self._project_output_dir(project_dir)
                snapshot = self._project_settings_snapshot()
                audiobook = self.audiobook_store.create_audiobook(
                    self.text_editor.toPlainText(),
                    voice_config,
                    output_dir,
                    str(self.split_combo.currentData() or "safe_chunks"),
                    "single",
                    title,
                    snapshot,
                    project_dir,
                )
            else:
                project_dir = self.audiobook_store.project_paths(self.current_audiobook_id).root
                output_dir = self._project_output_dir(project_dir)
                audiobook = self.audiobook_store.save_audiobook_project(
                    self.current_audiobook_id,
                    self.text_editor.toPlainText(),
                    voice_config,
                    output_dir,
                    str(self.split_combo.currentData() or "safe_chunks"),
                    "single",
                    self._current_project_title(),
                    snapshot,
                )
            audiobook = self._materialize_project_book_assets(audiobook, snapshot)
            self._set_current_project(audiobook.id)
            self.project_dirty = False
            self.log_view.append_event(
                self.tr(
                    "project_saved",
                    "Project saved: {title}",
                    title=audiobook.title,
                )
            )
            return True
        except Exception as exc:
            self._show_error(self.tr("project_save_failed", "Could not save project"), str(exc))
            return False

    def _save_project_as(self) -> bool:
        current_title = self._current_project_title()
        location = self._prompt_project_location(
            f"{current_title} Copy",
            self.tr("file_save_as", "Save As"),
        )
        if location is None:
            return False
        title, project_dir = location
        try:
            snapshot = self._project_settings_snapshot()
            voice_config = self._project_voice_config_snapshot()
            output_dir = self._project_output_dir(project_dir)
            snapshot = self._project_settings_snapshot()
            if self.current_audiobook_id is not None:
                audiobook = self.audiobook_store.clone_audiobook(
                    self.current_audiobook_id,
                    title,
                    self.text_editor.toPlainText(),
                    voice_config,
                    output_dir,
                    str(self.split_combo.currentData() or "safe_chunks"),
                    "single",
                    snapshot,
                    project_dir,
                )
            else:
                audiobook = self.audiobook_store.create_audiobook(
                    self.text_editor.toPlainText(),
                    voice_config,
                    output_dir,
                    str(self.split_combo.currentData() or "safe_chunks"),
                    "single",
                    title,
                    snapshot,
                    project_dir,
                )
            audiobook = self._materialize_project_book_assets(audiobook, snapshot)
            self._set_current_project(audiobook.id)
            self.project_dirty = False
            self.log_view.append_event(
                self.tr(
                    "project_saved_as",
                    "Project saved as: {title}",
                    title=audiobook.title,
                )
            )
            return True
        except Exception as exc:
            self._show_error(self.tr("project_save_failed", "Could not save project"), str(exc))
            return False

    def _new_project(self) -> None:
        if not self._confirm_project_switch():
            return
        try:
            self._create_new_project()
        except Exception as exc:
            self._show_error(self.tr("project_save_failed", "Could not save project"), str(exc))

    def _create_new_project(self) -> None:
        title, project_dir = self._automatic_project_location(
            self.audiobook_store.next_project_title()
        )
        output_dir = self._project_output_dir(project_dir)
        snapshot = self._project_settings_snapshot()
        if snapshot.pop("document_source", None):
            snapshot.pop("book_metadata", None)
        audiobook = self.audiobook_store.create_audiobook(
            "",
            {"engine": str(self.settings.get("tts_engine", "piper") or "piper")},
            output_dir,
            str(self.split_combo.currentData() or "safe_chunks"),
            "single",
            title,
            snapshot,
            project_dir,
        )
        audiobook = self._materialize_project_book_assets(
            audiobook, snapshot
        )
        self._load_project(audiobook.id)
        self.log_view.append_event(
            self.tr("project_created", "New project created: {title}", title=title)
        )

    def _open_project_dialog(self) -> None:
        if not self._confirm_project_switch():
            return
        path_text, _selected_filter = QFileDialog.getOpenFileName(
            self,
            self.tr("file_open_project", "Open Project"),
            str(self._default_project_parent()),
            self._project_manifest_filter(),
        )
        if not path_text:
            return
        try:
            audiobook = self.audiobook_store.open_project_manifest(Path(path_text))
        except Exception as exc:
            self._show_error(self.tr("file_open_project", "Open Project"), str(exc))
            return
        self.settings["last_project_parent"] = str(Path(path_text).parent.parent)
        self._load_project(audiobook.id)

    def _populate_recent_projects_menu(self) -> None:
        self.recent_projects_menu.clear()
        projects = self.audiobook_store.list_audiobooks()[:10]
        if not projects:
            empty_action = self.recent_projects_menu.addAction(
                self.tr("file_no_recent_projects", "No recent projects")
            )
            empty_action.setEnabled(False)
            return

        duplicate_titles = {
            project.title
            for project in projects
            if sum(item.title == project.title for item in projects) > 1
        }
        for project in projects:
            label = project.title or self.tr("untitled_project", "Untitled Audiobook")
            if project.title in duplicate_titles:
                label = f"{label} ({project.project_dir.name})"
            action = self.recent_projects_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(project.id == self.current_audiobook_id)
            action.setStatusTip(str(project.project_dir))
            action.triggered.connect(
                lambda _checked=False, audiobook_id=project.id: (
                    self._open_recent_project(audiobook_id)
                )
            )

    def _open_recent_project(self, audiobook_id: int) -> None:
        if audiobook_id == self.current_audiobook_id:
            return
        if not self._confirm_project_switch():
            return
        if self.audiobook_store.get_audiobook(audiobook_id) is None:
            self._show_error(
                self.tr("file_open_recent", "Open Recent"),
                self.tr("project_not_found", "Project not found."),
            )
            return
        self._load_project(audiobook_id)

    def _export_source_text(self) -> None:
        text = self.text_editor.toPlainText()
        audiobook = self.audiobook_store.get_audiobook(self.current_audiobook_id)
        default_path = (
            audiobook.project_dir / "source.txt"
            if audiobook is not None
            else self._default_project_parent() / "source.txt"
        )
        path_text, _selected_filter = QFileDialog.getSaveFileName(
            self,
            self.tr("file_export_source_text", "Export Source Text..."),
            str(default_path),
            "Text files (*.txt);;Markdown files (*.md);;All files (*.*)",
        )
        if not path_text:
            return
        try:
            Path(path_text).write_text(text, encoding="utf-8")
        except OSError as exc:
            self._show_error(
                self.tr("project_save_failed", "Could not save project"),
                str(exc),
            )
            return
        self.log_view.append_event(
            self.tr("source_text_exported", "Source text exported: {path}", path=path_text)
        )

    def _project_status_text(self, audiobook) -> str:
        if audiobook.clean_audio_path and Path(audiobook.clean_audio_path).is_file():
            return self.tr("completed", "Completed")
        segments = self.audiobook_store.list_segments(audiobook.id)
        if segments:
            return self.tr("in_progress", "In progress")
        return self.tr("draft", "Draft")

    def _load_project(self, audiobook_id: int) -> None:
        self.audiobook_store.flush_project_manifest(audiobook_id)
        audiobook = self.audiobook_store.get_audiobook(audiobook_id)
        if audiobook is None:
            self._show_error(
                self.tr("file_open_project", "Open Project"),
                self.tr("project_not_found", "Project not found."),
            )
            return
        self._set_current_project(audiobook.id)
        try:
            project_settings = json.loads(audiobook.project_settings_json or "{}")
        except json.JSONDecodeError:
            project_settings = {}
        previous_loading = self._loading_project
        self._loading_project = True
        try:
            # Keep editor callbacks blocked through the final rehighlight too:
            # formatting changes can emit textChanged without a user edit.
            with (
                QSignalBlocker(self.text_editor),
                QSignalBlocker(self.normalized_text_editor),
                QSignalBlocker(self.editor_tabs),
                self.markup_highlighter.suspend_highlighting(),
                self.normalized_markup_highlighter.suspend_highlighting(),
            ):
                self._show_original_text_tab()
                self.text_editor.setPlainText(audiobook.source_text)
                self.normalized_text_editor.clear()
                if isinstance(project_settings, dict):
                    project_settings.update(output_preferences(project_settings, audiobook.project_dir, audiobook.output_dir))
                    project_settings.pop("projects_dir", None)
                    project_settings.pop("sidebar_collapsed", None)
                    # Download authentication belongs to this installation, not a book.
                    project_settings.pop("hf_token", None)
                    project_settings.pop("qwen_downloads", None)
                    if self.settings.get("document_source") and "book_metadata" not in project_settings:
                        self.settings.pop("book_metadata", None)
                    self.settings.pop("document_source", None)
                    self.settings.update(project_settings)
                    self.settings["current_project_id"] = audiobook.id
                    self.settings_manager.save(self.settings)
                    self._restore_settings()
        finally:
            self._loading_project = previous_loading
        self._mark_normalization_preview_stale()
        self._update_markup_editor_assist()
        self._refresh_project_title_header()
        self.project_dirty = False
        if audiobook.clean_audio_path and Path(audiobook.clean_audio_path).is_file():
            self._set_audio_mix_preview_context(Path(audiobook.clean_audio_path))
        else:
            self.audio_mix_preview_panel.clear_context()
        self._refresh_review_page()
        self._show_generation()
        self.log_view.append_event(
            self.tr("project_opened", "Project opened: {title}", title=audiobook.title)
        )

    def _restore_active_project(self) -> None:
        audiobook = self.audiobook_store.get_audiobook(self.current_audiobook_id)
        if audiobook is None:
            self._set_current_project(None)
            return
        self._loading_project = True
        self.text_editor.setPlainText(audiobook.source_text)
        self._loading_project = False
        self._show_original_text_tab()
        self.project_dirty = False
        if audiobook.clean_audio_path and Path(audiobook.clean_audio_path).is_file():
            self._set_audio_mix_preview_context(Path(audiobook.clean_audio_path))
        else:
            self.audio_mix_preview_panel.clear_context()

    def _set_current_project(self, audiobook_id: int | None) -> None:
        self.current_audiobook_id = audiobook_id
        self.settings["current_project_id"] = audiobook_id
        try:
            self.settings_manager.save(self.settings)
        except OSError as exc:
            self.log_view.append_event(f"Could not save current project id: {exc}")
        if audiobook_id is None:
            self._draft_project_title = self.audiobook_store.next_project_title()
        self._refresh_project_title_header()
        self._refresh_wav_cache_stats()

    def _confirm_project_switch(self) -> bool:
        if not self.project_dirty:
            return True
        choice = QMessageBox.question(
            self,
            self.tr("unsaved_project", "Unsaved project"),
            self.tr(
                "unsaved_project_message",
                "Save changes to the current project before continuing?",
            ),
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
        )
        if choice == QMessageBox.StandardButton.Cancel:
            return False
        if choice == QMessageBox.StandardButton.Save:
            return self._save_project()
        return True

    def _show_about_dialog(self) -> None:
        QMessageBox.information(
            self,
            self.tr("help_about", "About LocalText2Voice"),
            (
                self.tr(
                    "about_text",
                    "LocalText2Voice\nAI Voice & Audio Production\n"
                    "By Esteban, AndromedaNova.com",
                )
                + "\n"
                + self.tr("version_label", "Version: {version}", version=__version__)
            ),
        )

    def _maybe_check_for_updates(self) -> None:
        if not getattr(sys, "frozen", False):
            return
        if self.installer_setup_running:
            QTimer.singleShot(60_000, self._maybe_check_for_updates)
            return
        update_settings = self.settings.get("updates", {})
        if not isinstance(update_settings, dict) or not bool(
            update_settings.get("auto_check", True)
        ):
            return
        try:
            last_checked_at = float(update_settings.get("last_checked_at", 0) or 0)
        except (TypeError, ValueError):
            last_checked_at = 0
        if time.time() - last_checked_at < CHECK_INTERVAL_SECONDS:
            return
        self._check_for_updates(manual=False)

    def _check_for_updates(self, manual: bool) -> None:
        if self.update_check_thread is not None:
            return
        self._update_check_manual = manual
        update_settings = self.settings.setdefault("updates", {})
        if isinstance(update_settings, dict):
            update_settings["last_checked_at"] = int(time.time())
            try:
                self.settings_manager.save(self.settings)
            except OSError as exc:
                self.log_view.append_event(
                    f"Could not save the update check timestamp: {exc}"
                )

        self.check_updates_action.setEnabled(False)
        if manual:
            self.status_label.setText(
                self.tr("checking_for_updates", "Checking for updates...")
            )

        thread = QThread(self)
        worker = UpdateCheckWorker(self.update_manager)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.update_available.connect(self._on_update_available)
        worker.no_update.connect(self._on_no_update_available)
        worker.failed.connect(self._on_update_check_failed)
        worker.done.connect(thread.quit)
        worker.done.connect(worker.deleteLater)
        thread.finished.connect(self._on_update_check_thread_finished)
        thread.finished.connect(thread.deleteLater)
        self.update_check_thread = thread
        self.update_check_worker = worker
        thread.start()

    def _on_update_check_thread_finished(self) -> None:
        self.update_check_thread = None
        self.update_check_worker = None
        if self.update_download_thread is None:
            self.check_updates_action.setEnabled(True)

    def _on_no_update_available(self) -> None:
        if not self._update_check_manual:
            return
        self.status_label.setText(
            self.tr("no_updates_status", "LocalText2Voice is up to date.")
        )
        QMessageBox.information(
            self,
            self.tr("updates_title", "LocalText2Voice updates"),
            self.tr(
                "no_updates_message",
                "You already have the latest version ({version}).",
                version=__version__,
            ),
        )

    def _on_update_check_failed(self, message: str) -> None:
        self.log_view.append_event(f"Update check failed: {message}")
        if self._update_check_manual:
            QMessageBox.warning(
                self,
                self.tr("update_check_failed", "Could not check for updates"),
                message,
            )

    def _on_update_available(self, info: object) -> None:
        if not isinstance(info, UpdateInfo):
            return
        published = info.published_at.replace("T", " ").removesuffix("Z")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle(self.tr("update_available", "Update available"))
        box.setText(
            self.tr(
                "update_available_message",
                "LocalText2Voice {version} is available.",
                version=info.version,
            )
        )
        details = [info.release_name]
        if published:
            details.append(
                self.tr("update_published", "Published: {date}", date=published)
            )
        if info.installer_size:
            details.append(
                self.tr(
                    "update_download_size",
                    "Download: {size}",
                    size=self._format_bytes(info.installer_size),
                )
            )
        box.setInformativeText("\n".join(details))
        if info.release_notes.strip():
            box.setDetailedText(info.release_notes.strip())
        download_button = box.addButton(
            self.tr("download_update", "Download update"),
            QMessageBox.ButtonRole.AcceptRole,
        )
        box.addButton(
            self.tr("remind_me_later", "Later"),
            QMessageBox.ButtonRole.RejectRole,
        )
        box.exec()
        if box.clickedButton() is download_button:
            self._download_update(info)

    def _download_update(self, info: UpdateInfo) -> None:
        if self.update_download_thread is not None:
            return
        self.check_updates_action.setEnabled(False)
        dialog = QProgressDialog(
            self.tr("downloading_update", "Downloading update..."),
            self.tr("cancel", "Cancel"),
            0,
            100,
            self,
        )
        dialog.setWindowTitle(self.tr("updates_title", "LocalText2Voice updates"))
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.setValue(0)

        thread = QThread(self)
        worker = UpdateDownloadWorker(self.update_manager, info)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_update_download_progress)
        worker.finished.connect(self._on_update_download_finished)
        worker.failed.connect(self._on_update_download_failed)
        worker.cancelled.connect(self._on_update_download_cancelled)
        worker.done.connect(thread.quit)
        worker.done.connect(worker.deleteLater)
        thread.finished.connect(self._on_update_download_thread_finished)
        thread.finished.connect(thread.deleteLater)
        dialog.canceled.connect(lambda: worker.request_cancel())
        self.update_progress_dialog = dialog
        self.update_download_thread = thread
        self.update_download_worker = worker
        dialog.show()
        thread.start()

    def _on_update_download_progress(self, percent: int, size_text: str) -> None:
        dialog = self.update_progress_dialog
        if dialog is None:
            return
        if percent < 0:
            dialog.setRange(0, 0)
        else:
            if dialog.maximum() == 0:
                dialog.setRange(0, 100)
            dialog.setValue(percent)
        dialog.setLabelText(
            self.tr(
                "downloading_update_progress",
                "Downloading update... {progress}",
                progress=size_text,
            )
        )

    def _on_update_download_finished(self, installer_path: object) -> None:
        self._close_update_progress_dialog()
        path = Path(installer_path)
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle(self.tr("update_ready", "Update ready"))
        box.setText(
            self.tr(
                "update_verified_message",
                "The update was downloaded and its SHA-256 checksum was verified.",
            )
        )
        box.setInformativeText(
            self.tr(
                "install_update_prompt",
                "Install it now? LocalText2Voice will close before the installer opens.",
            )
        )
        install_button = box.addButton(
            self.tr("install_now", "Install now"),
            QMessageBox.ButtonRole.AcceptRole,
        )
        box.addButton(
            self.tr("install_later", "Later"),
            QMessageBox.ButtonRole.RejectRole,
        )
        box.exec()
        if box.clickedButton() is install_button:
            self._launch_update_installer(path)

    def _on_update_download_failed(self, message: str) -> None:
        self._close_update_progress_dialog()
        self.log_view.append_event(f"Update download failed: {message}")
        QMessageBox.warning(
            self,
            self.tr("update_download_failed", "Could not download the update"),
            message,
        )

    def _on_update_download_cancelled(self) -> None:
        self._close_update_progress_dialog()
        self.status_label.setText(
            self.tr("update_download_cancelled", "Update download cancelled.")
        )

    def _on_update_download_thread_finished(self) -> None:
        self.update_download_thread = None
        self.update_download_worker = None
        if self.update_check_thread is None:
            self.check_updates_action.setEnabled(True)

    def _close_update_progress_dialog(self) -> None:
        if self.update_progress_dialog is not None:
            self.update_progress_dialog.close()
            self.update_progress_dialog.deleteLater()
            self.update_progress_dialog = None

    def _launch_update_installer(self, installer_path: Path) -> None:
        if not self.close():
            return
        try:
            launch_installer(installer_path)
        except UpdateError as exc:
            self.show()
            QMessageBox.critical(
                self,
                self.tr("update_install_failed", "Could not start the installer"),
                str(exc),
            )

    def _music_library_dir(self) -> Path:
        return library_directory(self.settings, "music", create=True)

    def _sfx_library_dir(self) -> Path:
        return library_directory(self.settings, "sfx", create=True)

    def _ensure_default_music_selection(self) -> None:
        if self.settings.get("background_path"):
            return
        default_track = self._music_library_dir() / "relax1.mp3"
        if default_track.is_file():
            self.settings["background_enabled"] = True
            self.settings["background_path"] = str(
                default_track.relative_to(application_root())
            )

    def _music_files(self) -> list[Path]:
        return audio_library_files(self._music_library_dir())

    def _sfx_files(self) -> list[Path]:
        return audio_library_files(self._sfx_library_dir())

    def _refresh_music_library(self) -> None:
        if not hasattr(self, "music_table"):
            return
        files = self._music_files()
        selected = self._resolved_audio_path(
            Path(str(self.settings.get("background_path", "")))
            if self.settings.get("background_path")
            else None
        )
        self.music_table.setRowCount(0)
        for row, path in enumerate(files):
            self.music_table.insertRow(row)
            is_default = selected is not None and selected == path
            default_item = QTableWidgetItem(
                self.tr("selected", "Selected") if is_default else ""
            )
            default_item.setIcon(ui_icon("apply", active=is_default))
            self.music_table.setItem(row, 0, default_item)

            name_item = QTableWidgetItem(
                path.relative_to(self._music_library_dir()).with_suffix("").as_posix()
            )
            name_item.setIcon(ui_icon("music"))
            name_item.setToolTip(str(path))
            self.music_table.setItem(row, 1, name_item)
            self.music_table.setItem(
                row, 2, QTableWidgetItem(self._music_duration_text(path))
            )
            self.music_table.setItem(
                row, 3, QTableWidgetItem(self._format_bytes(path.stat().st_size))
            )
            self.music_table.setCellWidget(row, 4, self._music_actions_widget(path))
            self.music_table.setRowHeight(row, 42)
        self.music_status_label.setText(
            self.tr(
                "music_library_count",
                "{count} music file(s) in {folder}",
                count=len(files),
                folder=str(self._music_library_dir()),
            )
        )
        self._refresh_sfx_library()

    def _refresh_sfx_library(self) -> None:
        if not hasattr(self, "sfx_table"):
            return
        files = self._sfx_files()
        self.sfx_table.setRowCount(0)
        for row, path in enumerate(files):
            self.sfx_table.insertRow(row)
            name_item = QTableWidgetItem(
                path.relative_to(self._sfx_library_dir()).with_suffix("").as_posix()
            )
            name_item.setIcon(ui_icon("music"))
            name_item.setToolTip(str(path))
            self.sfx_table.setItem(row, 0, name_item)
            self.sfx_table.setItem(
                row, 1, QTableWidgetItem(self._music_duration_text(path))
            )
            self.sfx_table.setItem(
                row, 2, QTableWidgetItem(self._format_bytes(path.stat().st_size))
            )
            self.sfx_table.setCellWidget(row, 3, self._sfx_actions_widget(path))
            self.sfx_table.setRowHeight(row, 42)
        self.sfx_status_label.setText(
            self.tr(
                "sfx_library_count",
                "{count} sound effect(s) in {folder}",
                count=len(files),
                folder=str(self._sfx_library_dir()),
            )
        )

    def _music_actions_widget(self, path: Path) -> QWidget:
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        for icon_name, tooltip, callback in (
            (
                "apply",
                self.tr("select_default", "Use as default"),
                lambda _checked=False, item=path: self._select_default_music(item),
            ),
            (
                "play",
                self.tr("play", "Play"),
                lambda _checked=False, item=path: self._play_music(item),
            ),
            (
                "pause",
                self.tr("pause", "Pause"),
                lambda _checked=False: self.music_library_player.pause(),
            ),
            (
                "stop",
                self.tr("stop", "Stop"),
                lambda _checked=False: self.music_library_player.stop(),
            ),
            (
                "file",
                self.tr("rename", "Rename"),
                lambda _checked=False, item=path: self._rename_music(item),
            ),
            (
                "delete",
                self.tr("delete", "Delete"),
                lambda _checked=False, item=path: self._delete_music(item),
            ),
        ):
            button = QPushButton()
            button.setIcon(ui_icon(icon_name))
            button.setIconSize(QSize(16, 16))
            button.setToolTip(tooltip)
            button.setFixedSize(32, 30)
            button.clicked.connect(callback)
            if icon_name in {"stop", "delete"}:
                button.setObjectName("dangerButton")
            layout.addWidget(button)
        return widget

    def _sfx_actions_widget(self, path: Path) -> QWidget:
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        for icon_name, tooltip, callback in (
            ("play", self.tr("play", "Play"), lambda _checked=False, item=path: self._play_music(item)),
            ("pause", self.tr("pause", "Pause"), lambda _checked=False: self.music_library_player.pause()),
            ("stop", self.tr("stop", "Stop"), lambda _checked=False: self.music_library_player.stop()),
            ("file", self.tr("rename", "Rename"), lambda _checked=False, item=path: self._rename_sfx(item)),
            ("delete", self.tr("delete", "Delete"), lambda _checked=False, item=path: self._delete_sfx(item)),
        ):
            button = QPushButton()
            button.setIcon(ui_icon(icon_name))
            button.setIconSize(QSize(16, 16))
            button.setToolTip(tooltip)
            button.setFixedSize(32, 30)
            button.clicked.connect(callback)
            if icon_name in {"stop", "delete"}:
                button.setObjectName("dangerButton")
            layout.addWidget(button)
        return widget

    def _import_music_file(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("import_music", "Import music"),
            "",
            self.tr("audio_files", "Audio files (*.mp3 *.wav)"),
        )
        if not selected:
            return
        source = Path(selected)
        destination = self._unique_music_destination(source.name)
        try:
            shutil.copy2(source, destination)
        except OSError as exc:
            self._show_error(
                self.tr("import_failed", "Import failed"),
                str(exc),
            )
            return
        self.log_view.append_event(f"Imported music: {destination.name}")
        self._refresh_music_library()

    def _import_sfx_file(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("import_sfx", "Import sound effect"),
            "",
            self.tr("audio_files", "Audio files (*.mp3 *.wav)"),
        )
        if not selected:
            return
        source = Path(selected)
        destination = self._unique_library_destination(self._sfx_library_dir(), source.name)
        try:
            shutil.copy2(source, destination)
        except OSError as exc:
            self._show_error(self.tr("import_failed", "Import failed"), str(exc))
            return
        self.log_view.append_event(f"Imported SFX: {destination.name}")
        self._refresh_sfx_library()

    def _unique_music_destination(self, file_name: str) -> Path:
        return self._unique_library_destination(self._music_library_dir(), file_name)

    @staticmethod
    def _unique_library_destination(directory: Path, file_name: str) -> Path:
        destination = directory / Path(file_name).name
        if not destination.exists():
            return destination
        stem = destination.stem
        suffix = destination.suffix
        counter = 2
        while True:
            candidate = destination.with_name(f"{stem}_{counter}{suffix}")
            if not candidate.exists():
                return candidate
            counter += 1

    def _select_default_music(self, path: Path) -> None:
        try:
            relative: Path = path.relative_to(application_root())
        except ValueError:
            relative = path
        self.settings["background_enabled"] = True
        self.settings["background_path"] = str(relative)
        self.background_enabled_checkbox.setChecked(True)
        self.background_picker.set_path(relative)
        self.settings_manager.save(self.settings)
        self.log_view.append_event(f"Default podcast music selected: {path.name}")
        self._refresh_music_library()
        self._refresh_audio_mix_music(path)

    def _play_music(self, path: Path) -> None:
        self.music_library_player.setSource(QUrl.fromLocalFile(str(path)))
        self.music_library_player.play()
        self.log_view.append_event(f"Playing music: {path.name}")

    def _refresh_audio_mix_music(self, path: Path | None = None) -> None:
        if not hasattr(self, "audio_mix_preview_panel"):
            return
        context = self.audio_mix_preview_panel.context
        if context is None:
            return
        selected = path if path is not None else self._selected_music_path()
        self.audio_mix_preview_panel.set_context(
            replace(
                context,
                music_path=selected if selected is not None and selected.is_file() else None,
                settings=self.audio_mix_preview_panel.current_settings(),
            )
        )

    def _rename_music(self, path: Path) -> None:
        new_name, accepted = QInputDialog.getText(
            self,
            self.tr("rename_music", "Rename music"),
            self.tr("new_name", "New name"),
            text=path.stem,
        )
        if not accepted:
            return
        safe_name = new_name.strip()
        if not safe_name:
            return
        destination = path.with_name(f"{safe_name}{path.suffix}")
        if destination.exists() and destination != path:
            self._show_error(
                self.tr("rename_failed", "Rename failed"),
                self.tr("file_already_exists", "A file with that name already exists."),
            )
            return
        try:
            path.rename(destination)
        except OSError as exc:
            self._show_error(self.tr("rename_failed", "Rename failed"), str(exc))
            return
        if self._is_default_music(path):
            self._select_default_music(destination)
        else:
            self._refresh_music_library()

    def _rename_sfx(self, path: Path) -> None:
        new_name, accepted = QInputDialog.getText(
            self,
            self.tr("rename_sfx", "Rename sound effect"),
            self.tr("new_name", "New name"),
            text=path.stem,
        )
        if not accepted or not new_name.strip():
            return
        destination = path.with_name(f"{new_name.strip()}{path.suffix}")
        if destination.exists() and destination != path:
            self._show_error(
                self.tr("rename_failed", "Rename failed"),
                self.tr("file_already_exists", "A file with that name already exists."),
            )
            return
        try:
            path.rename(destination)
        except OSError as exc:
            self._show_error(self.tr("rename_failed", "Rename failed"), str(exc))
            return
        self._refresh_sfx_library()

    def _delete_music(self, path: Path) -> None:
        choice = QMessageBox.question(
            self,
            self.tr("delete_music", "Delete music"),
            self.tr(
                "delete_music_confirm",
                "Delete {name} from the music library?",
                name=path.name,
            ),
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        try:
            path.unlink()
        except OSError as exc:
            self._show_error(self.tr("delete_failed", "Delete failed"), str(exc))
            return
        if self._is_default_music(path):
            self.settings["background_enabled"] = False
            self.settings["background_path"] = ""
            self.background_enabled_checkbox.setChecked(False)
            self.background_picker.set_path("")
            self.settings_manager.save(self.settings)
        self.music_library_player.stop()
        self.log_view.append_event(f"Deleted music: {path.name}")
        self._refresh_music_library()

    def _delete_sfx(self, path: Path) -> None:
        choice = QMessageBox.question(
            self,
            self.tr("delete_sfx", "Delete sound effect"),
            self.tr(
                "delete_sfx_confirm",
                "Delete {name} from the sound effects library?",
                name=path.name,
            ),
        )
        if choice != QMessageBox.StandardButton.Yes:
            return
        try:
            path.unlink()
        except OSError as exc:
            self._show_error(self.tr("delete_failed", "Delete failed"), str(exc))
            return
        self.music_library_player.stop()
        self.log_view.append_event(f"Deleted SFX: {path.name}")
        self._refresh_sfx_library()

    def _is_default_music(self, path: Path) -> bool:
        configured = self.settings.get("background_path")
        if not configured:
            return False
        resolved = self._resolved_audio_path(Path(str(configured)))
        return resolved == path

    def _selected_music_path(self) -> Path | None:
        if not bool(self.settings.get("background_enabled", True)):
            return None
        configured = str(self.settings.get("background_path", "")).strip()
        if not configured:
            configured = "music/background/relax1.mp3"
        resolved = self._resolved_audio_path(Path(configured))
        return resolved if resolved is not None and resolved.is_file() else None

    def _open_music_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._music_library_dir())))

    def _open_sfx_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._sfx_library_dir())))

    def _music_duration_text(self, path: Path) -> str:
        duration = self._probe_audio_duration(path)
        if duration is None:
            return "--:--"
        total = max(0, round(duration))
        minutes, seconds = divmod(total, 60)
        hours, minutes = divmod(minutes, 60)
        if hours:
            return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        return f"{minutes:02d}:{seconds:02d}"

    def _probe_audio_duration(self, path: Path) -> float | None:
        try:
            audio = MutagenFile(path)
        except Exception:
            return None
        info = getattr(audio, "info", None)
        length = getattr(info, "length", None)
        if length is None:
            return None
        try:
            return float(length)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _format_bytes(size: int) -> str:
        units = ("B", "KB", "MB", "GB")
        value = float(size)
        for unit in units:
            if value < 1024 or unit == units[-1]:
                return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} {unit}"
            value /= 1024
        return f"{size} B"

    def _current_voice_config(self) -> dict[str, object] | None:
        engine_id = str(self.tts_engine_combo.currentData() or "piper")
        speed = self.speed_spin.value()
        if engine_id == "piper":
            voice_id = self.voice_combo.currentData()
            voice = next(
                (
                    candidate
                    for candidate in self.voices
                    if candidate.voice_id == voice_id
                ),
                None,
            )
            if voice is None:
                self._show_error(
                    self.tr("missing_voice", "No voice selected"),
                    self.tr(
                        "missing_voice_message",
                        "Add a Piper .onnx model and its .onnx.json file to the "
                        "voices folder.",
                    ),
                )
                return None
            config = voice.as_config(speed)
            config["engine"] = "piper"
            return config

        if engine_id == "openai":
            return {
                "engine": "openai",
                "speed": speed,
                "api_key": self.openai_api_key_edit.text().strip(),
                "model": self.openai_model_combo.currentData(),
                "voice": self.openai_voice_combo.currentData(),
                "instructions": self.openai_instructions_edit.text().strip(),
            }
        if engine_id == "kokoro":
            voice_id = str(
                self.kokoro_python_voice_combo.currentData() or "af_heart"
            )
            return {
                "engine": "kokoro",
                "speed": speed,
                "voice": voice_id,
                "lang": self._kokoro_python_language_for_voice(voice_id),
                "provider": "auto",
                "model_path": str(
                    self.kokoro_python_manager.model_path_for_provider("auto")
                ),
            }
        if engine_id == "chatterbox":
            return self._chatterbox_voice_config_for_ui()
        if engine_id == "qwen":
            return self._qwen_voice_config_for_ui()
        if engine_id == "indextts":
            return self._indextts_voice_config_for_ui()
        if engine_id == "audiocpp":
            return self._audiocpp_voice_config_for_ui()
        if engine_id == "omnivoice":
            return self._omnivoice_voice_config_for_ui()
        if engine_id == "f5_russian":
            return self._f5_russian_voice_config_for_ui()
        if engine_id == "elevenlabs":
            return {
                "engine": "elevenlabs",
                "speed": speed,
                "api_key": self.elevenlabs_api_key_edit.text().strip(),
                "voice_id": self.elevenlabs_voice_id_edit.text().strip(),
                "model_id": self.elevenlabs_model_combo.currentData(),
                "output_format": self.elevenlabs_output_combo.currentData(),
                "stability": self.elevenlabs_stability_spin.value(),
                "similarity_boost": self.elevenlabs_similarity_spin.value(),
                "style": self.elevenlabs_style_spin.value(),
                "use_speaker_boost": (
                    self.elevenlabs_speaker_boost_checkbox.isChecked()
                ),
            }
        if engine_id == "gemini":
            return {
                "engine": "gemini",
                "speed": speed,
                "api_key": self.gemini_api_key_edit.text().strip(),
                "model": self.gemini_model_combo.currentData(),
                "voice": self.gemini_voice_combo.currentData(),
                "prompt": self.gemini_prompt_edit.text().strip(),
            }
        if engine_id == "azure":
            return {
                "engine": "azure",
                "speed": speed,
                "api_key": self.azure_api_key_edit.text().strip(),
                "region": self.azure_region_edit.text().strip(),
                "voice": self.azure_voice_edit.text().strip(),
                "output_format": self.azure_output_combo.currentData(),
                "style": self.azure_style_edit.text().strip(),
            }
        if engine_id.startswith("custom:"):
            engine = self._custom_engine_by_key(engine_id)
            if engine is None:
                self._show_error(
                    self.tr("generation_failed", "Generation failed"),
                    self.tr(
                        "custom_engine_missing",
                        "No custom engine is selected.",
                    ),
                )
                return None
            config = dict(engine)
            config["engine"] = engine_id
            config["speed"] = speed
            config["ffmpeg_path"] = self.settings.get("ffmpeg_path", "ffmpeg/ffmpeg.exe")
            config.setdefault("name", self._tts_engine_label(engine_id))
            return config
        self._show_error(
            self.tr("generation_failed", "Generation failed"),
            f"Unknown TTS engine: {engine_id}",
        )
        return None

    def _choose_generation_mode(self) -> str | None:
        if self.current_audiobook_id is None:
            return "resume"
        segments = self.audiobook_store.list_segments(self.current_audiobook_id)
        audiobook = self.audiobook_store.get_audiobook(self.current_audiobook_id)
        has_audio = any(s.wav_path and Path(s.wav_path).is_file() for s in segments)
        has_export = audiobook is not None and any(
            path and Path(path).is_file()
            for path in (audiobook.clean_audio_path, audiobook.mix_audio_path)
        )
        source_status = self.audiobook_store.generation_source_status(
            self.current_audiobook_id, self.text_editor.toPlainText(),
        )
        can_resume = source_status in {"new", "unchanged"}
        if not has_audio and not has_export and can_resume:
            return "resume"
        dialog = QMessageBox(self)
        dialog.setWindowTitle(self.tr("generation_existing_audio", "This project already has audio"))
        dialog.setIcon(QMessageBox.Icon.Question)
        if source_status == "changed":
            message = self.tr(
                "generation_source_changed",
                "The Stage 1 text has changed since generation started. Continue generation is unavailable.\n\n"
                "Choose Regenerate all to generate Stage 2 again from the current text, "
                "or cancel and edit individual segments in Review. Changes made in Review "
                "are not carried over when regenerating from Stage 1.",
            )
        elif source_status == "unknown":
            message = self.tr(
                "generation_source_unknown",
                "The original generation text cannot be verified for this older project, "
                "so Continue generation is unavailable.\n\nChoose Regenerate all to generate "
                "Stage 2 again, or cancel and work with the existing segments in Review.",
            )
        else:
            message = self.tr(
                "generation_existing_audio_message",
                "Continue generation is available only while the Stage 1 text is unchanged. "
                "It reuses valid segments with matching voice and settings and generates pending, "
                "failed or outdated audio. If everything matches, only the export is rebuilt.\n\n"
                "Regenerate all generates every segment again from Stage 1, replacing any "
                "segment edits made in Review. Previous audio is kept until its replacement succeeds.",
            )
        dialog.setText(message)
        resume = dialog.addButton(
            self.tr("generation_continue", "Continue generation"), QMessageBox.ButtonRole.AcceptRole,
        )
        resume.setEnabled(can_resume)
        regenerate = dialog.addButton(
            self.tr("generation_regenerate_all", "Regenerate all"), QMessageBox.ButtonRole.ActionRole,
        )
        cancel = dialog.addButton(self.tr("cancel", "Cancel"), QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(resume if can_resume else cancel)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        if can_resume and dialog.clickedButton() is resume:
            return "resume"
        if dialog.clickedButton() is regenerate:
            return "regenerate"
        return None

    def _start_generation(self) -> None:
        if self.worker_thread is not None:
            return
        if self.bulk_audiobook_thread is not None:
            self._show_error(
                self.tr("bulk_already_running", "Bulk task is running"),
                self.tr(
                    "generation_wait_for_bulk",
                    "Pause or cancel the bulk task before starting an individual audiobook.",
                ),
            )
            return

        text = self.text_editor.toPlainText().strip()
        if not text:
            self._show_error(
                self.tr("missing_text", "Missing text"),
                self.tr("missing_text_message", "Paste or import text first."),
            )
            return

        parsed_markup = LTVMarkupParser.parse(text)
        self.markup_audio_review_required = any(
            event.type == "play" for event in parsed_markup.events
        )
        if (
            self.markup_audio_review_required
            and not self.faster_whisper_manager.is_installed()
        ):
            self._show_error(
                self.tr("whisper_required", "Faster Whisper required"),
                self.tr(
                    "play_requires_whisper",
                    "PLAY requires word-level Whisper timestamps. Install Faster Whisper from Settings > Review before generating this project.",
                ),
            )
            return

        voice_config = self._current_voice_config()
        if voice_config is None:
            return
        engine_id = str(voice_config.get("engine", "piper"))
        configured_language_hint = str(
            voice_config.get("language")
            or voice_config.get("lang")
            or voice_config.get("locale")
            or ""
        )
        normalization_language_hint = configured_language_hint
        if configured_language_hint.strip().casefold() in {"", "auto", "default"}:
            normalization_language_hint = self._normalization_language_hint()
        if self.current_audiobook_id is None and not self._save_project():
            return
        generation_mode = self._choose_generation_mode()
        if generation_mode is None:
            return
        try:
            output_dir = self._project_output_dir(self._output_project_root())
        except (ValueError, OSError) as exc:
            self._show_error(self.tr("output_folder", "Output folder"), str(exc))
            return
        output_dir = output_directory(
            {**self.settings, "save_next_to_source": self.save_next_to_source_checkbox.isChecked()}, output_dir
        )
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._show_error(
                self.tr("output_error", "Output folder error"),
                str(exc),
            )
            return

        self._save_settings()
        self._refresh_normalized_preview(
            language_hint=normalization_language_hint
        )
        title = self._current_project_title()
        request = {
            "text": text,
            "title": title or "Audiobook",
            "engine_id": engine_id,
            "voice": str(
                voice_config.get("voice") or voice_config.get("voice_id") or ""
            ),
            "language": str(
                voice_config.get("language") or voice_config.get("lang") or ""
            ),
            "normalization_language_hint": normalization_language_hint,
            "speed": float(voice_config.get("speed", self.speed_spin.value())),
            "output_dir": str(output_dir),
            "split_mode": str(self.split_combo.currentData()),
            "export_mode": "single",
            "audio_format": str(self.audio_format_combo.currentData() or "mp3"),
            "audio_quality": str(
                self.audio_quality_combo.currentData() or "standard"
            ),
            "generation_settings": self._project_settings_snapshot(),
            "chunk_size": self._current_chunk_size(engine_id),
            "project_audiobook_id": self.current_audiobook_id,
            "generation_mode": generation_mode,
            # The desktop UI owns the interactive Review and Audio Mix transitions.
            "review_policy": "off",
            "mix_policy": "clean_only",
            "client": "desktop_ui",
        }
        self.log_view.clear()
        self.log_view.append_event(self.tr("starting", "Starting generation..."))
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setFormat("%p%")
        self.progress_bar.setValue(0)
        self.status_label.setText(self.tr("preparing", "Preparing audio job..."))
        self.generation_started_at = time.monotonic()
        self._generation_stage_progress = None
        self.progress_current = 0
        self.progress_total = 0
        self.last_output_folder = None
        self.open_output_button.setVisible(False)
        self.header_open_output_button.setEnabled(False)
        self.time_label.setVisible(True)
        self._update_generation_time()
        self.generation_timer.start()
        if self.preloaded_tts_engine is not None:
            self.log_view.append_event(
                self.tr(
                    "moving_generation_to_shared_host",
                    "Generation uses the shared engine host; releasing the legacy "
                    "in-process {engine} copy.",
                    engine=self._tts_engine_label(engine_id),
                )
            )
            self._unload_preloaded_tts_engine(log_message=False)
        self.worker_uses_preloaded_engine = False
        self.host_generation_engine_id = engine_id
        self.loaded_tts_engine_id = engine_id
        self._update_header_engine_label()
        self._set_running(True)

        thread = QThread(self)
        worker = EngineHostGenerationWorker(self.engine_host_client, request)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_progress)
        worker.stage_progress.connect(self._on_stage_progress)
        worker.log.connect(self.log_view.append_event)
        worker.finished.connect(self._on_host_generation_finished)
        worker.failed.connect(self._on_failed)
        worker.cancelled.connect(self._on_cancelled)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_worker)
        self.worker_thread = thread
        self.worker = worker
        thread.start()

    def _on_host_generation_finished(self, result: dict[str, object]) -> None:
        audiobook_id = result.get("audiobook_id")
        try:
            resolved_id = int(audiobook_id) if audiobook_id is not None else None
        except (TypeError, ValueError):
            resolved_id = None
        if resolved_id is not None:
            self._set_current_project(resolved_id)
        engine_id = self.host_generation_engine_id
        if engine_id:
            self.host_loaded_tts_engine_ids.add(engine_id)
        outputs_value = result.get("outputs", [])
        outputs = (
            [str(path) for path in outputs_value]
            if isinstance(outputs_value, list)
            else []
        )
        if not outputs:
            clean_audio = str(
                result.get("clean_audio") or result.get("clean_mp3", "") or ""
            )
            mix_audio = str(
                result.get("mix_audio") or result.get("mix_mp3", "") or ""
            )
            outputs = [path for path in (clean_audio, mix_audio) if path]
        self._on_finished(outputs)

    def _cancel_generation(self) -> None:
        if self.worker is None:
            return
        self.status_label.setText(
            self.tr("cancelling", "Cancelling generation...")
        )
        self.cancel_button.setEnabled(False)
        self.worker.request_cancel()

    def _on_progress(self, current: int, total: int, status: str) -> None:
        self._generation_stage_progress = None
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setFormat("%p%")
        percentage = int((current / total) * 100) if total else 0
        self.progress_bar.setValue(min(99, percentage))
        self.status_label.setText(status)
        self.progress_current = current
        self.progress_total = total
        self._update_generation_time()

    def _on_stage_progress(self, progress: dict[str, object]) -> None:
        self._generation_stage_progress = progress
        current = int(progress.get("current", 0) or 0)
        total = int(progress.get("total", 0) or 0)
        self.progress_current, self.progress_total = current, total
        self.progress_bar.setRange(0, 100 if total else 0)
        if total:
            self.progress_bar.setValue(min(100, int(current / total * 100)))
        labels = {
            "synthesis": self.tr("stage_synthesis", "Generating speech"),
            "preparation": self.tr(
                "stage_preparation", "Preparing pauses and chapters"
            ),
            "joining": self.tr("stage_joining", "Joining audio"),
            "encoding": self.tr("stage_encoding", "Encoding audio"),
            "finalizing": self.tr("stage_finalizing", "Finalizing files and project"),
            "mixing": self.tr("stage_mixing", "Creating podcast mix"),
        }
        label = labels.get(
            str(progress.get("stage", "")), str(progress.get("message", ""))
        )
        if total:
            if progress.get("unit") == "milliseconds":
                label += f" · {self._format_duration(current // 1000)} / {self._format_duration(total // 1000)}"
            else:
                label += f" · {current:,} / {total:,}"
        self.status_label.setText(label)
        self.progress_bar.setFormat(self.tr("stage_percent", "Current stage: %p%"))
        self._update_generation_time()

    def _on_finished(self, output_paths: list[str]) -> None:
        self._generation_stage_progress = None
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setFormat("%p%")
        self.generation_timer.stop()
        self.progress_current = self.progress_total = max(1, self.progress_total)
        self._update_generation_time()
        self.progress_bar.setValue(100)
        self.status_label.setText(
            self.tr(
                "generation_complete",
                "Generation complete. Created {count} file(s).",
                count=len(output_paths),
            )
        )
        self.log_view.append_event(self.status_label.text())
        if output_paths:
            audiobook = self._current_audiobook()
            if audiobook is not None:
                self._set_current_project(audiobook.id)
                self.project_dirty = False
            self.last_output_folder = Path(output_paths[0]).parent
            self.header_open_output_button.setEnabled(
                self.header_open_output_button.isVisible()
                and self._current_output_folder() is not None
            )
            should_review = self.markup_audio_review_required or (
                self.review_enabled_checkbox.isChecked()
                and self.review_auto_checkbox.isChecked()
            )
            if should_review:
                if (
                    self.faster_whisper_manager.is_installed()
                    and self.verification_thread is None
                ):
                    self.review_after_generation_outputs = list(output_paths)
                    self._start_verification_for_latest(show_review=False)
                    return
                self.log_view.append_event(
                    "Required review skipped: Faster Whisper is not ready."
                )
            self._show_audio_mix_preview(output_paths)

    def _on_failed(self, message: str) -> None:
        self.generation_timer.stop()
        self.progress_bar.setRange(0, 100)
        self._update_generation_time()
        self.status_label.setText(self.tr("generation_failed", "Generation failed"))
        self.log_view.append_event(message)
        if self.worker_uses_preloaded_engine:
            self._unload_preloaded_tts_engine(log_message=True)
        self._show_error(self.tr("generation_failed", "Generation failed"), message)

    def _on_cancelled(self) -> None:
        self.generation_timer.stop()
        self.progress_bar.setRange(0, 100)
        self._update_generation_time()
        self.status_label.setText(
            self.tr("generation_cancelled", "Generation cancelled")
        )
        self.log_view.append_event(
            self.tr("generation_cancelled", "Generation cancelled")
        )
        if self.worker_uses_preloaded_engine:
            self._unload_preloaded_tts_engine(log_message=True)

    def _clear_worker(self) -> None:
        self.generation_timer.stop()
        self.worker = None
        self.worker_thread = None
        self.worker_uses_preloaded_engine = False
        selected_engine = str(self.tts_engine_combo.currentData() or "piper")
        self.loaded_tts_engine_id = (
            selected_engine
            if selected_engine in self.host_loaded_tts_engine_ids
            else self.preloaded_tts_engine_id
        )
        self.host_generation_engine_id = None
        self._update_header_engine_label()
        self._set_running(False)

    def _update_generation_time(self) -> None:
        if self.generation_started_at is None:
            return
        elapsed = max(0, round(time.monotonic() - self.generation_started_at))
        stage = getattr(self, "_generation_stage_progress", None)
        if stage:
            eta = stage.get("stage_eta_seconds")
            remaining = (
                self._format_duration(int(eta))
                if eta is not None
                else self.tr("calculating", "Calculating...")
            )
            self.time_label.setText(
                self.tr(
                    "generation_stage_time_status",
                    "Elapsed: {elapsed} | Estimated remaining for this stage: {remaining}",
                    elapsed=self._format_duration(elapsed),
                    remaining=remaining,
                )
            )
            return
        if self.progress_current > 0 and self.progress_total > self.progress_current:
            remaining = round(
                elapsed
                / self.progress_current
                * (self.progress_total - self.progress_current)
            )
            remaining_text = self._format_duration(remaining)
        elif self.progress_total > 0 and self.progress_current >= self.progress_total:
            remaining_text = self._format_duration(0)
        else:
            remaining_text = self.tr("calculating", "Calculating...")
        self.time_label.setText(
            self.tr(
                "generation_time_status",
                "Elapsed: {elapsed} | Estimated remaining: {remaining}",
                elapsed=self._format_duration(elapsed),
                remaining=remaining_text,
            )
        )

    @staticmethod
    def _format_duration(seconds: int) -> str:
        hours, remainder = divmod(max(0, seconds), 3600)
        minutes, seconds = divmod(remainder, 60)
        if hours:
            return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
        return f"{minutes:02d}:{seconds:02d}"

    def _open_last_output_folder(self) -> None:
        folder = self._current_output_folder()
        if folder is not None:
            QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(folder))
            )

    def _current_output_folder(self) -> Path | None:
        if (
            hasattr(self, "audio_mix_preview_panel")
            and self.header_open_output_button.isVisible()
            and self.audio_mix_preview_panel.context is not None
        ):
            return self.audio_mix_preview_panel.context.output_dir
        return self.last_output_folder

    def _show_audio_mix_preview(self, output_paths: list[str]) -> None:
        narration_path = self._first_narration_output(output_paths)
        if narration_path is None:
            return
        self._set_audio_mix_preview_context(narration_path)
        self._show_mix_preview_page()

    def _ensure_audio_mix_preview_context(self) -> None:
        if not hasattr(self, "audio_mix_preview_panel"):
            return
        narration_path = self._latest_clean_narration_path()
        if narration_path is None:
            return
        context = self.audio_mix_preview_panel.context
        if context is not None and context.voice_path.resolve() == narration_path.resolve():
            return
        self._set_audio_mix_preview_context(narration_path)

    def _latest_clean_narration_path(self) -> Path | None:
        audiobook = self._current_audiobook()
        if audiobook is None:
            return None
        clean_path, _mix_path = self.audiobook_store.audiobook_output_paths(
            audiobook.id
        )
        if clean_path:
            path = Path(clean_path)
            if path.is_file():
                return path
        return None

    def _set_audio_mix_preview_context(self, narration_path: Path) -> None:
        if not narration_path.is_file():
            self.log_view.append_event(
                f"Audio Mix skipped: narration file not found: {narration_path}"
            )
            return
        output_dir = narration_path.parent
        self.last_output_folder = output_dir
        self.header_open_output_button.setEnabled(
            self.header_open_output_button.isVisible()
        )
        audiobook = self._current_audiobook()
        segments = ()
        audio_events = ()
        timeline_clips = ()
        speech_intervals = ()
        stem_cache_dir = None
        if audiobook is not None:
            segments = tuple(self.audiobook_store.list_segments(audiobook.id))
            audio_events = tuple(self.audiobook_store.list_audio_events(audiobook.id))
            duration_seconds = self._probe_audio_duration(narration_path) or 0.0
            timeline_clips = tuple(
                resolved_audio_clips(
                    self.audiobook_store,
                    audiobook.id,
                    max(1, round(duration_seconds * 1000)),
                )
            )
            speech_intervals = tuple(
                speech_intervals_for_audiobook(
                    self.audiobook_store,
                    audiobook.id,
                )
            )
            stem_cache_dir = audiobook.project_dir / "cache" / "stems"
        context = AudioMixPreviewContext(
            voice_path=narration_path,
            output_dir=output_dir,
            ffmpeg_path=self.settings.get("ffmpeg_path", "ffmpeg/ffmpeg.exe"),
            music_path=self._selected_music_path(),
            settings=self._current_mix_settings(),
            metadata=dict(self.settings.get("metadata", {})),
            audiobook_id=audiobook.id if audiobook is not None else None,
            project_dir=audiobook.project_dir if audiobook is not None else None,
            project_settings=(
                json.loads(audiobook.project_settings_json or "{}")
                if audiobook is not None
                else {}
            ),
            segments=segments,
            audio_events=audio_events,
            timeline_clips=timeline_clips,
            speech_intervals=speech_intervals,
            stem_cache_dir=stem_cache_dir,
            project_title=(
                audiobook.title
                if audiobook is not None
                else self._current_project_title()
            ),
        )
        self.audio_mix_preview_panel.set_context(context)

    @staticmethod
    def _first_narration_output(output_paths: list[str]) -> Path | None:
        for output_path in output_paths:
            path = Path(output_path)
            stem = path.stem.lower()
            if (
                not stem.endswith("_mix")
                and not stem.endswith("_podcast")
                and not stem.startswith("podcast_remix")
            ):
                return path
        return Path(output_paths[0]) if output_paths else None

    def _current_mix_settings(self) -> AudioMixSettings:
        return AudioMixSettings(
            voice_volume_db=self.voice_volume_db_spin.value(),
            music_volume_db=self.background_volume_spin.value(),
            voice_start_offset_ms=self.voice_start_offset_spin.value(),
            music_tail_ms=self.music_tail_spin.value(),
            music_fade_in_seconds=self.fade_in_spin.value(),
            music_fade_out_seconds=self.fade_out_spin.value(),
            ducking_enabled=self.podcast_ducking_checkbox.isChecked(),
            ducking_strength=str(
                self.ducking_strength_combo.currentData() or "low"
            ),
            loop_background=self.background_loop_checkbox.isChecked(),
            normalize=self.podcast_normalize_checkbox.isChecked(),
            audio_format=str(self.audio_format_combo.currentData() or "mp3"),
            audio_quality=str(
                self.audio_quality_combo.currentData() or "standard"
            ),
            mp3_bitrate=str(self.settings.get("mp3_bitrate", "128k")),
            markup_music_volume_db=float(
                self.settings.get("markup_music_volume_db", 0.0)
            ),
            ambient_volume_db=float(self.settings.get("ambient_volume_db", 0.0)),
            sfx_volume_db=float(self.settings.get("sfx_volume_db", 0.0)),
            voice_muted=bool(self.settings.get("voice_muted", False)),
            background_music_muted=bool(
                self.settings.get("background_music_muted", False)
            ),
            markup_music_muted=bool(
                self.settings.get("markup_music_muted", False)
            ),
            ambient_muted=bool(self.settings.get("ambient_muted", False)),
            sfx_muted=bool(self.settings.get("sfx_muted", False)),
            solo_track=str(self.settings.get("markup_audio_solo_track", "")),
        )

    def _on_mix_preview_settings_changed(self, settings: AudioMixSettings) -> None:
        self.voice_volume_db_spin.blockSignals(True)
        self.background_volume_spin.blockSignals(True)
        self.voice_start_offset_spin.blockSignals(True)
        self.music_tail_spin.blockSignals(True)
        self.fade_in_spin.blockSignals(True)
        self.fade_out_spin.blockSignals(True)
        self.podcast_ducking_checkbox.blockSignals(True)
        self.ducking_strength_combo.blockSignals(True)
        self.voice_volume_db_spin.setValue(settings.voice_volume_db)
        self.background_volume_spin.setValue(settings.music_volume_db)
        self.voice_start_offset_spin.setValue(settings.voice_start_offset_ms)
        self.music_tail_spin.setValue(settings.music_tail_ms)
        self.fade_in_spin.setValue(settings.music_fade_in_seconds)
        self.fade_out_spin.setValue(settings.music_fade_out_seconds)
        self.podcast_ducking_checkbox.setChecked(settings.ducking_enabled)
        self._select_combo_data(
            self.ducking_strength_combo,
            settings.ducking_strength,
        )
        self.voice_volume_db_spin.blockSignals(False)
        self.background_volume_spin.blockSignals(False)
        self.voice_start_offset_spin.blockSignals(False)
        self.music_tail_spin.blockSignals(False)
        self.fade_in_spin.blockSignals(False)
        self.fade_out_spin.blockSignals(False)
        self.podcast_ducking_checkbox.blockSignals(False)
        self.ducking_strength_combo.blockSignals(False)
        self.settings.update(
            {
                "markup_music_volume_db": settings.markup_music_volume_db,
                "ambient_volume_db": settings.ambient_volume_db,
                "sfx_volume_db": settings.sfx_volume_db,
                "voice_muted": settings.voice_muted,
                "background_music_muted": settings.background_music_muted,
                "markup_music_muted": settings.markup_music_muted,
                "ambient_muted": settings.ambient_muted,
                "sfx_muted": settings.sfx_muted,
                "markup_audio_solo_track": settings.solo_track,
            }
        )
        self._save_settings()

    def _jump_to_markup_source_position(self, position: int) -> None:
        self._show_generation()
        cursor = self.text_editor.textCursor()
        cursor.setPosition(
            max(0, min(position, len(self.text_editor.toPlainText()))),
            QTextCursor.MoveMode.MoveAnchor,
        )
        self.text_editor.setTextCursor(cursor)
        self.text_editor.setFocus()

    def _resolve_current_audio_timeline(self) -> None:
        audiobook = self._current_audiobook()
        if audiobook is None:
            return
        summary = resolve_audio_event_timeline(
            self.audiobook_store,
            audiobook.id,
        )
        self.log_view.append_event(
            "PLAY/STOP timeline: "
            f"{summary.resolved}/{summary.total} ready, "
            f"{summary.pending} pending, {summary.missing} missing."
        )
        if summary.pending and self.verification_thread is None:
            if self.faster_whisper_manager.is_installed():
                self._start_verification_for_latest(show_review=False)
                return
        narration_path = self._latest_clean_narration_path()
        if narration_path is not None:
            self._set_audio_mix_preview_context(narration_path)

    def _on_mix_preview_render_finished(self, path: str) -> None:
        self.last_output_folder = Path(path).parent
        self.log_view.append_event(f"Saved mix preview render: {path}")
        audiobook = self._current_audiobook()
        if audiobook is not None:
            clean_path, _old_mix = self.audiobook_store.audiobook_output_paths(
                audiobook.id
            )
            outputs = [Path(clean_path)] if clean_path else []
            outputs.append(Path(path))
            self.audiobook_store.complete_audiobook(audiobook.id, outputs)
            subtitle_result = export_audiobook_subtitles(
                self.audiobook_store,
                audiobook.id,
                outputs,
            )
            if subtitle_result.files:
                self.log_view.append_event(
                    f"Created {len(subtitle_result.files)} subtitle file(s)."
                )
        if not bool(self.settings.get("auto_delete_segment_wavs_after_mix", False)):
            return
        if audiobook is None:
            return
        try:
            count, size = self.audiobook_store.cleanup_segment_wav_cache(audiobook.id)
        except OSError as exc:
            self.log_view.append_event(
                self.tr(
                    "cleanup_wavs_failed_with_error",
                    "WAV cleanup failed: {error}",
                    error=str(exc),
                )
            )
            return
        if count:
            self.log_view.append_event(
                self.tr(
                    "auto_cleanup_wavs_done",
                    "Auto cleanup removed {count} WAV file(s), freed {size}.",
                    count=count,
                    size=self._format_bytes(size),
                )
            )
        self._refresh_wav_cache_stats()
        if hasattr(self, "review_table"):
            self._refresh_review_page()

    def _refresh_review_page(self) -> None:
        audiobook = self._current_audiobook()
        previous_selection = self.selected_review_segment_id
        current_selection = self._selected_review_segment() if hasattr(self, "review_table") else None
        if current_selection is not None:
            previous_selection = current_selection.id
        self.review_segments = []
        self.review_table.blockSignals(True)
        self.review_table.setRowCount(0)
        if audiobook is None:
            self.review_table.blockSignals(False)
            self.selected_review_segment_id = None
            self._clear_review_detail()
            self.review_status_label.setText(
                self.tr("review_no_audiobook", "No generated audiobook found yet.")
            )
            self.review_verify_button.setEnabled(False)
            self.review_rebuild_button.setEnabled(False)
            return
        segments = self.audiobook_store.list_segments(audiobook.id)
        pending_count = self._review_pending_count(segments)
        dirty_count = self._review_dirty_count(segments)
        filtered_segments = [
            segment for segment in segments if self._review_filter_matches(segment)
        ]
        self.review_segments = filtered_segments
        self.review_subtitle_label.setText(
            self.tr(
                "review_current_audiobook",
                "Latest audiobook: {title} ({count} segment(s)).",
                title=audiobook.title,
                count=len(segments),
            )
        )
        self.review_verify_button.setEnabled(
            pending_count > 0
            and self.faster_whisper_manager.is_installed()
            and self.verification_thread is None
        )
        self.review_verify_button.setText(
            self.tr(
                "verify_pending_segments",
                "Verify pending ({count})",
                count=pending_count,
            )
            if pending_count
            else self.tr("verify_pending_segments_none", "No pending verification")
        )
        self.review_rebuild_button.setEnabled(
            bool(segments)
            and self.audiobook_rebuild_thread is None
            and self.segment_regeneration_thread is None
        )
        self.review_rebuild_button.setText(
            self.tr(
                "review_rebuild_audiobook_dirty",
                "Rebuild audiobook",
            )
            if dirty_count
            else self.tr("review_rebuild_audiobook", "Rebuild audiobook")
        )
        self.review_rebuild_button.setIcon(
            ui_icon("warning", danger=True)
            if dirty_count
            else ui_icon("render")
        )
        self.review_rebuild_button.setToolTip(
            self.tr(
                "review_rebuild_dirty_tooltip",
                "{count} changed segment(s) need rebuilding.",
                count=dirty_count,
            )
            if dirty_count
            else self.tr(
                "review_rebuild_clean_tooltip",
                "Rebuild the audiobook from current segment audio files.",
            )
        )
        self.review_table.setRowCount(len(filtered_segments))
        selected_row = -1
        for row_index, segment in enumerate(filtered_segments):
            if previous_selection == segment.id:
                selected_row = row_index
            score = (
                ""
                if segment.similarity_score is None
                else f"{segment.similarity_score:.1f}%"
            )
            state = self._segment_review_state(segment)
            values = [
                str(segment.sequence_index),
                segment.chapter_title,
                state,
                score,
                self._segment_tail_label(segment),
                self._short_table_text(segment.source_text),
                self._short_table_text(segment.transcript_text),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, segment.id)
                item.setToolTip(value)
                if column in {0, 3, 4}:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self._apply_review_item_style(item, state)
                self.review_table.setItem(row_index, column, item)

            action_widget = QWidget()
            action_layout = QHBoxLayout(action_widget)
            action_layout.setContentsMargins(0, 0, 0, 0)
            action_layout.setSpacing(4)
            play_button = QPushButton()
            play_button.setIcon(ui_icon("play"))
            play_button.setToolTip(self.tr("play", "Play"))
            play_button.setFixedWidth(34)
            play_button.setEnabled(
                not self._project_audio_write_in_progress() and Path(segment.wav_path).is_file()
            )
            play_button.clicked.connect(
                lambda _checked=False, path=segment.wav_path: self._play_review_audio(path)
            )
            action_layout.addWidget(play_button)
            pause_button = QPushButton()
            pause_button.setIcon(ui_icon("pause"))
            pause_button.setToolTip(self.tr("pause", "Pause"))
            pause_button.setFixedWidth(34)
            pause_button.setEnabled(Path(segment.wav_path).is_file())
            pause_button.clicked.connect(
                lambda _checked=False: self._pause_review_audio()
            )
            action_layout.addWidget(pause_button)
            stop_button = QPushButton()
            stop_button.setIcon(ui_icon("stop"))
            stop_button.setToolTip(self.tr("stop", "Stop"))
            stop_button.setObjectName("dangerButton")
            stop_button.setFixedWidth(34)
            stop_button.setEnabled(Path(segment.wav_path).is_file())
            stop_button.clicked.connect(
                lambda _checked=False: self._stop_review_audio()
            )
            action_layout.addWidget(stop_button)
            self.review_table.setCellWidget(row_index, 7, action_widget)
        self.review_table.blockSignals(False)
        if selected_row >= 0:
            self.review_table.selectRow(selected_row)
            self.selected_review_segment_id = previous_selection
            self._on_review_selection_changed()
        else:
            self.selected_review_segment_id = None
            self._clear_review_detail()
        self.review_status_label.setText(
            self.tr(
                "review_filter_status",
                "Showing {shown} of {total} segment(s). Review database: {path}",
                shown=len(filtered_segments),
                total=len(segments),
                path=str(self.audiobook_store.db_path),
            )
        )

    def _segment_review_state(self, segment: StoredSegment) -> str:
        if segment.status in {"failed", "edited", "rendering"}:
            return segment.status
        if not self._tail_review_enabled():
            metrics = parse_review_metrics(segment.review_metrics_json)
            transcript_status = str(metrics.get("transcript_status", ""))
            if transcript_status in {"approved", "review", "retry_needed"}:
                return transcript_status
        return segment.verification_status or segment.status

    def _review_filter_matches(self, segment: StoredSegment) -> bool:
        if not hasattr(self, "review_filter_combo"):
            return True
        filter_value = str(self.review_filter_combo.currentData() or "all")
        state = self._segment_review_state(segment)
        if filter_value == "all":
            return True
        if filter_value == "attention":
            return state in {"retry_needed", "review", "failed", "edited"}
        return state == filter_value

    def _review_pending_count(self, segments: list[StoredSegment]) -> int:
        tail_enabled = self._tail_review_enabled()
        return sum(
            1
            for segment in segments
            if segment.status in {"rendered", "verified"}
            and Path(segment.wav_path).is_file()
            and (
                segment.similarity_score is None
                or segment.verification_status in {"", "not_verified"}
                or not self._comparison_normalization_current(segment)
                or not self._russian_silero_stress_comparison_current(segment)
                or not tail_analysis_is_current(
                    segment.review_metrics_json,
                    enabled=tail_enabled,
                    safety_margin_seconds=self.review_tail_safety_spin.value(),
                    warning_threshold_seconds=self.review_tail_warning_spin.value(),
                    failure_threshold_seconds=self.review_tail_failure_spin.value(),
                )
            )
        )

    def _comparison_normalization_current(self, segment: StoredSegment) -> bool:
        config = self._text_normalization_configuration()
        selected = str(config.get("language", "auto"))
        review_language = str(self.review_language_combo.currentData() or "auto")
        language_hint = (
            review_language if review_language != "auto" else segment.language
        )
        resolved = (
            TextNormalizer.resolve_language(selected, language_hint)
            if bool(config.get("enabled", False))
            else None
        )
        return comparison_normalization_is_current(
            segment.review_metrics_json,
            enabled=resolved is not None,
            language=resolved or "",
            rules=config.get("rules"),
        )

    @staticmethod
    def _russian_silero_stress_comparison_current(segment: StoredSegment) -> bool:
        """Require one fresh review only for F5 segments retaining Silero ``+``."""
        try:
            config = json.loads(segment.engine_config_json or "{}")
        except json.JSONDecodeError:
            return True
        if not isinstance(config, dict):
            return True
        if str(config.get("engine", "")).strip().casefold() != "f5_russian":
            return True
        if not bool(config.get("russian_silero_preprocessed", False)):
            return True
        language_candidates = (
            segment.language,
            str(config.get("language", "")),
            str(config.get("lang", "")),
            str(config.get("locale", "")),
        )
        uses_russian = any(
            TextNormalizer.resolve_language("auto", str(candidate)) == "ru"
            for candidate in language_candidates
        )
        if not uses_russian:
            return True
        metrics = parse_review_metrics(segment.review_metrics_json)
        value = metrics.get("russian_silero_stress_comparison")
        return isinstance(value, dict) and bool(value.get("enabled", False))

    def _tail_review_enabled(self) -> bool:
        return (
            hasattr(self, "review_tail_enabled_checkbox")
            and self.review_enabled_checkbox.isChecked()
            and self.review_tail_enabled_checkbox.isChecked()
        )

    @staticmethod
    def _segment_tail_analysis(segment: StoredSegment) -> dict[str, object]:
        metrics = parse_review_metrics(segment.review_metrics_json)
        tail = metrics.get("tail_analysis")
        return tail if isinstance(tail, dict) else {}

    def _segment_tail_label(self, segment: StoredSegment) -> str:
        tail = self._segment_tail_analysis(segment)
        if not bool(tail.get("enabled", False)):
            return self.tr("review_tail_not_checked", "Not checked")
        excess = tail.get("excess_tail_seconds")
        if excess is None:
            return self.tr("review_tail_unavailable", "Unavailable")
        return self.tr(
            "review_tail_value",
            "{seconds:.2f} s / {risk:.0f}%",
            seconds=float(excess),
            risk=float(tail.get("risk_percent", 100.0)),
        )

    @staticmethod
    def _review_dirty_count(segments: list[StoredSegment]) -> int:
        return sum(1 for segment in segments if segment.needs_rebuild)

    def _review_failed_count(self, segments: list[StoredSegment]) -> int:
        return sum(
            1
            for segment in segments
            if segment.status in {"failed", "edited"}
            or self._segment_review_state(segment) in {"retry_needed", "review"}
        )

    def _apply_review_item_style(self, item: QTableWidgetItem, state: str) -> None:
        state = state.casefold()
        background: QColor | None = None
        foreground: QColor | None = None
        dark = self.ui_theme == DARK_THEME
        if state in {"retry_needed", "failed"}:
            background = QColor("#3a171c" if dark else "#fff1f2")
            foreground = QColor("#fca5a5" if dark else "#b91c1c")
        elif state == "review":
            background = QColor("#342710" if dark else "#fffbeb")
            foreground = QColor("#fde68a" if dark else "#92400e")
        elif state == "edited":
            background = QColor("#102442" if dark else "#eff6ff")
            foreground = QColor("#93c5fd" if dark else "#1d4ed8")
        elif state == "approved":
            background = QColor("#0e2b28" if dark else "#ecfdf5")
            foreground = QColor("#6ee7b7" if dark else "#047857")
        if background is not None:
            item.setBackground(QBrush(background))
        if foreground is not None:
            item.setForeground(QBrush(foreground))

    def _refresh_review_item_styles(self) -> None:
        if not hasattr(self, "review_table"):
            return
        for row in range(self.review_table.rowCount()):
            state_item = self.review_table.item(row, 2)
            state = state_item.text() if state_item is not None else ""
            for column in range(7):
                item = self.review_table.item(row, column)
                if item is not None:
                    self._apply_review_item_style(item, state)

    def _on_review_selection_changed(self) -> None:
        segment = self._selected_review_segment()
        if segment is None:
            self._clear_review_detail()
            return
        self.selected_review_segment_id = segment.id
        state = self._segment_review_state(segment)
        score = (
            self.tr("not_available", "N/A")
            if segment.similarity_score is None
            else f"{segment.similarity_score:.1f}%"
        )
        tail = self._segment_tail_analysis(segment)
        tail_summary = self._segment_tail_label(segment)
        if bool(tail.get("enabled", False)) and tail.get("raw_tail_seconds") is not None:
            tail_summary += self.tr(
                "review_tail_detail",
                " (raw {raw:.2f} s, margin {margin:.2f} s, {status})",
                raw=float(tail.get("raw_tail_seconds", 0.0)),
                margin=float(tail.get("safety_margin_seconds", 0.0)),
                status=str(tail.get("status", "unavailable")),
            )
        self.review_detail_label.setText(
            self.tr(
                "review_selected_segment_with_tail",
                "Segment {index} | Status: {status} | Similarity: {score} | Tail: {tail}",
                index=segment.sequence_index,
                status=state,
                score=score,
                tail=tail_summary,
            )
        )
        self.review_source_detail.setPlainText(segment.source_text)
        self.review_transcript_detail.setPlainText(segment.transcript_text)
        has_audio = Path(segment.wav_path).is_file()
        tail_tools_visible = self._tail_review_enabled()
        tail_cut_point = full_tail_cut_seconds(tail) if tail_tools_visible else None
        busy = (
            self.segment_regeneration_thread is not None
            or self.audio_tail_cut_thread is not None
            or self.verification_thread is not None
        )
        self.review_save_text_button.setEnabled(not busy)
        self.review_play_current_button.setEnabled(
            has_audio and not self._project_audio_write_in_progress()
        )
        self.review_regenerate_button.setEnabled(not busy)
        self.review_segment_detail_button.setEnabled(not busy and self.review_regeneration_dialog is None and not self._project_audio_write_in_progress())
        self.review_waveform_cut_button.setVisible(tail_tools_visible)
        self.review_waveform_cut_button.setEnabled(has_audio and not busy)
        self.review_cut_audio_tail_button.setVisible(tail_tools_visible)
        self.review_cut_audio_tail_button.setEnabled(
            has_audio and tail_cut_point is not None and not busy
        )

    def _clear_review_detail(self) -> None:
        if not hasattr(self, "review_source_detail"):
            return
        self.review_detail_label.setText(
            self.tr(
                "review_select_segment",
                "Select a segment to inspect the full original and transcript.",
            )
        )
        self.review_source_detail.clear()
        self.review_transcript_detail.clear()
        self.review_save_text_button.setEnabled(False)
        self.review_play_current_button.setEnabled(False)
        self.review_regenerate_button.setEnabled(False)
        self.review_segment_detail_button.setEnabled(False)
        tail_tools_visible = self._tail_review_enabled()
        self.review_waveform_cut_button.setVisible(tail_tools_visible)
        self.review_waveform_cut_button.setEnabled(False)
        self.review_cut_audio_tail_button.setVisible(tail_tools_visible)
        self.review_cut_audio_tail_button.setEnabled(False)

    def _selected_review_segment(self) -> StoredSegment | None:
        selected_items = self.review_table.selectedItems()
        if not selected_items:
            return None
        segment_id = selected_items[0].data(Qt.ItemDataRole.UserRole)
        try:
            wanted_id = int(segment_id)
        except (TypeError, ValueError):
            return None
        for segment in self.review_segments:
            if segment.id == wanted_id:
                return segment
        return self.audiobook_store.get_segment(wanted_id)

    def _save_review_segment_text(self) -> None:
        segment = self._selected_review_segment()
        if segment is None:
            return
        new_text = self.review_source_detail.toPlainText().strip()
        if not new_text:
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                self.tr("review_empty_segment", "Segment text cannot be empty."),
            )
            return
        if new_text == segment.source_text:
            self.review_status_label.setText(
                self.tr("review_no_text_changes", "No text changes to save.")
            )
            return
        self.audiobook_store.update_segment_text(segment.id, new_text)
        self.log_view.append_event(f"Edited segment {segment.sequence_index}.")
        self.selected_review_segment_id = segment.id
        self._refresh_review_page()

    def _open_review_segment_detail(self) -> None:
        if self._project_audio_write_in_progress() or self.verification_thread is not None or self.review_regeneration_dialog is not None:
            return
        segment = self._selected_review_segment()
        if segment is None:
            return
        from app.ui.segment_detail_dialog import SegmentDetailDialog
        book = self.audiobook_store.get_audiobook(segment.audiobook_id)
        fallback = json.loads(book.engine_config_json or "{}") if book else {}
        config = self._stored_segment_voice_config(segment, fallback)
        voices = []
        engine = str(config.get("engine", "piper"))
        if engine == "piper":
            voices = [(v.display_name, v.as_config(float(config.get("speed", 1)))) for v in self.voices]
        else:
            for voice in self.voice_gallery_manager.list_voices(engine):
                path = resolve_large_asset_path(voice.installed_path or voice.ref_audio_path or "")
                if path.is_file():
                    voices.append((voice.name, {"voice": voice.voice_id, "reference_audio_path": str(path), "reference_text": voice.ref_text}))
        from app.ui.segment_engine_options import installed_options
        from app.core.segment_engine import identity
        options = installed_options(self)
        matching = next((o for o in options if identity(o["config"]) == identity(config)), None)
        if matching is not None:
            voices = matching["voices"]
        dialog = SegmentDetailDialog(self.review_source_detail.toPlainText(), config, voices, self.tr, self,
                                     engine_options=options)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        text, config = dialog.values()
        if text == segment.source_text and config == self._stored_segment_voice_config(segment, fallback):
            return
        self.audiobook_store.update_segment_details(segment.id, text, config)
        self.selected_review_segment_id = segment.id
        self._refresh_review_page()
        self.review_status_label.setText(self.tr("segment_detail_saved", "Segment changes saved. Regenerate the segment to hear them."))

    def _play_selected_review_audio(self) -> None:
        segment = self._selected_review_segment()
        if segment is not None:
            self._play_review_audio(segment.wav_path)

    def _open_selected_tail_waveform(self) -> None:
        if self._project_audio_write_in_progress():
            return
        if not self._tail_review_enabled() or self.audio_tail_cut_thread is not None:
            return
        segment = self._selected_review_segment()
        if segment is None:
            return
        wav_path = Path(segment.wav_path)
        if not wav_path.is_file():
            return
        try:
            duration = self._wav_duration_seconds(wav_path)
            tail = self._segment_tail_analysis(segment)
            initial_cut = full_tail_cut_seconds(tail)
            if initial_cut is None:
                initial_cut = max(
                    0.02,
                    duration - self.review_tail_warning_spin.value(),
                )
            dialog = AudioTailCutDialog(
                wav_path,
                self.settings.get("ffmpeg_path", "ffmpeg/ffmpeg.exe"),
                initial_cut,
                self.tr,
                self,
            )
        except Exception as exc:
            self._show_error(
                self.tr("review_tail_waveform_title", "Waveform tail editor"),
                self.tr(
                    "review_tail_waveform_failed",
                    "Could not load the segment waveform: {message}",
                    message=str(exc),
                ),
            )
            return
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if dialog.cut_seconds is not None:
            self._confirm_and_start_tail_cut(segment, dialog.cut_seconds)

    def _quick_cut_selected_audio_tail(self) -> None:
        if not self._tail_review_enabled() or self.audio_tail_cut_thread is not None:
            return
        segment = self._selected_review_segment()
        if segment is None:
            return
        cut_seconds = full_tail_cut_seconds(self._segment_tail_analysis(segment))
        if cut_seconds is None:
            self._show_error(
                self.tr("review_cut_audio_tail", "Cut Audio Tail"),
                self.tr(
                    "review_tail_cut_unavailable",
                    "Whisper did not provide a reliable last-word timestamp for "
                    "this segment. Use Waveform & Cut to choose the point manually.",
                ),
            )
            return
        self._confirm_and_start_tail_cut(segment, cut_seconds)

    def _confirm_and_start_tail_cut(
        self,
        segment: StoredSegment,
        cut_seconds: float,
    ) -> None:
        wav_path = Path(segment.wav_path)
        if not wav_path.is_file():
            return
        try:
            duration = self._wav_duration_seconds(wav_path)
        except (OSError, wave.Error) as exc:
            self._show_error(
                self.tr("review_cut_audio_tail", "Cut Audio Tail"),
                str(exc),
            )
            return
        removed_seconds = max(0.0, duration - cut_seconds)
        if not 0.01 < cut_seconds < duration - 0.01:
            return
        answer = QMessageBox.question(
            self,
            self.tr("review_tail_cut_confirm_title", "Cut audio tail?"),
            self.tr(
                "review_tail_cut_confirm",
                "Segment {index} will end at {position:.2f} s, removing "
                "{removed:.2f} s. The trimmed WAV will replace this segment and "
                "Whisper will review it again. Continue?",
                index=segment.sequence_index,
                position=cut_seconds,
                removed=removed_seconds,
            ),
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._start_review_tail_cut(segment, cut_seconds)

    def _start_review_tail_cut(
        self,
        segment: StoredSegment,
        cut_seconds: float,
    ) -> None:
        if (
            self.audio_tail_cut_thread is not None
            or self.segment_regeneration_thread is not None
            or self.verification_thread is not None
        ):
            return
        output_wav = self._review_tail_cut_wav_path(segment)
        self.review_player.stop()
        self.review_player.setSource(QUrl())
        self.review_tail_cut_reverify_pending = False
        self.review_progress_bar.setVisible(True)
        self.review_progress_bar.setRange(0, 0)
        self.review_status_label.setText(
            self.tr(
                "review_tail_cutting",
                "Cutting the audio tail for segment {index}...",
                index=segment.sequence_index,
            )
        )
        thread = QThread(self)
        worker = AudioTailCutWorker(
            AudiobookStore(),
            segment.id,
            output_wav,
            cut_seconds,
            self.settings.get("ffmpeg_path", "ffmpeg/ffmpeg.exe"),
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.log.connect(self.log_view.append_event)
        worker.finished.connect(self._on_review_tail_cut_finished)
        worker.failed.connect(self._on_review_tail_cut_failed)
        worker.cancelled.connect(self._on_review_tail_cut_cancelled)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_audio_tail_cut_worker)
        self.audio_tail_cut_worker = worker
        self.audio_tail_cut_thread = thread
        self._update_audio_preview_lock()
        self._refresh_review_page()
        thread.start()

    def _on_review_tail_cut_finished(
        self,
        segment_id: int,
        output_path: str,
        cut_seconds: float,
        removed_seconds: float,
    ) -> None:
        self.review_progress_bar.setVisible(False)
        self.selected_review_segment_id = segment_id
        self.review_tail_cut_reverify_pending = True
        self.log_view.append_event(
            f"Audio tail cut at {cut_seconds:.2f}s; removed {removed_seconds:.2f}s "
            f"and saved {output_path}. Whisper review will run again."
        )
        self.review_status_label.setText(
            self.tr(
                "review_tail_cut_complete",
                "Audio tail removed. Starting Whisper review...",
            )
        )

    def _on_review_tail_cut_failed(self, message: str) -> None:
        self.review_progress_bar.setVisible(False)
        self.review_tail_cut_reverify_pending = False
        self.log_view.append_event(message)
        self._show_error(
            self.tr("review_cut_audio_tail", "Cut Audio Tail"),
            message,
        )

    def _on_review_tail_cut_cancelled(self) -> None:
        self.review_progress_bar.setVisible(False)
        self.review_tail_cut_reverify_pending = False
        self.log_view.append_event("Audio tail cut cancelled.")

    def _clear_audio_tail_cut_worker(self) -> None:
        self.audio_tail_cut_worker = None
        self.audio_tail_cut_thread = None
        self._update_audio_preview_lock()
        self._refresh_review_page()
        if self.review_tail_cut_reverify_pending:
            self.review_tail_cut_reverify_pending = False
            QTimer.singleShot(
                0,
                lambda: self._start_verification_for_latest(show_review=True),
            )

    @staticmethod
    def _review_tail_cut_wav_path(segment: StoredSegment) -> Path:
        current = Path(segment.wav_path)
        directory = (
            current.parent
            if current.parent.name == "candidates"
            else current.parent / "candidates"
        )
        directory.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        milliseconds = int(time.time() * 1000) % 1000
        return directory / (
            f"segment_{segment.sequence_index:04d}_tailcut_"
            f"{stamp}_{milliseconds:03d}.wav"
        )

    def _regenerate_selected_review_segment(self) -> None:
        segment = self._selected_review_segment()
        if segment is not None:
            self._regenerate_review_segment(segment.id)

    def _regenerate_review_segment(self, segment_id: int) -> None:
        if self.segment_regeneration_thread is not None:
            return
        segment = self.audiobook_store.get_segment(segment_id)
        if segment is None:
            return
        book = self.audiobook_store.get_audiobook(segment.audiobook_id)
        fallback_voice_config = json.loads(book.engine_config_json or "{}") if book else {}
        voice_config = self._stored_segment_voice_config(segment, fallback_voice_config)
        if not voice_config.get("engine"):
            return
        engine_id = str(voice_config.get("engine", "piper"))
        self.segment_regeneration_uses_preloaded_engine = (
            engine_id in self.host_loaded_tts_engine_ids
        )
        candidate_wav = self._review_candidate_wav_path(segment)
        self.review_candidate_segment_id = segment.id
        self.review_candidate_wav = candidate_wav
        self._show_review_regeneration_dialog(segment)
        self.review_progress_bar.setVisible(True)
        self.review_progress_bar.setRange(0, 100)
        self.review_progress_bar.setValue(0)
        self.review_status_label.setText(
            self.tr(
                "review_regenerating_segment",
                "Regenerating segment {index}...",
                index=segment.sequence_index,
            )
        )
        thread = QThread(self)
        worker = EngineHostSegmentRegenerationWorker(
            self.engine_host_client,
            segment_id,
            segment.source_text,
            voice_config,
            candidate_wav,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_review_regeneration_progress)
        worker.log.connect(self.log_view.append_event)
        worker.finished.connect(self._on_review_segment_regenerated)
        worker.failed.connect(self._on_review_regeneration_failed)
        worker.cancelled.connect(self._on_review_regeneration_cancelled)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_segment_regeneration_worker)
        self.segment_regeneration_worker = worker
        self.segment_regeneration_thread = thread
        self._update_audio_preview_lock()
        self._refresh_review_page()
        thread.start()

    def _review_candidate_wav_path(self, segment: StoredSegment) -> Path:
        current = Path(segment.wav_path)
        directory = (
            current.parent
            if current.parent.name == "candidates"
            else current.parent / "candidates"
        )
        directory.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        return directory / f"segment_{segment.sequence_index:04d}_{stamp}.wav"

    def _show_review_regeneration_dialog(self, segment: StoredSegment) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(
            self.tr(
                "review_regeneration_title",
                "Regenerated segment preview",
            )
        )
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.setMinimumWidth(520)
        layout = QVBoxLayout(dialog)
        layout.setSpacing(12)
        self.review_regeneration_label = QLabel(
            self.tr(
                "review_regenerating_segment",
                "Regenerating segment {index}...",
                index=segment.sequence_index,
            )
        )
        self.review_regeneration_label.setWordWrap(True)
        self.review_regeneration_progress = QProgressBar()
        self.review_regeneration_progress.setRange(0, 0)
        layout.addWidget(self.review_regeneration_label)
        layout.addWidget(self.review_regeneration_progress)

        actions = QHBoxLayout()
        self.review_candidate_play_button = QPushButton(
            self.tr("review_play_candidate", "Play candidate")
        )
        self.review_candidate_play_button.setIcon(ui_icon("play"))
        self.review_candidate_play_button.setEnabled(False)
        self.review_candidate_play_button.clicked.connect(self._play_review_candidate)
        self.review_candidate_approve_button = QPushButton(
            self.tr("review_approve_candidate", "Approve and replace")
        )
        self.review_candidate_approve_button.setIcon(ui_icon("apply"))
        self.review_candidate_approve_button.setEnabled(False)
        self.review_candidate_approve_button.clicked.connect(self._approve_review_candidate)
        self.review_candidate_discard_button = QPushButton(
            self.tr("review_discard_candidate", "Discard")
        )
        self.review_candidate_discard_button.setIcon(ui_icon("cancel"))
        self.review_candidate_discard_button.clicked.connect(self._discard_review_candidate)
        actions.addStretch(1)
        actions.addWidget(self.review_candidate_play_button)
        actions.addWidget(self.review_candidate_approve_button)
        actions.addWidget(self.review_candidate_discard_button)
        layout.addLayout(actions)
        dialog.finished.connect(self._on_review_regeneration_dialog_finished)
        self.review_regeneration_dialog = dialog
        dialog.show()

    def _stored_segment_voice_config(
        self,
        segment: StoredSegment,
        fallback: dict,
    ) -> dict:
        try:
            stored = json.loads(segment.engine_config_json or "{}")
        except json.JSONDecodeError:
            stored = {}
        if isinstance(stored, dict) and stored.get("engine"):
            return stored
        return dict(fallback)

    def _on_review_regeneration_progress(
        self,
        current: int,
        total: int,
        message: str,
    ) -> None:
        self._on_review_progress(current, total, message)
        if hasattr(self, "review_regeneration_label"):
            self.review_regeneration_label.setText(message)
        if hasattr(self, "review_regeneration_progress"):
            if total > 0:
                self.review_regeneration_progress.setRange(0, 100)
                self.review_regeneration_progress.setValue(
                    round(current / total * 100)
                )
            else:
                self.review_regeneration_progress.setRange(0, 0)

    def _on_review_segment_regenerated(self, segment_id: int, candidate_path: str) -> None:
        self.review_progress_bar.setVisible(False)
        self.review_candidate_segment_id = segment_id
        self.review_candidate_wav = Path(candidate_path)
        segment = self.audiobook_store.get_segment(segment_id)
        if segment is not None:
            self.log_view.append_event(
                f"Candidate audio for segment {segment.sequence_index} is ready."
            )
        if hasattr(self, "review_regeneration_label"):
            self.review_regeneration_label.setText(
                self.tr(
                    "review_candidate_ready",
                    "Candidate generated. Listen to it, then approve or discard it.",
                )
            )
        if hasattr(self, "review_regeneration_progress"):
            self.review_regeneration_progress.setRange(0, 100)
            self.review_regeneration_progress.setValue(100)
        for button_name in (
            "review_candidate_play_button",
            "review_candidate_approve_button",
        ):
            if hasattr(self, button_name):
                getattr(self, button_name).setEnabled(True)
        self._play_review_candidate()
        self._refresh_review_page()

    def _on_review_regeneration_failed(self, message: str) -> None:
        self.review_progress_bar.setVisible(False)
        if hasattr(self, "review_regeneration_label"):
            self.review_regeneration_label.setText(message)
        self.log_view.append_event(message)
        self._show_error(self.tr("generation_failed", "Generation failed"), message)

    def _on_review_regeneration_cancelled(self) -> None:
        self.review_progress_bar.setVisible(False)
        if hasattr(self, "review_regeneration_label"):
            self.review_regeneration_label.setText(
                self.tr("generation_cancelled", "Generation cancelled")
            )
        self.log_view.append_event("Segment regeneration cancelled.")

    def _clear_segment_regeneration_worker(self) -> None:
        self.segment_regeneration_worker = None
        self.segment_regeneration_thread = None
        self._update_audio_preview_lock()
        self.segment_regeneration_uses_preloaded_engine = False
        self._refresh_review_page()

    def _play_review_candidate(self) -> None:
        if self.review_candidate_wav is None:
            return
        self._play_review_audio(str(self.review_candidate_wav))

    def _approve_review_candidate(self) -> None:
        if self.review_candidate_segment_id is None or self.review_candidate_wav is None:
            return
        segment = self.audiobook_store.get_segment(self.review_candidate_segment_id)
        if segment is None:
            return
        candidate = self.review_candidate_wav
        if not candidate.is_file():
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                self.tr("review_candidate_missing", "Candidate audio file is missing."),
            )
            return
        self.review_player.stop()
        self.review_player.setSource(QUrl())
        try:
            duration_ms = round(self._wav_duration_seconds(candidate) * 1000)
            self.audiobook_store.mark_segment_rendered(
                segment.id,
                candidate,
                duration_ms,
                0,
            )
        except (OSError, wave.Error) as exc:
            self._show_error(
                self.tr("generation_failed", "Generation failed"),
                f"Could not approve candidate audio: {exc}",
            )
            return
        self.log_view.append_event(
            f"Approved regenerated audio for segment {segment.sequence_index}."
        )
        self.review_candidate_wav = None
        self.review_candidate_segment_id = None
        if self.review_regeneration_dialog is not None:
            self.review_regeneration_dialog.close()
        self._refresh_review_page()

    def _discard_review_candidate(self) -> None:
        self._stop_review_audio()
        if self.segment_regeneration_worker is not None:
            self.segment_regeneration_worker.request_cancel()
        candidate = self.review_candidate_wav
        if candidate is not None and candidate.is_file():
            try:
                candidate.unlink()
            except OSError as exc:
                self.log_view.append_event(f"Could not delete candidate audio: {exc}")
        self.review_candidate_wav = None
        self.review_candidate_segment_id = None
        if self.review_regeneration_dialog is not None:
            self.review_regeneration_dialog.close()

    def _on_review_regeneration_dialog_finished(self) -> None:
        self._stop_review_audio()
        if self.segment_regeneration_worker is not None:
            self.segment_regeneration_worker.request_cancel()
        candidate = self.review_candidate_wav
        if candidate is not None and candidate.is_file():
            try:
                candidate.unlink()
            except OSError as exc:
                self.log_view.append_event(f"Could not delete candidate audio: {exc}")
        self.review_candidate_wav = None
        self.review_candidate_segment_id = None
        self.review_regeneration_dialog = None
        self._refresh_review_page()

    @staticmethod
    def _wav_duration_seconds(path: Path) -> float:
        with wave.open(str(path), "rb") as audio:
            return audio.getnframes() / audio.getframerate()

    def _start_review_rebuild(self) -> None:
        if self.audiobook_rebuild_thread is not None:
            return
        audiobook = self._current_audiobook()
        if audiobook is None:
            return
        options = self._review_rebuild_options(audiobook)
        self.review_progress_bar.setVisible(True)
        self.review_progress_bar.setRange(0, 100)
        self.review_progress_bar.setValue(0)
        self.review_status_label.setText(
            self.tr("review_rebuilding", "Rebuilding audiobook from segments...")
        )
        self._show_review_rebuild_dialog()
        thread = QThread(self)
        worker = AudiobookRebuildWorker(
            AudiobookStore(),
            audiobook.id,
            options.output_dir,
            options.ffmpeg_path,
            options,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_review_rebuild_progress)
        worker.log.connect(self.log_view.append_event)
        worker.finished.connect(self._on_review_rebuild_finished)
        worker.failed.connect(self._on_review_rebuild_failed)
        worker.cancelled.connect(self._on_review_rebuild_cancelled)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_audiobook_rebuild_worker)
        self.audiobook_rebuild_worker = worker
        self.audiobook_rebuild_thread = thread
        self._update_audio_preview_lock()
        self._refresh_review_page()
        thread.start()

    def _show_review_rebuild_dialog(self) -> None:
        if self.review_rebuild_dialog is not None:
            self.review_rebuild_dialog.close()
        dialog = QDialog(self)
        dialog.setWindowTitle(
            self.tr("review_rebuild_progress_title", "Rebuilding audiobook")
        )
        dialog.setModal(True)
        dialog.setMinimumWidth(360)
        layout = QVBoxLayout(dialog)
        label = QLabel(
            self.tr("review_rebuilding", "Rebuilding audiobook from segments...")
        )
        progress = QProgressBar()
        progress.setRange(0, 0)
        layout.addWidget(label)
        layout.addWidget(progress)
        dialog.finished.connect(self._clear_review_rebuild_dialog)
        self.review_rebuild_dialog = dialog
        self.review_rebuild_dialog_label = label
        self.review_rebuild_dialog_progress = progress
        dialog.show()

    def _clear_review_rebuild_dialog(self, _result: int = 0) -> None:
        self.review_rebuild_dialog = None
        self.review_rebuild_dialog_label = None
        self.review_rebuild_dialog_progress = None

    def _close_review_rebuild_dialog(
        self,
        message: str | None = None,
        delay_ms: int = 700,
    ) -> None:
        dialog = self.review_rebuild_dialog
        if dialog is None:
            return
        if message and self.review_rebuild_dialog_label is not None:
            self.review_rebuild_dialog_label.setText(message)
        if self.review_rebuild_dialog_progress is not None:
            self.review_rebuild_dialog_progress.setRange(0, 100)
            self.review_rebuild_dialog_progress.setValue(100)
        if delay_ms <= 0:
            dialog.accept()
            return
        QTimer.singleShot(delay_ms, dialog.accept)

    def _review_rebuild_options(self, audiobook) -> AudioGenerationOptions:
        output_dir = audiobook.output_dir
        if not str(output_dir) or str(output_dir) == ".":
            output_dir = self.output_picker.path()
        if not output_dir.is_absolute():
            output_dir = resolve_app_path(output_dir)
        voice_config = {
            "engine": str(
                self.settings.get(
                    "tts_engine",
                    self.tts_engine_combo.currentData() if hasattr(self, "tts_engine_combo") else "piper",
                )
                or "piper"
            )
        }
        return AudioGenerationOptions(
            output_dir=output_dir,
            voice_config=voice_config,
            ffmpeg_path=self.settings.get("ffmpeg_path", "ffmpeg/ffmpeg.exe"),
            split_mode="safe_chunks",
            export_mode="single",
            audio_format=str(self.settings.get("audio_format", "mp3")),
            audio_quality=str(self.settings.get("audio_quality", "standard")),
            chunk_size=self._current_chunk_size(
                str(voice_config.get("engine", "piper"))
            ),
            pause_between_blocks_ms=int(
                self.settings.get("pause_between_blocks_ms", 350)
            ),
            pause_between_chapters_ms=int(
                self.settings.get("pause_between_chapters_ms", 900)
            ),
            paragraph_pause_min_ms=round(
                self.paragraph_pause_min_spin.value() * 1000
            ),
            paragraph_pause_max_ms=round(
                self.paragraph_pause_max_spin.value() * 1000
            ),
            adaptive_paragraph_pause=self.adaptive_pause_checkbox.isChecked(),
            group_short_dialogue=self.group_short_dialogue_checkbox.isChecked(),
            paragraph_length_reference_chars=(
                self.paragraph_length_reference_spin.value()
            ),
            paragraph_length_extra_ms=round(
                self.paragraph_length_extra_spin.value() * 1000
            ),
            periodic_pause_every_paragraphs=(
                self.periodic_pause_every_spin.value()
            ),
            periodic_pause_min_ms=round(
                self.periodic_pause_min_spin.value() * 1000
            ),
            periodic_pause_max_ms=round(
                self.periodic_pause_max_spin.value() * 1000
            ),
            normalize_audio=self.normalize_checkbox.isChecked(),
            mp3_bitrate=str(self.settings.get("mp3_bitrate", "128k")),
            metadata=dict(self.settings.get("metadata", {})),
        )

    def _on_review_rebuild_finished(self, path: str) -> None:
        self.review_progress_bar.setVisible(False)
        self.last_output_folder = Path(path).parent
        self.header_open_output_button.setEnabled(
            self.header_open_output_button.isVisible()
            and self._current_output_folder() is not None
        )
        self.log_view.append_event(f"Review rebuild saved: {path}")
        self._set_audio_mix_preview_context(Path(path))
        self._close_review_rebuild_dialog(
            self.tr("review_rebuild_complete", "Audiobook rebuilt.")
        )
        self._refresh_review_page()

    def _on_review_rebuild_progress(
        self,
        current: int,
        total: int,
        message: str,
    ) -> None:
        self._on_review_progress(current, total, message)
        if self.review_rebuild_dialog_label is not None:
            self.review_rebuild_dialog_label.setText(message)
        if self.review_rebuild_dialog_progress is None:
            return
        if total <= 0:
            self.review_rebuild_dialog_progress.setRange(0, 0)
            return
        self.review_rebuild_dialog_progress.setRange(0, 100)
        self.review_rebuild_dialog_progress.setValue(round(current / total * 100))

    def _on_review_rebuild_failed(self, message: str) -> None:
        self._close_review_rebuild_dialog(delay_ms=0)
        self._on_review_failed(message)

    def _on_review_rebuild_cancelled(self) -> None:
        self._close_review_rebuild_dialog(delay_ms=0)
        self._on_review_cancelled()

    def _clear_audiobook_rebuild_worker(self) -> None:
        self.audiobook_rebuild_worker = None
        self.audiobook_rebuild_thread = None
        self._update_audio_preview_lock()
        self._refresh_review_page()

    def _refresh_whisper_status(self) -> None:
        if not hasattr(self, "whisper_status_label"):
            return
        model_detected = self._manager_model_detected(
            self.faster_whisper_manager
        )
        installed = self.faster_whisper_manager.is_installed()
        runtime_ready = self.faster_whisper_manager.has_runtime()
        loaded = self.whisper_model_loaded
        status = (
            self.tr("loaded_in_memory", "Loaded in memory")
            if loaded
            else self._local_engine_install_status(
                installed,
                model_detected,
                runtime_ready,
            )
        )
        self.whisper_status_label.setText(
            self.tr(
                "whisper_status",
                "Faster Whisper status: {status}. Runtime: {runtime}. Model cache: {path}",
                status=status,
                runtime=(
                    self.tr("installed", "Installed")
                    if runtime_ready
                    else self.tr("not_installed", "Not installed")
                ),
                path=str(self.faster_whisper_manager.cache_dir),
            )
        )
        self.whisper_install_button.setText(
            self._local_engine_install_action(
                installed,
                model_detected,
                runtime_ready,
            )
        )
        self.whisper_install_button.setEnabled(self.whisper_thread is None)
        if hasattr(self, "whisper_missing_frame"):
            self.whisper_missing_frame.setVisible(not installed)
        if hasattr(self, "whisper_missing_install_button"):
            self.whisper_missing_install_button.setEnabled(self.whisper_thread is None)
        self.whisper_remove_button.setEnabled(
            self.whisper_thread is None
            and (installed or runtime_ready or self.faster_whisper_manager.install_dir.exists())
        )
        self.whisper_load_button.setEnabled(
            installed
            and self.whisper_thread is None
            and self.whisper_preload_thread is None
        )
        self.whisper_load_button.setText(
            self.tr("unload_from_memory", "Unload from memory")
            if loaded
            else self.tr("load_into_memory", "Load into memory")
        )
        self._refresh_review_page()

    def _install_faster_whisper(self) -> None:
        self._start_faster_whisper_operation("install")

    def _remove_faster_whisper(self) -> None:
        self._unload_faster_whisper()
        self._start_faster_whisper_operation("remove")

    def _start_faster_whisper_operation(self, operation: str) -> None:
        if self.whisper_thread is not None:
            return
        self.whisper_progress_bar.setVisible(True)
        self.whisper_progress_bar.setRange(0, 0 if operation == "install" else 100)
        self.whisper_progress_bar.setValue(0)
        worker = FasterWhisperInstallWorker(FasterWhisperManager(), operation)
        thread = QThread(self)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_whisper_progress)
        worker.finished.connect(self._on_whisper_finished)
        worker.failed.connect(self._on_whisper_failed)
        worker.cancelled.connect(self._on_whisper_cancelled)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_whisper_worker)
        self.whisper_thread = thread
        self.whisper_worker = worker
        self._refresh_whisper_status()
        thread.start()

    def _on_whisper_progress(self, current: int, total: int, message: str) -> None:
        if total > 0:
            self.whisper_progress_bar.setRange(0, 100)
            self.whisper_progress_bar.setValue(round(current / total * 100))
        self.whisper_status_label.setText(message)
        self.log_view.append_event(message)

    def _on_whisper_finished(self, message: str) -> None:
        self.whisper_progress_bar.setVisible(False)
        self.log_view.append_event(f"Faster Whisper operation complete: {message}")
        self._continue_pending_installer_setup()

    def _on_whisper_failed(self, message: str) -> None:
        self.whisper_progress_bar.setVisible(False)
        self.log_view.append_event(message)
        self._abort_pending_installer_setup(message)
        self._show_error(self.tr("generation_failed", "Generation failed"), message)

    def _on_whisper_cancelled(self) -> None:
        self.whisper_progress_bar.setVisible(False)
        self.log_view.append_event("Faster Whisper operation cancelled.")
        self._abort_pending_installer_setup("Faster Whisper operation cancelled.")

    def _clear_whisper_worker(self) -> None:
        self.whisper_worker = None
        self.whisper_thread = None
        self.faster_whisper_manager = FasterWhisperManager()
        self._refresh_whisper_status()

    def _toggle_faster_whisper_preload(self) -> None:
        if self.whisper_model_loaded:
            self._unload_faster_whisper()
            return
        if self.whisper_preload_thread is not None:
            return
        verifier = FasterWhisperVerifier(FasterWhisperManager())
        thread = QThread(self)
        worker = FasterWhisperPreloadWorker(
            verifier,
            str(self.review_device_combo.currentData() or "cpu"),
            str(self.review_compute_combo.currentData() or "int8"),
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.log.connect(self.log_view.append_event)
        worker.finished.connect(lambda: self._on_whisper_preloaded(verifier))
        worker.failed.connect(self._on_whisper_preload_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_whisper_preload_worker)
        self.whisper_preload_thread = thread
        self.whisper_preload_worker = worker
        self.whisper_status_label.setText("Loading Faster Whisper model...")
        thread.start()

    def _on_whisper_preloaded(self, verifier: FasterWhisperVerifier) -> None:
        self.preloaded_whisper_verifier = verifier
        self.whisper_model_loaded = True
        self.log_view.append_event("Faster Whisper model loaded in memory.")
        self._refresh_whisper_status()

    def _on_whisper_preload_failed(self, message: str) -> None:
        self.whisper_model_loaded = False
        self.log_view.append_event(message)
        self._show_error(self.tr("generation_failed", "Generation failed"), message)

    def _clear_whisper_preload_worker(self) -> None:
        self.whisper_preload_worker = None
        self.whisper_preload_thread = None
        self._refresh_whisper_status()

    def _unload_faster_whisper(self) -> None:
        if self.preloaded_whisper_verifier is not None:
            self.preloaded_whisper_verifier.close(force=True)
        self.preloaded_whisper_verifier = None
        self.whisper_model_loaded = False
        self._refresh_whisper_status()

    def _start_latest_verification(self) -> None:
        self._start_verification_for_latest(show_review=True)

    def _start_verification_for_latest(self, show_review: bool = False) -> None:
        if self.verification_thread is not None:
            return
        audiobook = self._current_audiobook()
        if audiobook is None:
            self.log_view.append_event("No audiobook project is available for review.")
            return
        if not self.faster_whisper_manager.is_installed():
            self.log_view.append_event(
                "Faster Whisper small is not installed. Install it from Settings > Review."
            )
            return
        max_retries = self.review_max_retries_spin.value()
        fallback_voice_config: dict[str, object] = {}
        if max_retries > 0:
            current_config = self._current_voice_config()
            if current_config is not None:
                fallback_voice_config = dict(current_config)
        if show_review:
            self._show_review_page()
        self.review_progress_bar.setVisible(True)
        self.review_progress_bar.setRange(0, 100)
        self.review_progress_bar.setValue(0)
        verifier = self.preloaded_whisper_verifier
        piper_path = resolve_executable(
            self.piper_path_edit.text().strip() or "engines/piper/piper.exe"
        )
        normalization = self._text_normalization_configuration()
        worker = SegmentVerificationWorker(
            AudiobookStore(),
            audiobook.id,
            verifier,
            str(self.review_device_combo.currentData() or "cpu"),
            str(self.review_compute_combo.currentData() or "int8"),
            str(self.review_language_combo.currentData() or "auto"),
            self.review_beam_spin.value(),
            self.review_threshold_spin.value(),
            max_retries,
            piper_path,
            fallback_voice_config,
            True,
            tail_analysis_enabled=self._tail_review_enabled(),
            tail_safety_margin_seconds=self.review_tail_safety_spin.value(),
            tail_warning_threshold_seconds=self.review_tail_warning_spin.value(),
            tail_failure_threshold_seconds=self.review_tail_failure_spin.value(),
            tail_autocut_enabled=self.review_tail_autocut_checkbox.isChecked(),
            ffmpeg_path=self.settings.get("ffmpeg_path", "ffmpeg/ffmpeg.exe"),
            comparison_normalization_enabled=bool(
                normalization.get("enabled", False)
            ),
            comparison_normalization_language=str(
                normalization.get("language", "auto")
            ),
            comparison_normalization_db_path=(
                self.text_normalization_panel.store.db_path
            ),
            comparison_normalization_rules=normalization.get("rules"),
            engine_host_client=self.engine_host_client,
        )
        thread = QThread(self)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.progress.connect(self._on_review_progress)
        worker.log.connect(self.log_view.append_event)
        worker.finished.connect(self._on_review_finished)
        worker.failed.connect(self._on_review_failed)
        worker.cancelled.connect(self._on_review_cancelled)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        worker.cancelled.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_verification_worker)
        self.verification_worker = worker
        self.verification_thread = thread
        thread.start()

    def _on_review_progress(self, current: int, total: int, message: str) -> None:
        percentage = round(current / total * 100) if total else 0
        self.review_progress_bar.setValue(percentage)
        self.review_status_label.setText(message)

    def _on_review_finished(self) -> None:
        self.review_progress_bar.setVisible(False)
        self.log_view.append_event("Generation review complete.")
        self._refresh_review_page()
        if self.review_after_generation_outputs:
            outputs = self.review_after_generation_outputs
            self.review_after_generation_outputs = []
            audiobook = self._current_audiobook()
            segments = (
                self.audiobook_store.list_segments(audiobook.id)
                if audiobook is not None
                else []
            )
            if (
                self._review_failed_count(segments) > 0
                or self._review_dirty_count(segments) > 0
            ):
                self._show_review_page()
            else:
                self._show_audio_mix_preview(outputs)

    def _on_review_failed(self, message: str) -> None:
        self.review_progress_bar.setVisible(False)
        self.log_view.append_event(message)
        self.review_after_generation_outputs = []
        self._show_error(self.tr("generation_failed", "Generation failed"), message)

    def _on_review_cancelled(self) -> None:
        self.review_progress_bar.setVisible(False)
        self.review_after_generation_outputs = []
        self.log_view.append_event("Generation review cancelled.")

    def _clear_verification_worker(self) -> None:
        self.verification_worker = None
        self.verification_thread = None
        self._refresh_review_page()

    def _play_review_audio(self, path_text: str) -> None:
        if self._project_audio_write_in_progress():
            return
        path = Path(path_text)
        if not path.is_file():
            return
        self.review_player.setSource(QUrl.fromLocalFile(str(path)))
        self.review_player.play()

    def _pause_review_audio(self) -> None:
        if self.review_player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.review_player.pause()

    def _stop_review_audio(self) -> None:
        self.review_player.stop()
        self.review_player.setSource(QUrl())

    def _project_audio_write_in_progress(self) -> bool:
        return bool(getattr(self, "_audio_generation_running", False)) or any(
            getattr(self, name, None) is not None
            for name in (
                "worker_thread", "bulk_audiobook_thread", "segment_regeneration_thread",
                "audio_tail_cut_thread", "audiobook_rebuild_thread",
            )
        )

    def _release_audio_previews(self) -> None:
        # Include nested preview dialogs and sample players: stop alone leaves
        # the media loaded and may retain a Windows file handle.
        for player in self.findChildren(QMediaPlayer):
            player.stop()
            player.setSource(QUrl())

    def _update_audio_preview_lock(self) -> None:
        blocked = self._project_audio_write_in_progress()
        self.audio_mix_preview_panel.set_playback_blocked(blocked)
        if blocked:
            self._release_audio_previews()

    @staticmethod
    def _short_table_text(text: str, limit: int = 120) -> str:
        clean = " ".join(text.split())
        return clean if len(clean) <= limit else clean[: limit - 1] + "..."

    def _set_running(self, running: bool) -> None:
        self._audio_generation_running = running
        self._update_audio_preview_lock()
        self.generate_button.setEnabled(not running)
        self.cancel_button.setEnabled(running)
        self.open_output_button.setEnabled(not running)
        self.header_open_output_button.setEnabled(
            not running
            and self.header_open_output_button.isVisible()
            and self._current_output_folder() is not None
        )
        self.text_editor.setReadOnly(running)
        for widget in (
            self.import_button,
            self.project_title_edit,
            self.project_rename_button,
            self.project_properties_button,
            self.generation_voice_combo,
            self.language_combo,
            self.voice_combo,
            self.manage_voices_button,
            self.settings_button,
            self.back_button,
            self.speed_spin,
            self.split_combo,
            self.audio_format_combo,
            self.audio_quality_combo,
            self.ui_language_combo,
            self.theme_button,
            self.gpu_device_combo,
            self.sidebar_change_gpu_button,
            self.tts_engine_combo,
            self.tts_engine_table,
            self.piper_path_edit,
            self.kokoro_python_voice_combo,
            self.kokoro_python_install_button,
            self.kokoro_python_remove_button,
            self.kokoro_python_test_button,
            self.kokoro_python_load_button,
            self.kokoro_python_cancel_button,
            self.chatterbox_model_combo,
            self.chatterbox_language_combo,
            self.chatterbox_device_combo,
            self.chatterbox_reference_picker,
            self.chatterbox_exaggeration_spin,
            self.chatterbox_cfg_spin,
            self.chatterbox_install_button,
            self.chatterbox_remove_button,
            self.chatterbox_test_button,
            self.chatterbox_load_button,
            self.chatterbox_detect_gpu_button,
            self.qwen_model_combo,
            self.qwen_language_combo,
            self.qwen_speaker_combo,
            self.qwen_device_combo,
            self.qwen_dtype_combo,
            self.qwen_instruct_edit,
            self.qwen_reference_picker,
            self.qwen_reference_text_edit,
            self.qwen_install_button,
            self.qwen_remove_button,
            self.qwen_test_button,
            self.qwen_load_button,
            self.qwen_detect_gpu_button,
            self.indextts_panel,
            self.audiocpp_panel,
            self.omnivoice_model_combo,
            self.omnivoice_mode_combo,
            self.omnivoice_device_combo,
            self.omnivoice_dtype_combo,
            self.omnivoice_instruct_edit,
            self.omnivoice_reference_picker,
            self.omnivoice_reference_text_edit,
            self.omnivoice_num_step_spin,
            self.omnivoice_engine_speed_spin,
            self.omnivoice_duration_spin,
            self.omnivoice_install_button,
            self.omnivoice_remove_button,
            self.omnivoice_test_button,
            self.omnivoice_load_button,
            self.omnivoice_detect_gpu_button,
            self.f5_russian_model_combo,
            self.f5_russian_device_combo,
            self.f5_russian_reference_picker,
            self.f5_russian_reference_text_edit,
            self.f5_russian_stress_checkbox,
            self.f5_russian_nfe_spin,
            self.f5_russian_speed_spin,
            self.f5_russian_remove_silence_checkbox,
            self.f5_russian_install_button,
            self.f5_russian_remove_button,
            self.f5_russian_test_button,
            self.f5_russian_load_button,
            self.review_enabled_checkbox,
            self.review_auto_checkbox,
            self.review_filter_combo,
            self.review_rebuild_button,
            self.review_model_combo,
            self.review_device_combo,
            self.review_compute_combo,
            self.review_language_combo,
            self.review_beam_spin,
            self.review_threshold_spin,
            self.review_max_retries_spin,
            self.review_empty_audio_retries_spin,
            self.review_tail_enabled_checkbox,
            self.review_tail_autocut_checkbox,
            self.review_tail_safety_spin,
            self.review_tail_warning_spin,
            self.review_tail_failure_spin,
            self.whisper_install_button,
            self.whisper_remove_button,
            self.whisper_load_button,
            self.openai_api_key_edit,
            self.hf_token_edit,
            self.openai_model_combo,
            self.openai_voice_combo,
            self.openai_instructions_edit,
            self.elevenlabs_api_key_edit,
            self.elevenlabs_voice_id_edit,
            self.elevenlabs_model_combo,
            self.elevenlabs_output_combo,
            self.elevenlabs_stability_spin,
            self.elevenlabs_similarity_spin,
            self.elevenlabs_style_spin,
            self.elevenlabs_speaker_boost_checkbox,
            self.gemini_api_key_edit,
            self.gemini_model_combo,
            self.gemini_voice_combo,
            self.gemini_prompt_edit,
            self.azure_api_key_edit,
            self.azure_region_edit,
            self.azure_voice_edit,
            self.azure_output_combo,
            self.azure_style_edit,
            self.paragraph_pause_min_spin,
            self.paragraph_pause_max_spin,
            self.adaptive_pause_checkbox,
            self.group_short_dialogue_checkbox,
            self.paragraph_length_reference_spin,
            self.paragraph_length_extra_spin,
            self.periodic_pause_every_spin,
            self.periodic_pause_min_spin,
            self.periodic_pause_max_spin,
            self.chunk_size_spin,
            self.piper_chunk_size_spin,
            self.kokoro_chunk_size_spin,
            self.chatterbox_chunk_size_spin,
            self.qwen_chunk_size_spin,
            self.omnivoice_chunk_size_spin,
            self.f5_russian_chunk_size_spin,
            self.indextts_chunk_size_spin,
            self.audiocpp_chunk_size_spin,
            self.breeze_chunk_size_spin,
            self.cosyvoice3_chunk_size_spin,
            self.voxcpm_chunk_size_spin,
            self.fish_chunk_size_spin,
            self.output_picker,
            self.output_mode_combo,
            self.save_next_to_source_checkbox,
            self.use_source_filename_checkbox,
            self.normalize_checkbox,
            self.auto_delete_segment_wavs_checkbox,
            self.cleanup_current_wavs_button,
            self.cleanup_all_wavs_button,
            self.cleanup_temp_audio_button,
            self.change_ai_asset_location_button,
            self.open_ai_asset_location_button,
            self.editor_highlighting_checkbox,
            self.markup_toolbar_checkbox,
            self.markup_corrector_checkbox,
            self.podcast_enabled_checkbox,
            self.background_enabled_checkbox,
            self.background_picker,
            self.background_loop_checkbox,
            self.voice_volume_db_spin,
            self.background_volume_spin,
            self.voice_start_offset_spin,
            self.music_tail_spin,
            self.fade_in_spin,
            self.fade_out_spin,
            self.podcast_gap_spin,
            self.podcast_normalize_checkbox,
            self.podcast_ducking_checkbox,
            self.ducking_strength_combo,
            self.open_folder_checkbox,
            self.normalize_preview_button,
            self.text_normalization_panel,
            self.markup_toolbar,
        ):
            widget.setEnabled(not running)
        if not running:
            self._update_voice_panel_for_engine()
            self._refresh_generation_voice_combo()
            self._refresh_kokoro_python_status()
            self._refresh_chatterbox_status()
            self._refresh_qwen_status()
            self._refresh_indextts_status()
            self._refresh_omnivoice_status()
            self._refresh_f5_russian_status()
            self._refresh_wav_cache_stats()
            self._update_review_tail_controls_state()

    def _save_settings(self) -> None:
        if self._restoring_settings:
            return
        output_dir = self.output_picker.path_edit.text().strip() or "exports"
        self.settings.pop("kokoro_python", None)
        self.settings.update(
            {
                "output_dir": str(output_dir),
                "output_dir_mode": self.output_mode_combo.currentData() or "relative",
                "ui_language": self.ui_language_combo.currentData() or "en",
                "ui_theme": self.ui_theme,
                "hf_token": self.hf_token_edit.text().strip(),
                "gpu_device_index": normalize_gpu_device(
                    self.gpu_device_combo.currentData()
                ),
                "tts_engine": self.tts_engine_combo.currentData() or "piper",
                "piper_path": self.piper_path_edit.text().strip()
                or "engines/piper/piper.exe",
                "voice_id": self.voice_combo.currentData() or "",
                "language": self.language_combo.currentData() or "",
                "speed": self.speed_spin.value(),
                "paragraph_pause_min_ms": round(
                    self.paragraph_pause_min_spin.value() * 1000
                ),
                "paragraph_pause_max_ms": round(
                    self.paragraph_pause_max_spin.value() * 1000
                ),
                "adaptive_paragraph_pause": (
                    self.adaptive_pause_checkbox.isChecked()
                ),
                "group_short_dialogue": self.group_short_dialogue_checkbox.isChecked(),
                "paragraph_length_reference_chars": (
                    self.paragraph_length_reference_spin.value()
                ),
                "paragraph_length_extra_ms": round(
                    self.paragraph_length_extra_spin.value() * 1000
                ),
                "periodic_pause_every_paragraphs": (
                    self.periodic_pause_every_spin.value()
                ),
                "periodic_pause_min_ms": round(
                    self.periodic_pause_min_spin.value() * 1000
                ),
                "periodic_pause_max_ms": round(
                    self.periodic_pause_max_spin.value() * 1000
                ),
                "split_mode": "safe_chunks",
                "export_mode": "single",
                "audio_format": self.audio_format_combo.currentData() or "mp3",
                "audio_quality": (
                    self.audio_quality_combo.currentData() or "standard"
                ),
                "chunk_size": self.chunk_size_spin.value(),
                "engine_chunk_sizes": {
                    "piper": self.piper_chunk_size_spin.value(),
                    "kokoro": self.kokoro_chunk_size_spin.value(),
                    "chatterbox": self.chatterbox_chunk_size_spin.value(),
                    "qwen": self.qwen_chunk_size_spin.value(),
                    "omnivoice": self.omnivoice_chunk_size_spin.value(),
                    "indextts": self.indextts_chunk_size_spin.value(),
                    "audiocpp": self.audiocpp_chunk_size_spin.value(),
                    "audiocpp:breeze_tts_2_q8_0": self.breeze_chunk_size_spin.value(),
                    "audiocpp:cosyvoice3_q8_0": self.cosyvoice3_chunk_size_spin.value(),
                    "audiocpp:voxcpm2_q8_0": self.voxcpm_chunk_size_spin.value(),
                    "audiocpp:fish_audio_s2_pro_q8_0": self.fish_chunk_size_spin.value(),
                    "f5_russian": self.f5_russian_chunk_size_spin.value(),
                },
                "normalize_audio": self.normalize_checkbox.isChecked(),
                "text_normalization": (
                    self.text_normalization_panel.configuration()
                ),
                "auto_delete_segment_wavs_after_mix": (
                    self.auto_delete_segment_wavs_checkbox.isChecked()
                ),
                "editor_syntax_highlighting": (
                    self.editor_highlighting_checkbox.isChecked()
                ),
                "show_markup_toolbar": (
                    self.markup_toolbar_checkbox.isChecked()
                    if hasattr(self, "markup_toolbar_checkbox")
                    else bool(self.settings.get("show_markup_toolbar", True))
                ),
                "markup_corrector_enabled": (
                    self.markup_corrector_checkbox.isChecked()
                    if hasattr(self, "markup_corrector_checkbox")
                    else bool(self.settings.get("markup_corrector_enabled", True))
                ),
                "podcast_enabled": self.podcast_enabled_checkbox.isChecked(),
                "background_enabled": (
                    self.background_enabled_checkbox.isChecked()
                ),
                "background_path": str(self.background_picker.path() or ""),
                "music_library_dir": (
                    self.music_library_picker.path_edit.text().strip()
                    or "music/background"
                ),
                "sfx_library_dir": (
                    self.sfx_library_picker.path_edit.text().strip()
                    or "music/sfx"
                ),
                "background_loop": self.background_loop_checkbox.isChecked(),
                "background_volume_percent": (
                    self._db_to_percent(self.background_volume_spin.value())
                ),
                "voice_volume_db": self.voice_volume_db_spin.value(),
                "music_volume_db": self.background_volume_spin.value(),
                "voice_start_offset_ms": self.voice_start_offset_spin.value(),
                "music_tail_ms": self.music_tail_spin.value(),
                "music_fade_in_seconds": self.fade_in_spin.value(),
                "music_fade_out_seconds": self.fade_out_spin.value(),
                "podcast_gap_ms": round(self.podcast_gap_spin.value() * 1000),
                "podcast_normalize": (
                    self.podcast_normalize_checkbox.isChecked()
                ),
                "podcast_ducking": self.podcast_ducking_checkbox.isChecked(),
                "ducking_strength": (
                    self.ducking_strength_combo.currentData() or "low"
                ),
                "open_output_on_finish": self.open_folder_checkbox.isChecked(),
                "save_next_to_source": self.save_next_to_source_checkbox.isChecked(),
                "use_source_filename": self.use_source_filename_checkbox.isChecked(),
                "kokoro": {
                    "voice": (
                        self.kokoro_python_voice_combo.currentData() or "af_heart"
                    ),
                    "lang": self._kokoro_python_language_for_voice(
                        str(
                            self.kokoro_python_voice_combo.currentData()
                            or "af_heart"
                        )
                    ),
                    "provider": "auto",
                },
                "chatterbox": {
                    "model": (
                        self.chatterbox_model_combo.currentData()
                        or "multilingual_v3"
                    ),
                    "language": self.chatterbox_language_combo.currentData() or "en",
                    "device": self.chatterbox_device_combo.currentData() or "auto",
                    "reference_audio_path": str(
                        self.chatterbox_reference_picker.path() or ""
                    ),
                    "exaggeration": self.chatterbox_exaggeration_spin.value(),
                    "cfg_weight": self.chatterbox_cfg_spin.value(),
                },
                "qwen": {
                    "model": (
                        self.qwen_model_combo.currentData()
                        or "custom_voice_0_6b"
                    ),
                    "language": self.qwen_language_combo.currentData() or "Spanish",
                    "speaker": self.qwen_speaker_combo.currentData() or "Serena",
                    "device": self.qwen_device_combo.currentData() or "auto",
                    "dtype": self.qwen_dtype_combo.currentData() or "auto",
                    "instruct": self.qwen_instruct_edit.text().strip(),
                    "reference_audio_path": str(
                        self.qwen_reference_picker.path() or ""
                    ),
                    "reference_text": (
                        self.qwen_reference_text_edit.toPlainText().strip()
                    ),
                },
                "indextts": self._indextts_settings(),
                "audiocpp": self._audiocpp_settings(),
                "omnivoice": {
                    "model": (
                        self.omnivoice_model_combo.currentData()
                        or "omnivoice"
                    ),
                    "mode": "clone",
                    "language": self._omnivoice_language_value(),
                    "device": self.omnivoice_device_combo.currentData() or "auto",
                    "dtype": self.omnivoice_dtype_combo.currentData() or "auto",
                    "instruct": "",
                    "reference_audio_path": str(
                        self.omnivoice_reference_picker.path() or ""
                    ),
                    "reference_text": (
                        self.omnivoice_reference_text_edit.toPlainText().strip()
                    ),
                    "num_step": self.omnivoice_num_step_spin.value(),
                    "speed": self.omnivoice_engine_speed_spin.value(),
                    "duration": self.omnivoice_duration_spin.value(),
                },
                "f5_russian": {
                    "model": (
                        self.f5_russian_model_combo.currentData()
                        or "f5tts_v1_base_v2"
                    ),
                    "device": self.f5_russian_device_combo.currentData() or "auto",
                    "reference_audio_path": str(
                        self.f5_russian_reference_picker.path() or ""
                    ),
                    "reference_text": (
                        self.f5_russian_reference_text_edit.toPlainText().strip()
                    ),
                    "use_stress": self.f5_russian_stress_checkbox.isChecked(),
                    "nfe_step": self.f5_russian_nfe_spin.value(),
                    "speed": self.f5_russian_speed_spin.value(),
                    "remove_silence": (
                        self.f5_russian_remove_silence_checkbox.isChecked()
                    ),
                },
                "review": {
                    "enabled": self.review_enabled_checkbox.isChecked(),
                    "auto_verify_after_generation": (
                        self.review_auto_checkbox.isChecked()
                    ),
                    "model": self.review_model_combo.currentData() or "small",
                    "device": self.review_device_combo.currentData() or "cpu",
                    "compute_type": (
                        self.review_compute_combo.currentData() or "int8"
                    ),
                    "language": (
                        self.review_language_combo.currentData() or "auto"
                    ),
                    "beam_size": self.review_beam_spin.value(),
                    "approve_threshold": self.review_threshold_spin.value(),
                    "max_retries": self.review_max_retries_spin.value(),
                    "empty_audio_retries": self.review_empty_audio_retries_spin.value(),
                    "preload_model": self.whisper_model_loaded,
                    "tail_analysis_enabled": (
                        self.review_tail_enabled_checkbox.isChecked()
                    ),
                    "tail_autocut_enabled": (
                        self.review_tail_autocut_checkbox.isChecked()
                    ),
                    "tail_safety_margin_seconds": (
                        self.review_tail_safety_spin.value()
                    ),
                    "tail_warning_threshold_seconds": (
                        self.review_tail_warning_spin.value()
                    ),
                    "tail_failure_threshold_seconds": (
                        self.review_tail_failure_spin.value()
                    ),
                },
                "internal_engine_host_port": self._internal_engine_host_port_from_ui(),
                "voice_gallery": {
                    "catalog_url": str(
                        self.settings.get("voice_gallery", {}).get(
                            "catalog_url",
                            "https://raw.githubusercontent.com/estebanstifli/LocalText2Voice-VoiceGallery/main/catalog.json",
                        )
                    ),
                    "local_catalog_path": str(
                        self.settings.get("voice_gallery", {}).get(
                            "local_catalog_path",
                            "",
                        )
                    ),
                    "auto_sync": bool(
                        self.settings.get("voice_gallery", {}).get("auto_sync", False)
                    ),
                    "last_sync_at": str(
                        self.settings.get("voice_gallery", {}).get(
                            "last_sync_at",
                            "",
                        )
                    ),
                },
                "api_tts": {
                    "openai": {
                        "api_key": self.openai_api_key_edit.text().strip(),
                        "model": self.openai_model_combo.currentData(),
                        "voice": self.openai_voice_combo.currentData(),
                        "instructions": (
                            self.openai_instructions_edit.text().strip()
                        ),
                        "timeout_seconds": 120,
                    },
                    "elevenlabs": {
                        "api_key": self.elevenlabs_api_key_edit.text().strip(),
                        "voice_id": (
                            self.elevenlabs_voice_id_edit.text().strip()
                        ),
                        "model_id": self.elevenlabs_model_combo.currentData(),
                        "output_format": (
                            self.elevenlabs_output_combo.currentData()
                        ),
                        "stability": self.elevenlabs_stability_spin.value(),
                        "similarity_boost": (
                            self.elevenlabs_similarity_spin.value()
                        ),
                        "style": self.elevenlabs_style_spin.value(),
                        "use_speaker_boost": (
                            self.elevenlabs_speaker_boost_checkbox.isChecked()
                        ),
                        "timeout_seconds": 120,
                    },
                    "gemini": {
                        "api_key": self.gemini_api_key_edit.text().strip(),
                        "model": self.gemini_model_combo.currentData(),
                        "voice": self.gemini_voice_combo.currentData(),
                        "prompt": self.gemini_prompt_edit.text().strip(),
                        "timeout_seconds": 180,
                    },
                    "azure": {
                        "api_key": self.azure_api_key_edit.text().strip(),
                        "region": self.azure_region_edit.text().strip(),
                        "voice": self.azure_voice_edit.text().strip(),
                        "output_format": self.azure_output_combo.currentData(),
                        "style": self.azure_style_edit.text().strip(),
                        "timeout_seconds": 120,
                    },
                },
                "custom_tts_engines": self._custom_tts_engines(),
                "video_storyboard": (
                    {**self.video_storyboard_settings.configuration(),
                     "continuity_analysis": self.continuity_analysis_settings.configuration()}
                ),
            }
        )
        try:
            self.settings_manager.save(self.settings)
        except OSError as exc:
            self.log_view.append_event(f"Could not save config.json: {exc}")
        self.video_storyboard_page.set_configuration(
            self.settings.get("video_storyboard", {})
        )
        self._update_text_normalization_editor_state()
        self._mark_normalization_preview_stale()

    @staticmethod
    def _resolved_audio_path(path: Path | None) -> Path | None:
        if path is None:
            return None
        return path if path.is_absolute() else resolve_app_path(path)

    @staticmethod
    def _format_bytes(size: int) -> str:
        value = float(max(0, size))
        for unit in ("B", "KB", "MB", "GB"):
            if value < 1024 or unit == "GB":
                return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
            value /= 1024
        return f"{value:.1f} GB"

    @staticmethod
    def _percent_to_db(percent: int) -> float:
        if percent <= 0:
            return -36.0
        return max(-36.0, min(0.0, 20 * math.log10(percent / 100)))

    @staticmethod
    def _db_to_percent(db_value: float) -> int:
        return max(0, min(100, round((10 ** (db_value / 20)) * 100)))

    def _show_error(self, title: str, message: str) -> None:
        QMessageBox.critical(self, title, message)

    def _shared_engine_close_action(self) -> str:
        if not self.engine_host_client.health(timeout=0.25):
            return "none"
        try:
            host_status = self.engine_host_client.request_json("GET", "/health", timeout=2)
            if host_status.get("storyboard_active_jobs", 0):
                return "keep"
        except Exception:
            pass
        loaded_names: list[str] = []
        try:
            memory = self.engine_host_client.engine_memory()
            loaded_names = [
                self._tts_engine_label(engine_id)
                for engine_id, status in memory.items()
                if isinstance(status, dict) and bool(status.get("loaded", False))
            ]
        except Exception:
            loaded_names = []
        loaded_text = (
            self.tr(
                "close_shared_engine_loaded",
                "Loaded model(s): {models}.",
                models=", ".join(loaded_names),
            )
            if loaded_names
            else self.tr(
                "close_shared_engine_no_models",
                "No TTS model is currently reported as loaded.",
            )
        )
        dialog = QMessageBox(self)
        dialog.setIcon(QMessageBox.Icon.Question)
        dialog.setWindowTitle(
            self.tr("close_shared_engine_title", "Shared engine server is running")
        )
        dialog.setText(
            self.tr(
                "close_shared_engine_message",
                "{loaded}\n\nClose the shared server and release its memory, or keep it running for MCP clients?",
                loaded=loaded_text,
            )
        )
        shutdown_button = dialog.addButton(
            self.tr(
                "close_shared_engine_shutdown",
                "Close server and free memory",
            ),
            QMessageBox.ButtonRole.AcceptRole,
        )
        keep_button = dialog.addButton(
            self.tr(
                "close_shared_engine_keep",
                "Keep running for MCP",
            ),
            QMessageBox.ButtonRole.ActionRole,
        )
        cancel_button = dialog.addButton(QMessageBox.StandardButton.Cancel)
        dialog.setDefaultButton(shutdown_button)
        dialog.exec()
        clicked = dialog.clickedButton()
        if clicked is shutdown_button:
            return "shutdown"
        if clicked is keep_button:
            return "keep"
        if clicked is cancel_button:
            return "cancel"
        return "cancel"

    def closeEvent(self, event: QCloseEvent) -> None:
        breeze_dialog = getattr(self, "breeze_design_dialog", None)
        if breeze_dialog is not None and breeze_dialog.busy:
            breeze_dialog.raise_()
            event.ignore()
            return
        analysis_dialog = getattr(self, "video_storyboard_analysis_dialog", None)
        if analysis_dialog is not None and analysis_dialog._reference_worker is not None:
            analysis_dialog.show_and_raise()
            event.ignore()
            return
        if self.asset_storage_thread is not None:
            QMessageBox.warning(
                self,
                self.tr("move_ai_assets_title", "Move AI assets"),
                self.tr(
                    "storage_move_close_message",
                    "AI assets are being moved. Cancel the move and wait for it to stop before closing LocalText2Voice.",
                ),
            )
            event.ignore()
            return
        if (
            hasattr(self, "video_storyboard_settings")
            and self.video_storyboard_settings.detection_active()
        ):
            QMessageBox.warning(
                self,
                self.tr(
                    "engine_install_running_title",
                    "Engine installation in progress",
                ),
                self.tr(
                    "storyboard_engine_operation_close",
                    "Video Storyboard is checking or installing engines. Cancel the installation and wait for it to stop before closing LocalText2Voice.",
                ),
            )
            event.ignore()
            return
        if self.video_storyboard_planner_thread is not None:
            QMessageBox.warning(
                self,
                self.tr(
                    "video_storyboard_analysis_running_title",
                    "Storyboard analysis in progress",
                ),
                self.tr(
                    "video_storyboard_analysis_running_close_message",
                    "Ollama is analyzing the audiobook. Wait for the current "
                    "planning block to finish before closing LocalText2Voice.",
                ),
            )
            event.ignore()
            return
        if self.video_storyboard_frame_thread is not None:
            QMessageBox.warning(
                self,
                self.tr(
                    "video_storyboard_generation_running_title",
                    "Frame generation in progress",
                ),
                self.tr(
                    "video_storyboard_generation_running_close_message",
                    "{provider} is generating storyboard frames. Wait for the "
                    "current frame to finish before closing LocalText2Voice.",
                    provider=active_provider_label(self),
                ),
            )
            event.ignore()
            return
        if getattr(self, "video_storyboard_image_edit_thread", None) is not None:
            QMessageBox.warning(
                self,
                self.tr(
                    "video_storyboard_image_edit_running_title",
                    "Image editing in progress",
                ),
                self.tr(
                    "video_storyboard_image_edit_running_close_message",
                    "The image editor is generating a storyboard candidate. Wait for it to finish or cancel it before closing LocalText2Voice.",
                ),
            )
            event.ignore()
            return
        if self.video_storyboard_video_thread is not None:
            QMessageBox.warning(
                self,
                self.tr(
                    "video_storyboard_video_generation_running_title",
                    "Scene video generation in progress",
                ),
                self.tr(
                    "video_storyboard_video_generation_running_close_message",
                    "{provider} is generating a storyboard scene video. Wait for the candidate to finish before closing LocalText2Voice.",
                    provider=active_provider_label(self, "video"),
                ),
            )
            event.ignore()
            return
        if self.video_storyboard_render_thread is not None:
            QMessageBox.warning(
                self,
                self.tr(
                    "video_storyboard_render_running_title",
                    "Video rendering in progress",
                ),
                self.tr(
                    "video_storyboard_render_running_close_message",
                    "FFmpeg is rendering the storyboard video. Wait for the "
                    "MP4 file to finish before closing LocalText2Voice.",
                ),
            )
            event.ignore()
            return
        if self._tts_engine_install_in_progress():
            QMessageBox.warning(
                self,
                self.tr(
                    "engine_install_running_title",
                    "Engine installation in progress",
                ),
                self.tr(
                    "engine_install_running_close_message",
                    "Do not close LocalText2Voice while a TTS engine is being "
                    "installed. Cancel the installation from its progress window "
                    "and wait for it to stop safely.",
                ),
            )
            event.ignore()
            return
        if not self._confirm_project_switch():
            event.ignore()
            return
        if self.worker is not None:
            choice = QMessageBox.question(
                self,
                self.tr("generation_running", "Generation is running"),
                self.tr(
                    "close_running_message",
                    "Cancel the current generation and close the application?",
                ),
            )
            if choice != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.worker.request_cancel()
            if self.worker_thread is not None:
                self.worker_thread.quit()
                if not self.worker_thread.wait(5000):
                    QMessageBox.warning(
                        self,
                        self.tr("still_stopping", "Still stopping"),
                        self.tr(
                            "still_stopping_message",
                            "The audio process is still stopping. Please wait a moment "
                            "and close the application again.",
                        ),
                    )
                    event.ignore()
                    return
        if self.bulk_audiobook_worker is not None:
            choice = QMessageBox.question(
                self,
                self.tr("bulk_running", "Bulk Audiobooks is running"),
                self.tr(
                    "bulk_close_running_message",
                    "Stop the current book and preserve the task so it can be "
                    "resumed next time?",
                ),
            )
            if choice != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.bulk_audiobook_worker.request_stop()
            deadline = time.monotonic() + 10.0
            while (
                self.bulk_audiobook_thread is not None
                and self.bulk_audiobook_thread.isRunning()
                and time.monotonic() < deadline
            ):
                QApplication.processEvents()
                self.bulk_audiobook_thread.wait(100)
            if (
                self.bulk_audiobook_thread is not None
                and self.bulk_audiobook_thread.isRunning()
            ):
                QMessageBox.warning(
                    self,
                    self.tr("still_stopping", "Still stopping"),
                    self.tr(
                        "bulk_still_stopping_message",
                        "The current bulk generation is still stopping. Please "
                        "wait a moment and close the application again.",
                    ),
                )
                event.ignore()
                return
        if self.update_download_worker is not None:
            self.update_download_worker.request_cancel()
        for update_thread in (
            self.update_check_thread,
            self.update_download_thread,
        ):
            if update_thread is not None:
                update_thread.quit()
                update_thread.wait(3000)
        shared_engine_action = self._shared_engine_close_action()
        if shared_engine_action == "cancel":
            event.ignore()
            return
        if self.preload_worker is not None:
            self.preload_worker.request_cancel()
            if self.preload_thread is not None:
                self.preload_thread.quit()
                self.preload_thread.wait(3000)
        if self.verification_worker is not None:
            self.verification_worker.request_cancel()
            if self.verification_thread is not None:
                self.verification_thread.quit()
                self.verification_thread.wait(3000)
        if self.segment_regeneration_worker is not None:
            self.segment_regeneration_worker.request_cancel()
            if self.segment_regeneration_thread is not None:
                self.segment_regeneration_thread.quit()
                self.segment_regeneration_thread.wait(3000)
        if self.audio_tail_cut_worker is not None:
            self.audio_tail_cut_worker.request_cancel()
            if self.audio_tail_cut_thread is not None:
                self.audio_tail_cut_thread.quit()
                self.audio_tail_cut_thread.wait(3000)
        if self.audiobook_rebuild_worker is not None:
            self.audiobook_rebuild_worker.request_cancel()
            if self.audiobook_rebuild_thread is not None:
                self.audiobook_rebuild_thread.quit()
                self.audiobook_rebuild_thread.wait(3000)
        if self.whisper_worker is not None:
            self.whisper_worker.request_cancel()
            if self.whisper_thread is not None:
                self.whisper_thread.quit()
                self.whisper_thread.wait(3000)
        if self.whisper_preload_thread is not None:
            if self.whisper_preload_worker is not None:
                self.whisper_preload_worker.verifier.cancel_current()
            self._unload_faster_whisper()
            self.whisper_preload_thread.quit()
            self.whisper_preload_thread.wait(3000)
        else:
            self._unload_faster_whisper()
        self._unload_preloaded_tts_engine(log_message=False)
        if shared_engine_action in {"shutdown", "none"}:
            self.local_server_controller.stop()
        self._save_settings()
        self.qwen_temporary_preview.release()
        event.accept()
