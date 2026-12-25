# Lyrics Alignment, Editing & Karaoke Subtitle Bar Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add user-provided multilingual lyrics alignment (Chinese/English/Japanese/Korean, `.txt`/`.lrc`, auto repeat recovery via Segment/Line-Level Semi-Markov DP), a single canonical MusicXML lyric patcher (`lyrics_xml.py`) with async CJK-safe PDF export, Web UI stanza/inline editing, and a falling-notes Piano Roll KTV subtitle bar.

**Architecture:** All ML/NLP alignment packages live in an isolated `.venv-lyrics` subprocess (`lyrics_worker.py`), invoked by `lyrics_align.py` with automatic CUDA/CPU detection and zero local LLM or ASR dependency. `results/v2-lyrics/<song_id>/lyrics.json` is the single source of truth; base `.musicxml`/`.pdf` stay untouched and lyrics-free on disk while `lyrics_xml.py` injects `<lyric>` or `<direction id="ps-lyric-cue-...">` on demand for `?lyrics=1` MusicXML and async MuseScore PDF export.

**Tech Stack:** Python 3.11 (`.venv` + isolated `.venv-lyrics`), `torch`/`torchaudio` (`MMS_FA`, pinned compatible versions), `pypinyin`, `pykakasi`, `pyphen`, `soundfile`, `ffmpeg`, `numpy`, MuseScore 4, `werkzeug`, OpenSheetMusicDisplay (OSMD), vanilla JS/Canvas.

**Spec:** [2026-12-25-lyrics-alignment-design.md](../../specs/2026-12-25-lyrics-alignment-design.md)

## Global Constraints
- Do not modify frozen `stage0_*.py`–`stage3_*.py` or `.venv` packages (`numpy<2` pinned). All new ML/NLP dependencies (`torch`, `torchaudio`, `pypinyin`, `pykakasi`, `pyphen`, `soundfile`) live exclusively in isolated `.venv-lyrics`.
- Keep `engrave.py` and base cached `.musicxml`/`.pdf` strictly lyrics-free on disk; `pianosheet/lyrics_xml.py` is the single canonical MusicXML lyric injector; `?lyrics=0` serves untouched base files.
- Hardware auto-detection (`cuda` if available, else `cpu`); zero local LLM (Basalt) or ASR dependency.
- Decode `vocals.mp3` via `ffmpeg` (already in PATH) + `soundfile`, never `torchaudio.load()` on MP3; chunk `MMS_FA` in 30 s overlapping windows (5 s overlap, discard 2.5 s inner borders).
- Single source of truth `results/v2-lyrics/<song_id>/lyrics.json` (atomic writes via `.tmp` + `os.replace`, `base_revision` + active-job `409 Conflict` guard, cleaned by `delete_song_results`).
- Existing `verify_roundtrip`, `violations == 0`, and all existing self-tests (`track_a`, `track_b`, `simplify`, `ui`) must remain green; CJK/Hangul PDF exports must contain zero tofu boxes (`□`).

## Review Focus
1. Mixed-language line (Chinese + Japanese multi-mora Kanji + Korean Hangul + English) emits tokens strictly in `MMS_FA`'s 29-symbol dictionary with zero empty-token or `KeyError` crashes → pinned in Task 1.
2. Glued Verse+Pre-Chorus (no silence gap) and breath-split Chorus (>2 s internal pause) plus omitted Chorus repeat + ad-lib tail → pinned in Task 2.
3. Track-A-only (`grid_source == "track_a_vad"`) and `solo_source == "track_a_topline"` never attach `<lyric>` to piano topline notes, falling back to `start_s`-remapped `id="ps-lyric-cue-..."` `<words>` → pinned in Task 4.
4. Concurrent `PUT /api/lyrics/<song_id>` with stale `base_revision` or active align job returns `409 Conflict`, and re-alignment freezes any stanza containing a `locked: true` syllable → pinned in Task 5.
5. Piano Roll KTV subtitle bar on a transposed `c_am` variant (`piano` synth mode via `wnToAudioSeconds`) vs `stems` mode, plus MuseScore CJK/Hangul PDF rendering with zero tofu boxes (`□`) → pinned in Task 4 & Task 7.

---

### Task 1: Lyrics Input Parser, Explicit Repeat Expander & Multilingual Script-Run Tokenizer

