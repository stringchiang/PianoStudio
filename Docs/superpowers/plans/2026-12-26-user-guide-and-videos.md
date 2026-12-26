# PianoStudio User Guide & Automated Tutorial Videos Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a reproducible Python pipeline in an isolated `.venv-guide/` that clones the author's voice locally (`Qwen3-TTS-12Hz-1.7B-Base`), captures two 1080p live-browser tutorial videos with real stem audio mixing & dedicated bottom subtitles, generates annotated screenshots + a 9-chapter Traditional Chinese user manual in 3 formats (`/guide/`, PDF, offline HTML), and exposes `/guide/` in PianoStudio's Web UI.

**Architecture:** All video/TTS dependencies live exclusively in `.venv-guide/` (`tools/setup_guide_venv.ps1`), keeping `.venv/` (`numpy<2`) and frozen `stage0..3` untouched. `tools/guide_builder/` executes strictly in order (`prewarm` → `build-tts` → `capture` → `mix` + `screenshots` → `manual`), writing gitignored outputs into `Docs/guide/` served by `pianosheet/ui.py` at `/guide/` with HTTP `Range` support.

**Tech Stack:** Python 3.11 (`.venv` + `.venv-guide/`), `torch==2.11.0` (`cu128`), `qwen-tts` (`Qwen/Qwen3-TTS-12Hz-1.7B-Base`), `edge-tts` (online dry-run fallback), `playwright` (`channel="msedge"`), `ffmpeg 9.0`, `Pillow`, `PyYAML`, `soundfile`, `werkzeug`.

**Spec:** [2026-12-26-user-guide-and-videos-design.md](../specs/2026-12-26-user-guide-and-videos-design.md)

## Global Constraints
- Do not modify `.venv/` (`numpy<2` pinned) or frozen `stage0_*.py`–`stage3_*.py`. All new dependencies live exclusively in isolated `.venv-guide/` provisioned with Python 3.11 + `torch==2.11.0` (`https://download.pytorch.org/whl/cu128`) for RTX 5070 Ti (`sm_120`).
- Use capital-D `Docs/guide/` matching existing Git-tracked `Docs/`. Gitignore `.venv-guide/`, `MyVoice.m4a`, `tools/guide_builder/voice_sample/`, `tools/guide_builder/build/`, and all generated outputs under `Docs/guide/` (`index.html`, `screenshots/`, `*.mp4`, `*.pdf`, `*.srt`, `PianoStudio-User-Guide.html`).
- All user-facing copy, narration, subtitles, and manual prose must be in Traditional Chinese (Taiwan Mandarin), plain language for family and friends, skipping installation instructions completely.
- Disk filenames in `Docs/guide/` must be pure ASCII (`01-feature-overview.mp4`, `02-step-by-step-tutorial.mp4`, `PianoStudio-User-Guide.pdf`, `PianoStudio-User-Guide.html`).
- `build-tts` MUST finish before `capture` (narration cue durations drive scene pacing). Video 2 (`02-step-by-step-tutorial.mp4`) must stay `≤ 4:45` (285 s) to fit LINE's ~5-minute video limit.
- Non-destructive capture: never trigger real YouTube downloads or delete real songs; pre-warming writes only standard caches to `results/v2-variants/`.
- All existing UI self-tests (`pianosheet.ui --self-test`) must remain green.

