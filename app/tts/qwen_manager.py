from __future__ import annotations

import json
import os
import subprocess
import textwrap
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from app.utils.gpu_detection import (
    GPUDetectionResult,
    detect_gpus,
    format_gpu_detection,
    gpu_detection_for_selected_device,
    gpu_runtime_environment,
)
from app.utils.paths import engine_dependencies_root, models_root
from app.utils.huggingface_auth import huggingface_runtime_environment

from .install_logging import (
    ProcessOutputCallback,
    communicate_with_live_output,
    progress_output_callback,
    report_process_command,
)
from .qwen_downloads import (
    DownloadMonitor, DownloadStalled, download_environment, download_settings,
    enabled, pip_source_args,
)
from .model_cache import (
    format_file_size,
    huggingface_cached_files,
    huggingface_model_is_cached,
)
from .python_runtime_manager import (
    PythonRuntimeCancelled,
    PythonRuntimeError,
    PythonRuntimeManager,
)
from .runtime_profiles import TorchRuntimeProfile, select_torch_runtime_profile


class QwenError(RuntimeError):
    pass


class QwenCancelled(QwenError):
    pass


class QwenDownloadError(QwenError):
    pass


QwenProgress = Callable[[int, int, str], None]


@dataclass(frozen=True)
class QwenModel:
    model_id: str
    display_name: str
    repo_id: str
    kind: str
    requires_gpu: bool = True


@dataclass(frozen=True)
class QwenVoice:
    voice_id: str
    display_name: str


@dataclass(frozen=True)
class QwenLanguage:
    language_id: str
    display_name: str


QWEN_CPU_PROFILE = TorchRuntimeProfile(
    profile_id="cpu-torch260",
    display_name="CPU / PyTorch 2.6",
    backend="cpu",
    torch_version="2.6.0",
    torch_index_url="https://download.pytorch.org/whl/cpu",
)
QWEN_CUDA_LEGACY_PROFILE = TorchRuntimeProfile(
    profile_id="cuda126-torch260",
    display_name="CUDA 12.6 / PyTorch 2.6",
    backend="cuda",
    torch_version="2.6.0",
    torch_index_url="https://download.pytorch.org/whl/cu126",
    cuda_build="12.6",
    priority=10,
    maximum_compute_capability=(9, 99),
)
QWEN_CUDA_BLACKWELL_PROFILE = TorchRuntimeProfile(
    profile_id="cuda130-torch2110-blackwell",
    display_name="CUDA 13.0 / PyTorch 2.11 (Blackwell)",
    backend="cuda",
    torch_version="2.11.0",
    torch_index_url="https://download.pytorch.org/whl/cu130",
    cuda_build="13.0",
    priority=100,
    minimum_compute_capability=(10, 0),
    maximum_compute_capability=(12, 99),
    gpu_name_markers=("RTX 50", "Blackwell"),
)
QWEN_RUNTIME_PROFILES = (
    QWEN_CPU_PROFILE,
    QWEN_CUDA_LEGACY_PROFILE,
    QWEN_CUDA_BLACKWELL_PROFILE,
)


