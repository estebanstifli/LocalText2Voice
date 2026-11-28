from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from app.tts.qwen_downloads import QWEN_DOWNLOAD_DEFAULTS


class QwenDownloadSettingsDialog(QDialog):
    def __init__(self, settings: dict, cache_dir: Path, tr, parent=None) -> None:
        super().__init__(parent)
        values = {**QWEN_DOWNLOAD_DEFAULTS, **settings}
        self.setWindowTitle(tr("qwen_download_settings", "Qwen Download settings"))
        self.resize(650, 440)
        layout = QVBoxLayout(self)
        help_label = QLabel(
            tr(
                "qwen_download_help",
                "Empty fields inherit environment variables or use the default source. Offline mode requires Python, all dependency wheels and a complete model cache. A mirror may still redirect to a blocked CDN.",
            )
        )
        help_label.setWordWrap(True)
        layout.addWidget(help_label)
        form = QFormLayout()
        self.fields = {}
        for key, label, default, placeholder in (
            (
                "pip_index_url",
                "qwen_pip_index",
                "Python package index",
                "https://pypi.org/simple",
            ),
            ("torch_index_url", "qwen_torch_index", "PyTorch index (optional)", ""),
            (
                "hf_endpoint",
                "qwen_hf_endpoint",
                "Hugging Face endpoint",
                "https://huggingface.co",
            ),
            ("pip_find_links", "qwen_wheel_directory", "Offline wheel directory", ""),
        ):
            edit = QLineEdit(str(values.get(key) or ""))
            edit.setPlaceholderText(placeholder)
            self.fields[key] = edit
            if key == "pip_find_links":
                row = QHBoxLayout()
                row.addWidget(edit)
                browse = QPushButton(tr("browse", "Browse"))
                browse.clicked.connect(self._browse_wheels)
                row.addWidget(browse)
                form.addRow(tr(label, default), row)
            else:
                form.addRow(tr(label, default), edit)
        self.offline = QCheckBox(
            tr("qwen_offline", "Offline installation (no downloads)")
        )
        self.offline.setChecked(bool(values.get("offline")))
        form.addRow(self.offline)
        self.xet = QComboBox()
        for value, key, label in (
            ("auto", "qwen_xet_auto", "Automatic (disable for mirrors)"),
            ("enabled", "qwen_xet_disable", "Disable Xet"),
            ("disabled", "qwen_xet_allow", "Allow Xet"),
        ):
            self.xet.addItem(tr(key, label), value)
        self.xet.setCurrentIndex(
            max(0, self.xet.findData(values.get("disable_xet", "auto")))
        )
        form.addRow("Xet", self.xet)
        self.timeout = QSpinBox()
        self.timeout.setRange(15, 3600)
        self.timeout.setValue(int(values.get("stall_timeout_seconds", 60)))
        form.addRow(
            tr("qwen_stall_timeout", "Download stall timeout (seconds)"), self.timeout
        )
        layout.addLayout(form)
        cache_label = QLabel(
            tr(
                "qwen_cache_directory",
                "Offline model cache: {path}",
                path=str(cache_dir / "hub"),
            )
        )
        cache_label.setWordWrap(True)
        layout.addWidget(cache_label)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Save).setText(tr("file_save", "Save"))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("cancel", "Cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _browse_wheels(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, self.windowTitle(), self.fields["pip_find_links"].text()
        )
        if path:
            self.fields["pip_find_links"].setText(path)

    def values(self) -> dict:
        return {
            **{key: field.text().strip() for key, field in self.fields.items()},
            "offline": self.offline.isChecked(),
            "disable_xet": self.xet.currentData(),
            "stall_timeout_seconds": self.timeout.value(),
        }