**Files:**
- Create: `pianosheet/lyrics_parse.py`
- Create: `pianosheet/selftest_lyrics.py` (initial harness)

**Interfaces:**
- Produces:
  - `MMS_FA_LABELS: tuple[str, ...]` (exact 29-symbol tuple: `("-", "a", "i", "e", "n", "o", "u", "t", "s", "r", "m", "k", "l", "d", "g", "h", "y", "b", "p", "w", "c", "v", "j", "z", "f", "'", "q", "x", "*")`)
  - `@dataclass class ParsedToken`: `surface: str`, `align_token: str`, `syllabic: str` (`"single"|"begin"|"middle"|"end"`), `lang: str` (`"zh"|"ja"|"ko"|"en"`)
  - `@dataclass class ParsedLine`: `text: str`, `tokens: list[ParsedToken]`, `lrc_start_s: float | None = None`
  - `@dataclass class ParsedStanza`: `source_idx: int`, `label: str`, `lines: list[ParsedLine]`, `lrc_start_s: float | None = None`, `explicit_repeat: bool = False`
  - `expand_explicit_repeats(raw_text: str) -> str`
  - `hangul_to_romaji(char: str) -> str`
  - `tokenize_line_runs(line_text: str, language_hint: str = "auto") -> list[ParsedToken]`
  - `parse_lyrics_input(raw_text: str, source_format: str = "paste", language_hint: str = "auto") -> list[ParsedStanza]`

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_lyrics.py`**
  - `_test_1_parser_lrc_and_repeats()`: assert `.lrc` metadata tags (`[ar:]`, `[ti:]`) are stripped, `[01:12.50]` becomes `lrc_start_s == 72.5`, trailing `×2` / `x2` duplicates the line/stanza, `[Chorus]` back-reference and `(Repeat Chorus)` expand stored stanza text, and blank-line-free input falls back to 4-line chunks.
  - `_test_2_multilingual_script_runs()` (Review Focus #1): tokenize `"I'll be waiting 等你回來 世界 사랑해 baby"` (plus explicit `language_hint="ja"` on `"世界を見る"` and Traditional/Simplified Chinese); assert every `ParsedToken.align_token` is non-empty and every character belongs to `set(MMS_FA_LABELS)`, Japanese multi-mora Kanji splits cleanly (e.g., `世界` → 3 morae `せ`/`か`/`い` when `pykakasi` is available or deterministic fallback in `.venv`), Hangul blocks map via `hangul_to_romaji`, and English words assign valid `syllabic` tags (`begin`/`middle`/`end`/`single`).
- [ ] **Step 2: Run test to verify it fails**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_lyrics`
  - Expected: FAIL (`ModuleNotFoundError: No module named 'pianosheet.lyrics_parse'`).
- [ ] **Step 3: Implement `pianosheet/lyrics_parse.py`**
  - Pure-Python core importable inside `.venv` without new packages; lazy-import `pypinyin`, `pykakasi`, and `pyphen` when available (used inside `.venv-lyrics`), with deterministic ASCII/single-syllable fallbacks when absent so unit tests run cleanly in `.venv`.
  - Split contiguous script runs (`Han`, `Kana`, `Hangul`, `Latin`); filter punctuation; enforce `MMS_FA_LABELS` normalization on every emitted `align_token`.
  - Support `.lrc` `[mm:ss.xx]` extraction, section headers (`[Verse 1]`, `[Chorus]`, `[副歌]`, `[A]`, `[B]`), back-reference expansion, and 4-line chunk fallback when no blank lines exist.
