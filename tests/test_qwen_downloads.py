from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from app.tts.install_logging import communicate_with_live_output
from app.tts.python_runtime_manager import PythonRuntimeManager
from app.tts.qwen_downloads import (
    DownloadMonitor,
    DownloadStalled,
    download_environment,
    download_settings,
    pip_source_args,
)
from app.tts.qwen_manager import QWEN_PYTHON_CLI, QwenDownloadError, QwenManager


def test_saved_sources_override_without_mutating_environment(tmp_path):
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "qwen_downloads": {
                    "pip_index_url": "https://packages.example/simple",
                    "hf_endpoint": "https://models.example",
                    "offline": True,
                }
            }
        )
    )
    original = {"PIP_FIND_LINKS": "D:/wheels", "HF_TOKEN": "test-token"}
    env = download_environment(original, download_settings(config))
    assert "PIP_NO_INDEX" not in original
    assert env["PIP_NO_INDEX"] == env["HF_HUB_OFFLINE"] == "1"
    assert env["TRANSFORMERS_OFFLINE"] == env["HF_HUB_DISABLE_XET"] == "1"
    assert env["HF_TOKEN"] == "test-token"
    assert env["PIP_FIND_LINKS"] == "D:/wheels"
    assert pip_source_args(env, "https://torch.example/cpu") == ["--no-index"]


def test_inherited_sources_and_explicit_xet_choice_are_kept():
    original = {
        "PIP_INDEX_URL": "https://packages.example/simple",
        "PIP_EXTRA_INDEX_URL": "https://extra.example/simple",
        "HF_ENDPOINT": "https://models.example",
        "HF_HUB_DISABLE_XET": "0",
    }
    env = download_environment(original, {})
    args = pip_source_args(env, "https://torch.example/cpu")
    assert "https://pypi.org/simple" not in args
    assert "https://extra.example/simple" in args
    assert env["HF_HUB_DISABLE_XET"] == "0"
    assert (
        download_environment(env, {"disable_xet": "enabled"})["HF_HUB_DISABLE_XET"]
        == "1"
    )


def worker_functions():
    namespace = {"__name__": "test_qwen_cli"}
    exec(compile(QWEN_PYTHON_CLI, "qwen_worker.py", "exec"), namespace)
    return namespace


@pytest.mark.parametrize("offline_key", ["HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"])
def test_warmup_keeps_offline_and_uses_exact_cache(tmp_path, offline_key):
    cli = worker_functions()
    snapshot = Mock(return_value=str(tmp_path / "snapshot"))
    with (
        patch.dict(os.environ, {offline_key: "1"}, clear=True),
        patch.dict(
            sys.modules,
            {"huggingface_hub": SimpleNamespace(snapshot_download=snapshot)},
        ),
    ):
        cli["configure_model_network_access"](allow_download=True)
        cli["resolve_model_source"]("Qwen/model", str(tmp_path), True)
        assert os.environ[offline_key] == "1"
    assert snapshot.call_args.kwargs == {
        "repo_id": "Qwen/model",
        "cache_dir": str(tmp_path / "hub"),
        "local_files_only": True,
    }


def test_missing_offline_cache_reports_layout(tmp_path):
    cli = worker_functions()
    with patch.dict(
        sys.modules,
        {
            "huggingface_hub": SimpleNamespace(
                snapshot_download=Mock(side_effect=OSError)
            )
        },
    ):
        with pytest.raises(RuntimeError, match="blobs, refs and snapshots"):
            cli["resolve_model_source"]("Qwen/model", str(tmp_path), False)


def test_cpu_auto_stays_float32():
    torch = SimpleNamespace(float32=object(), cuda=Mock())
    assert worker_functions()["resolve_dtype"](torch, "cpu", "auto") == (
        torch.float32,
        "float32",
    )


