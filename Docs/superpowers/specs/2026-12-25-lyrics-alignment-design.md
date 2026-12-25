# Lyrics Alignment, Editing & Karaoke Subtitle Bar Design

- **Date**: 2026-12-25
- **Status**: Proposed (builder-checked, awaiting user approval)
- **Scope**: Isolated `.venv-lyrics` multilingual forced aligner, 2-stage repeat-expanding stanza alignment, `lyrics.json` single source of truth, engraving across all Track A/B & simplified variants, Web UI editor, and Piano Roll KTV subtitle bar

---

## 1. Intent & Why

PianoSheet Studio already produces clean Lead Sheets, 3-staff Piano-Vocal scores, Track A faithful transcriptions, beginner simplified variants, phase-locked practice stems (`vocals.mp3`), and a Synthesia-style falling-notes piano roll synced to playback. What is missing is **singable lyrics** inside the scores and falling-notes view—plus a practical way to fix imperfect alignments.

Online lyrics for pop songs are easy to obtain, whereas running pure speech-to-text (ASR) on singing vocals introduces homophone typos (especially in Chinese), interlude hallucinations, and heavy GPU requirements. The one major flaw with internet lyrics is that **they frequently omit repeated sections** (e.g., skipping the second and third Chorus, or writing shorthand like `×2` / `Repeat Chorus`).

This design adds **Route 1: User-Provided Lyrics + 2-Stage Stanza-Jump Forced Alignment** using **Meta `MMS-FA`** (CTC aligner), so:
- Lyrics text starts nearly 100% accurate with **zero ASR model bloat and zero local LLM dependency**.
- Family laptops **without discrete GPUs** can align a 4-minute song cleanly on CPU (benchmark to be measured after chunked inference; ~1–3s on CUDA GPU) via automatic hardware detection.
- Omitted repeated choruses are automatically detected and restored via a **Segment/Line-Level Semi-Markov DP** pass.
- Lyrics appear across **every** sheet view AND as a **KTV word-by-word subtitle bar** over the falling-notes piano roll, controlled by a single global `顯示歌詞` toggle and editable in-place.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **Lyrics input**: Accept user-provided lyrics via Web UI paste or `.txt` / `.lrc` file upload (`.lrc` timestamps parsed as optional stanza-level alignment hints).
- **Multilingual & mixed-language support**: Handle **Chinese** (Traditional & Simplified), **English**, **Japanese** (including multi-mora Kanji), **Korean** (Hangul), and mixed-language lines (e.g., Mandarin/Korean + English hooks) in a single unified pipeline.
- **Automatic repeat expansion**:
  - Explicit markup expansion (`×2`, `x2`, `(Repeat Chorus)`, `Repeat *`, `[Chorus]` back-references).
  - Silent omitted-chorus recovery via 2-stage **Stanza-Jump CTC Alignment**.
- **Hardware auto-detection**: `device = "cuda" if torch.cuda.is_available() else "cpu"` inside an isolated `.venv-lyrics` subprocess—works on RTX PCs and CPU-only family laptops with identical outputs and zero local LLM requirement.
- **Universal display with one global toggle (`☑ 顯示歌詞`)**:
  - Toggles instantly in OSMD interactive sheet view and Piano Roll KTV subtitle bar, and controls PDF / MusicXML export downloads (`?lyrics=1|0`).
  - **Melody-bearing views** (`b_leadsheet`, `b_piano`, and `variant_solo` with `profile` in `{solo_novice, solo_beginner}` when `grid_source == "track_b"` and `solo_source == "track_b_vocal"`): standard MusicXML `<lyric>` under melody notes (with `<extend/>` for melisma, onset-only placement on tied notes, and never on intro/interlude cue notes).
  - **Cue-text views** (`a_piano`, `variant_solo` with `profile` in `{accomp_novice, accomp_beginner}`, and `solo_*` when `grid_source == "track_a_vad"` or `solo_source == "track_a_topline"`): beat-aligned cue text (`<direction id="ps-lyric-cue-...">` / `<words>` above staff 1 / RH).