## Review Focus
1. `GET /guide` without trailing slash breaking relative asset links, or `%2e%2e` / `..\` traversal escaping `Docs/guide/` → pinned in Task 2.
2. `audio_mixer.py` accidentally using Track A root `piano.wav` (raw separated stem) instead of `<song_id>.piano.wav` / `v2-variants/<song>/<variant>/<song>.piano.wav`, or dropping `gain`/`seek`/`source_change`/`compare.wav` events → pinned in Task 5.
3. Windows `ffmpeg` `ass=` filter breaking on unescaped `C:\` paths or missing `Microsoft JhengHei` font (`fontsdir`), or subtitles obscuring piano keys/KTV bar → pinned in Task 5.
4. Standalone `PianoStudio-User-Guide.html` / `PianoStudio-User-Guide.pdf` having broken `<video>` frames, un-inlined images, or bloated LINE file sizes (>12 MB) → pinned in Task 6.
5. Personal voice files (`MyVoice.m4a`, `voice_sample/`) or generated MP4/PDF binaries leaking into `git status`, or `capture` running before `build-tts` → pinned in Task 1 & Task 7.

---

### Task 1: Git Hygiene, Voice Sample Staging & `.venv-guide/` Provisioning

**Files:**
- Modify: `.gitignore`
- Create: `tools/setup_guide_venv.ps1`
- Create: `tools/guide_builder/__init__.py`
- Stage (gitignored): move `MyVoice.m4a` → `tools/guide_builder/voice_sample/ref.m4a`, create `tools/guide_builder/voice_sample/ref.txt`

**Interfaces:**
- Produces in `tools/guide_builder/__init__.py`:
  - `REPO_ROOT: Path`
  - `GUIDE_VENV_PYTHON: Path` (`REPO_ROOT / ".venv-guide" / "Scripts" / "python.exe"`)
  - `GUIDE_ROOT: Path` (`REPO_ROOT / "Docs" / "guide"`)
  - `BUILDER_ROOT: Path` (`REPO_ROOT / "tools" / "guide_builder"`)
  - `VOICE_SAMPLE_DIR: Path` (`BUILDER_ROOT / "voice_sample"`)
  - `BUILD_DIR: Path` (`BUILDER_ROOT / "build"`)
  - `PRIMARY_DEMO_SONG: str = "taeyang-nun-ko-ib"`
  - `SECONDARY_DEMO_SONG: str = "adele-someone-like-you"`
  - `REQUIRED_DEMO_VARIANTS: tuple[str, ...]` (exact 8 keys: `"original__original__f1"`, `"accomp_novice__original__f1"`, `"accomp_beginner__original__f1"`, `"solo_novice__original__f1"`, `"solo_beginner__original__f1"`, `"accomp_novice__c_am__f1"`, `"accomp_novice__c_am__f0"`, `"solo_novice__c_am__f1"`)

- [ ] **Step 1: Update `.gitignore` and verify ignore rules**
  - Add `.venv-guide/`, `MyVoice.m4a`, `tools/guide_builder/voice_sample/`, `tools/guide_builder/build/`, `Docs/guide/index.html`, `Docs/guide/screenshots/`, `Docs/guide/*.mp4`, `Docs/guide/*.pdf`, `Docs/guide/*.srt`, `Docs/guide/PianoStudio-User-Guide.html`.
  - Run: `git check-ignore -v MyVoice.m4a tools/guide_builder/voice_sample/ref.m4a tools/guide_builder/build/a.wav Docs/guide/index.html Docs/guide/screenshots/s1.png Docs/guide/01-feature-overview.mp4 Docs/guide/PianoStudio-User-Guide.pdf`
  - Expected: every path prints a matching `.gitignore` line (Review Focus #5).
- [ ] **Step 2: Stage the user's voice recording and verbatim transcript**
  - Move `D:\Code\PianoSheet\MyVoice.m4a` to `tools/guide_builder/voice_sample/ref.m4a`.
  - Write `tools/guide_builder/voice_sample/ref.txt` (UTF-8, exact text spoken in `ref.m4a`):
    `嗨大家好，這是我做的鋼琴練習小工具 PianoStudio。只要把喜歡的歌丟進去，不管是 YouTube 連結還是音檔，都能自動轉成可以跟著彈的互動樂譜，還可以調整難度跟下載 PDF 喔。`
- [ ] **Step 3: Create `tools/guide_builder/__init__.py` and `tools/setup_guide_venv.ps1`**
  - Define the constants listed in **Interfaces**.
  - Mirror `tools/setup_lyrics_venv.ps1` (Python 3.11, prefer `uv`, pin `torch==2.11.0` from `https://download.pytorch.org/whl/cu128` for RTX 5070 Ti `sm_120`), then install `qwen-tts`, `soundfile`, `playwright`, `edge-tts`, `pyyaml`, `pillow`, plus Playwright Edge readiness check (`channel="msedge"`).
- [ ] **Step 4: Run provisioning and verify CUDA + imports**
  - Run: `powershell -ExecutionPolicy Bypass -File tools\setup_guide_venv.ps1`
  - Run: `.\.venv-guide\Scripts\python.exe -c "import torch, soundfile, yaml, PIL, edge_tts, playwright, qwen_tts; assert torch.cuda.is_available(); print('OK', torch.__version__)"`
  - Expected: `OK 2.11.0+cu128` (exit `0`).
- [ ] **Step 5: Commit**
  - `git add .gitignore tools/setup_guide_venv.ps1 tools/guide_builder/__init__.py`
  - `git commit -m "chore(guide): add .venv-guide setup, gitignore rules, and builder constants"`

---

### Task 2: PianoStudio Web UI `/guide/` Routes, Topbar Button & Self-Tests

**Files:**
- Modify: `pianosheet/ui_static/index.html`
- Modify: `pianosheet/ui.py`
- Modify: `pianosheet/selftest_ui.py`

**Interfaces:**
- Produces in `pianosheet/ui.py`:
  - `create_app(..., guide_root: Path | None = None) -> Callable` (defaults to `REPO_ROOT / "Docs" / "guide"`)
  - `_safe_guide_path(subpath: str, guide_root: Path) -> Path | None` (rejects `..`, `%2e%2e`, `\`, NUL, and paths resolving outside `guide_root`)
  - `MIME_OVERRIDES` entries: `".mp4": "video/mp4"`, `".vtt": "text/vtt; charset=utf-8"`, `".srt": "text/plain; charset=utf-8"`
  - Routes: `GET|HEAD /guide` → `302` (`Location: /guide/`); `GET|HEAD /guide/` → `index.html` or Traditional Chinese unbuilt placeholder HTML (`200`); `GET|HEAD /guide/<subpath>` → `_serve_file` with `Range` `206` support and proper `HEAD` empty body with `Content-Length`.

- [ ] **Step 1: Write failing test `_test_13_guide_routes_and_guards()` in `pianosheet/selftest_ui.py`**
  - Assert homepage contains `id="open-guide-btn"` and `href="/guide"`.
  - Assert `GET /guide` returns `302` with `Location` ending in `/guide/` (Review Focus #1).
  - With empty temp `guide_root`: assert `GET /guide/` returns `200` and contains Traditional Chinese rebuild hint.
  - With temp `guide_root` containing `index.html`, `screenshots/a.png`, and `01-feature-overview.mp4` (`b"0123456789abcdef"`):
    - `GET /guide/` returns `200` with `index.html` bytes.
    - `HEAD /guide/01-feature-overview.mp4` returns `200`, `Content-Type: video/mp4`, `Content-Length: 16`, empty body.
    - `GET /guide/01-feature-overview.mp4` with `Range: bytes=0-9` returns `206` with `b"0123456789"`.
    - Traversal attempts `/guide/%2e%2e/ui.py`, `/guide/..%5cui.py`, `/guide/a%00.png` return `400` or `404` (Review Focus #1).
  - Register `_test_13_guide_routes_and_guards` in `run_self_test()`.
- [ ] **Step 2: Run test to verify it fails**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
  - Expected: FAIL on test 13 (`open-guide-btn` / `/guide` route missing).
- [ ] **Step 3: Implement UI button and `/guide/` routes**
  - Add `<a id="open-guide-btn" class="btn btn-ghost small" href="/guide" target="_blank" rel="noopener">📖 使用說明</a>` in `.topbar-actions` of `pianosheet/ui_static/index.html`.
  - Update `MIME_OVERRIDES`, `_serve_file` (return headers with empty body when `req.method == "HEAD"`), add `_safe_guide_path`, `guide_root` parameter on `create_app`, and `/guide`, `/guide/`, `/guide/<subpath>` handlers in `pianosheet/ui.py`.
- [ ] **Step 4: Run test to verify it passes**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
  - Expected: `self-test: 13/13 passed` (exit `0`).
- [ ] **Step 5: Commit**
  - `git add pianosheet/ui_static/index.html pianosheet/ui.py pianosheet/selftest_ui.py`
  - `git commit -m "feat(ui): serve /guide/ with Range, HEAD, traversal guards, and topbar link"`

---

### Task 3: Local Voice Cloning & TTS Engine (`tts_engine.py`) + Voice Preview Gate

**Files:**
- Create: `tools/guide_builder/tts_engine.py`
- Create: `tools/guide_builder/test_guide_builder.py`

**Interfaces:**
- Consumes: `VOICE_SAMPLE_DIR`, `BUILD_DIR` from `tools.guide_builder`
- Produces:
  - `@dataclass class CueSpec`: `cue_id: str`, `text: str`, `pause_after_s: float = 0.25`, `is_demo: bool = False`
  - `@dataclass class CueAudio`: `cue_id: str`, `text: str`, `wav_path: Path | None`, `duration_s: float`, `pause_after_s: float`, `is_demo: bool`
  - `preprocess_reference_audio(src: Path, dst: Path) -> Path` (ffmpeg → 24 kHz mono WAV, trim silence, `highpass=f=80`, `loudnorm=I=-16:TP=-1.5:LRA=11`)
  - `make_cache_key(engine: str, ref_hash: str, text: str) -> str`
  - `class VoiceEngine`: `__init__(engine: str = "clone", voice_dir: Path = VOICE_SAMPLE_DIR, cache_dir: Path = BUILD_DIR / "tts_cache")`, `synthesize_cues(cues: list[CueSpec]) -> list[CueAudio]`
  - `generate_voice_preview(voice_dir: Path = VOICE_SAMPLE_DIR, out_wav: Path = BUILD_DIR / "voice_preview.wav", text: str | None = None) -> CueAudio`

- [ ] **Step 1: Write failing unit tests in `tools/guide_builder/test_guide_builder.py`**
  - `test_cache_key_deterministic_and_sensitive`: same `(engine, ref_hash, text)` matches; changing any field changes hash.
  - `test_preprocess_reference_audio_creates_24k_mono`: run on synthetic 48 kHz stereo sine WAV generated via `soundfile`; assert output is 24000 Hz, 1 channel, non-empty.
  - `test_missing_ref_txt_raises_clear_error`: `VoiceEngine(engine="clone", voice_dir=empty_dir)` raises `FileNotFoundError` mentioning `ref.txt`.
- [ ] **Step 2: Run test to verify it fails**
  - Run: `.\.venv-guide\Scripts\python.exe -m unittest tools\guide_builder\test_guide_builder.py -v`
  - Expected: FAIL (`ModuleNotFoundError: No module named 'tools.guide_builder.tts_engine'`).
- [ ] **Step 3: Implement `tools/guide_builder/tts_engine.py`**
  - Lazy-load `Qwen3TTSModel.from_pretrained("Qwen/Qwen3-TTS-12Hz-1.7B-Base", device_map="cuda:0", dtype=torch.bfloat16, attn_implementation="sdpa")`.
  - Build reusable voice clone prompt once per run via `create_voice_clone_prompt(ref_audio=..., ref_text=...)`.
  - Normalize synthesized WAVs to `-16 LUFS` via `ffmpeg` and cache by `make_cache_key`.
  - Support `engine="edge"` fallback using `edge-tts` voice `zh-TW-HsiaoChenNeural` (online).
- [ ] **Step 4: Run unit tests + generate live voice preview from user's `ref.m4a`**
  - Run: `.\.venv-guide\Scripts\python.exe -m unittest tools\guide_builder\test_guide_builder.py -v` → PASS.
  - Run: `.\.venv-guide\Scripts\python.exe -c "from tools.guide_builder.tts_engine import generate_voice_preview; c = generate_voice_preview(); print(c.wav_path, round(c.duration_s, 2))"`
  - Expected: `tools/guide_builder/build/voice_preview.wav` created (>2 s). Inspect/share path with user for ear-check confirmation before Task 8 final clone build.
- [ ] **Step 5: Commit**
  - `git add tools/guide_builder/tts_engine.py tools/guide_builder/test_guide_builder.py`
  - `git commit -m "feat(guide): add local Qwen3-TTS voice cloning engine with edge-tts fallback"`

---

### Task 4: Demo Variant Pre-Warmer, Presenter Overlay (`overlay.js`), Recorder (`recorder.py`) & 10-Second Capture Spike

**Files:**
- Create: `tools/guide_builder/overlay.js`
- Create: `tools/guide_builder/recorder.py`
- Modify: `tools/guide_builder/test_guide_builder.py`

**Interfaces:**
- Consumes: `CueAudio` from `tts_engine.py`; `REQUIRED_DEMO_VARIANTS`, `PRIMARY_DEMO_SONG`, `REPO_ROOT` from `tools.guide_builder`
- Produces:
  - `find_missing_variants(song_id: str, required: tuple[str, ...], results_root: Path) -> list[str]`
  - `ensure_demo_variants(results_root: Path = REPO_ROOT / "results") -> list[str]` (calls `.venv\Scripts\python.exe -m pianosheet.simplify` for missing keys only)
  - `class SceneContext`: methods `move_and_click(selector, label=None)`, `highlight(selector, label=None)`, `clear_highlight()`, `set_chapter_badge(text)`, `set_mode_badge(text)`, `flash_sync_marker()`, `log_audio_event(kind: str, **payload)` (supports `play`, `pause`, `stop`, `preset`, `gain`, `speed`, `seek`, `source_change`), `wait_cue(cue: CueAudio)`
  - `record_scene(scene_id: str, fn: Callable, cues: list[CueAudio], base_url: str, out_dir: Path, capture_backend: str = "video") -> Path` (returns `scene_timeline.json`; headed Edge, `viewport={"width": 1920, "height": 960}`, `record_video_size={"width": 1920, "height": 960}`, `device_scale_factor=1`, `--autoplay-policy=no-user-gesture-required`)
  - `start_local_ui_server(port: int = 7891) -> subprocess.Popen` / `stop_local_ui_server(proc)`

- [ ] **Step 1: Write failing unit tests in `tools/guide_builder/test_guide_builder.py`**
  - `test_find_missing_variants_detects_gaps`: create temp `v2-variants/taeyang-nun-ko-ib/` with 2 keys present; assert remaining 6 keys returned.
  - `test_scene_timeline_schema_records_all_event_types`: verify `SceneContext` serializes `cues` and `audio_events` covering `play`, `pause`, `stop`, `preset`, `gain`, `speed`, `seek`, `source_change`.
- [ ] **Step 2: Run tests to verify failure**
  - Run: `.\.venv-guide\Scripts\python.exe -m unittest tools\guide_builder\test_guide_builder.py -v`
  - Expected: FAIL (`recorder` missing).
- [ ] **Step 3: Implement `overlay.js` and `recorder.py`**
  - `overlay.js`: smooth cursor dot + click ripple, rounded highlight box + Traditional Chinese label pill, top-left chapter badge, top-right audio mode badge, and 2-frame full-screen magenta/cyan `sync_flash` helper for `audio_mixer.py`.
  - `recorder.py`: fresh Playwright context per scene (clean `localStorage`), both `"video"` (Playwright `record_video`) and `"screencast"` (CDP `Page.startScreencast` piped to `ffmpeg`) backends behind `capture_backend`.
- [ ] **Step 4: Run unit tests + 10-second live capture spike**
  - Run: `.\.venv-guide\Scripts\python.exe -m unittest tools\guide_builder\test_guide_builder.py -v` → PASS.
  - Run a 10-second spike capturing `taeyang-nun-ko-ib` playing in split layout; verify `audioCtx.currentTime` advances > 3.0 s; extract a frame and inspect sharpness via `read_file` (locking in `"video"` vs `"screencast"`).
- [ ] **Step 5: Commit**
  - `git add tools/guide_builder/overlay.js tools/guide_builder/recorder.py tools/guide_builder/test_guide_builder.py`
  - `git commit -m "feat(guide): add presenter overlay, variant prewarmer, and scene recorder"`

---

### Task 5: Subtitles (`subtitles.py`), Real Stem Audio Mixer (`audio_mixer.py`) & Title Cards

**Files:**
- Create: `tools/guide_builder/subtitles.py`
- Create: `tools/guide_builder/audio_mixer.py`
- Modify: `tools/guide_builder/test_guide_builder.py`

**Interfaces:**
- Consumes: `scene_timeline.json` from `recorder.py`
- Produces:
  - `escape_ffmpeg_filter_path(path: Path) -> str` (forward slashes + escaped `:` as `\:` for Windows libass)
  - `write_ass_and_srt(cues: list[dict], ass_path: Path, srt_path: Path) -> tuple[Path, Path]` (`Microsoft JhengHei` bold centered in the bottom 120 px strip of `1920×1080`)
  - `resolve_audio_source(event: dict, results_root: Path) -> dict` (strict mapping: stems → `v2-track-a/<song>/stems/{vocals,piano,band}.mp3`; Track A synth → `v2-track-a/<song>/<song>.piano.wav`; Track B synth → `v2-track-b/<song>/<song>.piano.wav`; variant synth → `v2-variants/<song>/<variant_key>/<song>.piano.wav`; compare → `<track>/<song>/<song>.compare.wav`)
  - `detect_sync_flash_offset(video_path: Path) -> float`
  - `render_title_card(title: str, subtitle: str, out_png: Path, duration_s: float, out_mp4: Path) -> Path`
  - `mix_scene(scene_dir: Path, results_root: Path, out_mp4: Path) -> Path` (`pad=1920:1080:0:0:#0b1220`, ducking `-20 dB` under narration / `-6 dB` in demo windows with 0.3 s ramps, `atempo` for slow playback, `fontsdir=C\:/Windows/Fonts`, H.264 `yuv420p` `crf 20` `+faststart`, AAC 192 kbps)
  - `concat_scenes(scene_mp4s: list[Path], out_mp4: Path, out_srt: Path, scene_srts: list[Path]) -> Path`

- [ ] **Step 1: Write failing unit tests in `tools/guide_builder/test_guide_builder.py`**
  - `test_resolve_audio_source_never_uses_raw_stem_piano_wav` (Review Focus #2): assert all 5 modes resolve to the exact paths above, and `synth` Track A resolves to `<song>.piano.wav` rather than root `piano.wav`.
  - `test_escape_ffmpeg_filter_path_windows` (Review Focus #3): `Path(r"D:\Code\PianoSheet\sub.ass")` → `"D\\:/Code/PianoSheet/sub.ass"`.
  - `test_write_ass_and_srt_positions_in_bottom_strip` (Review Focus #3): assert `PlayResX: 1920`, `PlayResY: 1080`, `Microsoft JhengHei`, and vertical alignment/margin sits inside `[960..1080]`.
  - `test_mix_scene_synthetic_smoke`: generate a 3 s `1920×960` blank video + synthetic narration/music WAVs, call `mix_scene`, verify via `ffprobe` that output is `1920×1080`, H.264 `yuv420p`, has AAC audio stream, and `volumedetect` mean volume > `-60 dB`.
- [ ] **Step 2: Run tests to verify failure**
  - Run: `.\.venv-guide\Scripts\python.exe -m unittest tools\guide_builder\test_guide_builder.py -v`
  - Expected: FAIL (`subtitles` / `audio_mixer` missing).
- [ ] **Step 3: Implement `subtitles.py` and `audio_mixer.py`**
  - Handle `gain` slider updates, `seek` (including Arrow ±5 s), `speed` (`atempo`), and `source_change` cleanly when reconstructing the scene music bed in Python/numpy or `ffmpeg`.
- [ ] **Step 4: Run tests to verify pass**
  - Run: `.\.venv-guide\Scripts\python.exe -m unittest tools\guide_builder\test_guide_builder.py -v`
  - Expected: PASS.
- [ ] **Step 5: Commit**
  - `git add tools/guide_builder/subtitles.py tools/guide_builder/audio_mixer.py tools/guide_builder/test_guide_builder.py`
  - `git commit -m "feat(guide): add ASS/SRT subtitles, real stem audio mixer, and title cards"`

---

### Task 6: Automated Annotated Screenshots (`screenshots.py`) & Single-Source 3-Format Manual (`manual_content.yaml`, `manual_builder.py`)

**Files:**
- Create: `tools/guide_builder/manual_content.yaml`
- Create: `tools/guide_builder/screenshots.py`
- Create: `tools/guide_builder/templates/guide_web.html`
- Create: `tools/guide_builder/templates/guide_print.html`
- Create: `tools/guide_builder/manual_builder.py`
- Modify: `tools/guide_builder/test_guide_builder.py`

**Interfaces:**
- Consumes: running PianoStudio server, Playwright Edge, Pillow
- Produces:
  - `capture_all_screenshots(base_url: str, out_dir: Path) -> dict[str, Path]` (12–14 annotated PNGs with Pillow `①②③` badges + highlight rects, plus video poster thumbnails)
  - `build_manual(content_yaml: Path, screenshots_dir: Path, out_dir: Path) -> dict[str, Path]` (outputs `index.html`, `PianoStudio-User-Guide.html`, `PianoStudio-User-Guide.pdf` via Playwright `page.pdf(format="A4", print_background=True, display_header_footer=False)`)

- [ ] **Step 1: Write failing unit tests in `tools/guide_builder/test_guide_builder.py`**
  - `test_manual_yaml_has_9_chapters`: assert 9 ordered chapters, Traditional Chinese titles, zero raw engineering jargon left unexplained.
  - `test_build_manual_offline_html_no_broken_video_or_relative_imgs` (Review Focus #4): given dummy PNGs, assert `PianoStudio-User-Guide.html` has zero `<video` tags, zero `src="screenshots/`, contains `data:image/`, and stays compact (`< 12 MB`).
  - `test_build_manual_pdf_header_and_size` (Review Focus #4): assert `PianoStudio-User-Guide.pdf` starts with `b"%PDF"` and size > 10 KB.
- [ ] **Step 2: Run tests to verify failure**
  - Run: `.\.venv-guide\Scripts\python.exe -m unittest tools\guide_builder\test_guide_builder.py -v`
  - Expected: FAIL (`manual_builder` missing).
- [ ] **Step 3: Author `manual_content.yaml`, `screenshots.py`, templates, and `manual_builder.py`**
  - `manual_content.yaml`: 9 chapters matching spec §5.6 (快速開始 3 分鐘、主畫面全圖解、曲庫與加入新歌、難度/白鍵/指法詳解、畫面與瀑布流設定、分軌混音與慢速練習、歌詞對齊與雙語 KTV、預覽/下載與左右耳驗證對照、快捷鍵與 FAQ), plain family-friendly Traditional Chinese, zero installation steps.
  - `guide_web.html`: sidebar TOC, embedded `<video controls>` for both MP4s with client-side `HEAD` check to auto-hide missing files, download buttons for PDF & offline HTML, screenshot click-to-zoom lightbox.
  - `guide_print.html`: clean light A4 stylesheet, static video poster cards, downscaled JPEG/WebP (`~1280px` wide) embedded images.
- [ ] **Step 4: Run tests to verify pass**
  - Run: `.\.venv-guide\Scripts\python.exe -m unittest tools\guide_builder\test_guide_builder.py -v`
  - Expected: PASS.
- [ ] **Step 5: Commit**
  - `git add tools/guide_builder/manual_content.yaml tools/guide_builder/screenshots.py tools/guide_builder/templates/ tools/guide_builder/manual_builder.py tools/guide_builder/test_guide_builder.py`
  - `git commit -m "feat(guide): add annotated screenshot capture and 3-format user manual builder"`

---

### Task 7: Video 1 & Video 2 Scene Scripts (`scenes_overview.py`, `scenes_tutorial.py`) & Unified CLI (`cli.py`)

**Files:**
- Create: `tools/guide_builder/scenes_overview.py`
- Create: `tools/guide_builder/scenes_tutorial.py`
- Create: `tools/guide_builder/cli.py`
- Modify: `tools/guide_builder/test_guide_builder.py`

**Interfaces:**
- Consumes: `tts_engine.py`, `recorder.py`, `audio_mixer.py`, `screenshots.py`, `manual_builder.py`
- Produces:
  - `OVERVIEW_SCENES: list[dict]` (6 scenes, ~95–120 s)
  - `TUTORIAL_SCENES: list[dict]` (7 chapters, `≤ 285 s`, switches `taeyang-nun-ko-ib` ↔ `adele-someone-like-you` in Ch.1)
  - `main(argv: list[str] | None = None) -> int` supporting subcommands `preview-voice`, `prewarm`, `build-tts`, `capture`, `mix`, `screenshots`, `manual`, `all`, and flags `--tts clone|edge`, `--video overview|tutorial|all`, `--scene <id>`, `--spike`.

- [ ] **Step 1: Write failing unit tests in `tools/guide_builder/test_guide_builder.py`**
  - `test_cli_refuses_capture_before_build_tts` (Review Focus #5): invoke `cli.main(["capture", "--video", "overview"])` with empty TTS cache; assert non-zero exit and message instructing to run `build-tts` first.
  - `test_all_scene_variant_keys_are_prewarmed`: assert every variant key referenced by `OVERVIEW_SCENES` and `TUTORIAL_SCENES` is a member of `REQUIRED_DEMO_VARIANTS`.
  - `test_tutorial_script_fits_line_limit`: assert estimated total narration duration + demo listen windows + title cards for `TUTORIAL_SCENES` is `≤ 275 s` (safe buffer under 4:45).
- [ ] **Step 2: Run tests to verify failure**
  - Run: `.\.venv-guide\Scripts\python.exe -m unittest tools\guide_builder\test_guide_builder.py -v`
  - Expected: FAIL (`scenes_overview` / `cli` missing).
- [ ] **Step 3: Implement `scenes_overview.py`, `scenes_tutorial.py`, and `cli.py`**
  - Ensure all narration copy is warm, concise, plain Taiwan Mandarin aimed at family and friends (zero unexplained jargon, zero destructive UI clicks).
- [ ] **Step 4: Run unit tests to verify pass**
  - Run: `.\.venv-guide\Scripts\python.exe -m unittest tools\guide_builder\test_guide_builder.py -v`
  - Expected: PASS.
- [ ] **Step 5: Commit**
  - `git add tools/guide_builder/scenes_overview.py tools/guide_builder/scenes_tutorial.py tools/guide_builder/cli.py tools/guide_builder/test_guide_builder.py`
  - `git commit -m "feat(guide): add overview/tutorial video scripts and unified builder CLI"`

---

### Task 8: End-to-End Production Build, Visual/Audio Verification & Final Test Sweep

**Files:** (Outputs land in gitignored `Docs/guide/` and cached `results/v2-variants/`.)

- [ ] **Step 1: Run `prewarm` for all 8 required `taeyang-nun-ko-ib` variants**
  - Run: `.\.venv-guide\Scripts\python.exe -m tools.guide_builder.cli prewarm`
  - Expected: exit `0`; all 8 keys exist in `results/v2-variants/taeyang-nun-ko-ib/`.
- [ ] **Step 2: Confirm voice preview approval & run full production build**
  - Ask user to listen to `tools/guide_builder/build/voice_preview.wav` (generated in Task 3). Once approved, run:
    `.\.venv-guide\Scripts\python.exe -m tools.guide_builder.cli all --tts clone --video all`
  - *(If user prefers interim verification before approving clone, run with `--tts edge` first.)*
- [ ] **Step 3: Verify MP4 specs, duration & audio loudness**
  - Run `ffprobe` on `Docs/guide/01-feature-overview.mp4` and `Docs/guide/02-step-by-step-tutorial.mp4` (assert `1920×1080`, `h264`, `yuv420p`, `aac`, Video 1 `95–125 s`, Video 2 `≤ 285 s`).
  - Run `ffmpeg -af volumedetect -f null NUL` on both MP4s (confirm audible audio track, no clipping).
- [ ] **Step 4: Visual inspection of video keyframes, screenshots & PDF**
  - Extract 3 keyframes per video (intro card, split-view playback with subtitle bar, listen-demo mode) and inspect via `read_file` alongside key annotated PNGs and rendered PDF pages (confirm bottom 120 px subtitle strip never blocks piano keys/KTV bar, sharp notation, zero tofu boxes).
- [ ] **Step 5: Run full test suites & Git cleanliness check**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.ui --self-test` → `13/13 passed`.
  - Run: `.\.venv-guide\Scripts\python.exe -m unittest tools\guide_builder\test_guide_builder.py -v` → all PASS.
  - Run: `git status --short` → verify ZERO `MyVoice.m4a`, `voice_sample/`, `build/`, `.venv-guide/`, or `Docs/guide/` generated files appear.
