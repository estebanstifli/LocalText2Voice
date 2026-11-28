# Qwen downloads and offline installation

Qwen3 TTS uses the existing isolated Python runtime for CustomVoice 0.6B and
Base 1.7B. These fixes do not migrate it to audio.cpp.

## Download settings

Open **Settings > TTS Engines**, select Qwen, then **Qwen Download settings**.
Save settings before starting **Install** or **Repair / Update**.

| Setting | Behavior |
| --- | --- |
| Python package index | Replaces the PyPI source for Qwen dependencies. Empty inherits `PIP_INDEX_URL`, otherwise uses PyPI. |
| PyTorch index | Optional replacement for the selected CPU/CUDA wheel index. The default remains the hardware-specific PyTorch index. Environment equivalent: `LTV_QWEN_TORCH_INDEX_URL`. |
| Offline wheel directory | A folder containing all compatible dependency wheels; paths with spaces are supported. Environment equivalent: `PIP_FIND_LINKS`. |
| Hugging Face endpoint | Overrides `HF_ENDPOINT` for Qwen model downloads. |
| Offline installation | Sets `PIP_NO_INDEX=1`, `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`. No automatic Python download is attempted if the embedded runtime is missing. |
| Xet | Automatic disables Xet for a custom endpoint, unless `HF_HUB_DISABLE_XET` was explicitly supplied. Disable/Allow overrides that choice. |
| Download stall timeout | Defaults to 60 seconds without progress. Increase it for unusually slow networks. It does not time out model loading or local wheel installation. |

Empty source fields preserve inherited environment variables. Unchecking offline
mode does not clear an external `PIP_NO_INDEX` or `HF_HUB_OFFLINE`; remove those
variables from the launcher to return online. `PIP_EXTRA_INDEX_URL`, proxy and
certificate variables are inherited. TLS certificate verification stays enabled.
Settings are saved under `qwen_downloads` in the application's `config.json` and
apply to newly launched Qwen workers, without changing the app's global environment.
They are excluded from exported project settings.

Python dependency progress uses pip's raw byte counters. Model progress comes
from HTTP/Xet byte callbacks; HTTP reads use small chunks so slow traffic remains
visible. A stalled process is terminated before installation staging is cleaned.
Existing model `.incomplete` downloads remain available for Hugging Face to resume.

**A mirror is not a guarantee of access.** An endpoint may redirect to
`cas-bridge.xethub.hf.co` or another blocked CDN. Disabling the Xet client does not
remove HTTP redirects. If the final file host is unreachable, use a reachable
source or prepare a complete offline copy on another machine.

## Prepare an offline CPU installation on Windows

Use the full application distribution with embedded Python already installed.
Prepare wheels with Python 3.11 on Windows x64 (the same platform as the target).
On a machine with access to the chosen package hosts:

```bat
python -m pip download --dest D:\ltv-offline --only-binary=:all: ^
  --index-url https://pypi.org/simple ^
  --extra-index-url https://download.pytorch.org/whl/cpu ^
  torch==2.6.0+cpu torchaudio==2.6.0+cpu ^
  faster-qwen3-tts==0.3.0 qwen-tts==0.1.1 transformers==4.57.3 ^
  huggingface-hub==0.36.1 accelerate==1.12.0 ^
  librosa soundfile onnxruntime einops sox
```

Replace the package index with a reachable mirror if needed. This command is for
the `cpu-torch260` profile only. CUDA installations need the matching profile's
PyTorch/torchaudio builds and all of their CUDA dependencies.

Download the **complete** model snapshot, including the nested speech tokenizer:

```python
from huggingface_hub import snapshot_download

snapshot_download(
    "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice",
    cache_dir=r"D:\qwen-offline\hf-cache\hub",
)
# For cloning, use Qwen/Qwen3-TTS-12Hz-1.7B-Base instead.
```

Copy the wheel folder and the complete cache to the offline machine. The Qwen
dialog displays the actual cache destination, including relocated AI assets.
The default layout is:

```text
<application>\data\models\qwen\hf-cache\hub\
  models--Qwen--Qwen3-TTS-12Hz-0.6B-CustomVoice\
    blobs\...
    refs\main
    snapshots\<commit>\config.json
    snapshots\<commit>\model.safetensors
    snapshots\<commit>\speech_tokenizer\...
```

Keep `blobs`, `refs` and `snapshots` together and preserve/resolve any symlink
targets when copying. Putting `models--Qwen--...` directly under `hf-cache`
instead of `hf-cache\hub` is insufficient for the worker. An incomplete cache
is not an offline install; warmup must load and validate the model successfully.

In Qwen Download settings choose the wheel directory, enable **Offline
installation**, save, then click **Repair / Update**. Alternatively launch with:

```bat
set PIP_NO_INDEX=1
set PIP_FIND_LINKS=D:\ltv-offline
set HF_HUB_OFFLINE=1
set HF_HUB_DISABLE_XET=1
start "" "LocalText2Voice.exe"
```

The installer validates dependencies and model files before marking the model
installed. CPU precision **Auto** selects float32; explicitly selecting bfloat16
can be much slower on CPUs without efficient BF16 instructions.

## Consecutive previews

Each Qwen **Test voice** now uses a unique WAV. The player unloads the previous
source before a new generation and at playback completion. Owned preview files
are deleted after release, with deferred retries for Windows file handles.
Reference recordings and project audio are not part of this cleanup.