- **Piano Roll KTV subtitle bar**: Translucent overlay anchored at the top of `#piano-pane` synced to real-audio time `start_s / end_s` (works at 0.6x–1.0x speed across all views and measure grids), highlighting the currently sung syllable and showing a dimmed next-line preview, linked to `☑ 顯示歌詞`.
- **Dual human-in-the-loop editing**:
  1. **Structure / Stanza panel**: Inspect auto-expanded repeats and unmatched vocal ad-libs, play vocal stem per stanza, edit/delete/duplicate/lock stanzas, and re-align only unlocked stanzas.
  2. **Inline OSMD click-to-edit popover**: Low-confidence syllables (`confidence < 0.70 && !edited`) highlighted softly in amber; click to edit text, `🔊 聽此小節` dry vocal snippet playback (via cached `vocals` Web Audio buffer + `sync_map.json`), `← / →` shift to adjacent note, `_` extend toggle, `Enter`/`Tab` jump to next note, and lock.

### Non-Goals
- No pure ASR (`faster-whisper`, `SenseVoice`, `Paraformer`) in v1 (Route 1 selected; the `lyrics.json` schema and aligner boundary keep a clean extension point if ASR is ever added later).
- No local LLM (Basalt) dependency.
- No modification to frozen legacy `stage0_*.py`–`stage3_*.py` scripts or `.venv` (`numpy<2` remains pinned).
- No rebuilding of `piano.wav` or `compare.wav` when lyrics are added or edited.

### Anti-Goals
- Naive monotonic forced alignment that stretches remaining lines across an omitted Chorus.
- Attaching syllable lyrics directly onto accompaniment arpeggio notes in 2-staff piano scores.
- Blocking every small single-word edit on a 10–30s MuseScore PDF/WAV re-render.
- Breaking existing Track A, Track B, or simplified variant `verify_roundtrip` or `violations == 0` quality gates.

---

## 3. Constraints

- **Platform**: Windows + Python.
- **Environment isolation**: New alignment dependencies live inside `.venv-lyrics`, invoked via subprocess JSON I/O by `pianosheet/lyrics_align.py` (matching the existing `ss2_adapter.py` and `piano_sep.py` pattern). `.venv` stays untouched (`numpy<2`).
- **GPU optional**: Automatic CUDA detection with clean CPU fallback; no hardcoded GPU assumptions and no local LLM server dependency.
- **Single source of truth**: All lyric state is stored atomically (`*.tmp` + `os.replace`) at `results/v2-lyrics/<song_id>/lyrics.json`. `delete_song_results` in `pianosheet/ui.py` must clean up `results/v2-lyrics/<song_id>/` alongside `v2-track-a`, `v2-track-b`, and `v2-variants`.

---

## 4. Approaches Considered

| Approach | Description | Trade-offs | Decision |
|---|---|---|---|
| **Route 1 — User-Provided Lyrics + 2-Stage Stanza-Jump `MMS-FA`** | User pastes or uploads `.txt`/`.lrc`; isolated `.venv-lyrics` runs chunked `MMS-FA` CTC encoder once, recovers omitted repeats via Segment/Line-Level Semi-Markov DP, aligns syllables with DP, stores `lyrics.json`. | Requires user to supply lyrics; in exchange: ~300M model, CPU-friendly via 30 s windowing (timing benchmarked empirically), ~95%+ text accuracy, zero hallucinations, no homophone typos. | **Selected** |
| **Route 2 — `faster-whisper` + `MMS-FA` Dual Mode** | Add local Whisper ASR fallback alongside forced alignment. | Adds 1.5–3 GB model, 45–90s CPU latency on family laptops, Chinese homophone errors, interlude hallucinations. Can be bolted onto the same aligner later if needed. | Rejected for v1 |
| **Route 2b — Whisper + Local Basalt LLM Polish + `MMS-FA`** | Send ASR draft to Basalt (`qwen4-hq`) to fix homophones and unify repeated choruses before alignment. | Basalt needs 25–45 GB RAM + discrete GPU; unavailable on family laptops. | Rejected |
| **Route 3 — Language-Routed `SenseVoice`/`Paraformer` + `SOFA` / `Wav2Vec2`** | Route CJK and English to separate ASR and singing-alignment models. | High multi-model maintenance cost; fragile at CJK+EN code-switching boundaries in pop songs. | Rejected |

---

## 5. Algorithmic & Pipeline Specification