def test_hf_watchdog_uses_bytes_ignores_retry_logs_and_excludes_model_loading(tmp_path):
    now = [0.0]
    events = []
    partial = tmp_path / "models--Qwen--test" / "blobs" / "hash.incomplete"
    partial.parent.mkdir(parents=True)
    partial.write_bytes(b"previous download")
    monitor = DownloadMonitor(
        60,
        cache_dir=tmp_path,
        clock=lambda: now[0],
        output=lambda *args: events.append(args),
    )
    now[0] = 1000  # Importing torch must not trigger the download watchdog.
    monitor.check()
    monitor.on_output("stdout", '{"type":"download_start"}')
    now[0] += 59
    partial.write_bytes(b"previous download plus new bytes")
    monitor.check()
    assert monitor.received == len(b" plus new bytes")
    assert "MB received" in events[-1][1]
    now[0] += 59
    monitor.on_output("stderr", "Retrying request...")
    monitor.check()
    now[0] += 2
    with pytest.raises(DownloadStalled, match="blocked CDN"):
        monitor.check()
    monitor.on_output("stdout", '{"type":"download_end"}')
    now[0] += 3600  # Slow model load on CPU is also outside the watchdog.
    monitor.check()


def test_pip_raw_bytes_and_install_phase():
    now = [0.0]
    events = []
    monitor = DownloadMonitor(
        60, clock=lambda: now[0], output=lambda *args: events.append(args)
    )
    monitor.on_output("stdout", "Progress 0 of 1000000")
    now[0] = 59
    monitor.on_output("stdout", "Progress 100 of 1000000")
    monitor.check()
    now[0] = 118
    monitor.on_output("stdout", "Progress 100 of 1000000")
    monitor.check()
    now[0] = 120
    with pytest.raises(DownloadStalled):
        monitor.check()
    monitor.on_output("stdout", "Installing collected packages: torch")
    now[0] = 900
    monitor.check()
    assert "MB" in events[1][1]


def test_pip_retry_logs_do_not_hide_a_stalled_connection():
    now = [0.0]
    monitor = DownloadMonitor(60, clock=lambda: now[0])
    now[0] = 40
    monitor.on_output("stderr", "WARNING: Retrying connection")
    now[0] = 61
    with pytest.raises(DownloadStalled):
        monitor.check()


