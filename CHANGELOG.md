# Changelog

All notable changes to LocalText2Voice are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [3.0.3] - 2026-12-25

### Added

- Add CosyVoice3 Q8 through the pinned audio.cpp runtime, with verified optional
  weights, zero-shot and cross-lingual voice cloning, instruction-conditioned
  emotion control, shared Voice Gallery references, MCP/Engine Host exposure,
  per-segment Review controls and `{{emotion ...}}` markup support.

### Fixed

- Report audio.cpp model-license download failures with an actionable engine error
  and show the license-download stage in installation progress.
- Translate the CosyVoice3 mode selector in Review using the same localized labels
  as Settings. New controls are available in all 11 UI languages.

### Changed

- Expose CosyVoice3 template, token limits, sampling seed, top-k and internal chunk
  size through the existing MCP generation tools. Keep model parameters separate.
- Keep audio.cpp pinned to v0.9.5. CosyVoice3 weights (approximately 2.26 GB) are
  downloaded on demand and are not bundled in the Windows installer.

## [3.0.2] - 2026-11-28

### Fixed

- Prevent Continue generation from rebuilding Stage 2 from a changed Stage 1
  script. A separate generation-source fingerprint survives saving drafts,
  reopening, cloning and portable project import; UI and Engine Host both enforce
  the check. Existing Review edits remain separate from the original script.
- Safely migrate SQLite to schema 8 without assuming that an older saved draft
  was the text used to generate audio. Older generated projects without a
  fingerprint require Regenerate all to enable Continue; their audio remains in Review.
- Use unique temporary WAVs for Qwen previews and release the player before
  another preview. Retry cleanup of Windows-locked files without deleting reference
  recordings or project audio; delayed playback callbacks cannot unload a newer preview.
- Show Qwen HTTP/Xet download byte progress, detect stalled transfers, and terminate
  the child process before cleaning installation staging. Preserve partial Hub cache
  downloads and do not treat a network stall as a reason to retry loading on CPU.
- Honor inherited/offline Qwen download settings and wheel directories containing
  spaces. Report missing offline cache content clearly, including the speech tokenizer.

### Added

- Qwen download settings for Python/PyTorch package sources, Hugging Face endpoints,
  offline wheels, offline mode, Xet selection and a configurable stall timeout.
  Settings stay local to the installation and are excluded from portable projects.
  Pin the Qwen worker's Hugging Face Hub dependency to 0.36.1 for its progress hooks.
- Optional `end_frame_paths` in MCP `sb_generate_videos` for Alibaba Cloud
  `wan2.7-i2v` and LTX. Validate references before submitting a batch, reject unsupported
  providers, and retain only pending-scene references when retrying a partial batch.
- Translated download, generation-protection and empty-audio recovery controls in
  all 11 UI languages, plus a Qwen offline installation guide.

### Changed

- Make empty-WAV synthesis retries configurable in Settings > Review, including
  when Whisper is disabled. Default: 3 additional attempts (4 total), replacing the
  previous fixed 3 total attempts. Zero means unlimited retries until success or
  cancellation; non-empty-audio errors still stop. Apply changes to reused Host engines.
- Keep audio.cpp at v0.9.5 and optional AI models outside the base Windows installer.

## [3.0.1] - 2026-11-17

### Added

- Continue generation or explicitly regenerate all audio in an existing project.
  Resume validates saved WAVs and matches text, effective voice/model settings,
  reference-file metadata and segment postprocessing before reusing a recording.
- Persist render signatures in SQLite and portable project manifests. Successful
  segments survive failures/cancellation and reopening; unchanged projects can
  rebuild their export without synthesizing speech again.
- Optional Hugging Face read token in Advanced Settings for Chatterbox, Qwen,
  OmniVoice, F5-TTS Russian, IndexTTS and Faster Whisper child processes.
  New processes read the current configuration, including with a running Host.
  The token remains local, is excluded from project settings and is redacted in
  server/MCP settings responses. Clearing it preserves external authentication.

### Changed

- Update pinned audio.cpp runtimes to v0.9.5, with verified sizes and SHA-256
  digests for Windows, Linux and macOS downloads. Existing GGUF weights are reused;
  no optional AI models or native runtimes are added to the base installer.
- Clarify that empty-audio synthesis retries (three attempts total) are separate
  from configurable Whisper review retries.
- Translate the new generation choices and download-token help in all 11 UI languages.

### Fixed

- Preserve matching segment identities and WAVs when text is inserted or reordered;
  invalidate incompatible recordings before synthesis so a later failure cannot
  expose stale audio as ready to export.
- Preserve previous valid audio and its review metadata if replacement synthesis
  fails. Review rebuild rejects pending/failed segments instead of using old WAVs.
- Resolve legacy output folders against the restored project before loading or
  saving UI settings. New projects use their own relative export directory;
  explicitly configured absolute destinations remain unchanged.
- Correct outdated audio.cpp documentation about pending signing certificates.

## [3.0.0] - 2026-11-06

Includes the previously unpublished 2.3.0 preparation below; existing engines
remain supported. The Windows installer and project executables are now signed
with the maintainer's production Certum certificate.

### Added