### 5.1 Environment & Device Auto-Detection
- Isolated venv: `.venv-lyrics/` containing pinned compatible `torch` / `torchaudio` versions (preserving `torchaudio.functional.forced_align` and `MMS_FA` bundle while avoiding `torchcodec`/MP3 breaking changes), `pypinyin`, `pykakasi`, `pyphen`, `soundfile`, and `numpy`.
- **Audio decoding**: Always decode and resample `vocals.mp3` to 16 kHz mono WAV via `ffmpeg` (already in PATH) and read samples with `soundfile`; never rely on `torchaudio.load()` for MP3 decoding.
- **Provisioning & degraded mode *(builder-check call)***: Provide `tools/setup_lyrics_venv.ps1` (auto-detects NVIDIA GPU via `nvidia-smi` to choose CUDA vs. CPU PyTorch wheel, plus `-CpuOnly` switch for family laptops). If `.venv-lyrics` is missing or first-run `MMS_FA` weight download fails (offline / network error), `POST /api/lyrics/align` fails cleanly with an actionable error message in the queue drawer, while viewing, editing, toggling, and KTV playback of existing `lyrics.json` files continue to work normally.
- Runtime device selection:
  ```python
  device = (
      "cuda" if (req_device == "auto" and torch.cuda.is_available())
      else ("cuda" if req_device == "cuda" and torch.cuda.is_available() else "cpu")
  )
  ```
- Subprocess CLI (`python -m pianosheet.lyrics_worker` or script invoked by `pianosheet/lyrics_align.py`) accepts a JSON request path (vocal audio path, parsed stanzas/lines/tokens, optional vocal blocks & `.lrc` hints, device mode) and writes a JSON result path (frame-aligned syllable spans, stanza assignments, confidences, `device_used`).

### 5.2 Vocal Stem & Grid Resolution
- **Vocal audio**: Prefer `results/v2-track-a/<song_id>/stems/vocals.mp3`. If missing and original audio exists (`resolve_song_sources`), automatically run `extract_practice_stems` before alignment and emit progress updates via `JobManager`.
- **Measure grid & melody notes**:
  - When Track B `ss2/` exists: load `measures`, `sections`, and `vocal_notes` from `load_blueprint_from_ss2` (stores `grid_source: "track_b"` in `lyrics.json`).
  - Track-A-only fallback (no `ss2/`): load `measures` from Track A grid (`build_measures_for_track_a`) and derive active vocal segments using energy-based VAD on `vocals.mp3` (note-free cue alignment only; stores `grid_source: "track_a_vad"`).
- **Cross-grid anchor & Track-A → Track-B upgrade *(builder-check call)***: Every syllable and `cue_phrase` persists real-audio `start_s` / `end_s` alongside Track B `measure_index` / `slot_on`. When serving a Track A score whose measure grid differs from `lyrics.json`, `cue_phrases` are remapped onto that score's own `sync_map.json` via `start_s`. If a song was aligned with `grid_source: "track_a_vad"` and Track B results are later added, the UI shows a non-blocking banner offering one-click re-alignment to snap lyrics onto `vocal_notes` (never silently overwriting user edits).

### 5.3 Lyrics Input Parser & Explicit Repeat Expander
- Accept plain text, `.txt`, or `.lrc`.
- **`.lrc` parsing**: Strip `[mm:ss.xx]` tags into optional `lrc_start_s` anchors on lines/stanzas; ignore metadata tags (`[ar:]`, `[ti:]`, `[al:]`, `[by:]`, `[offset:]`).
- **Explicit repeat expansion**:
  - Inline/trailing repeat markers: `×2`, `x2`, `X2`, `(×2)`, `(x2)` duplicate the preceding line or stanza.
  - Labelled stanza definitions (`[Verse 1]`, `[Chorus]`, `[副歌]`, `[A]`, `[B]`) and back-references (`[Chorus]`, `(Repeat Chorus)`, `Repeat *`, `(重複副歌)`) expand from the stored stanza body.
- **Stanza segmentation**: Split by blank lines (standard on web lyrics). If the entire input has zero blank lines, fall back to 4-line chunks and show a gentle UI hint recommending blank lines between sections.