def test_watchdog_terminates_and_reaps_silent_process():
    process = subprocess.Popen(
        [sys.executable, "-u", "-c", "import time; time.sleep(30)"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    monitor = DownloadMonitor(1)
    with pytest.raises(DownloadStalled):
        communicate_with_live_output(process, monitor.check, monitor.on_output)
    assert process.poll() is not None
    assert process.stdout.closed and process.stderr.closed


def test_python_child_receives_environment_and_live_output(tmp_path):
    runtime = PythonRuntimeManager(runtime_dir=tmp_path)
    env = dict(os.environ, PIP_NO_INDEX="1", HF_HUB_OFFLINE="1")
    result = runtime._run_process(
        [
            sys.executable,
            "-c",
            "import os,json; print(json.dumps([os.getenv('PIP_NO_INDEX'),os.getenv('HF_HUB_OFFLINE')]))",
        ],
        None,
        tmp_path,
        environment=env,
    )
    assert json.loads(result) == ["1", "1"]
    assert runtime._process is None


def test_qwen_pip_uses_raw_progress_and_preserves_wheel_path_spaces(tmp_path):
    config = tmp_path / "config.json"
    wheels = str(tmp_path / "offline wheels")
    config.write_text(
        json.dumps({"qwen_downloads": {"offline": True, "pip_find_links": wheels}})
    )
    runtime = Mock(runtime_dir=tmp_path / "runtime")
    manager = QwenManager(
        install_dir=tmp_path / "qwen", python_runtime=runtime, config_path=config
    )
    manager._run_pip(["install", "--no-index", "package"], None)
    call = runtime.run_python.call_args
    args = call.args[0]
    assert args[args.index("--progress-bar") + 1] == "raw"
    assert args[args.index("--find-links") + 1] == wheels
    assert call.kwargs["environment"]["PIP_NO_INDEX"] == "1"
    assert "PIP_FIND_LINKS" not in call.kwargs["environment"]


def test_network_stall_does_not_retry_as_cpu_warmup(tmp_path):
    manager = QwenManager(install_dir=tmp_path / "qwen")
    with (
        patch.object(manager, "_install_runtime_dependencies"),
        patch.object(
            manager, "_run_runtime", side_effect=QwenDownloadError("stalled")
        ) as run,
    ):
        with pytest.raises(QwenDownloadError):
            manager.install(device="auto")
    assert run.call_count == 1
    assert manager.install_manifest()["state"] == "failed"


def test_hub_progress_reports_http_and_xet_updates_and_restores_hooks():
    from contextlib import contextmanager

    from huggingface_hub import constants, file_download

    cli = worker_functions()
    events = []
    cli["emit"] = events.append
    original_chunk_size = constants.DOWNLOAD_CHUNK_SIZE

    @contextmanager
    def context(**kwargs):
        yield Mock()

    with patch.object(file_download, "_get_progress_bar_context", context):
        restore = cli["configure_download_progress"]()
        try:
            assert constants.DOWNLOAD_CHUNK_SIZE == 64 * 1024
            for name in ("huggingface_hub.http_get", "huggingface_hub.xet_get"):
                with file_download._get_progress_bar_context(name=name) as progress:
                    progress.update(100)
                    progress.update(-20)  # Resume/reset is not received traffic.
                    progress.update(200)
            assert sum(event["bytes"] for event in events) == 600
        finally:
            restore()
        assert file_download._get_progress_bar_context is context
        assert constants.DOWNLOAD_CHUNK_SIZE == original_chunk_size


def test_hub_byte_events_handle_preallocated_xet_file(tmp_path):
    now = [0.0]
    monitor = DownloadMonitor(60, cache_dir=tmp_path, clock=lambda: now[0])
    monitor.on_output("stdout", '{"type":"download_start","byte_events":true}')
    for _ in range(3):
        now[0] += 50
        monitor.on_output("stdout", '{"type":"download_progress","bytes":100}')
        monitor.check()
    assert monitor.received == 300
    now[0] += 61
    with pytest.raises(DownloadStalled):
        monitor.check()


def test_real_pip_installs_offline_wheel_from_path_with_spaces(tmp_path):
    import zipfile

    wheels = tmp_path / "offline wheels"
    wheels.mkdir()
    wheel = wheels / "ltv_test_dependency-1.0-py3-none-any.whl"
    metadata = "ltv_test_dependency-1.0.dist-info"
    files = {
        "ltv_test_dependency/__init__.py": "VALUE = 42\n",
        f"{metadata}/METADATA": "Metadata-Version: 2.1\nName: ltv-test-dependency\nVersion: 1.0\n",
        f"{metadata}/WHEEL": "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    files[f"{metadata}/RECORD"] = "".join(
        f"{name},,\n" for name in [*files, f"{metadata}/RECORD"]
    )
    with zipfile.ZipFile(wheel, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "qwen_downloads": {
                    "offline": True,
                    "pip_find_links": str(wheels),
                    "pip_index_url": "http://127.0.0.1:1/unreachable",
                }
            }
        )
    )
    runtime = PythonRuntimeManager(runtime_dir=tmp_path / "runtime")
    runtime.python_dir.mkdir(parents=True)
    manager = QwenManager(
        install_dir=tmp_path / "qwen", python_runtime=runtime, config_path=config
    )
    target = tmp_path / "installed"
    with (
        patch.object(runtime, "is_installed", return_value=True),
        patch.object(runtime, "python_exe", Path(sys.executable)),
    ):
        manager._run_pip(
            [
                "install",
                "--no-index",
                "--target",
                str(target),
                "ltv-test-dependency==1.0",
            ],
            None,
        )
    assert (
        target / "ltv_test_dependency" / "__init__.py"
    ).read_text() == "VALUE = 42\n"
    assert runtime._process is None