- [ ] **Step 4: Run test to verify it passes**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_lyrics`
  - Expected: PASS (2/2).
- [ ] **Step 5: Commit**
  - `git add pianosheet/lyrics_parse.py pianosheet/selftest_lyrics.py`
  - `git commit -m "feat(lyrics): add parser, repeat expander, and multilingual script-run tokenizer"`

---

### Task 2: Chunk Stitching, Semi-Markov Stanza-Jump DP & Monotonic Note DP

**Files:**
- Create: `pianosheet/lyrics_dp.py`
- Modify: `pianosheet/selftest_lyrics.py`

**Interfaces:**
- Consumes: `ScoreNote`, `MeasureInfo` from `pianosheet.common`; `numpy`
- Produces:
  - `stitch_chunk_emissions(chunks: list[np.ndarray], overlap_frames: int) -> np.ndarray` (discards `overlap_frames // 2` from each inner boundary, returns continuous `[T, C]` matrix)
  - `discover_stanzas_semi_markov(segment_scores: np.ndarray, n_stanzas: int, lrc_bonus: np.ndarray | None = None, section_bonus: np.ndarray | None = None, locked_spans: list[tuple[int, int, int]] | None = None) -> list[dict]` (returns ordered list of `{"stanza_idx": int | None, "seg_start": int, "seg_end": int, "score": float, "is_auto_repeat": bool, "is_unmatched": bool}`; `stanza_idx=None` for `UNMATCHED / AD-LIB`)
  - `align_syllables_to_notes_dp(syllables: list[dict], vocal_notes: list[ScoreNote], measures: list[MeasureInfo]) -> list[dict]` (populates `measure_index`, `slot_on`, `wn_start`, `wn_end`, `extend: bool`, and flags overflows by lowering `confidence`)
  - `build_cue_phrases(lines: list[dict], syllables: list[dict]) -> list[dict]` (returns `[{"line_id", "measure_index", "slot_on", "start_s", "end_s", "text"}]`)

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_lyrics.py`**
  - `_test_3_chunk_stitching_continuity()`: build 3 synthetic overlapping emission arrays (5 s = 250 frames overlap at 50 Hz, 125 frames trimmed per inner edge) with unique frame signatures and assert exact concatenated shape and zero boundary duplication/gaps.
  - `_test_4_semi_markov_repeat_and_glued_segments()` (Review Focus #2): construct a synthetic segment×stanza score matrix covering (a) Chorus sung 3 times while input lists it once, (b) glued Verse+Pre-Chorus across 1 continuous block, (c) one Chorus split across 2 segments (>2 s breath pause), and (d) an ad-lib tail → assert both omitted choruses return `is_auto_repeat=True`, glued/split spans recover the right stanza order, and the ad-lib maps to `is_unmatched=True`.
  - `_test_5_monotonic_note_dp_melisma_and_overflow()`: test 1-to-1 onset match, melisma (1 syllable spanning 2 vocal notes → `extend=True`), and overflow (3 syllables for 2 notes → reduced confidence on overflow without cascading shift to subsequent phrase).
- [ ] **Step 2: Run test to verify it fails**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_lyrics`
  - Expected: FAIL (`ModuleNotFoundError: No module named 'pianosheet.lyrics_dp'`).
- [ ] **Step 3: Implement `pianosheet/lyrics_dp.py`**
  - Use Semi-Markov DP over candidate segment spans `[a..b)` allowing multi-segment stanzas (`b - a >= 1`) and backward repeat jumps (`k -> m`, `m <= k`) with `UNMATCHED` state absorption. Note: `locked_spans` pins exact `(seg_start, seg_end, stanza_idx)` assignments during re-alignment.
  - Implement Monotonic DP for `(syllable_i, note_j)` honoring onset diff, overlap reward, melisma note-skip (`extend=True`), and overflow penalty.
  - Ensure all emitted fields use canonical names (`extend: bool`, `slot_on`, `measure_index`, `start_s`, `end_s`; no `extend_to_slot`, `beat_slot`, or `note_index`).