- Review can switch an individual segment to another installed local engine/model,
  without changing global defaults. Compatible reference, language and playback
  controls are retained; incompatible controls are reset with explanatory notices.
- Headless voice design shared by the desktop and MCP, with `design_voice` and
  `get_voice` tools, tracked jobs, idempotency keys and structured failures.
  OmniVoice, Breeze and VoxCPM designs require Whisper small and an exact normalized
  transcript match before saving; desktop previews are saved without regenerating.
- Imported/cloned/designed voices store independent 24 kHz and 48 kHz PCM versions
  with hashes. Breeze/VoxCPM prefer the 48 kHz companion when available.
- Extend the optional audio.cpp catalog with Breeze TTS 2 Q8 and VoxCPM 2
  in Q8, BF16 and Original precision. Each variant has pinned checksums and
  its own settings; weights remain outside the base installer.
- Breeze and VoxCPM voice designers: describe a voice, preview it through the
  shared Engine Host and save the complete recording with its transcript.
- Model-specific instruction, guidance and diffusion controls, including
  `{{emotion ...}}` direction for Breeze and VoxCPM and Breeze vocal events.
- Share locally imported reference recordings across compatible cloning engines
  without duplicating the WAV; Qwen Base exposes these voices through MCP too.
- Native crash diagnostic logs alongside the normal application log.
- Optional audio.cpp v0.9.1 integration with Higgs Audio v3 TTS 4B Q8 and Fish
  Audio S2 Pro Q8. Shared native runtimes and pinned GGUF weights are downloaded
  separately, with SHA-256 validation, resumable downloads and cancellation.
- Separate model rows, per-model settings, CPU/CUDA/Vulkan Windows packages,
  GPU index selection, installation/removal and persistent EngineHost inference.
- Compatible reference voices with transcripts in the gallery and cloning UI.
- Native Higgs/Fish expression menus; control tags survive text normalization
  and multiword tags survive chunk splitting.
- Segment Detail in Review: edit text, reference voice and engine parameters
  without changing global settings or replacing the current audio before approval.
- MCP model/backend/reference arguments on existing generation and preload tools,
  model download/license metadata and actual loaded-model/backend status.

### Changed

- With short-dialogue grouping enabled, dialogue boundaries suppress automatic
  pauses across voice changes. Explicit `{{pause ...}}` commands always take
  priority, including leading/trailing pauses and chapter exports.
- Voice-design verification checks the 48 kHz master on CPU/int8; mismatches do not
  publish a voice. Missing sample text uses templates only for English, Spanish
  and Chinese; other languages require explicit text.
- VoxCPM sends independently directed chunks with a consistent seed and validates
  WAV formats before atomically committing combined output. Breeze defaults to
  600-character chunks, VoxCPM to 400, with editable per-model controls.
- MCP generation tools accept instruction, guidance scale and diffusion steps.
- Higgs defaults to 200-character chunks and Fish to 400, with separately saved
  generation settings and migration of the earlier development defaults.
- Higgs retries its specific max-tokens-before-EOC error at most twice with a
  larger token budget, smaller internal chunks and varied deterministic seeds.
- Complete new UI translations across 11 languages and add English/Spanish
  audio.cpp documentation, storage figures and limitations.

### Fixed

- All TTS engines validate WAV output before atomic replacement and retry empty
  output at most twice using the same engine instance. Cancellation is preserved;
  truncated/invalid WAV errors do not trigger the empty-audio retry policy.
- Rebuilding an audiobook rejects empty/invalid segments with an actionable error.
- Preserve dual-rate reference audio during replacement, roll back failed writes
  and remove both versions on deletion; existing single-rate references still work.
- Resolve catalog voice IDs exactly and include newly designed references in the
  host's per-job audio.cpp voice snapshot for markup switching.
- Include audio.cpp and all installed compatible references in the markup voice
  menu, even when a voice has never been selected in Settings. Discard stale
  deleted references instead of incorrectly reporting duplicate-name ambiguity.
- Confirm overwrite, rename or cancellation when saving a designed voice with an
  existing name; retain the existing voice identity when replacing a local recording.
- Preserve source timing and leading padding when fitting compatible generated
  video clips; keep source duration and audio context in Storyboard jobs.
- Retry briefly when Windows denies a job-status read during atomic replacement,
  and include provider `msg` details in error reporting.
- Keep the HTTP event loop responsive while the Engine Host synthesizes previews.
- Restore the selected audio.cpp model and backend during installation and report
  installation state using each model's backend rather than the current selection.
- Clear deleted shared voice references across engines and keep their identity
  consistent in the gallery; exclude Breeze vocal events from Whisper comparison.
- Randomize Breeze sampling when the seed is set to random instead of silently
  using the upstream fixed seed. Protect voice-design workers while closing dialogs.
- Preserve explicit Chatterbox Turbo emotion tags across split text, avoid
  duplicate metadata tags and omit its native control tags from Whisper comparison.
- Apply stored speed/volume postprocessing during EngineHost segment regeneration.
- Invalidate stale verification, word timestamps and audio-event alignment when
  segment details change; use the saved segment configuration for regeneration.

### Distribution

- No audio.cpp runtime, GGUF weights or extra PyTorch environment in the base
  installer. Model licenses are separate from the application's license.
