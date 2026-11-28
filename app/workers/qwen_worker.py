from __future__ import annotations

import tempfile
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from app.tts.base import TTSEngineError
from app.tts.python_runtime_manager import PythonRuntimeCancelled, PythonRuntimeError
from app.tts.qwen_manager import QwenCancelled, QwenError, QwenManager
from app.utils.gpu_detection import (
    detect_gpus,
    format_gpu_detection,
    format_runtime_cuda_info,
)


class QwenInstallWorker(QObject):
    progress = Signal(int, int, str)
    finished = Signal(str)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        manager: QwenManager,
        operation: str,
        model: str,
        device: str,
    ) -> None:
        super().__init__()
        self.manager = manager
        self.operation = operation
        self.model = model
        self.device = device

    @Slot()
    def run(self) -> None:
        try:
            if self.operation == "install":
                destination = self.manager.install(
                    self.model,
                    self.device,
                    self.progress.emit,
                )
                self.finished.emit(str(destination))
            elif self.operation == "remove":
                self.manager.uninstall()
                self.manager.uninstall_runtime()
                self.finished.emit(str(self.manager.install_dir))
            else:
                raise QwenError("Unknown Qwen3 TTS operation.")
        except (QwenCancelled, PythonRuntimeCancelled):
            self.cancelled.emit()
        except (QwenError, PythonRuntimeError, TTSEngineError) as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            traceback.print_exc()
            self.failed.emit(f"Unexpected Qwen3 TTS error: {exc}")

    def request_cancel(self) -> None:
        self.manager.cancel()


class QwenPreviewWorker(QObject):
    finished = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        manager: QwenManager,
        voice_config: dict[str, object],
        preview_text: str,
    ) -> None:
        super().__init__()
        self.manager = manager
        self.voice_config = voice_config
        self.preview_text = preview_text

    @Slot()
    def run(self) -> None:
        output_path: Path | None = None
        succeeded = False
        try:
            # Close the reserved file before the engine/Qt opens it on Windows.
            with tempfile.NamedTemporaryFile(prefix="localtext2voice_qwen_preview_", suffix=".wav", delete=False) as temporary:
                output_path = Path(temporary.name)
            self.manager.synthesize(
                self.preview_text,
                output_path,
                self.voice_config,
            )
            succeeded = True
            self.finished.emit(str(output_path))
        except (QwenError, TTSEngineError) as exc:
            self.failed.emit(str(exc))
        except Exception as exc:
            traceback.print_exc()
            self.failed.emit(f"Unexpected Qwen3 TTS preview error: {exc}")
        finally:
            if not succeeded and output_path is not None:
                try:
                    output_path.unlink(missing_ok=True)
                except OSError:
                    pass


class QwenHardwareWorker(QObject):
    finished = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        manager: QwenManager,
        include_runtime: bool,
    ) -> None:
        super().__init__()
        self.manager = manager
        self.include_runtime = include_runtime

    @Slot()
    def run(self) -> None:
        try:
            system_text = format_gpu_detection(detect_gpus())
            runtime_text = ""
            if self.include_runtime:
                runtime_text = format_runtime_cuda_info(
                    self.manager.cuda_info(),
                    engine_name="Qwen3 TTS",
                )
            if runtime_text:
                self.finished.emit(f"{system_text}\n{runtime_text}")
            else:
                self.finished.emit(system_text)
        except Exception as exc:
            traceback.print_exc()
            self.failed.emit(f"GPU detection failed: {exc}")