- [ ] **Step 4: Run test to verify it passes**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_lyrics`
  - Expected: PASS (5/5).
- [ ] **Step 5: Commit**
  - `git add pianosheet/lyrics_dp.py pianosheet/selftest_lyrics.py`
  - `git commit -m "feat(lyrics): add chunk stitching, Semi-Markov stanza-jump DP, and note DP"`

---

### Task 3: `.venv-lyrics` Setup Script, Chunked `MMS_FA` Worker & Orchestrator

**Files:**
- Modify: `pianosheet/common.py` (add `LYRICS_VENV_PYTHON`)
- Create: `tools/setup_lyrics_venv.ps1`
- Create: `pianosheet/lyrics_worker.py`
- Create: `pianosheet/lyrics_align.py`
- Modify: `pianosheet/selftest_lyrics.py`

**Interfaces:**
- Consumes: `pianosheet.lyrics_parse`, `pianosheet.lyrics_dp`, `pianosheet.common.REPO_ROOT`, `pianosheet.simplify.resolve_song_sources`, `pianosheet.piano_sep.extract_practice_stems`, `pianosheet.ss2_adapter.load_blueprint_from_ss2`
- Produces:
  - `LYRICS_VENV_PYTHON = REPO_ROOT / ".venv-lyrics" / "Scripts" / "python.exe"`
  - `lyrics_path(song_id: str, results_root: Path) -> Path` (`results_root / "v2-lyrics" / song_id / "lyrics.json"`)
  - `load_lyrics(song_id: str, results_root: Path) -> dict | None`
  - `save_lyrics_atomic(song_id: str, data: dict, results_root: Path) -> dict` (writes `*.tmp` + `os.replace`)
  - `merge_locked_stanzas(old_data: dict | None, new_data: dict) -> dict` (freezes any stanza with `locked=True` or containing any syllable with `locked=True`)
  - `align_song_lyrics(song_id: str, raw_text: str, results_root: Path, source_format: str = "paste", language_hint: str = "auto", device: str = "auto", log_cb: Callable[[str], None] | None = None, worker_cmd_override: Callable | None = None, preserve_locked: bool = True) -> dict`
  - CLI: `python -m pianosheet.lyrics_align --song-id <id> --lyrics-file <path> [--device auto|cuda|cpu]`

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_lyrics.py`**
  - `_test_6_orchestrator_mock_worker_and_lock_merge()`: run `align_song_lyrics` with a mocked `worker_cmd_override` against a temp `results_root` for both a `track_b` song and a `track_a_vad` song; assert `lyrics.json` matches schema (`version == 1`, `revision == 1`, no `note_index`, canonical `start_s`/`end_s`/`slot_on`/`extend`), second call with `stanza.locked=True` or a single `syllable.locked=True` preserves the frozen stanza while bumping `revision == 2`, and missing `.venv-lyrics` raises an actionable `PianoSheetError` mentioning `tools/setup_lyrics_venv.ps1`.
- [ ] **Step 2: Run test to verify it fails**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_lyrics`
  - Expected: FAIL (`ModuleNotFoundError: No module named 'pianosheet.lyrics_align'`).
- [ ] **Step 3: Implement `common.py`, `tools/setup_lyrics_venv.ps1`, `pianosheet/lyrics_worker.py`, `pianosheet/lyrics_align.py`**
  - `tools/setup_lyrics_venv.ps1`: supports `-CpuOnly` switch; otherwise checks `nvidia-smi` to choose CUDA vs CPU PyTorch wheel; pins compatible `torch`/`torchaudio` versions (preserving `torchaudio.functional.forced_align` + `MMS_FA`), plus `pypinyin`, `pykakasi`, `pyphen`, `soundfile`, `numpy`.
  - `lyrics_worker.py`: subprocess JSON CLI (`--request <in.json> --response <out.json>`). Decodes `vocals.mp3` via `ffmpeg -y -i <in> -ac 1 -ar 16000 <tmp.wav>` + `soundfile.read()`, auto-selects `cuda`/`cpu`, runs `MMS_FA` in 30 s windows (5 s overlap) stitched via `stitch_chunk_emissions`, runs Semi-Markov stanza discovery + `torchaudio.functional.forced_align`, writes `[start_s, end_s, confidence]` JSON.
  - `lyrics_align.py`: resolves `vocals.mp3` (auto-runs `extract_practice_stems` if missing and original audio exists), selects `track_b` vs `track_a_vad`, invokes `.venv-lyrics` worker subprocess, aligns syllables via `align_syllables_to_notes_dp`, computes `cue_phrases`, acquires per-song lock to re-read & `merge_locked_stanzas`, saves atomically.
- [ ] **Step 4: Run test to verify it passes**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_lyrics`
  - Expected: PASS (6/6).
- [ ] **Step 5: Commit**
  - `git add pianosheet/common.py tools/setup_lyrics_venv.ps1 pianosheet/lyrics_worker.py pianosheet/lyrics_align.py pianosheet/selftest_lyrics.py`
  - `git commit -m "feat(lyrics): add .venv-lyrics setup, chunked MMS_FA worker, and align orchestrator"`

---

### Task 4: Canonical MusicXML Lyric Patcher & CJK-Safe PDF Style

**Files:**
- Create: `pianosheet/lyrics_xml.py`
- Create: `pianosheet/lyrics_cjk.mss`
- Modify: `pianosheet/audio_render.py` (`render_pdf` adds optional `style_path: Path | None = None`)
- Modify: `pianosheet/selftest_lyrics.py`