### 5.4 Multilingual Script-Run Tokenizer & Syllabification
Split every line into contiguous script runs (`Han`, `Kana`, `Hangul`, `Latin`) so mixed-language lines (e.g., `"I'll be waiting 等你回來"`, `"사랑해 baby"`) tokenize seamlessly.

All phonetic alignment tokens are mapped strictly onto **`MMS_FA`'s 29-symbol dictionary**:
`- a i e n o u t s r m k l d g h y b p w c v j z f ' q x *`

- **Chinese (`Han` outside Japanese context)**:
  - 1 character = 1 sung syllable; keep exact Traditional or Simplified surface text for display.
  - `pypinyin` (`Style.NORMAL`, `v_to_u` / neutral normalized ASCII letters) produces the alignment token.
- **Japanese (`Kana`, or `Han` when line contains Kana / `language_hint == "ja"`)**:
  - `pykakasi` converts Kanji → Kana + Hepburn-style Romaji.
  - Split into sung **morae** (e.g., `世界` → `せ` / `か` / `い`, small `ゃゅょ` stay attached to preceding kana, long vowel `ー` and geminate `っ` handled cleanly) so multi-mora Kanji can align across multiple melody notes. Display surface keeps kana on multi-mora splits and original Kanji on single-mora matches.
- **Korean (`Hangul`, `U+AC00..U+D7A3`)**:
  - 1 Hangul syllable block = 1 sung syllable; preserve original Hangul surface text.
  - Deterministic Unicode Jamo decomposition (`choseong`, `jungseong`, `jongseong`) mapped to Revised Romanization ASCII tokens.
- **English (`Latin`)**:
  - `pyphen` splits words into syllables, assigning MusicXML `syllabic`: `single | begin | middle | end`.
  - Note: `pyphen` uses orthographic hyphenation, which can occasionally differ from sung syllabification (e.g., `"every"`). These mismatches are absorbed by the DP melisma/overflow handling and can be fixed inline.
  - Lowercase ASCII letters (stripped of punctuation except `'`) feed `MMS_FA`.

### 5.5 Two-Stage Structural Stanza-Jump Alignment
1. **Chunked single acoustic pass**: Load the 16 kHz mono WAV decoded via `ffmpeg` + `soundfile` and run `MMS_FA` in overlapping **30 s windows** (5 s overlap, discarding 2.5 s from each inner border before concatenating). This prevents $O(T^2)$ wav2vec2 attention memory spikes on CPU-only laptops while producing one continuous log-posterior matrix $P \in \mathbb{R}^{T \times 29}$ at 50 Hz (20 ms/frame). CPU runtime will be benchmarked empirically after chunking.
2. **Stage 1 — Coarse Stanza Discovery (Segment/Line-Level Semi-Markov DP)**:
   - Because real songs often glue Verse → Pre-Chorus with no silence gap, or split a single Chorus across a >2 s breath, **do not assume 1 vocal block = 1 stanza**.
   - Partition the audio timeline into fine acoustic candidate segments (split at `bp.sections` boundaries and pauses $\ge 0.8\text{s}$, or VAD pauses for Track-A-only songs).
   - Run a **Segment/Line-Level Semi-Markov DP** where a single stanza $S_k$ may **span one or more consecutive segments** and a single continuous vocal span may be partitioned into **multiple consecutive stanzas** via subsequence CTC scoring (free leading/trailing blank frames), with optional small bonuses when `.lrc` timestamp anchors or `bp.sections` section types agree.
   - Allowed stanza-boundary transitions:
     - Forward progression (`k → k + 1`): lowest transition cost.
     - Backward repeat jump (`k → m`, $m \le k$): allowed when acoustic match clearly beats alternatives; sets `is_auto_repeat: true`.
     - Stanza skip (`k → k + 2+`): modest penalty.
     - `UNMATCHED / AD-LIB` state: absorbs vocal runs (`oh~ / la la la`), intros, and outro ad-libs so they never stretch real lyrics out of place.