- Retain Windows ICU contamination checks and exact installer metadata checks.
- Replace the SignPath test-only CI integration with local Certum signing for
  the three application EXEs, Inno uninstaller and installer. All five signatures
  are verified with SHA-256 and RFC 3161 timestamps; failed signing aborts the build.
- Isolate the Inno signing callback from inherited PowerShell module paths and
  retain a verified copy of the signed uninstaller plus signing/checksum evidence.
- Earlier unsigned releases remain unchanged. A valid production signature does
  not guarantee SmartScreen reputation or antivirus results.
- Temporary-assets service source supports validated 3–15 second mono PCM WAV
  uploads in addition to PNG. This local preparation does not deploy that service.

## [2.3.0] - 2026-10-09

Unpublished local preparation, incorporated into 3.0.0.

### Added

- Added Chatterbox Turbo emotion/style direction and nine inline vocal events
  through `{{emotion ...}}` and `{{vocal ...}}`, with a dedicated editor submenu.
  These tags target the English Turbo model; percentages and Custom emotion
  descriptions remain IndexTTS features, and unsupported controls produce warnings.
- Added Qwen Base reference voices from compatible gallery recordings that have
  transcripts, including cached-catalog updates, separate local installation,
  audio reuse and markup reference selection without replacing preset speakers.
- Added recoverable physical project-folder renaming with collision-safe names,
  stable project identity, updated SQLite/manifest/storyboard paths, cross-process
  operation locking and an interruption recovery journal.
- Added project-relative or absolute output-folder preferences. New projects use
  `exports` relative to their project; existing external output paths are retained.
- Added a manual, test-only SignPath CI workflow with pinned build tools, exact
  product/version restrictions, Windows signature verification and a silent
  installer test. This development-only workflow was retired in 3.0.0 in favor of
  production Certum signing; test certificates are not for end-user trust.

### Changed

- Move WAV cache accounting off the GUI thread, coalesce scans and briefly cache
  results so large audio libraries do not block Settings.
- Batch text/settings restoration and syntax highlighting when opening projects,
  preserving unsaved-edit detection and invalidating stale normalization previews.
- Extend markup documentation with Chatterbox Turbo emotion/vocal examples and
  compatibility details, and translate the new project/output controls across
  all 11 UI languages.

### Fixed

- Select the requested language's Qwen Base reference when several gallery voices
  share a name, including language suffixes in markup, and log approximate matches.
- Release Qt media handles and block conflicting playback during audio writes,
  regeneration, tail trimming and rebuilds to avoid Windows sharing violations.
- Validate generated WAVs before atomic replacement, retry transient Windows
  file locks and keep the previous usable audio intact on failure. Retain a valid
  replacement candidate when Windows still refuses publication.
- Preserve regeneration cancellation and use the same protected publication path
  for EngineHost synthesis and Whisper-triggered retry candidates.
- Keep multiword native vocal tags together during text chunking and prevent
  unsupported Chatterbox variants from speaking Turbo control tags as text.
- Force Chatterbox's Hugging Face cache variables to its managed model cache so
  inherited environment variables cannot hide installed weights.
- Recursively redact provider credentials, storage tokens and encrypted secret
  fields from settings returned by the local API/MCP service.
- Normalize Inno Setup's padded PE product/version strings before signing without
  moving or changing its compressed payload; refuse to modify signed installers.

## [2.2.0] - 2026-10-03

### Added

- Added optional IndexTTS-2.5 voice cloning with a persistent worker shared
  through EngineHost, on-demand installation/repair/removal, memory loading,
  and integration with the voice library, generation, review and local API.
- Added eight IndexTTS emotion presets and an Emotion menu in the markup
  editor, with `{{emotion sad 70%}}`, `{{emotion off}}` and free-form
  `{{emotion custom "Friendly and energetic" 90%}}` instructions.
- Added batch preparation of custom emotion descriptions with QwenEmotion.
  Repeated descriptions are resolved once; vectors and provenance are saved
  with segments and reused for regeneration. QwenEmotion exits before the
  narration model loads to avoid keeping both models in VRAM simultaneously.
- Added reference-audio reuse from compatible voice-gallery entries for
  IndexTTS, including automatic download on selection and local cache reuse.
- Included IndexTTS license notices and a dedicated engine/emotion guide.
  The optional IndexTTS code and weights use the bilibili Model Use License
  Agreement, not the application's MIT license.

### Changed

- Estimate synthesis time from processed characters after at least three
  blocks, rather than treating short and long blocks as equally costly.
- Make Qwen and Chatterbox chunk packing honor the configured character limit
  instead of a hidden lower target. Short standalone text remains valid;
  the default Chatterbox limit for new settings is now 400 characters.
- Keep IndexTTS emotion direction in the editor instead of hidden global UI
  settings. Advanced synthesis parameters remain configurable separately.
- Localized the new engine controls, emotion presets and development controls
  across all 11 interface languages.

### Fixed

- Guard Chatterbox's alignment analyzer against an empty reduction for very
  short input, in both the isolated worker and the source CLI.
- Run engine preloading outside the HTTP event loop and remove failed
  preload instances from the EngineHost cache, avoiding a false loaded state.