**Interfaces:**
- Consumes: `lyrics.json` dict, `sync_map.json` dict, `pianosheet.audio_render.render_pdf`, `pianosheet.engrave.verify_roundtrip`
- Produces:
  - `extract_xml_note_slots(root: ET.Element, target_part_idx: int, staff_filter: str | None = None) -> list[dict]` (handles `<divisions>`, `<backup>`, `<forward>`, `<chord>`, skips `<grace>`)
  - `inject_lyrics_into_musicxml(xml_bytes: bytes, lyrics_data: dict, view_kind: str, sync_map: dict | None = None, solo_source: str | None = None) -> bytes`
    - `view_kind in {"b_leadsheet", "b_piano", "variant_solo", "a_piano", "accomp"}`
    - Uses `<lyric>` ONLY on `b_leadsheet`, `b_piano` (`Vocal` part), and `variant_solo` when `lyrics_data["grid_source"] == "track_b"` and `solo_source == "track_b_vocal"` (RH `staff == "1"` DP remap by `slot_on`).
    - Uses `<direction id="ps-lyric-cue-<line_id>" placement="above"><direction-type><words font-family="...">...</words></direction-type></direction>` above `staff == "1"` on `a_piano`, `accomp`, and any `track_a_vad` / `track_a_topline` score (Review Focus #3).
  - `render_pdf(xml_path: Path, pdf_path: Path, timeout_s: int = 300, style_path: Path | None = None) -> dict` (passes `-S <style_path>` to MuseScore 4 when provided)

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_lyrics.py`**
  - `_test_7_xml_slot_extraction_and_injection()` (Review Focus #3): test `<divisions>`/`<backup>`/`<forward>`/`<chord>`/`<grace>` slot calculation; inject synthetic CJK+EN+KO+JA lyrics into `b_leadsheet` (verify `ins_notes` bars stay lyric-free and tied continuation notes omit `<lyric>`), `b_piano` (Vocal part only), `solo_novice` (transposed C/Am with 8th-note DP remap), `track_a_topline` / `track_a_vad` (verify NO `<lyric>` tags, only `id="ps-lyric-cue-..."` `<words>` above staff 1), and `a_piano` (remapped via `sync_map` `start_s`); verify `verify_roundtrip` PASS on base and injected XML.
  - `_test_8_cjk_pdf_render_if_musescore()` (Review Focus #5): when MuseScore 4 is installed, render a short CJK+JP+KR+EN lyric-injected MusicXML with `lyrics_cjk.mss` and assert PDF output is valid (`%PDF-`, `size > 10KB`, `pages >= 1`).
- [ ] **Step 2: Run test to verify it fails**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_lyrics`
  - Expected: FAIL (`ModuleNotFoundError: No module named 'pianosheet.lyrics_xml'`).
- [ ] **Step 3: Implement `pianosheet/lyrics_xml.py`, `pianosheet/lyrics_cjk.mss`, and update `render_pdf`**
  - `lyrics_cjk.mss`: minimal MuseScore 4 style XML configuring CJK/Hangul-capable lyric & text font family (e.g., `Microsoft JhengHei` / `Noto Sans CJK TC` fallback) so Windows PDF exports avoid tofu boxes (`□`).
  - `lyrics_xml.py`: strictly single injection path using `xml.etree.ElementTree`, setting explicit `font-family` on `<lyric><text>` and `<words>`, emitting `<syllabic>` and `<extend/>` properly.
  - `audio_render.py`: add optional `style_path: Path | None = None` to `render_pdf` appending `["-S", str(style_path.resolve())]`.
- [ ] **Step 4: Run test to verify it passes**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_lyrics`
  - Expected: PASS (8/8).
- [ ] **Step 5: Commit**
  - `git add pianosheet/lyrics_xml.py pianosheet/lyrics_cjk.mss pianosheet/audio_render.py pianosheet/selftest_lyrics.py`
  - `git commit -m "feat(lyrics): add canonical MusicXML lyric patcher and CJK MuseScore PDF style"`

---

### Task 5: Backend REST API, Concurrency Control & Async Lyric PDF Export

**Files:**
- Modify: `pianosheet/ui.py`
- Modify: `pianosheet/selftest_ui.py`

**Interfaces:**
- Consumes: `pianosheet.lyrics_align` (`load_lyrics`, `save_lyrics_atomic`, `align_song_lyrics`, `recompute_cue_phrases`), `pianosheet.lyrics_xml.inject_lyrics_into_musicxml`, `pianosheet.audio_render.render_pdf`
- Produces HTTP endpoints on `create_app(...)`:
  - `GET /api/lyrics/<song_id>` → `lyrics.json` or `{"exists": false}` (`200`)
  - `PUT /api/lyrics/<song_id>` → requires `base_revision`; `409` on revision mismatch or active align job; recomputes `cue_phrases`, bumps `revision`, writes atomically
  - `DELETE /api/lyrics/<song_id>` → removes `results/v2-lyrics/<song_id>/`
  - `POST /api/lyrics/align` → enqueues async `JobManager` task (`source_type="lyrics_align"`) accepting `{song_id, raw_text, source_format, language_hint, device}`
  - `POST /api/lyrics/render-pdf` → `{song_id, target, variant_key}`; returns `200 {"ready": true, "url": "..."}` if cached, else enqueues `JobManager` task (`source_type="lyrics_pdf"`) and returns `202 {"ready": false, "job_id": "..."}`
  - `GET /files/lyrics-pdf/<song_id>/<filename>` (safe traversal guard)
  - `GET /files/.../*.musicxml?lyrics=0|1` (`?lyrics=0` serves untouched base file; `?lyrics=1` injects via `lyrics_xml.py`)
  - `scan_songs()` adds `has_lyrics: bool`, `lyrics_revision: int | None`, `lyrics_grid_source: str | None`
  - `delete_song_results()` also deletes `results/v2-lyrics/<song_id>/`
  - `/static/` whitelist adds `"lyrics_ui.js"`

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_ui.py`**
  - `_test_9_lyrics_api_concurrency_and_cleanup()` (Review Focus #4):
    - `GET /api/lyrics/demo-song` returns `{"exists": false}` initially.
    - `POST /api/lyrics/align` (mocked runner) writes `lyrics.json` (`revision == 1`); `GET /api/songs` reports `has_lyrics=True, lyrics_revision=1`.
    - `PUT /api/lyrics/demo-song` with `base_revision=1` returns `200` (`revision == 2`); stale `base_revision=1` returns `409 Conflict`.
    - While an align job is queued/running for `demo-song`, `PUT /api/lyrics/demo-song` returns `409 Conflict`.
    - `GET /files/track-b/demo-song/demo-song.leadsheet.musicxml?lyrics=0` returns byte-identical base XML; `?lyrics=1` returns XML containing `<lyric>`.
    - `POST /api/lyrics/render-pdf` returns `202` when uncached and `200 {"ready": true, "url": ...}` once cached; traversal guard blocks `..` on `/files/lyrics-pdf/`.
    - `DELETE /api/songs/demo-song` deletes `results/v2-lyrics/demo-song/`.
- [ ] **Step 2: Run test to verify it fails**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_ui`
  - Expected: FAIL (`404` on `/api/lyrics/demo-song`).
- [ ] **Step 3: Implement backend routes & job handlers in `pianosheet/ui.py`**
  - Add optional `lyrics_aligner` and `lyrics_pdf_renderer` injection hooks to `create_app(...)` for clean testing (matching existing `runner`, `variant_runner`, `stems_runner` hooks).
  - Prune older `pdf_cache/<target>_r*_l1.pdf` revisions when writing a new cached PDF.
- [ ] **Step 4: Run test to verify it passes**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_ui`
  - Expected: PASS (all UI tests green).
- [ ] **Step 5: Commit**
  - `git add pianosheet/ui.py pianosheet/selftest_ui.py`
  - `git commit -m "feat(ui): add lyrics REST API, 409 conflict guard, XML toggle, and async PDF export"`

---

### Task 6: Frontend Lyrics Editor Drawer, Inline OSMD Popover & Global Toggle

**Files:**
- Create: `pianosheet/ui_static/lyrics_ui.js`
- Modify: `pianosheet/ui_static/index.html`
- Modify: `pianosheet/ui_static/app.js`
- Modify: `pianosheet/ui_static/style.css`
- Modify: `pianosheet/selftest_ui.py`

**Interfaces:**
- Consumes: Task 5 REST API (`/api/lyrics/*`, `/files/.../*.musicxml?lyrics=0|1`, `/files/lyrics-pdf/*`), existing `app.js` state (`getActiveSong`, `activeViewKey`, `activeProfile`, `ensureStemBuffers`, `stemBufferCache`, `loadOsmdScore`, `currentSyncMap`)
- Produces:
  - Global `window.LyricsUI` module exposing `init(ctx)`, `onSongChanged(song)`, `onOsmdRendered(osmdContainer, viewMeta)`, `isShowLyrics()`, `getCurrentLyrics()`, `updateKaraokeTime(audioSec)`
  - Toolbar controls: `#toggle-lyrics-check` (`☑ 顯示歌詞`, `localStorage: pianosheet_show_lyrics`, default `true`), `#toggle-lyrics-panel-btn` (`✏️ 歌詞`)
  - Editor drawer (`#lyrics-drawer`) with Input tab (textarea, `.txt`/`.lrc` file input/drop, language hint, `開始對齊`, Track-A→Track-B upgrade banner) and Structure tab (stanza badges `🔁 自動補回重複` / `⚠️ 未配對人聲` / `含鎖定字`, `▶ 聽乾聲`, `🔒 鎖定`, stanza text edit marking dirty, duplicate, delete, `重新對齊未鎖定段落`)
  - Inline OSMD click-to-edit popover (`#lyric-popover`) with amber tint for `confidence < 0.70 && !edited`, single-syllable text input, lazy `vocals.mp3` snippet playback (`🔊 聽此小節`), `←`/`→`/`_` (enabled only on `b_leadsheet`/`b_piano`, disabled with tooltip on `variant_solo`), `🔒 鎖定`, and `Enter`/`Tab`/`Esc` keyboard flow
  - Async PDF download/preview wiring via `POST /api/lyrics/render-pdf` polling queue when `?lyrics=1`

- [ ] **Step 1: Add UI wiring assertions in `pianosheet/selftest_ui.py`**
  - Extend UI smoke test to assert `GET /` includes `#toggle-lyrics-check`, `#toggle-lyrics-panel-btn`, `#lyrics-drawer`, `#lyric-popover`, and `/static/lyrics_ui.js` serves HTTP 200.
- [ ] **Step 2: Run test to verify it fails**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_ui`
  - Expected: FAIL (missing IDs / 404 on `/static/lyrics_ui.js`).
- [ ] **Step 3: Implement `lyrics_ui.js` and wire `index.html`, `app.js`, `style.css`**
  - Load `lyrics_ui.js` before `app.js` in `index.html`.
  - In `app.js`: append `?lyrics=${showLyrics ? 1 : 0}` to MusicXML URLs when loading OSMD; update download links accordingly; route `?lyrics=1` PDF button clicks through `POST /api/lyrics/render-pdf` with non-blocking status toast.
  - Disable inline edits temporarily while an align job for the active song is running; handle `409 Conflict` by displaying a refresh prompt without silently losing user input.
  - Keep `#lyric-popover` lazy-loading `vocals.mp3` via `ensureStemBuffers` (or standalone single-track fetch) if not yet cached.
- [ ] **Step 4: Run test to verify it passes**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_ui`
  - Expected: PASS.
- [ ] **Step 5: Commit**
  - `git add pianosheet/ui_static/lyrics_ui.js pianosheet/ui_static/index.html pianosheet/ui_static/app.js pianosheet/ui_static/style.css pianosheet/selftest_ui.py`
  - `git commit -m "feat(ui): add lyrics editor drawer, inline OSMD popover, and global toggle"`

---

### Task 7: Piano Roll KTV Karaoke Subtitle Bar & Full End-to-End Verification

**Files:**
- Modify: `pianosheet/ui_static/index.html` (`#piano-karaoke-bar` inside `#piano-pane`)
- Modify: `pianosheet/ui_static/app.js` (`wnToAudioSeconds(wn)` + per-frame `updateKaraokeTime`)
- Modify: `pianosheet/ui_static/lyrics_ui.js` (`updateKaraokeTime(audioSec)`)
- Modify: `pianosheet/ui_static/style.css` (translucent KTV overlay styling)
- Modify: `pianosheet/selftest_ui.py` (assert `#piano-karaoke-bar` exists)

**Interfaces:**
- Consumes: `currentSyncMap`, `timeToWholeNotes`, `transportSource` (`"stems"|"piano"`), `window.LyricsUI.updateKaraokeTime(audioSec)`
- Produces:
  - `wnToAudioSeconds(wn)` in `app.js` (inverse piecewise linear map of `timeToWholeNotes` against `currentSyncMap.measures`)
  - Translucent `#piano-karaoke-bar` showing current line with syllable-level active (`start_s <= audioSec < end_s`) & sung highlighting + dimmed next-line preview, hidden when `showLyrics === false` or no lyrics exist

- [ ] **Step 1: Add failing test check in `pianosheet/selftest_ui.py`**
  - Assert `GET /` includes `#piano-karaoke-bar` inside `#piano-pane`.
- [ ] **Step 2: Run test to verify it fails**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_ui`
  - Expected: FAIL (`#piano-karaoke-bar` not found).
- [ ] **Step 3: Implement `#piano-karaoke-bar` and real-audio-second sync**
  - Add `#piano-karaoke-bar` overlay at top of `#piano-pane` (`position: absolute`, `pointer-events: none`) so piano-roll canvas height and red felt line geometry remain untouched.
  - In `syncVisualsToTime(t, mode, allowScroll)`: compute `audioSec = mode === "piano" ? wnToAudioSeconds(wn) : t` and call `window.LyricsUI?.updateKaraokeTime(audioSec)` on every frame (works at 0.6x–1.0x speed and across transposed `c_am` variants — Review Focus #5).
- [ ] **Step 4: Run full automated regression suite**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_lyrics; .\.venv\Scripts\python.exe -m pianosheet.selftest_ui; .\.venv\Scripts\python.exe -m pianosheet.selftest_simplify; .\.venv\Scripts\python.exe -m pianosheet.track_a --self-test; .\.venv\Scripts\python.exe -m pianosheet.track_b --self-test`
  - Expected: all PASS.
- [ ] **Step 5: Run live end-to-end verification (when `.venv-lyrics` is provisioned)**
  - Run: `powershell -ExecutionPolicy Bypass -File tools\setup_lyrics_venv.ps1` (if not yet set up).
  - Test at least one English song (e.g., `adele-someone-like-you`) and one CJK pop song with both complete lyrics and intentionally omitted-chorus lyrics under both `--device cuda` and `--device cpu` (record actual CPU timing).
  - Export CJK/JP/KR PDFs via `POST /api/lyrics/render-pdf` and visually verify zero tofu boxes (`□`).
  - Visually verify in browser: `顯示歌詞` toggle, inline popover edit, lazy `vocals.mp3` snippet playback, and Piano Roll KTV bar in both `stems` and `piano` synth modes.
- [ ] **Step 6: Commit**
  - `git add pianosheet/ui_static/index.html pianosheet/ui_static/app.js pianosheet/ui_static/lyrics_ui.js pianosheet/ui_static/style.css pianosheet/selftest_ui.py`
  - `git commit -m "feat(ui): add Piano Roll KTV karaoke subtitle bar synced to real audio time"`

---

## Self-Review Summary
- **Spec coverage**: §5.1–5.5 → Tasks 1–3; §6 (`lyrics.json`, `base_revision`, `409`, lock merge, `delete_song_results`) → Tasks 3 & 5; §7 (`lyrics_xml.py`, `?lyrics=0`, `lyrics_cjk.mss`, async PDF) → Tasks 4 & 5; §8 (toolbar, drawer, popover, cross-view scope, lazy `vocals`, KTV bar) → Tasks 6 & 7; §9 (unit tests + live GPU/CPU + CJK PDF check) → Tasks 1–7.
- **Type consistency**: `MMS_FA_LABELS`, `ParsedToken`/`ParsedLine`/`ParsedStanza`, `stitch_chunk_emissions`, `discover_stanzas_semi_markov`, `align_syllables_to_notes_dp`, `build_cue_phrases`, `inject_lyrics_into_musicxml`, `load_lyrics`, `save_lyrics_atomic`, `merge_locked_stanzas`, and `window.LyricsUI` match across all tasks. No stale terms (`is_melody_score`, `extend_to_slot`, `beat_slot`, `note_index`).
- **Proportion**: Concise, signature-driven steps with zero pasted implementation transcripts.