3. **Stage 2 — Fine Syllable Alignment + Monotonic DP to Notes**:
   - Inside each matched stanza span (using the expanded stanza sequence), run exact `torchaudio.functional.forced_align` to obtain per-syllable `[start_s, end_s, confidence]` (confidence derived from mean aligned emission posterior over the syllable span).
   - Convert `[start_s, end_s]` into score `slot` and `wn` coordinates using `measures` (piecewise linear map matching `ss2_adapter.time_to_slot`).
   - **Melody-note alignment (Monotonic DP)** onto `bp.vocal_notes`:
     - State `(i, j)`: syllable `i` aligned to vocal note `j`.
     - **Match**: cost based on onset time difference + overlap bonus.
     - **Melisma (skip note `j`)**: low cost when note `j` falls within syllable `i`'s acoustic span → sets `extend: true` so injection emits MusicXML `<extend/>`.
     - **Overflow (skip syllable `i` / share note)**: high penalty; attaches syllable with `confidence` reduced and flagged for user review rather than cascading misalignment across the whole song.
   - **Cue-phrase derivation** (for accompaniment and Track-A-only scores): group each line's syllables into measure/beat-aligned cue phrases anchored at the line's starting `(measure_index, slot_on)` plus canonical `start_s / end_s`.
4. **Locked-region preservation *(builder-check call)***: On `重新對齊未鎖定段落`, any stanza with `locked: true`—or any stanza containing one or more syllables with `locked: true`—is treated as **frozen** (UI displays a `含鎖定字` badge). Only unlocked stanzas and their audio spans participate in Semi-Markov DP / forced alignment. Mid-stanza constrained CTC splitting around individual locked syllables is intentionally omitted in v1 to keep alignment deterministic and simple.

---

## 6. Data Model & Persistence (`results/v2-lyrics/<song_id>/lyrics.json`)

```json
{
  "version": 1,
  "revision": 3,
  "song_id": "adele-someone-like-you",
  "raw_text": "I heard that you're settled down\n...",
  "source_format": "txt",
  "grid_source": "track_b",
  "language_hint": "auto",
  "device_used": "cpu",
  "updated_at": "2026-12-25T23:30:00+08:00",
  "stanzas": [
    {
      "id": "st_0",
      "source_stanza_idx": 0,
      "label": "Verse 1",
      "is_auto_repeat": false,
      "is_unmatched": false,
      "locked": false,
      "confidence": 0.94,
      "measure_start": 0,
      "measure_end": 15,
      "audio_start_s": 13.42,
      "audio_end_s": 42.10,
      "line_ids": ["ln_0", "ln_1"]
    }
  ],
  "lines": [
    {
      "id": "ln_0",
      "stanza_id": "st_0",
      "text": "I heard that you're settled down",
      "syllable_ids": ["sy_0", "sy_1", "sy_2", "sy_3", "sy_4", "sy_5", "sy_6"],
      "start_wn": 3.5,
      "end_wn": 5.25,
      "audio_start_s": 13.42,
      "audio_end_s": 16.85
    }
  ],
  "syllables": [
    {
      "id": "sy_0",
      "line_id": "ln_0",
      "text": "I",
      "syllabic": "single",
      "lang": "en",
      "start_s": 13.42,
      "end_s": 13.78,
      "measure_index": 3,
      "slot_on": 56,
      "wn_start": 3.5,
      "wn_end": 3.75,
      "extend": false,
      "confidence": 0.96,
      "edited": false,
      "locked": false
    }
  ],
  "cue_phrases": [
    {
      "line_id": "ln_0",
      "measure_index": 3,
      "slot_on": 56,
      "start_s": 13.42,
      "end_s": 16.85,
      "text": "I heard that you're settled down"
    }
  ]
}
```

- **Keying & stability**: Syllables are keyed by stable `id` and attached to melody notes via `(measure_index, slot_on)` (no fragile `note_index` that breaks if Track B is re-run).
- All writes use atomic temp-file + `os.replace`.
- `revision` increments monotonically on every save or re-alignment so lazy PDF caches invalidate deterministically.
- **Concurrency protection**:
  - `PUT /api/lyrics/<song_id>` requires `base_revision`; returns `409 Conflict` if it does not match the current `revision` on disk **or** if an align job for `song_id` is currently active in `JobManager`.
  - Before writing results, an align job acquires a per-song lock, re-reads `lyrics.json`, and preserves `locked` stanzas (and bumps `revision`).
- `delete_song_results(song_id, ...)` in `pianosheet/ui.py` deletes `results/v2-lyrics/<song_id>/` when present.

---