- Validate effective IndexTTS voice/language/emotion settings after applying
  markup, so inline voice selection works without a global reference file.
### In Development

- Retained the experimental private H3 Runpod/ComfyUI adapter for development
  testing, clearly labeled **In development** in the interface. General-purpose
  H3 JSON workflow support for local ComfyUI or remote services is not ready
  for public use yet. The prototype is not the commercial MiniMax API and does
  not provision or start GPU infrastructure.
- Prototype work includes start-image input, fast/normal presets, timing
  reports and completed-job recovery without submitting a second paid job.
  Its test setup and limitations are documented in `docs/RUNPOD_H3.md`.

## [2.1.2] - 2026-09-28

### Added

- Added 57 Video Storyboard MCP tools, bringing the stdio server to 76 tools:
  projects, timed narration, styles, entities and appearance states, scenes,
  references, images, video clips, previews, validation and final MP4 rendering.
- Added persistent visual jobs in EngineHost with per-item results, cancellation,
  explicit retries, idempotency keys and candidate media for human review.
- Added a storyboard MCP documentation resource at
  `localtext2voice://docs/storyboard` and a complete headless workflow guide.
- Added revision checks, cross-process locking and snapshots to protect
  storyboards edited by the desktop app and an MCP client concurrently.
- Added generation progress by phase, including pause/chapter preparation,
  joining, encoding, mixing and finalization, with current-phase time estimates.

### Changed

- Batched project-manifest snapshots during generation and Whisper review while
  retaining durable per-segment SQLite updates. Pending snapshots are flushed
  at completion, cancellation and errors, and recovered on project reopening.
- Batched pause persistence and reused matching silence WAVs, WAV headers and
  concatenation paths to reduce preparation overhead on large audiobooks.
- Added explicit entity/state assignments for agent-authored scenes, avoiding
  unwanted visual references inferred from names mentioned only in narration.
- Kept EngineHost alive while visual jobs are active and rejected shutdown
  requests that would interrupt them.
- Completed translations for the new progress messages in all 11 UI languages.

### Fixed