QWEN_PYTHON_CLI = r'''
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import threading
import warnings
from importlib.metadata import PackageNotFoundError, version as package_version
from pathlib import Path


EMIT_LOCK = threading.Lock()


def emit(message: dict) -> None:
    with EMIT_LOCK:
        print(json.dumps(message, ensure_ascii=False), flush=True)


def emit_timing(label: str, started_at: float, request_id: str | None = None) -> None:
    payload = {"type": "timing", "label": label, "elapsed": time.perf_counter() - started_at}
    if request_id is not None:
        payload["id"] = request_id
    emit(payload)


def emit_info(message: str) -> None:
    emit({"type": "info", "message": message})


def emit_fatal(message: str) -> None:
    emit({"type": "fatal", "message": message})


def runtime_package_version(distribution: str, module) -> str:
    try:
        return package_version(distribution)
    except PackageNotFoundError:
        return str(getattr(module, "__version__", "unknown"))


def configure_environment(cache_dir: str, deps_dir: str) -> None:
    deps_path = Path(deps_dir)
    if str(deps_path) not in sys.path:
        sys.path.insert(0, str(deps_path))
    add_dll_search_paths(deps_path)
    cache_path = Path(cache_dir)
    cache_path.mkdir(parents=True, exist_ok=True)
    os.environ["HF_HOME"] = str(cache_path)
    os.environ["HUGGINGFACE_HUB_CACHE"] = str(cache_path / "hub")
    os.environ["HF_HUB_CACHE"] = str(cache_path / "hub")
    os.environ["TRANSFORMERS_CACHE"] = str(cache_path / "hub")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    warnings.filterwarnings("ignore", category=FutureWarning)


def add_dll_search_paths(deps_path: Path) -> None:
    candidates = [
        deps_path,
        deps_path / "torch" / "lib",
        deps_path / "torchaudio" / "lib",
    ]
    for nvidia_dir in (deps_path / "nvidia").glob("*"):
        candidates.append(nvidia_dir / "bin")
        candidates.append(nvidia_dir / "lib")

    path_parts = []
    for candidate in candidates:
        if not candidate.exists():
            continue
        path_parts.append(str(candidate))
        if hasattr(os, "add_dll_directory"):
            try:
                os.add_dll_directory(str(candidate))
            except OSError:
                pass
    if path_parts:
        os.environ["PATH"] = os.pathsep.join(
            [*path_parts, os.environ.get("PATH", "")]
        )


def cuda_info() -> dict[str, object]:
    try:
        import torch
    except Exception as exc:
        return {
            "torch_available": False,
            "cuda_available": False,
            "device_count": 0,
            "error": str(exc),
        }
    devices = []
    for index in range(torch.cuda.device_count()):
        try:
            props = torch.cuda.get_device_properties(index)
            devices.append(
                {
                    "index": index,
                    "name": torch.cuda.get_device_name(index),
                    "total_memory_gb": props.total_memory / (1024**3),
                    "capability": f"{props.major}.{props.minor}",
                }
            )
        except Exception as exc:
            devices.append({"index": index, "error": str(exc)})
    return {
        "torch_available": True,
        "torch_version": getattr(torch, "__version__", ""),
        "torch_cuda_version": getattr(torch.version, "cuda", None),
        "cuda_available": bool(torch.cuda.is_available()),
        "device_count": int(torch.cuda.device_count()),
        "devices": devices,
        "error": "",
    }


def resolve_device(torch, requested: str) -> str:
    if requested == "auto":
        return "cuda" if torch.cuda.is_available() else "cpu"
    if requested == "cuda" and not torch.cuda.is_available():
        emit_info("CUDA requested but PyTorch cannot see a CUDA GPU; using CPU.")
        return "cpu"
    return requested


def resolve_dtype(torch, selected_device: str, requested: str):
    value = (requested or "auto").lower()
    if value in {"bf16", "bfloat16"}:
        return torch.bfloat16, "bfloat16"
    if value in {"fp16", "float16", "half"}:
        return torch.float16, "float16"
    if value in {"fp32", "float32"}:
        return torch.float32, "float32"
    if selected_device == "cuda":
        if getattr(torch.cuda, "is_bf16_supported", lambda: False)():
            return torch.bfloat16, "bfloat16"
        return torch.float16, "float16"
    return torch.float32, "float32"


def configure_torch_runtime(torch, selected_device: str) -> None:
    if selected_device != "cuda":
        return
    try:
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
        torch.backends.cudnn.benchmark = True
        if hasattr(torch, "set_float32_matmul_precision"):
            torch.set_float32_matmul_precision("high")
        emit_info("CUDA optimizations enabled: TF32 matmul and cuDNN benchmark.")
    except Exception as exc:
        emit_info(f"Could not enable CUDA optimizations: {exc}")


def resolve_model_source(model_repo: str, cache_dir: str, allow_download: bool) -> str:
    """Materialize the complete Hub snapshot, including nested tokenizer assets."""
    from huggingface_hub import snapshot_download

    download_started = time.perf_counter()
    offline = any(os.environ.get(key, "").upper() in {"1", "TRUE", "YES", "ON"}
                  for key in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"))
    allow_download = allow_download and not offline
    restore_progress = configure_download_progress() if allow_download else lambda: None
    emit({"type": "download_start", "byte_events": allow_download})
    try:
        snapshot_path = snapshot_download(
            repo_id=model_repo,
            cache_dir=str(Path(cache_dir) / "hub"),
            local_files_only=not allow_download,
        )
    except Exception as exc:
        if not allow_download:
            raise RuntimeError(
                f"Qwen offline cache could not be opened at {Path(cache_dir) / 'hub'} "
                f"for {model_repo}. Copy the complete Hub cache (blobs, refs and snapshots) "
                "including speech_tokenizer files, then retry."
            ) from exc
        raise
    finally:
        restore_progress()
        emit({"type": "download_end"})
    emit_timing("model snapshot", download_started)
    return str(Path(snapshot_path).resolve())


def configure_download_progress():
    """Forward HTTP and Xet byte callbacks from Hub 0.36.x, even without a TTY."""
    from huggingface_hub import constants, file_download
    from contextlib import contextmanager

    original_context = file_download._get_progress_bar_context
    original_chunk_size = constants.DOWNLOAD_CHUNK_SIZE
    # Hub's default 10 MB chunks can hide minutes of valid traffic on slow links.
    constants.DOWNLOAD_CHUNK_SIZE = 64 * 1024

    class ByteProgress:
        def __init__(self, progress):
            self.progress = progress
            self.pending = 0
            self.last_emit = time.monotonic()

        def __getattr__(self, name):
            return getattr(self.progress, name)

        def update(self, amount=1):
            result = self.progress.update(amount)
            self.pending += max(0, amount)
            if time.monotonic() - self.last_emit >= 0.5:
                self.flush()
            return result

        def flush(self):
            if self.pending:
                emit({"type": "download_progress", "bytes": self.pending})
                self.pending = 0
                self.last_emit = time.monotonic()

    @contextmanager
    def progress_context(**kwargs):
        with original_context(**kwargs) as progress:
            if isinstance(progress, ByteProgress):
                yield progress
                return
            wrapper = ByteProgress(progress)
            try:
                yield wrapper
            finally:
                wrapper.flush()

    file_download._get_progress_bar_context = progress_context

    def restore():
        file_download._get_progress_bar_context = original_context
        constants.DOWNLOAD_CHUNK_SIZE = original_chunk_size
    return restore


def configure_model_network_access(allow_download: bool) -> None:
    """Keep synthesis workers strictly local once a model is installed."""
    offline_variables = ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")
    if allow_download:
        return
    for variable in offline_variables:
        os.environ[variable] = "1"


def register_qwen3_tts_architecture() -> None:
    """Register Qwen's custom Transformers architecture before any config lookup.

    ``qwen-tts`` normally performs this registration inside
    ``Qwen3TTSModel.from_pretrained``.  Some loader/runtime combinations inspect
    ``config.json`` earlier, however, which produces the misleading
    ``Unrecognized model: qwen3_tts`` error.  Registration is idempotent in
    Transformers, so doing it here is safe with both the official and faster
    loaders.
    """
    from transformers import AutoConfig, AutoModel, AutoProcessor
    from qwen_tts.core.models import (
        Qwen3TTSConfig,
        Qwen3TTSForConditionalGeneration,
        Qwen3TTSProcessor,
    )

    AutoConfig.register("qwen3_tts", Qwen3TTSConfig)
    AutoModel.register(Qwen3TTSConfig, Qwen3TTSForConditionalGeneration)
    AutoProcessor.register(Qwen3TTSConfig, Qwen3TTSProcessor)


def is_unrecognized_qwen3_tts_error(exc: BaseException) -> bool:
    message = str(exc).lower()
    return "qwen3_tts" in message and (
        "unrecognized model" in message
        or "does not recognize this architecture" in message
        or "model type" in message
    )


def load_official_model(model_repo: str, device: str, dtype, resolved_dtype: str):
    from qwen_tts import Qwen3TTSModel

    kwargs = {
        "device_map": device,
        "dtype": dtype,
        "attn_implementation": "sdpa",
    }
    emit_info(
        "Qwen load options: "
        f"backend=official-qwen-tts, device={device}, "
        f"dtype={resolved_dtype}, attention=sdpa"
    )
    load_started = time.perf_counter()
    try:
        model = Qwen3TTSModel.from_pretrained(model_repo, **kwargs)
    except TypeError as exc:
        if "attn_implementation" not in str(exc):
            raise
        emit_info("Qwen loader does not accept attn_implementation; retrying default attention.")
        kwargs.pop("attn_implementation", None)
        model = Qwen3TTSModel.from_pretrained(model_repo, **kwargs)
    emit_timing("model load", load_started)
    return model


def load_model(model_repo: str, selected_device: str, dtype_name: str):
    import torch

    dtype, resolved_dtype = resolve_dtype(torch, selected_device, dtype_name)
    configure_torch_runtime(torch, selected_device)
    register_qwen3_tts_architecture()
    if selected_device == "cuda":
        from faster_qwen3_tts import FasterQwen3TTS

        emit_info(
            "Qwen load options: "
            f"backend=faster-qwen3-tts, device=cuda, "
            f"dtype={resolved_dtype}, attention=sdpa"
        )
        load_started = time.perf_counter()
        try:
            model = FasterQwen3TTS.from_pretrained(
                model_repo,
                device="cuda",
                dtype=dtype,
                attn_implementation="sdpa",
                max_seq_len=2048,
            )
            emit_timing("model load", load_started)
            return model, resolved_dtype, "faster-qwen3-tts/cuda"
        except Exception as exc:
            if not is_unrecognized_qwen3_tts_error(exc):
                raise
            emit_info(
                "faster-qwen3-tts could not recognize qwen3_tts; "
                "retrying with the official qwen-tts loader."
            )
            model = load_official_model(model_repo, "cuda", dtype, resolved_dtype)
            return model, resolved_dtype, "official-qwen-tts/cuda-fallback"

    model = load_official_model(model_repo, "cpu", dtype, resolved_dtype)
    return model, resolved_dtype, "official-qwen-tts/cpu"


def supported_values(model) -> tuple[list[str], list[str]]:
    languages: list[str] = []
    speakers: list[str] = []
    candidates = [
        model,
        getattr(model, "model", None),
        getattr(getattr(model, "model", None), "model", None),
    ]
    try:
        for candidate in candidates:
            getter = getattr(candidate, "get_supported_languages", None)
            if callable(getter):
                languages = [str(item) for item in (getter() or [])]
                if languages:
                    break
    except Exception as exc:
        emit_info(f"Could not read Qwen languages: {exc}")
    try:
        for candidate in candidates:
            getter = getattr(candidate, "get_supported_speakers", None)
            if callable(getter):
                speakers = [str(item) for item in (getter() or [])]
                if speakers:
                    break
    except Exception as exc:
        emit_info(f"Could not read Qwen speakers: {exc}")
    return languages, speakers


def main() -> int:
    total_started = time.perf_counter()
    parser = argparse.ArgumentParser(description="LocalText2Voice Qwen TTS worker")
    parser.add_argument("--model-repo", default="Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice")
    parser.add_argument("--device", choices=("auto", "cuda", "cpu"), default="auto")
    parser.add_argument("--dtype", choices=("auto", "bfloat16", "bf16", "float16", "fp16", "float32", "fp32"), default="auto")
    parser.add_argument("--cache-dir", required=True)
    parser.add_argument("--deps-dir", required=True)
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--warmup", action="store_true")
    parser.add_argument("--cuda-info", action="store_true")
    args = parser.parse_args()

    configure_environment(args.cache_dir, args.deps_dir)
    configure_model_network_access(allow_download=bool(args.warmup))

    try:
        import_started = time.perf_counter()
        import torch
        import soundfile as sf
        import transformers
        import qwen_tts
        import faster_qwen3_tts
        emit_timing("dependency import", import_started)
        emit_info(
            "Qwen runtime packages: "
            f"transformers={getattr(transformers, '__version__', 'unknown')}, "
            f"qwen-tts={runtime_package_version('qwen-tts', qwen_tts)}, "
            f"faster-qwen3-tts={runtime_package_version('faster-qwen3-tts', faster_qwen3_tts)}"
        )
        emit_info(
            "Qwen runtime paths: "
            f"transformers={getattr(transformers, '__file__', 'unknown')}, "
            f"qwen-tts={getattr(qwen_tts, '__file__', 'unknown')}, "
            f"faster-qwen3-tts={getattr(faster_qwen3_tts, '__file__', 'unknown')}"
        )
    except Exception as exc:
        if args.cuda_info:
            print(json.dumps(cuda_info(), ensure_ascii=False), flush=True)
            return 0
        emit_fatal(f"Qwen dependencies are missing: {exc}")
        return 3

    if args.cuda_info:
        print(json.dumps(cuda_info(), ensure_ascii=False), flush=True)
        return 0

    selected_device = resolve_device(torch, args.device)
    emit_info(
        "PyTorch: "
        f"{getattr(torch, '__version__', 'unknown')}, "
        f"CUDA build: {getattr(torch.version, 'cuda', None) or 'CPU'}"
    )
    if selected_device == "cuda":
        try:
            index = torch.cuda.current_device()
            props = torch.cuda.get_device_properties(index)
            emit_info(
                "CUDA device: "
                f"{torch.cuda.get_device_name(index)}, "
                f"{props.total_memory / (1024**3):.1f} GB VRAM"
            )
        except Exception as exc:
            emit_info(f"Could not read CUDA device details: {exc}")
    emit_info(f"Qwen device selected: {selected_device}")

    try:
        model_source = resolve_model_source(
            args.model_repo,
            args.cache_dir,
            allow_download=bool(args.warmup),
        )
        try:
            model, resolved_dtype, backend_used = load_model(model_source, selected_device, args.dtype)
        except Exception as exc:
            if args.device == "auto" and selected_device != "cpu":
                emit_info(f"CUDA model load failed; retrying CPU: {exc}")
                selected_device = "cpu"
                model, resolved_dtype, backend_used = load_model(model_source, selected_device, "float32")
            else:
                raise
    except Exception as exc:
        emit_fatal(f"Qwen model load failed: {exc}")
        return 5

    languages, speakers = supported_values(model)
    if languages:
        emit_info(f"Qwen languages: {', '.join(languages)}")
    if speakers:
        emit_info(f"Qwen speakers: {', '.join(speakers)}")
    emit_timing("worker startup", total_started)
    emit(
        {
            "type": "ready",
            "model": args.model_repo,
            "device": selected_device,
            "dtype": resolved_dtype,
            "backend": backend_used,
            "languages": languages,
            "speakers": speakers,
        }
    )

    if args.warmup and not args.worker:
        return 0

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            emit({"type": "error", "id": "", "message": f"Invalid JSON request: {exc}"})
            continue

        request_id = str(request.get("id", ""))
        request_type = str(request.get("type", "synthesize"))
        if request_type == "shutdown":
            emit({"type": "shutdown"})
            return 0
        if request_type != "synthesize":
            emit({"type": "error", "id": request_id, "message": f"Unknown request type: {request_type}"})
            continue

        request_started = time.perf_counter()
        try:
            text = str(request.get("text", "")).strip()
            if not text:
                raise ValueError("Input text is empty.")
            output_path = Path(str(request["output"]))
            language = str(request.get("language", "Spanish"))
            speaker = str(request.get("speaker", "Serena"))
            instruct = str(request.get("instruct", "")).strip() or None
            generation_mode = str(
                request.get("generation_mode", "custom_voice")
            ).strip()
            generation_kwargs = {}
            for key in ("temperature", "top_k", "top_p", "repetition_penalty", "max_new_tokens"):
                value = request.get(key)
                if value is not None:
                    generation_kwargs[key] = value

            synth_started = time.perf_counter()
            if generation_mode == "voice_clone":
                reference_audio = str(
                    request.get("reference_audio_path", "")
                ).strip()
                reference_text = str(
                    request.get("reference_text", "")
                ).strip()
                if not reference_audio:
                    raise ValueError(
                        "Qwen Base voice cloning requires reference audio."
                    )
                if not Path(reference_audio).is_file():
                    raise ValueError(
                        f"Qwen reference audio was not found: {reference_audio}"
                    )
                if not reference_text:
                    raise ValueError(
                        "Qwen Base ICL cloning requires an accurate reference transcript."
                    )
                clone_kwargs = {
                    "text": text,
                    "language": language,
                    "ref_audio": reference_audio,
                    "ref_text": reference_text,
                    **generation_kwargs,
                }
                if backend_used.startswith("faster-qwen3-tts"):
                    clone_kwargs["xvec_only"] = False
                    if instruct:
                        clone_kwargs["instruct"] = instruct
                else:
                    clone_kwargs["x_vector_only_mode"] = False
                    if instruct:
                        emit_info(
                            "Base-model emotion/style instructions are experimental "
                            "and only available through the accelerated CUDA backend; "
                            "the CPU backend will clone the reference expression."
                        )
                wavs, sample_rate = model.generate_voice_clone(**clone_kwargs)
            elif generation_mode == "custom_voice":
                wavs, sample_rate = model.generate_custom_voice(
                    text=text,
                    language=language,
                    speaker=speaker,
                    instruct=instruct,
                    **generation_kwargs,
                )
            else:
                raise ValueError(
                    f"Unsupported Qwen generation mode: {generation_mode}"
                )
            emit_timing("synthesis", synth_started, request_id)

            write_started = time.perf_counter()
            output_path.parent.mkdir(parents=True, exist_ok=True)
            sf.write(str(output_path), wavs[0], int(sample_rate), subtype="PCM_16")
            emit_timing("write wav", write_started, request_id)
            emit_timing("request total", request_started, request_id)
            emit({"type": "result", "id": request_id, "output": str(output_path)})
        except Exception as exc:
            emit({"type": "error", "id": request_id, "message": f"Qwen synthesis failed: {exc}"})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''.strip() + "\n"


class QwenManager:
    VERSION = "qwen3-tts-v1"
    RUNTIME_VERSION = "qwen3-tts-profiled-deps-v3"
    LEGACY_RUNTIME_VERSIONS = ("qwen3-tts-fast-deps-v1",)
    INSTALL_FILENAME = "qwen-install.json"
    RUNTIME_INSTALL_FILENAME = "qwen-runtime-install.json"
    PROFILE_INSTALL_FILENAME = "profile-install.json"
    CLI_FILENAME = "qwen_worker.py"
    QWEN_PACKAGE = "faster-qwen3-tts==0.3.0"
    UPSTREAM_QWEN_PACKAGE = "qwen-tts==0.1.1"
    RUNTIME_PROFILES = QWEN_RUNTIME_PROFILES
    CPU_RUNTIME_PROFILE = QWEN_CPU_PROFILE
    CUDA_RUNTIME_PROFILES = tuple(
        sorted(
            (
                QWEN_CUDA_LEGACY_PROFILE,
                QWEN_CUDA_BLACKWELL_PROFILE,
            ),
            key=lambda profile: profile.priority,
            reverse=True,
        )
    )
    MODEL_REPO = "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice"
    BASE_1_7B_MODEL_REPO = "Qwen/Qwen3-TTS-12Hz-1.7B-Base"
    MODEL_REQUIRED_FILES = {
        "config.json": 1_000,
        "model.safetensors": 100 * 1024 * 1024,
        "preprocessor_config.json": 100,
        "speech_tokenizer/config.json": 1_000,
        "speech_tokenizer/configuration.json": 50,
        "speech_tokenizer/model.safetensors": 100 * 1024 * 1024,
        "speech_tokenizer/preprocessor_config.json": 100,
    }

    MODELS: tuple[QwenModel, ...] = (
        QwenModel(
            "custom_voice_0_6b",
            "Qwen3 TTS CustomVoice 0.6B (Fast)",
            MODEL_REPO,
            "custom_voice",
            True,
        ),
        QwenModel(
            "base_1_7b",
            "Qwen3 TTS Base 1.7B (Voice cloning)",
            BASE_1_7B_MODEL_REPO,
            "voice_clone",
            True,
        ),
    )
    VOICES: tuple[QwenVoice, ...] = (
        QwenVoice("Serena", "Serena"),
        QwenVoice("Vivian", "Vivian"),
        QwenVoice("Uncle_fu", "Uncle Fu"),
        QwenVoice("Ryan", "Ryan"),
        QwenVoice("Aiden", "Aiden"),
        QwenVoice("Ono_anna", "Ono Anna"),
        QwenVoice("Sohee", "Sohee"),
        QwenVoice("Eric", "Eric"),
        QwenVoice("Dylan", "Dylan"),
    )
    LANGUAGES: tuple[QwenLanguage, ...] = (
        QwenLanguage("Chinese", "Chinese"),
        QwenLanguage("English", "English"),
        QwenLanguage("Japanese", "Japanese"),
        QwenLanguage("Korean", "Korean"),
        QwenLanguage("German", "German"),
        QwenLanguage("French", "French"),
        QwenLanguage("Russian", "Russian"),
        QwenLanguage("Portuguese", "Portuguese"),
        QwenLanguage("Spanish", "Spanish"),
        QwenLanguage("Italian", "Italian"),
    )
    SUPPORT_REQUIREMENTS = (
        "faster-qwen3-tts==0.3.0",
        "qwen-tts==0.1.1",
        "transformers==4.57.3",
        "huggingface-hub==0.36.1",
        "accelerate==1.12.0",
        "librosa",
        "soundfile",
        "onnxruntime",
        "einops",
        "sox",
    )

    def __init__(
        self,
        install_dir: Path | None = None,
        python_runtime: PythonRuntimeManager | None = None,
        dependencies_root: Path | None = None,
        timeout_seconds: int = 60,
        config_path: Path | None = None,
    ) -> None:
        self.install_dir = install_dir or models_root() / "qwen"
        self.cache_dir = self.install_dir / "hf-cache"
        self.python_runtime = python_runtime or PythonRuntimeManager()
        self.dependencies_root = dependencies_root or (
            self.python_runtime.runtime_dir / "engine-deps"
            if python_runtime is not None
            else engine_dependencies_root()
        )
        self.timeout_seconds = timeout_seconds
        self.config_path = config_path
        self._cancel_requested = threading.Event()
        self._process: subprocess.Popen[bytes] | None = None
        self._lock = threading.Lock()

    def is_installed(self, model_id: str | None = None) -> bool:
        return self.has_model_files(model_id) and self.has_runtime()

    def has_model_files(self, model_id: str | None = None) -> bool:
        model_repo = self.model_repo(model_id or self.MODELS[0].model_id)
        return huggingface_model_is_cached(
            self.cache_dir,
            model_repo,
            self.MODEL_REQUIRED_FILES,
        )

    def has_runtime(self) -> bool:
        return self.has_runtime_for_detection(
            gpu_detection_for_selected_device(detect_gpus())
        )

    def has_runtime_for_detection(
        self,
        gpu_detection: GPUDetectionResult,
    ) -> bool:
        manifest = self.runtime_manifest()
        requested_profile = self.select_runtime_profile(gpu_detection)
        active_profile = self.runtime_profile_by_id(
            str(manifest.get("profile_id", ""))
        )
        requested_profile_id = str(
            manifest.get("requested_profile_id", manifest.get("profile_id", ""))
        )
        profile_is_compatible = (
            active_profile is not None
            and requested_profile_id == requested_profile.profile_id
            and (
                active_profile.profile_id == requested_profile.profile_id
                or active_profile.backend == "cpu"
            )
        )
        dependency_dir = (
            self.profile_dependency_dir(active_profile)
            if active_profile is not None
            else self.legacy_dependency_dir
        )
        return (
            self.python_runtime.is_installed()
            and manifest.get("state") == "installed"
            and manifest.get("runtime_version") == self.RUNTIME_VERSION
            and profile_is_compatible
            and self.cli_path.is_file()
            and (dependency_dir / "qwen_tts").is_dir()
            and (dependency_dir / "faster_qwen3_tts").is_dir()
        )

    def runtime_is_current(self) -> bool:
        return self.has_runtime()

    def install_manifest(self) -> dict[str, Any]:
        return self._read_manifest(self.manifest_path)

    def runtime_manifest(self) -> dict[str, Any]:
        return self._read_manifest(self.runtime_manifest_path)

    @classmethod
    def runtime_profile_by_id(
        cls,
        profile_id: str,
    ) -> TorchRuntimeProfile | None:
        return next(
            (
                profile
                for profile in cls.RUNTIME_PROFILES
                if profile.profile_id == profile_id
            ),
            None,
        )

    @classmethod
    def select_runtime_profile(
        cls,
        gpu_detection: GPUDetectionResult,
    ) -> TorchRuntimeProfile:
        return select_torch_runtime_profile(
            gpu_detection,
            cls.CPU_RUNTIME_PROFILE,
            cls.CUDA_RUNTIME_PROFILES,
        )

    def list_models(self) -> list[QwenModel]:
        return list(self.MODELS)

    def list_voices(self) -> list[QwenVoice]:
        return list(self.VOICES)

    def list_languages(self) -> list[QwenLanguage]:
        return list(self.LANGUAGES)

    def model_definition(self, model_id: str) -> QwenModel:
        for model in self.MODELS:
            if model.model_id == model_id:
                return model
        return self.MODELS[0]

    def model_kind(self, model_id: str) -> str:
        return self.model_definition(model_id).kind

    def model_repo(self, model_id: str) -> str:
        return self.model_definition(model_id).repo_id

    def install(
        self,
        model: str = "custom_voice_0_6b",
        device: str = "auto",
        progress_callback: QwenProgress | None = None,
        cancel_token: threading.Event | None = None,
    ) -> Path:
        progress = progress_callback or (lambda current, total, message: None)
        self._cancel_requested.clear()
        self.install_dir.mkdir(parents=True, exist_ok=True)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        model_repo = self.model_repo(model)
        try:
            self._install_runtime_dependencies(progress, cancel_token)
            self._write_cli()
            self._write_manifest("installing", model, device)
            self._remove_path(self.cache_dir / "transformers")
            progress(80, 100, "Downloading and preparing Qwen model cache...")
            warmup_device = device
            try:
                self._run_runtime(
                    ["--warmup", "--model-repo", model_repo, "--device", device],
                    cancel_token,
                    output_callback=progress_output_callback(
                        progress, 80, "Qwen model"
                    ),
                )
            except QwenDownloadError:
                raise
            except QwenError as exc:
                if device == "cpu":
                    raise
                progress(
                    88,
                    100,
                    "Qwen CUDA warmup failed; retrying with CPU: "
                    f"{exc}",
                )
                warmup_device = "auto"
                self._run_runtime(
                    ["--warmup", "--model-repo", model_repo, "--device", "cpu"],
                    cancel_token,
                    output_callback=progress_output_callback(
                        progress, 88, "Qwen model"
                    ),
                )
            if warmup_device != device:
                device = warmup_device
            for filename, size in huggingface_cached_files(self.cache_dir, model_repo):
                progress(
                    98,
                    100,
                    f"OK: {filename} ({format_file_size(size)})",
                )
            self._write_manifest("installed", model, device)
            progress(100, 100, "Qwen TTS is ready.")
            return self.install_dir
        except QwenCancelled:
            self._write_manifest("cancelled", model, device)
            raise
        except Exception:
            self._write_manifest("failed", model, device)
            raise

    def uninstall(self) -> None:
        self.cancel()
        self._remove_path(self.install_dir)

    def uninstall_runtime(self) -> None:
        self.cancel()
        self._remove_path(self.runtime_manifest_path)
        self._remove_path(self.qwen_dependencies_root)

    def synthesize(
        self,
        text: str,
        output_path: Path,
        voice_config: dict[str, Any],
    ) -> Path:
        from .qwen_engine import QwenTTSEngine

        engine = QwenTTSEngine(self)
        try:
            return engine.synthesize_to_wav(text, output_path, voice_config)
        finally:
            engine.close()

    def cancel(self) -> None:
        self._cancel_requested.set()
        self.python_runtime.cancel()
        with self._lock:
            process = self._process
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()

    def runtime_command(self) -> list[str]:
        self._write_cli()
        return [str(self.python_runtime.python_exe), str(self.cli_path)]

    def runtime_environment(self) -> dict[str, str]:
        env = huggingface_runtime_environment(gpu_runtime_environment())
        env = download_environment(env, download_settings(self.config_path))
        env["PYTHONUTF8"] = "1"
        env["PYTHONPATH"] = str(self.dependency_dir)
        env["HF_HOME"] = str(self.cache_dir)
        env["HUGGINGFACE_HUB_CACHE"] = str(self.cache_dir / "hub")
        env["HF_HUB_CACHE"] = str(self.cache_dir / "hub")
        env["TRANSFORMERS_CACHE"] = str(self.cache_dir / "hub")
        dll_paths = [
            self.dependency_dir,
            self.dependency_dir / "torch" / "lib",
            self.dependency_dir / "torchaudio" / "lib",
        ]
        for nvidia_dir in (self.dependency_dir / "nvidia").glob("*"):
            dll_paths.append(nvidia_dir / "bin")
            dll_paths.append(nvidia_dir / "lib")
        existing_path = env.get("PATH", "")
        env["PATH"] = os.pathsep.join(
            [str(path) for path in dll_paths if path.exists()]
            + ([existing_path] if existing_path else [])
        )
        return env

    def cuda_info(self) -> dict[str, Any]:
        if not self.has_runtime():
            return {}
        try:
            output = self._run_runtime(["--cuda-info"])
            lines = [line for line in output.splitlines() if line.strip()]
            data = json.loads(lines[-1] if lines else "{}")
        except (QwenError, json.JSONDecodeError):
            return {}
        if not isinstance(data, dict):
            return {}
        manifest = self.runtime_manifest()
        profile = self.runtime_profile_by_id(str(manifest.get("profile_id", "")))
        if profile is not None:
            data["runtime_profile"] = profile.display_name
            data["runtime_profile_id"] = profile.profile_id
        fallback_reason = str(manifest.get("fallback_reason", "")).strip()
        if fallback_reason:
            data["runtime_fallback_reason"] = fallback_reason
        return data

    @property
    def manifest_path(self) -> Path:
        return self.install_dir / self.INSTALL_FILENAME

    @property
    def runtime_manifest_path(self) -> Path:
        return self.dependencies_root / self.RUNTIME_INSTALL_FILENAME

    @property
    def dependency_dir(self) -> Path:
        manifest = self.runtime_manifest()
        profile = self.runtime_profile_by_id(str(manifest.get("profile_id", "")))
        if profile is not None:
            return self.profile_dependency_dir(profile)
        return self.legacy_dependency_dir

    @property
    def qwen_dependencies_root(self) -> Path:
        return self.dependencies_root / "qwen"

    @property
    def legacy_dependency_dir(self) -> Path:
        return self.qwen_dependencies_root / "site-packages"

    def profile_root(self, profile: TorchRuntimeProfile) -> Path:
        return self.qwen_dependencies_root / "profiles" / profile.profile_id

    def profile_dependency_dir(self, profile: TorchRuntimeProfile) -> Path:
        return self.profile_root(profile) / "site-packages"

    @property
    def cli_path(self) -> Path:
        return self.install_dir / self.CLI_FILENAME

    @property
    def runtime_path(self) -> Path:
        return self.python_runtime.python_exe

    def _install_runtime_dependencies(
        self,
        progress: QwenProgress,
        cancel_token: threading.Event | None,
    ) -> None:
        if not self.python_runtime.is_installed():
            if enabled(self.runtime_environment().get("PIP_NO_INDEX")):
                raise PythonRuntimeError(
                    "Offline Qwen installation requires the embedded Python runtime first. "
                    "Use the full application distribution with Python already installed."
                )
            self.python_runtime.install(
                lambda current, total, message: progress(
                    int((current / total) * 25) if total else 0,
                    100,
                    message,
                ),
                cancel_token,
            )
        gpu_detection = gpu_detection_for_selected_device(detect_gpus())
        requested_profile = self.select_runtime_profile(gpu_detection)
        current_manifest = self.runtime_manifest()
        runtime_is_usable = self.has_runtime_for_detection(gpu_detection)
        fallback_is_active = bool(
            str(current_manifest.get("fallback_reason", "")).strip()
        )
        if runtime_is_usable and not fallback_is_active:
            progress(75, 100, "Qwen TTS Python dependencies already installed.")
            return
        if runtime_is_usable and fallback_is_active:
            progress(
                30,
                100,
                "Retrying the requested Qwen CUDA profile; the current CPU "
                "fallback remains available.",
            )

        gpu_summary = format_gpu_detection(gpu_detection)
        progress(30, 100, gpu_summary.splitlines()[0])
        progress(
            34,
            100,
            f"Selected Qwen runtime profile: {requested_profile.display_name}.",
        )
        if self._activate_cached_profile(
            requested_profile,
            requested_profile,
            gpu_summary,
            progress,
            cancel_token,
        ):
            return
        if self._migrate_legacy_runtime(
            requested_profile,
            gpu_summary,
            progress,
            cancel_token,
        ):
            return

        active_profile = requested_profile
        fallback_reason = ""
        try:
            requirements, runtime_info = self._install_profile_environment(
                requested_profile,
                progress,
                cancel_token,
            )
        except PythonRuntimeCancelled:
            raise
        except PythonRuntimeError as exc:
            if requested_profile.backend != "cuda":
                raise
            self._check_cancelled(cancel_token)
            fallback_reason = str(exc)
            active_profile = self.CPU_RUNTIME_PROFILE
            progress(
                42,
                100,
                "Qwen CUDA runtime could not be installed or validated; "
                "falling back to CPU: "
                f"{fallback_reason}",
            )
            if self._activate_cached_profile(
                active_profile,
                requested_profile,
                gpu_summary,
                progress,
                cancel_token,
                fallback_reason,
            ):
                return
            requirements, runtime_info = self._install_profile_environment(
                active_profile,
                progress,
                cancel_token,
            )

        self._write_runtime_manifest(
            "installed",
            requirements,
            active_profile,
            requested_profile,
            gpu_summary,
            runtime_info,
            fallback_reason,
        )

    def _activate_cached_profile(
        self,
        active_profile: TorchRuntimeProfile,
        requested_profile: TorchRuntimeProfile,
        gpu_summary: str,
        progress: QwenProgress,
        cancel_token: threading.Event | None,
        fallback_reason: str = "",
    ) -> bool:
        profile_root = self.profile_root(active_profile)
        dependency_dir = self.profile_dependency_dir(active_profile)
        profile_manifest = self._read_manifest(
            profile_root / self.PROFILE_INSTALL_FILENAME
        )
        if not (
            profile_manifest.get("state") == "installed"
            and profile_manifest.get("runtime_version") == self.RUNTIME_VERSION
            and profile_manifest.get("profile_id") == active_profile.profile_id
            and (dependency_dir / "qwen_tts").is_dir()
            and (dependency_dir / "faster_qwen3_tts").is_dir()
        ):
            return False
        progress(
            36,
            100,
            f"Validating cached Qwen profile: {active_profile.display_name}.",
        )
        try:
            runtime_info = self._validate_runtime(cancel_token, dependency_dir)
            self._validate_profile_runtime(active_profile, runtime_info)
        except PythonRuntimeCancelled:
            raise
        except (PythonRuntimeError, OSError) as exc:
            progress(
                37,
                100,
                f"Cached Qwen profile is not reusable; reinstalling it: {exc}",
            )
            return False
        requirements = profile_manifest.get("requirements")
        normalized_requirements = (
            [str(item) for item in requirements]
            if isinstance(requirements, list)
            else []
        )
        self._write_runtime_manifest(
            "installed",
            normalized_requirements,
            active_profile,
            requested_profile,
            gpu_summary,
            runtime_info,
            fallback_reason,
        )
        progress(
            75,
            100,
            f"Reused cached Qwen profile: {active_profile.display_name}.",
        )
        return True

    def _migrate_legacy_runtime(
        self,
        requested_profile: TorchRuntimeProfile,
        gpu_summary: str,
        progress: QwenProgress,
        cancel_token: threading.Event | None,
    ) -> bool:
        manifest = self.runtime_manifest()
        if not (
            requested_profile.profile_id
            == QWEN_CUDA_LEGACY_PROFILE.profile_id
            and manifest.get("state") == "installed"
            and manifest.get("runtime_version") in self.LEGACY_RUNTIME_VERSIONS
            and manifest.get("backend") == "cuda"
            and (self.legacy_dependency_dir / "qwen_tts").is_dir()
            and (self.legacy_dependency_dir / "faster_qwen3_tts").is_dir()
        ):
            return False

        progress(35, 100, "Validating the existing Qwen CUDA 12.6 runtime...")
        try:
            runtime_info = self._validate_runtime(
                cancel_token,
                self.legacy_dependency_dir,
            )
            self._validate_profile_runtime(requested_profile, runtime_info)
        except PythonRuntimeCancelled:
            raise
        except (PythonRuntimeError, OSError) as exc:
            progress(
                36,
                100,
                f"Existing Qwen runtime needs a clean profile install: {exc}",
            )
            return False

        requirements = manifest.get("requirements")
        normalized_requirements = (
            [str(item) for item in requirements]
            if isinstance(requirements, list)
            else []
        )
        staging_root = (
            self.qwen_dependencies_root
            / ".staging"
            / f"migrate-{requested_profile.profile_id}"
        )
        staging_dependency_dir = staging_root / "site-packages"
        target_root = self.profile_root(requested_profile)
        self._remove_path(staging_root)
        staging_root.mkdir(parents=True, exist_ok=True)
        try:
            self.legacy_dependency_dir.replace(staging_dependency_dir)
            self._write_profile_manifest(
                staging_root,
                requested_profile,
                normalized_requirements,
                runtime_info,
            )
            self._activate_profile_directory(requested_profile, staging_root)
            self._write_runtime_manifest(
                "installed",
                normalized_requirements,
                requested_profile,
                requested_profile,
                gpu_summary,
                runtime_info,
            )
        except Exception:
            moved_dependency_dir = (
                staging_dependency_dir
                if staging_dependency_dir.exists()
                else target_root / "site-packages"
            )
            if (
                moved_dependency_dir.exists()
                and not self.legacy_dependency_dir.exists()
            ):
                self.legacy_dependency_dir.parent.mkdir(
                    parents=True,
                    exist_ok=True,
                )
                moved_dependency_dir.replace(self.legacy_dependency_dir)
            self._remove_path(staging_root)
            if target_root.exists() and not (target_root / "site-packages").exists():
                self._remove_path(target_root)
            raise
        progress(
            75,
            100,
            "Migrated the existing Qwen CUDA 12.6 runtime without downloading it.",
        )
        return True

    def _install_profile_environment(
        self,
        profile: TorchRuntimeProfile,
        progress: QwenProgress,
        cancel_token: threading.Event | None,
    ) -> tuple[list[str], dict[str, Any]]:
        staging_root = (
            self.qwen_dependencies_root / ".staging" / profile.profile_id
        )
        staging_dependency_dir = staging_root / "site-packages"
        self._remove_path(staging_root)
        staging_dependency_dir.mkdir(parents=True, exist_ok=True)
        torch_requirements = [
            f"torch=={profile.torch_version}",
            f"torchaudio=={profile.torch_version}",
        ]
        requirements = [
            f"torch=={profile.torch_version} ({profile.torch_index_url})",
            f"torchaudio=={profile.torch_version} ({profile.torch_index_url})",
            self.QWEN_PACKAGE,
            *self.SUPPORT_REQUIREMENTS[1:],
        ]

        try:
            progress(
                38,
                100,
                f"Installing Qwen {profile.display_name} runtime...",
            )
            self._run_pip(
                [
                    "install",
                    "--upgrade",
                    "--target",
                    str(staging_dependency_dir),
                    "--no-warn-script-location",
                    *pip_source_args(self.runtime_environment(), profile.torch_index_url),
                    *torch_requirements,
                    self.QWEN_PACKAGE,
                    *self.SUPPORT_REQUIREMENTS[1:],
                ],
                cancel_token,
                progress,
                38,
            )

            progress(72, 100, "Validating Qwen TTS runtime profile...")
            runtime_info = self._validate_runtime(
                cancel_token,
                staging_dependency_dir,
            )
            self._validate_profile_runtime(profile, runtime_info)
            self._write_profile_manifest(
                staging_root,
                profile,
                requirements,
                runtime_info,
            )
            self._activate_profile_directory(profile, staging_root)
            return requirements, runtime_info
        except Exception:
            self._remove_path(staging_root)
            raise

    @staticmethod
    def _validate_profile_runtime(
        profile: TorchRuntimeProfile,
        runtime_info: dict[str, Any],
    ) -> None:
        installed_torch = str(runtime_info.get("torch_version", "")).split("+", 1)[0]
        if installed_torch != profile.torch_version:
            raise PythonRuntimeError(
                "Qwen runtime installed an unexpected PyTorch version: "
                f"expected {profile.torch_version}, got "
                f"{runtime_info.get('torch_version') or 'unknown'}."
            )
        if profile.backend != "cuda":
            return
        if not runtime_info.get("cuda_available"):
            raise PythonRuntimeError(
                f"{profile.display_name} was installed, but CUDA is unavailable."
            )
        installed_cuda = str(runtime_info.get("torch_cuda_version") or "")
        if profile.cuda_build and not installed_cuda.startswith(profile.cuda_build):
            raise PythonRuntimeError(
                "Qwen runtime installed an unexpected CUDA build: "
                f"expected {profile.cuda_build}, got {installed_cuda or 'unknown'}."
            )
        if not runtime_info.get("cuda_kernel_test"):
            errors = runtime_info.get("cuda_kernel_errors")
            details = "; ".join(str(item) for item in errors) if errors else ""
            suffix = f": {details}" if details else "."
            raise PythonRuntimeError(
                "PyTorch can detect the NVIDIA GPU, but its CUDA kernels cannot "
                f"execute on it{suffix}"
            )

    def _activate_profile_directory(
        self,
        profile: TorchRuntimeProfile,
        staging_root: Path,
    ) -> None:
        target_root = self.profile_root(profile)
        backup_root = (
            self.qwen_dependencies_root / ".backup" / profile.profile_id
        )
        target_root.parent.mkdir(parents=True, exist_ok=True)
        backup_root.parent.mkdir(parents=True, exist_ok=True)
        self._remove_path(backup_root)
        if target_root.exists():
            target_root.replace(backup_root)
        try:
            staging_root.replace(target_root)
        except Exception:
            if backup_root.exists() and not target_root.exists():
                backup_root.replace(target_root)
            raise
        try:
            self._remove_path(backup_root)
        except OSError:
            pass

    def _run_pip(
        self,
        args: list[str],
        cancel_token: threading.Event | None,
        progress: QwenProgress | None = None,
        current: int = 0,
    ) -> str:
        # Raw progress is emitted even when pip is connected to a pipe (no TTY).
        args = [args[0], "--verbose", "--progress-bar", "raw", *args[1:]]
        settings = download_settings(self.config_path)
        env = download_environment(dict(os.environ), settings)
        # pip splits PIP_FIND_LINKS on spaces. A single saved wheel directory
        # must be a distinct argument, including when its path contains spaces.
        wheel_dir = settings.get("pip_find_links")
        if isinstance(wheel_dir, str) and wheel_dir.strip():
            args.extend(["--find-links", wheel_dir.strip()])
            env.pop("PIP_FIND_LINKS", None)
        output_callback = (
            progress_output_callback(progress, current, "pip")
            if progress is not None
            else None
        )
        if progress is not None:
            report_process_command(progress, current, "pip", ["pip", *args])
        monitor = DownloadMonitor(settings.get("stall_timeout_seconds", 60), output=output_callback)
        try:
            return self.python_runtime.run_python(
                ["-m", "pip", *args], cancel_token,
                environment=env, output_callback=monitor.on_output,
                check_activity=None if enabled(env.get("PIP_NO_INDEX")) else monitor.check,
            )
        except DownloadStalled as exc:
            raise QwenDownloadError(str(exc)) from exc

    def _validate_runtime(
        self,
        cancel_token: threading.Event | None,
        dependency_dir: Path | None = None,
    ) -> dict[str, Any]:
        selected_dependency_dir = dependency_dir or self.dependency_dir
        code = (
            "import json, os, sys\n"
            "from pathlib import Path\n"
            f"deps = Path({str(selected_dependency_dir)!r})\n"
            + textwrap.dedent(
                """
                sys.path.insert(0, str(deps))
                dlls = [deps, deps / "torch" / "lib", deps / "torchaudio" / "lib"]
                nvidia = deps / "nvidia"
                dlls += [child / "bin" for child in nvidia.glob("*")]
                dlls += [child / "lib" for child in nvidia.glob("*")]
                paths = []
                for dll in dlls:
                    if not dll.exists():
                        continue
                    paths.append(str(dll))
                    add_dir = getattr(os, "add_dll_directory", None)
                    if add_dir is not None:
                        try:
                            add_dir(str(dll))
                        except OSError:
                            pass
                os.environ["PATH"] = os.pathsep.join(
                    paths + [os.environ.get("PATH", "")]
                )

                import torch
                import torchaudio
                import transformers
                import qwen_tts
                import faster_qwen3_tts
                import soundfile
                import onnxruntime
                import einops

                cuda_available = bool(torch.cuda.is_available())
                cuda_kernel_tests = []
                cuda_kernel_errors = []
                if cuda_available:
                    for index in range(torch.cuda.device_count()):
                        try:
                            probe = torch.ones(1, device=f"cuda:{index}")
                            probe.add_(1)
                            torch.cuda.synchronize(index)
                            cuda_kernel_tests.append(True)
                        except Exception as exc:
                            cuda_kernel_tests.append(False)
                            cuda_kernel_errors.append(f"cuda:{index}: {exc}")

                print(json.dumps({
                    "torch_version": torch.__version__,
                    "torch_cuda_version": torch.version.cuda,
                    "cuda_available": cuda_available,
                    "device_count": torch.cuda.device_count(),
                    "cuda_kernel_test": bool(
                        cuda_available
                        and cuda_kernel_tests
                        and all(cuda_kernel_tests)
                    ),
                    "cuda_kernel_errors": cuda_kernel_errors,
                    "transformers_version": transformers.__version__,
                }))
                """
            )
        )
        output = self.python_runtime.run_python(["-c", code], cancel_token)
        lines = [line for line in output.splitlines() if line.strip()]
        try:
            payload = json.loads(lines[-1] if lines else "{}")
        except json.JSONDecodeError as exc:
            raise PythonRuntimeError(f"Could not validate Qwen runtime: {output}") from exc
        return payload if isinstance(payload, dict) else {}

    def _run_runtime(
        self,
        args: list[str],
        cancel_token: threading.Event | None = None,
        output_callback: ProcessOutputCallback | None = None,
    ) -> str:
        if not self.python_runtime.is_installed():
            raise QwenError("Embedded Python runtime is not installed.")
        command = [
            *self.runtime_command(),
            *args,
            "--cache-dir",
            str(self.cache_dir),
            "--deps-dir",
            str(self.dependency_dir),
        ]
        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=self.runtime_environment(),
                creationflags=(
                    subprocess.CREATE_NO_WINDOW
                    if hasattr(subprocess, "CREATE_NO_WINDOW")
                    else 0
                ),
            )
        except OSError as exc:
            raise QwenError(f"Could not start Qwen TTS: {exc}") from exc
        with self._lock:
            self._process = process
        monitor = DownloadMonitor(
            download_settings(self.config_path).get("stall_timeout_seconds", 60),
            cache_dir=self.cache_dir / "hub", output=output_callback,
        )

        def check_process() -> None:
            self._check_cancelled(cancel_token)
            monitor.check()

        try:
            stdout, stderr = communicate_with_live_output(
                process,
                check_process,
                monitor.on_output,
            )
        except DownloadStalled as exc:
            raise QwenDownloadError(str(exc)) from exc
        finally:
            with self._lock:
                if self._process is process:
                    self._process = None
        stdout_text = stdout.decode("utf-8", errors="replace").strip()
        stderr_text = stderr.decode("utf-8", errors="replace").strip()
        if process.returncode != 0:
            details = self._runtime_json_error(stdout_text)
            if not details:
                details = self._clean_runtime_stderr(stderr_text)
            if not details:
                details = stdout_text
            raise QwenError(
                f"Qwen TTS failed with exit code {process.returncode}: "
                f"{details or 'No error details were returned.'}"
            )
        if "--cuda-info" in args:
            return stdout_text
        for line in reversed([line for line in stdout_text.splitlines() if line.strip()]):
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict) and data.get("type") == "fatal":
                raise QwenError(str(data.get("message", "Unknown error.")))
        return stdout_text

    def _write_cli(self) -> None:
        self.install_dir.mkdir(parents=True, exist_ok=True)
        self.cli_path.write_text(QWEN_PYTHON_CLI, encoding="utf-8")

    def _write_manifest(self, state: str, model: str, device: str) -> None:
        self.install_dir.mkdir(parents=True, exist_ok=True)
        manifest = {
            "engine": "qwen",
            "version": self.VERSION,
            "state": state,
            "model": model,
            "model_repo": self.model_repo(model),
            "device": device,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "cache_dir": str(self.cache_dir),
            "runtime": "python",
            "python_runtime": str(self.python_runtime.python_exe),
        }
        self._write_json_atomic(self.manifest_path, manifest)

    def _write_runtime_manifest(
        self,
        state: str,
        requirements: list[str],
        active_profile: TorchRuntimeProfile,
        requested_profile: TorchRuntimeProfile,
        gpu_summary: str,
        runtime_info: dict[str, Any],
        fallback_reason: str = "",
    ) -> None:
        manifest = {
            "engine": "qwen",
            "runtime_version": self.RUNTIME_VERSION,
            "state": state,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "requirements": requirements,
            "backend": active_profile.backend,
            "profile_id": active_profile.profile_id,
            "requested_profile_id": requested_profile.profile_id,
            "profile": active_profile.manifest_data(),
            "requested_profile": requested_profile.manifest_data(),
            "fallback_reason": fallback_reason,
            "gpu_detection": gpu_summary,
            "runtime_info": runtime_info,
            "dependency_dir": str(self.profile_dependency_dir(active_profile)),
            "python_runtime": str(self.python_runtime.python_exe),
        }
        self._write_json_atomic(self.runtime_manifest_path, manifest)

    def _write_profile_manifest(
        self,
        profile_root: Path,
        profile: TorchRuntimeProfile,
        requirements: list[str],
        runtime_info: dict[str, Any],
    ) -> None:
        manifest = {
            "engine": "qwen",
            "runtime_version": self.RUNTIME_VERSION,
            "state": "installed",
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "profile_id": profile.profile_id,
            "profile": profile.manifest_data(),
            "requirements": requirements,
            "runtime_info": runtime_info,
        }
        self._write_json_atomic(
            profile_root / self.PROFILE_INSTALL_FILENAME,
            manifest,
        )

    def _check_cancelled(self, cancel_token: threading.Event | None = None) -> None:
        if self._cancel_requested.is_set() or (
            cancel_token is not None and cancel_token.is_set()
        ):
            raise QwenCancelled("Qwen TTS operation cancelled.")

    @staticmethod
    def _runtime_json_error(output: str) -> str:
        for line in reversed([line for line in output.splitlines() if line.strip()]):
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict) and data.get("type") in {"fatal", "error"}:
                return str(data.get("message", "Unknown Qwen TTS error."))
        return ""

    @staticmethod
    def _clean_runtime_stderr(stderr_text: str) -> str:
        noisy_fragments = (
            "Fetching ",
            "FutureWarning:",
            "UserWarning:",
            "WARNING:",
            "HF Hub",
            "HF_TOKEN",
            "deprecated",
        )
        useful_lines = []
        for line in stderr_text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if any(fragment in stripped for fragment in noisy_fragments):
                continue
            useful_lines.append(stripped)
        return "\n".join(useful_lines).strip()

    @staticmethod
    def _read_manifest(path: Path) -> dict[str, Any]:
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary.replace(path)

    @staticmethod
    def _remove_path(path: Path) -> None:
        if path.is_dir():
            import shutil

            shutil.rmtree(path)
        elif path.exists():
            path.unlink()