## 7. Single Canonical MusicXML Patcher (`pianosheet/lyrics_xml.py`) & Async PDF

### 7.1 One Injection Path — No Dual Implementation
- Base `.musicxml` and `.pdf` files produced by `engrave.py` (`track_a.py`, `track_b.py`, `simplify.py`) remain strictly **lyrics-free** on disk. Existing `engrave.py` signatures (including `build_piano_solo_score(bp, piano_notes)`) do **not** need lyric parameters.
- **`pianosheet/lyrics_xml.py`** is the **single canonical** MusicXML lyric injector used everywhere: `/files/.../*.musicxml?lyrics=1`, PDF export jobs, and `selftest_lyrics.py`.
- **`?lyrics=0` fast path**: Serves the untouched base `.musicxml` or `.pdf` file directly (zero patching, zero risk of removing non-lyric directions).

### 7.2 Exact MusicXML Coordinate, Part & View Rules
- **Deriving `(measure_index, slot_on)` from MusicXML**: Parse each measure chronologically honoring `<divisions>`, `<backup>`, `<forward>`, `<chord>`, and skipping `<grace>` notes (matching `piano_roll.js`), accumulating `slot_on = measure_slot_start + round(ticks * 4 / divisions)`.
- **Part / staff selection**:
  - `b_leadsheet`: first `<part>` (melody). Only vocal spans in `lyrics.json` match; `ins_notes` cue melodies in intro/interlude bars never match and stay clean.
  - `b_piano` (3-staff Piano-Vocal): target the `<part>` whose `<part-name>` contains `"vocal"` (case-insensitive).
  - `variant_solo` with `profile` in `{solo_novice, solo_beginner}` **and** `grid_source == "track_b"` **and** `solo_source == "track_b_vocal"`: target `staff == 1` (RH). Note: `_simplify_melody_monophonic` 8th-note snapping (not transposition) shifts `slot_on`, while `_resolve_cross_hand` leaves RH untouched; remap syllables onto RH `<note>` elements by `slot_on` Monotonic DP.
  - `a_piano`, `variant_solo` with `profile` in `{accomp_novice, accomp_beginner}`, and `solo_*` when `grid_source == "track_a_vad"` or `solo_source == "track_a_topline"`: remap `cue_phrases` via real-audio `start_s` onto that score's own `sync_map.json` and insert beat-aligned `<direction id="ps-lyric-cue-<line_id>" placement="above"><direction-type><words>...</words></direction-type></direction>` above `staff == 1` (RH).
- **Tied-note rule**: Attach `<lyric>` **only** to onset fragments (never when `<tie type="stop"/>` is present without being the start of a new syllable).
- **Hard invariant**: `verify_roundtrip` and `violations == 0` must continue to PASS on both base scores and lyric-injected MusicXML re-parsed with `music21`.

### 7.3 CJK / Hangul Fonts & Non-Blocking PDF Export
- **CJK / Hangul font safety**: Inject explicit CJK-capable font settings (via MuseScore `-S` style file and/or `<lyric font-family="...">` / `<words font-family="...">`) so Traditional/Simplified Chinese, Japanese, and Korean PDFs render real glyphs with zero tofu boxes (`□`).
- **Async PDF rendering (`POST /api/lyrics/render-pdf`)**: Never block a synchronous HTTP `GET` on a 10–30 s MuseScore render.
  - `?lyrics=0`: direct download of the base PDF.
  - `?lyrics=1`: UI calls `POST /api/lyrics/render-pdf` with `{song_id, target, variant_key}`. If `results/v2-lyrics/<song_id>/pdf_cache/<target>_r<rev>_l1.pdf` exists, returns `200 {"ready": true, "url": "..."}` immediately; otherwise enqueues a `JobManager` task and returns `202 {"ready": false, "job_id": "..."}` for polling (pruning older revisions for the same target).
- Saving `lyrics.json` bumps `revision` (~5 ms) and never triggers MuseScore or WAV regeneration.

---

## 8. Web UI, REST API & Piano Roll KTV Subtitle Bar

