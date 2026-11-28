"""Qwen download configuration and progress monitoring (no global env changes)."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from pathlib import Path

from app.utils.paths import application_root

QWEN_DOWNLOAD_DEFAULTS = {
    "pip_index_url": "",
    "torch_index_url": "",
    "pip_find_links": "",
    "hf_endpoint": "",
    "offline": False,
    "disable_xet": "auto",
    "stall_timeout_seconds": 60,
}


def download_settings(config_path: Path | None = None) -> dict:
    try:
        config = json.loads(
            (config_path or application_root() / "config.json").read_text(
                encoding="utf-8"
            )
        )
        values = config.get("qwen_downloads", {})
    except (OSError, ValueError, AttributeError):
        values = {}
    settings = {
        **QWEN_DOWNLOAD_DEFAULTS,
        **(values if isinstance(values, dict) else {}),
    }
    try:
        settings["stall_timeout_seconds"] = max(
            15, min(3600, int(settings["stall_timeout_seconds"]))
        )
    except (TypeError, ValueError):
        settings["stall_timeout_seconds"] = 60
    return settings


def enabled(value: object) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def download_environment(environment: dict[str, str], settings: dict) -> dict[str, str]:
    env = dict(environment)
    for key, variable in (
        ("pip_index_url", "PIP_INDEX_URL"),
        ("torch_index_url", "LTV_QWEN_TORCH_INDEX_URL"),
        ("pip_find_links", "PIP_FIND_LINKS"),
        ("hf_endpoint", "HF_ENDPOINT"),
    ):
        value = settings.get(key)
        if isinstance(value, str) and value.strip():
            env[variable] = value.strip()
    if enabled(settings.get("offline")):
        env.update(PIP_NO_INDEX="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    xet = settings.get("disable_xet", "auto")
    if xet in {"enabled", "disabled"}:
        env["HF_HUB_DISABLE_XET"] = "1" if xet == "enabled" else "0"
    elif (
        env.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
        != "https://huggingface.co"
    ):
        env.setdefault("HF_HUB_DISABLE_XET", "1")
    # Retain user overrides while bounding blocked connections and retries.
    for key, value in {
        "PIP_DEFAULT_TIMEOUT": "30",
        "PIP_RETRIES": "2",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PIP_NO_INPUT": "1",
        "HF_HUB_DOWNLOAD_TIMEOUT": "30",
        "HF_HUB_ETAG_TIMEOUT": "30",
        "PYTHONUNBUFFERED": "1",
    }.items():
        env.setdefault(key, value)
    return env


def pip_source_args(env: dict[str, str], torch_index: str) -> list[str]:
    if enabled(env.get("PIP_NO_INDEX")):
        return ["--no-index"]
    args = ["--index-url", env.get("LTV_QWEN_TORCH_INDEX_URL") or torch_index]
    indexes = [env.get("PIP_INDEX_URL") or "https://pypi.org/simple"]
    indexes.extend(env.get("PIP_EXTRA_INDEX_URL", "").split())
    for index in dict.fromkeys(indexes):
        args.extend(["--extra-index-url", index])
    return args


class DownloadStalled(RuntimeError):
    pass


class DownloadMonitor:
    """Watch pip's raw byte updates or HF's actual incomplete cache files.

    Model import/loading and wheel installation are deliberately outside the
    watchdog. Repeated byte counters and HF retry logs do not count as progress.
    """

    def __init__(
        self,
        timeout: float = 60,
        *,
        cache_dir: Path | None = None,
        output: Callable[[str, str], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.timeout = max(1, float(timeout))
        self.cache_dir = cache_dir
        self.output = output
        self.clock = clock
        self.active = cache_dir is None
        self.last_progress = clock()
        self.last_scan = 0.0
        self.sizes: dict[Path, int] = {}
        self.received = 0
        self.pip_bytes = -1
        self.byte_events = False

    def on_output(self, source: str, line: str) -> None:
        if self.cache_dir is not None:
            try:
                payload = json.loads(line)
                event = payload.get("type")
            except (ValueError, AttributeError):
                event = None
            if event == "download_start":
                self.byte_events = bool(payload.get("byte_events"))
                self.sizes = self._cache_sizes()
                self.active = True
                self.last_progress = self.clock()
            elif event == "download_end":
                self.active = False
            elif event == "download_progress" and payload.get("bytes", 0) > 0:
                self.last_progress = self.clock()
                self.received += int(payload["bytes"])
                line = f"Model download: {self.received / 1024**2:.2f} MB received"
        else:
            raw = re.fullmatch(r"Progress (\d+) of (\d+)", line.strip())
            if raw:
                current, total = map(int, raw.groups())
                if current > self.pip_bytes:
                    self.last_progress = self.clock()
                self.pip_bytes = current
                self.active = True
                line = f"Download: {current / 1024**2:.2f} / {total / 1024**2:.2f} MB"
            elif any(
                marker in line
                for marker in (
                    "Installing collected packages",
                    "Building wheel for",
                    "Preparing metadata",
                )
            ):
                self.active = False
            elif any(
                marker in line
                for marker in (
                    "Collecting ",
                    "Downloading ",
                    "Obtaining dependency",
                    "Installing build dependencies",
                )
            ):
                self.active = True
                self.pip_bytes = -1
                self.last_progress = self.clock()
        if self.output is not None:
            self.output(source, line)

    def _cache_sizes(self) -> dict[Path, int]:
        sizes = {}
        if self.cache_dir is not None:
            for path in self.cache_dir.glob("models--*/blobs/*"):
                try:
                    sizes[path] = path.stat().st_size
                except OSError:
                    pass
        return sizes

    def check(self) -> None:
        now = self.clock()
        if not self.active:
            return
        if (
            self.cache_dir is not None
            and not self.byte_events
            and now - self.last_scan >= 0.5
        ):
            self.last_scan = now
            sizes = self._cache_sizes()
            # Renames of completed blobs are not new network traffic.
            growth = sum(
                max(0, size - self.sizes.get(path, 0))
                for path, size in sizes.items()
                if path.name.endswith(".incomplete")
            )
            self.sizes = sizes
            if growth:
                self.last_progress = now
                self.received += growth
                if self.output is not None:
                    self.output(
                        "download",
                        f"Model download: {self.received / 1024**2:.2f} MB received",
                    )
        if now - self.last_progress >= self.timeout:
            raise DownloadStalled(
                f"Qwen download stalled for {self.timeout:g} seconds without progress. "
                "Open Qwen Download settings to configure a reachable pip/PyTorch mirror "
                "and Hugging Face endpoint, or use offline wheels and the hf-cache/hub cache. "
                "A mirror that redirects to a blocked CDN still needs an offline copy."
            )