- Fixed the large-project export slowdown and misleading 99% encoding status
  reported in [issue #27](https://github.com/estebanstifli/LocalText2Voice/issues/27).
  Synthetic benchmarks cover up to 8,000 segments; their results measure
  persistence and export preparation, not end-to-end TTS speed.
- Preserved newer SQLite project data after interrupted snapshot publication
  and retained conflicting externally edited manifests before replacement.
- Added cancellation checks during timeline preparation and long silence
  generation, plus FFmpeg progress reporting while draining its error output.
- Included LiteLLM resources, the style catalog, bundled ComfyUI workflows and
  engine manifests in the Windows EngineHost build for headless image/video
  workflows. The packaged MCP smoke test exercises styles, preview and MP4 export.

### Removed

- Removed the MCP HTTP `/mcp` transport and its unused remote-port setting.
  MCP clients use stdio; the authenticated internal FastAPI API remains shared
  by the desktop app, EngineHost and stdio bridge.

## [2.1.1] - 2026-09-26

### Added

- Added manual import and editing of timestamped storyboard prompts from TXT,
  SRT or VTT, including validation, examples, undo/redo and an optional
  complete-prompt mode for externally authored prompts.
- Added source-aware scene alignment for long narration, with saved coordinate
  provenance, Analysis checks, safer handling of repeated dialogue or refrains,
  and clear approximate-timing markers where word timing is unavailable.
- Added resumable storyboard analysis and visual-prompt generation that verifies
  saved work before reuse and continues from the first missing scene.
- Added configurable retries for temporary Ollama and LiteLLM analysis failures,
  with cancellable backoff and no retries for authentication, credit or format
  errors.
- Added image-quality controls for compatible direct and LiteLLM image models,
  plus a dedicated render dialog with progress, cancellation and CPU-thread
  options.
- Added an option to group short dialogue turns while preserving explicit voice
  changes, pauses and line breaks.

### Changed

- Reduced the default TTS chunk limit to 300 characters and improved sentence
  boundaries so generative engines receive safer, more natural chunks.
- Expanded the Video Storyboard English and Spanish guides with the manual
  prompt workflow, alignment safeguards, retry behaviour and resume rules.

### Fixed

- Prevented invalid scene quotes from being silently interpolated across distant
  parts of a narration and preserved saved prompts when recovery cannot safely
  continue.
- Kept Qwen Base-only installations available to the Voice Library and
  generation readiness checks.
- Preserved full custom prompts through image regeneration without injecting
  incompatible project style or context instructions.

## [2.1.0] - 2026-09-21

### Added

- Expanded Video Storyboard into a long-form audio-to-video workflow for
  documentaries, films, illustrated lessons and animated stories.
- Added structured storyboard analysis for scenes, characters, locations, eras
  and important objects, including reviewable context and appearance states.
- Added persistent visual references, richer prompt construction, image editing,
  scene continuity improvements, batch image/video generation, cancellation and
  recovery for long-running provider jobs.
- Added direct video provider adapters for Alibaba Cloud Wan, LTX, MiniMax H3
  and BytePlus Seedance, alongside ComfyUI, Runpod and LiteLLM routes.
- Added shared asynchronous job handling, provider capability validation, media
  fitting, audio preservation and clearer diagnostics for video failures.

### Changed

- Refreshed Video Storyboard settings, dialogs, transitions, scene controls and
  localization strings for the larger production workflow.
- Updated the application and local HTTP/MCP service version metadata to 2.1.0.

### Fixed

- Hardened Qwen3 TTS model loading by registering its Transformers architecture
  before model inspection and falling back to the official loader when the
  accelerated loader cannot recognize the model.
- Added Qwen runtime package/version/path diagnostics to make incompatible local
  runtime installations easier to identify.
- Improved storyboard FFmpeg tail handling and preserved full render diagnostics
  outside temporary directories.

## [2.0.2] - 2026-09-13

### Fixed

- Fixed Windows startup failure while importing QtGui ([#24](https://github.com/estebanstifli/LocalText2Voice/issues/24)). The Windows build now
  isolates PyInstaller's DLL search paths so unrelated Poppler ICU libraries
  cannot replace the Windows ICU library used by Qt.
- Added a packaging validation step that rejects bundles containing the
  conflicting ICU DLLs before an installer is created.
- Upgrades remove the incompatible `icuuc.dll` and `icudt78.dll` files that were
  accidentally shipped in v2.0.1, while preserving user configuration,
  projects, models and generated data.

## [2.0.1] - 2026-09-13

### Added

- Added DRM-free EPUB 2/3 import in reading order, with navigation-based
  chapter headings, original book metadata, a project-owned cover and M4B
  export options. The implementation uses Python's standard ZIP/XML/HTML
  readers and adapts the contribution proposed by
  [Tomas-Falcon in PR #23](https://github.com/estebanstifli/LocalText2Voice/pull/23).
- Added Video Storyboard as a beta workflow for turning audiobook narration
  into editable scenes, images, video clips and a final MP4.
- Added conversational narration analysis, character and location discovery,
  appearance states, continuity review, scene alignment and long-scene
  subdivision.
- Added 50 bundled visual style samples, custom styles, image generation and
  import, image editing, reference images, camera controls and ComfyUI/Runpod
  video workflows.
- Added storyboard project persistence, atomic media references, temporary
  storage controls, installation identity and optional S3/R2-compatible storage.
- Added LiteLLM-compatible text analysis, Pillow image handling and new
  Runpod image/video model configuration.

### Changed

- Video Storyboard is explicitly marked beta. AI continuity, scene timing and
  generated media still require human review.
- Review segment regeneration now uses the persistent Engine Host to reuse the
  loaded TTS engine instead of creating a second local engine process.
- Voice Library selection now applies the stored Qwen voice audio, transcript
  and language consistently.
- Project and storyboard paths are stored atomically and normalized so projects
  can be moved between folders more reliably.

### Fixed

- Fixed [#20](https://github.com/estebanstifli/LocalText2Voice/issues/20), where
  selecting a Qwen voice from Voice Library did not always change the active
  audio, transcript and language.
- Fixed [#21](https://github.com/estebanstifli/LocalText2Voice/issues/21), where
  Review segment regeneration could remain at 0% because it launched a second
  local TTS path instead of using the persistent Engine Host.
- Preserved inline word spacing and text in lists, tables and generic blocks
  during EPUB import, and prevented imported metadata leaking into later books.

## [1.5.1] - 2026-08-21

### Added

- Added Hindi and free-form language selection for OmniVoice. Users can now
  enter any language name or ISO code supported by the engine.
- Added the `To the gates of Eleusis` background track by SamuelFJohanns, with
  its Pixabay source and license documented in the third-party notices.

### Changed

- Final Audio Mix filenames now use the current project title and the `_mix`
  suffix, with safe numbering when a file already exists.
- Voice lookup now gives exact IDs and display names priority over generic
  descriptions, styles, and tags before applying fuzzy matching.
- Added the OmniVoice language-field guidance to all eleven supported UI
  languages.

### Fixed

- Fixed non-looping background tracks that were longer than the narration
  extending the final mix with unwanted music-only audio.
- Fixed preview duration calculations for long non-looping music so the
  timeline ends with the intended narration and configured music tail.
- Fixed OmniVoice language markup rejecting supported languages outside the
  small built-in alias list.

## [1.5.0] - 2026-08-16

### Added

- Added M4B, M4A, Opus, FLAC, and OGG export alongside MP3, with compact,
  standard, and high-quality presets appropriate to each format.
- Added M4B book properties, embedded cover art, and named chapters generated
  from LTV chapter markers or detected text headings.
- Added automatic project covers, normalized custom cover images, persistent
  inline project names, and metadata updates without rerunning TTS.
- Added the Bulk Audiobooks workspace for importing multiple TXT books,
  creating independent editable projects, and rendering them sequentially
  with pause, resume, cancel, retry, recovery, and review metrics.
- Added per-book cover and music selection to bulk tasks, plus the option to
  create projects without immediately generating audio.
- Added the `Universo` background track by Da-Roz with its Pixabay source and
  license documented in the third-party notices.

### Changed

- Generation, review rebuilds, subtitles, Audio Mix, HTTP, MCP, and persisted
  project/job paths now follow the selected audio format and MIME type.
  Deprecated `clean_mp3` and `mix_mp3` API aliases remain available.
- Export now produces one finished audio file; use named M4B chapters when a
  navigable chapter structure is required.
- Qwen CustomVoice 0.6B and Base 1.7B now appear as separate engine rows. The
  Base model can reuse the default Harold cloning reference from Voice Gallery.
- Qwen model loading now materializes complete Hugging Face snapshots and
  keeps synthesis workers offline after installation.
- Added and updated all release UI strings in Arabic, Chinese, English,
  French, German, Hindi, Italian, Japanese, Portuguese, Russian, and Spanish.

### Fixed

- Fixed Qwen installations that appeared complete but were missing nested
  tokenizer configuration or preprocessing files required at synthesis time.
- Fixed the TTS engine table repeatedly probing hardware and model state while
  changing Qwen models, which could stall the interface and UI tests.
- Preserved legacy MP3 settings, project manifests, and server-job records
  while migrating them to generic audio-format fields.

## [1.4.4] - 2026-08-11

### Added

- Replaced the Voices-page reference import action with a Clone Voice dialog
  supporting common uploaded audio formats, selectable microphones, and
  selectable system-audio loopback sources.
- Added optional local Faster Whisper transcription for new reference samples,
  plus manual transcript entry and clear 12-second recording guidance.
- Added live recording levels, sample playback, and 3-20 second validation to
  the voice-cloning workflow.

### Changed

- Voice cloning now accepts WAV, MP3, FLAC, M4A, OGG, OPUS, AAC, and WEBM
  sources before normalizing them to the engine-compatible WAV format.
- Added all voice-cloning labels, guidance, progress states, and validation
  messages to the eleven supported UI languages.
- Added SoundCard and NumPy to the Windows application build for local
  microphone and WASAPI loopback capture.

## [1.4.3] - 2026-08-08

### Added

- Added an automatic, cancellable recovery flow for AI assets created in the
  legacy nested `data/data` location. Files are copied non-destructively and
  the original directory is retained as a backup.
- Added visible modal progress and distinct loading/unloading states while a
  local TTS engine is moved into or out of shared memory.

### Changed

- Optional local engines can only become active after their installation is
  complete. A successful install now refreshes its manager and selects the new
  engine automatically.
- Added localized engine-memory, installation, and legacy-migration guidance
  to all eleven UI languages.

### Fixed

- Voice Gallery database entries and selected reference-audio paths are now
  relocated when legacy assets are recovered, preserving imported voices and
  previews.
- Saved selections that point to an unavailable local engine now fall back to
  the first installed engine instead of leaving the application in an invalid
  state.
- Engine-memory controls now update the sidebar and table consistently during
  both load and unload operations.

## [1.4.2] - 2026-08-08

### Changed

- Voice Library actions and the Generation voice selector now expose only
  voices whose local engine is installed and ready. Catalog entries remain
  visible for discovery but cannot be selected or tested prematurely.
- TTS engine changes are persisted immediately. Choosing an engine other than
  OmniVoice now completes and clears the optional pending OmniVoice first-run
  bundle created by the GPU installer profile.
- Markup toolbar buttons and syntax highlighting now use theme-aware colors,
  backgrounds, hover states, and error underlines in dark mode.
- Added localized engine-readiness guidance to all eleven UI languages.

### Fixed

- Chatterbox no longer trusts an installed manifest when `torch`, `torchaudio`,
  or the `chatterbox` package is missing after an interrupted dependency
  installation; the runtime is reported as incomplete and can be repaired.
- Legacy storage settings that already point to the managed `data` directory
  no longer create a nested `data/data` tree.
- Existing model and voice paths containing the old duplicated `data/data`
  segment are resolved against the original managed asset directory.

## [1.4.1] - 2026-08-07

### Added

- Added an optional shared Silero Stress installation under Text Normalization,
  with asynchronous installation, removal, preview processing, and managed
  model storage independent from the F5-TTS runtime.
- Added pause, stop, and restart controls for Voice Library sample playback.
- Added in-app links to curated external voice-library resources.
- Added persistent engine-host stderr logging to simplify startup diagnostics.

### Changed

- Russian Silero processing now runs after dictionaries and deterministic
  rules for any TTS engine. F5-TTS Russian receives explicit `+` stress marks,
  while other engines receive pronunciation-safe `Ё` spelling.
- Safe chunking now uses explicit per-engine defaults: 300 characters for
  Piper, Kokoro, Chatterbox, OmniVoice, and F5-TTS Russian, and 520 for Qwen.
  Short explicit requests remain valid from 50 characters upward.
- The persistent engine host now uses a dedicated loopback-only port, separate
  from the future remote MCP transport port.
- User-imported reference voices can now be edited, replaced with a normalized
  WAV, or permanently deleted; synchronized catalog voices remain read-only.
- Voice Gallery synchronization now removes stale remote entries while
  preserving locally imported references.
- Fallback Python runtimes are stored with the other managed AI assets so the
  selected large-asset location remains authoritative.

### Fixed

- Whisper review now compares normalized text without overwriting the raw
  transcript, and strips Russian stress marks only for segments that were
  actually preprocessed for F5-TTS Russian.
- Tail review now handles missing alignment, stale metrics, retranscription
  after automatic trimming, and review status selection more consistently.
- Cancelled persistent engines are discarded before the next generation, and
  repeated cancellation or shutdown requests no longer race the engine host.
- Pending OmniVoice setup no longer overrides a different engine selected by
  the user.
- New Windows installations and the example configuration now start directly
  on settings schema 20 with safe per-engine chunk limits.

## [1.4.0] - 2026-08-01

### Added

- Added the optional F5-TTS Russian engine using the pinned
  `F5TTS_v1_Base_v2` safetensors checkpoint, persistent local inference,
  reference-audio cloning, selected-GPU support, previews, server generation,
  and voice-gallery imports.
- Added Russian deterministic text normalization for numbers, ordinals,
  percentages, ruble amounts, common abbreviations, and units.
- Added Silero Stress as an F5-only isolated dependency with lazy loading,
  automatic Russian stress marks, and preservation of manual `+` marks.
- Added mandatory CC BY-NC 4.0 acknowledgement and non-commercial notices for
  F5-TTS Russian in its installation dialog, engine UI, README, and
  third-party notices.
- Added a global NVIDIA GPU selector under General settings, with an automatic
  mode and a sidebar shortcut when multiple CUDA GPUs are available.
- Added a persistent light/dark interface theme with a localized sun/moon
  toggle, accessible tooltips, and an automatic progress dialog while the
  interface switches themes.
- Added the Qwen3 TTS Base 1.7B checkpoint with full ICL voice cloning from
  reference audio and an exact transcript, alongside the existing CustomVoice
  0.6B checkpoint.
- Added model-specific Qwen controls, cache detection, validation, preview, and
  local-server configuration for reference audio and transcripts.
- Added reusable, hardware-aware PyTorch runtime profiles for optional engines.
- Added separate Qwen CPU, CUDA 12.6 legacy, and CUDA 13.0 Blackwell profiles,
  with versioned dependency directories and profile metadata in install
  manifests.
- Added real CUDA kernel execution checks during Qwen runtime validation.
- Added a developer validation tool that can install profiles, run CUDA probes,
  load the cached Qwen model, and generate a test WAV for every profile.

### Changed

- F5-TTS Russian installations now configure the Voice Gallery `Russian Man`
  reference audio and its exact Russian transcript by default.
- Official F5-TTS long-silence trimming is now enabled by default, including
  its documented handling of long internal pauses, and remains user-configurable.
- F5-TTS Russian now shares the remote `Russian Man` and `Russian Woman`
  reference voices with OmniVoice, including automatic download and selection.
- Theme switching now restyles the existing interface and recolors icons in
  place instead of rebuilding every page and reloading application state.
- CUDA-based TTS engines and Faster Whisper now run on the selected GPU, and
  loaded models are released safely when the selection changes.
- Renamed the existing Qwen model in the UI to `CustomVoice 0.6B (Fast)` and
  documented the experimental Base 1.7B emotion/style instruction path.
- Qwen runtime upgrades are staged and validated before a profile is activated,
  preserving other engine environments and previously installed profiles.
- Qwen installs each pinned PyTorch profile and its engine dependencies in one
  resolver pass, avoiding repeated multi-gigabyte PyTorch installations.
- Existing working Qwen CUDA 12.6 installations migrate into the legacy profile
  without another package download, and cached profiles can be reactivated
  after a hardware change.

### Fixed

- Selecting a TTS engine now keeps its row selected and visible, while routine
  status refreshes preserve the engine table's current scroll position.
- Qwen now selects a PyTorch 2.11 CUDA 13.0 build for RTX 50-series and other
  Blackwell GPUs instead of installing the incompatible PyTorch 2.6 CUDA 12.6
  wheel.
- A Qwen CUDA profile that cannot be installed or execute kernels now records a
  CPU fallback instead of repeatedly treating the runtime as missing.
- New Windows installations now write the current settings schema instead of
  relying on a first-launch migration.

## [1.3.0] - 2026-07-24

### Added

- Added a supported Linux-from-source workflow with a Bash launcher, Wayland
  detection, setup documentation, and platform-focused tests.
- Added configurable storage for models, isolated engine dependencies,
  voice-gallery data, and download caches.
- Added safe in-app migration of managed AI assets between drives.
- Added a Windows installer page for selecting the large-model storage
  location during a fresh installation.
- Added detailed live output for optional-engine package installation and
  downloads.

### Changed

- Piper and FFmpeg executable discovery now accepts extensionless Linux/macOS
  binaries and system `PATH` installations.
- Non-Windows optional-engine runtimes now use a virtual environment created
  from the system Python installation.
- Model storage uses a marked `data` tree, while older configurations retain
  their historical locations until explicitly migrated.
- Windows uninstall cleanup recognizes the selected model location and only
  removes it when the LocalText2Voice ownership marker is present.

### Fixed

- Generated audio can now move from a temporary filesystem to a different
  output filesystem without failing with `EXDEV`.
- Piper status, preview, regeneration, verification, and server generation now
  resolve the executable consistently across platforms.
- Non-`EXDEV` file errors are no longer hidden by the cross-filesystem fallback.
- Linux runtime tests now use the platform-specific runtime version and layout.

## [1.2.1] - 2026-07-21

### Added

- Added a complete Russian desktop translation, expanding the interface to eleven languages.
- Added Russian to the Faster Whisper language selector and to the Windows installer language choices.
- Added five project-source tools to both MCP transports and the local HTTP API:
  `read_job_source`, `write_job_source`, `search_job_source`,
  `edit_job_source`, and `replace_job_source_text`.
- Added paginated source reads, literal or regular-expression searches, Unicode
  character offsets, and SHA-256 optimistic concurrency checks for agent edits.
- Added synchronized source updates across SQLite, `source.txt`, and the project
  manifest. Edited projects are marked for a new render while existing audio is preserved.
- Added physical Hugging Face cache discovery for Chatterbox, Qwen3 TTS,
  OmniVoice, and Faster Whisper, plus direct asset validation for Kokoro.
- Added repair/update actions that reuse existing model assets and download only
  missing or outdated engine files.

### Changed

- Engine status now distinguishes a missing runtime from a missing model and
  offers install, repair/update, or reinstall/update as appropriate.
- The normalized-text editor tab is inserted only when text normalization is
  enabled and is restored reliably after UI or project refreshes.
- The Generation Review table now reserves a stable fifteen-row working area.
- MCP and HTTP documentation now explains large-source pagination, result
  pagination, editable project behavior, and concurrency-safe mutations.

### Fixed

- Faster Whisper no longer aborts verification when CUDA was selected but its
  required CUDA libraries cannot be loaded or the selected backend cannot run
  `float16` efficiently. It logs the problem, restarts on CPU `int8`, and
  reuses that fallback for subsequent segments. CPU `float16` selections are
  normalized to `int8` before the worker starts.
- Fixed local engine installations being reported as missing solely because an
  installation manifest was stale or absent after a rebuild or interrupted setup.
- Fixed `auto` being treated as a real text-normalization dictionary language;
  the selected voice language is now used as the normalization hint when available.
- Fixed the normalized-text tab remaining hidden after normalization was re-enabled.

## [1.2.0] - 2026-07-18

### Added

- Added automatic SRT and karaoke-style ASS subtitles from Faster Whisper word timestamps.
- Added multilingual text normalization with editable SQLite dictionaries and
  rules for structured values such as dates, currencies, measurements, and ordinals.
- Added audio-tail artifact detection, manual trimming, and conservative automatic cleanup.

### Changed

- Made OmniVoice installation reproducible with pinned PyTorch resolution and
  more resilient Windows cleanup.
- Improved uninstall behavior so downloaded AI assets can be removed while
  projects, exports, settings, music, and logs are preserved.

[Unreleased]: https://github.com/estebanstifli/LocalText2Voice/compare/v3.0.2...HEAD
[3.0.2]: https://github.com/estebanstifli/LocalText2Voice/compare/v3.0.1...v3.0.2
[3.0.1]: https://github.com/estebanstifli/LocalText2Voice/compare/v3.0.0...v3.0.1
[3.0.0]: https://github.com/estebanstifli/LocalText2Voice/compare/v2.2.0...v3.0.0
[2.3.0]: https://github.com/estebanstifli/LocalText2Voice/blob/v3.0.0/docs/releases/v2.3.0.md
[2.2.0]: https://github.com/estebanstifli/LocalText2Voice/compare/v2.1.2...v2.2.0
[2.1.2]: https://github.com/estebanstifli/LocalText2Voice/compare/v2.1.1...v2.1.2
[2.1.1]: https://github.com/estebanstifli/LocalText2Voice/compare/v2.1.0...v2.1.1
[2.1.0]: https://github.com/estebanstifli/LocalText2Voice/compare/v2.0.2...v2.1.0
[2.0.2]: https://github.com/estebanstifli/LocalText2Voice/compare/v2.0.1...v2.0.2
[2.0.1]: https://github.com/estebanstifli/LocalText2Voice/compare/v1.5.1...v2.0.1
[1.5.1]: https://github.com/estebanstifli/LocalText2Voice/compare/v1.5.0...v1.5.1
[1.5.0]: https://github.com/estebanstifli/LocalText2Voice/compare/v1.4.4...v1.5.0
[1.4.4]: https://github.com/estebanstifli/LocalText2Voice/compare/v1.4.3...v1.4.4
[1.4.3]: https://github.com/estebanstifli/LocalText2Voice/compare/v1.4.2...v1.4.3
[1.4.2]: https://github.com/estebanstifli/LocalText2Voice/compare/v1.4.1...v1.4.2
[1.4.1]: https://github.com/estebanstifli/LocalText2Voice/compare/v1.4.0...v1.4.1
[1.4.0]: https://github.com/estebanstifli/LocalText2Voice/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/estebanstifli/LocalText2Voice/compare/v1.2.1...v1.3.0
[1.2.1]: https://github.com/estebanstifli/LocalText2Voice/compare/v1.2.0...v1.2.1
[1.2.0]: https://github.com/estebanstifli/LocalText2Voice/releases/tag/v1.2.0