### 8.1 REST API (`pianosheet/ui.py`)
- `GET /api/lyrics/<song_id>`: returns `lyrics.json` (or `{"exists": false}` with HTTP 200).
- `PUT /api/lyrics/<song_id>`: requires `base_revision` (returns `409 Conflict` on mismatch or active align job), validates payload, recomputes `cue_phrases`, bumps `revision`, writes atomically.
- `DELETE /api/lyrics/<song_id>`: removes `results/v2-lyrics/<song_id>/`.
- `POST /api/lyrics/align`: queues an async `JobManager` task accepting `{song_id, raw_text, source_format, language_hint, device}` (auto-extracts `vocals.mp3` first if missing, reports progress in queue drawer).
- `POST /api/lyrics/render-pdf`: serves cached lyric PDF (`200 {"ready": true, "url": "..."}`) or enqueues MuseScore render (`202 {"ready": false, "job_id": "..."}`).
- `GET /files/.../*.musicxml?lyrics=0|1`: `?lyrics=0` serves untouched base MusicXML; `?lyrics=1` injects via `pianosheet/lyrics_xml.py`.

### 8.2 Toolbar & Persistence
- Add `☑ 顯示歌詞` checkbox (persisted globally in `localStorage` as `pianosheet_show_lyrics`, default `true`) and `✏️ 歌詞` drawer/panel button to the sheet controls bar. When a song has no `lyrics.json`, lyric UI simply stays hidden without mutating the user's global preference.
- Toggling `顯示歌詞` updates:
  1. OSMD score view (reloads MusicXML with `?lyrics=1|0`).
  2. Piano Roll KTV subtitle bar visibility.
  3. All MusicXML / PDF download links in the dropdown menu.

### 8.3 Lyrics Editor Panel (Input & Structure Tabs)
- **Input tab**: Textarea for pasting lyrics, `.txt` / `.lrc` file picker + drag-drop, language selector (`自動 / 中文 / 英文 / 日文 / 韓文`), device badge (`auto (GPU/CPU)`), and `開始對齊` button.
- **Structure tab**: Lists aligned stanzas in song order with measure range, confidence %, badges (`🔁 自動補回重複`, `⚠️ 未配對人聲`, `含鎖定字`), and actions: `▶ 聽乾聲`, `🔒 鎖定`, edit stanza text (marks stanza dirty; user clicks `重新對齊未鎖定段落` to apply syllable-count changes), duplicate, delete, and `重新對齊未鎖定段落`. While an align job runs for the active song, single-word edits are temporarily disabled.

### 8.4 Inline OSMD Click-to-Edit Popover
- Low-confidence syllables (`confidence < 0.70 && !edited`) are tinted softly in amber in the rendered OSMD SVG.
- Clicking any lyric syllable opens a lightweight anchored popover containing:
  - Text input for editing **that single syllable's display text in-place** (never triggers surprise auto-realignment; multi-syllable text changes belong in the Structure panel).
  - `🔊 聽此小節` button (plays `[measure.start_s, measure.end_s]` via Web Audio; lazily fetches and decodes `vocals.mp3` into `stemBufferCache` with a brief loading indicator if not yet loaded).
  - `←` / `→` buttons to shift the syllable onto the previous/next melody note.
  - `_` toggle for melisma `<extend/>`.
  - `🔒 鎖定` checkbox.
  - Keyboard flow: `Enter` saves & advances to next syllable; `Tab` jumps to next syllable; `Esc` closes.
  - **Cross-view edit scope *(matches `app.js` view keys)***: Text edits, `🔒 鎖定`, and `🔊 聽此小節` work on melody-bearing views (`b_leadsheet`, `b_piano`, and `variant_solo` with `profile` in `{solo_novice, solo_beginner}` when `grid_source == "track_b"` and `solo_source == "track_b_vocal"`). Structural note-binding edits (`← / →` shift and `_` extend toggle) mutate canonical Track B `(measure_index, slot_on)` coordinates and are enabled only on `b_leadsheet` / `b_piano`; on `variant_solo` they are disabled with a brief tooltip (`「音符微調請在 Lead Sheet / Piano-Vocal 視圖操作」`). On cue-text views (`a_piano`, `accomp_*`, or `track_a_vad` / `track_a_topline`), cue text is read-only inline (edited via the Structure panel).

### 8.5 Piano Roll KTV Subtitle Bar (`#piano-pane`)
- Add translucent HTML overlay `#piano-karaoke-bar` anchored at the top edge of `#piano-pane` (does not shrink canvas geometry or cover falling bars near the red felt line).
- Driven on every animation frame in `app.js` using **real-audio seconds** (never raw Track B `wn_start` directly, so timing stays accurate across all views and measure grids):
  - In `stems` mode: compare directly against current Web Audio playback seconds.
  - In `piano` synth mode: map `currentWn` to real-audio seconds via `wnToAudioSeconds(currentWn)` using the active `currentSyncMap`.
  - Displays the active line with each syllable as a `<span>`, highlighting syllables where `start_s <= audioTimeS < end_s` (and subtly styling already-sung syllables).
  - Displays a dimmed preview of the upcoming line underneath.
  - Auto-hides when `showLyrics === false` or the song has no `lyrics.json`.

---

## 9. Quality Gates & Verification Strategy

### Automated Self-Tests (`pianosheet/selftest_lyrics.py`)
1. **Input parser**: plain text, `.txt`, `.lrc` timestamp extraction, explicit `×2` / `[Chorus]` repeat expansion, no-blank-line chunk fallback.
2. **Multilingual tokenizer**: Chinese Traditional/Simplified chars, Japanese multi-mora Kanji (`pykakasi` → morae), Korean Hangul Jamo decomposition, English `pyphen` syllabification, and mixed CJK+EN lines; every emitted token validated against the 29-symbol `MMS_FA` dictionary.
3. **Synthetic Semi-Markov Stanza-Jump DP**: mock acoustic score matrix where (a) Chorus is sung 3 times while input lyrics list it once, (b) Verse → Pre-Chorus has no silence pause, and (c) one Chorus splits across a >2 s breath → verify both omitted choruses are recovered with `is_auto_repeat=True`, glued/split spans align properly, and an ad-lib block lands in `UNMATCHED`.
4. **Chunked `MMS_FA` emission continuity**: verify 30 s overlapping window stitching (discarding 2.5 s inner borders) produces exact expected total frame count with no discontinuities or OOM.
5. **Monotonic DP & melisma**: verify onset alignment, `extend: true` / `<extend/>` skip on long held syllables, and overflow flagging without cascading shift.
6. **Canonical XML injection (`lyrics_xml.py`) & round-trip**: inject synthetic lyrics into Lead Sheet, 3-staff Piano-Vocal, `solo_novice` (transposed to C/Am), `track_a_topline` solo fallback, and 2-staff `a_piano` → verify `verify_roundtrip == PASS`, `violations == 0`, onset-only tied-note lyrics, no lyrics on `ins_notes`, `id="ps-lyric-cue-..."` `<words>` cues above RH staff on cue-text views, and `?lyrics=0` returning untouched base XML.
7. **UI API, concurrency & cleanup**: `GET/PUT/DELETE /api/lyrics/<song_id>`, `409 Conflict` on stale `base_revision` or active align job, `POST /api/lyrics/render-pdf` (`200` cache hit vs `202` async job), `?lyrics=0|1` MusicXML endpoints, `delete_song_results` removing `results/v2-lyrics/<song_id>/`.

### Real-Song End-to-End Validation
- Test at least one English song (e.g., `adele-someone-like-you`) and CJK/Korean pop songs with both **complete lyrics** and **intentionally omitted-chorus lyrics**.
- Verify both GPU (`--device cuda`) and forced-CPU (`--device cpu`) execution complete cleanly and match structurally (record actual CPU timing).
- Verify exported Traditional/Simplified Chinese, Japanese, and Korean PDFs render real glyphs with **zero tofu boxes (`□`)**.
- Verify OSMD inline edit + `顯示歌詞` toggle + lazy `vocals.mp3` snippet playback + Piano Roll KTV bar (in both `stems` and `piano` synth modes) in browser.

---

## 10. Explicitly Left to the Builder

- Exact Viterbi / DP penalty weights and confidence calibration constants (to be tuned against benchmark songs).
- Exact CSS styling tokens, amber highlight shades, and popover viewport-edge clamping logic.
- Exact OSMD SVG DOM selector / mapping helper for resolving clicked `<text>` lyric elements back to `(measure_index, syllable_id)`.
- Choice of how older cached PDF revisions under `pdf_cache/` are pruned (LRU vs. keep-latest-per-target).
