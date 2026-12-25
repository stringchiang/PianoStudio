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
- Family laptops **without discrete GPUs** can align a 4-minute song cleanly on CPU (~10–25s on CPU, ~1–2s on CUDA GPU) via automatic hardware detection.
- Omitted repeated choruses are automatically detected and restored via a structural **Stanza-Level Viterbi** pass.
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
  - **Melody-bearing views** (`b_leadsheet`, `b_piano`, `solo_novice`, `solo_beginner`): standard MusicXML `<lyric>` under melody notes (with `<extend/>` for melisma, onset-only placement on tied notes, and never on intro/interlude cue notes).
  - **2-staff accompaniment views** (`a_piano`, `accomp_novice`, `accomp_beginner`): beat-aligned cue text (`<direction><words>` via `music21.expressions.TextExpression`, `placement="above"`) above the RH staff.
- **Piano Roll KTV subtitle bar**: Translucent overlay anchored at the top of `#piano-pane` synced to `currentWn` (works at 0.6x–1.0x speed), highlighting the currently sung syllable and showing a dimmed next-line preview, linked to `☑ 顯示歌詞`.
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
| **Route 1 — User-Provided Lyrics + 2-Stage Stanza-Jump `MMS-FA`** | User pastes or uploads `.txt`/`.lrc`; isolated `.venv-lyrics` runs `MMS-FA` CTC encoder once, recovers omitted repeats via Stanza-Level Viterbi, aligns syllables with DP, stores `lyrics.json`. | Requires user to supply lyrics; in exchange: ~300M model, fast on CPU laptops (~10–25s), ~95%+ text accuracy, zero hallucinations, no homophone typos. | **Selected** |
| **Route 2 — `faster-whisper` + `MMS-FA` Dual Mode** | Add local Whisper ASR fallback alongside forced alignment. | Adds 1.5–3 GB model, 45–90s CPU latency on family laptops, Chinese homophone errors, interlude hallucinations. Can be bolted onto the same aligner later if needed. | Rejected for v1 |
| **Route 2b — Whisper + Local Basalt LLM Polish + `MMS-FA`** | Send ASR draft to Basalt (`qwen4-hq`) to fix homophones and unify repeated choruses before alignment. | Basalt needs 25–45 GB RAM + discrete GPU; unavailable on family laptops. | Rejected |
| **Route 3 — Language-Routed `SenseVoice`/`Paraformer` + `SOFA` / `Wav2Vec2`** | Route CJK and English to separate ASR and singing-alignment models. | High multi-model maintenance cost; fragile at CJK+EN code-switching boundaries in pop songs. | Rejected |

---

## 5. Algorithmic & Pipeline Specification

### 5.1 Environment & Device Auto-Detection
- Isolated venv: `.venv-lyrics/` containing `torch`, `torchaudio` (`MMS_FA` bundle), `pypinyin`, `pykakasi`, `pyphen`, `soundfile`, and `numpy`.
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
  - Lowercase ASCII letters (stripped of punctuation except `'`) feed `MMS_FA`.

### 5.5 Two-Stage Structural Stanza-Jump Alignment
1. **Single acoustic pass**: Resample `vocals.mp3` to 16 kHz mono and run `MMS_FA` acoustic model once → frame log-posterior matrix $P \in \mathbb{R}^{T \times 29}$ at 50 Hz (20 ms/frame).
2. **Stage 1 — Coarse Stanza Discovery (Repeat Recovery)**:
   - Segment the audio timeline into **vocal blocks** $B_1 \dots B_A$ using `bp.sections` boundaries and `bp.vocal_notes` silence gaps ($\ge 2.0\text{s}$), or VAD silence gaps for Track-A-only songs.
   - For every pair $(B_a, S_k)$ (vocal block × unique stanza block), compute a **subsequence CTC match score** (allowing free leading/trailing blank frames). Add optional small bonuses when:
     - `.lrc` timestamp anchors agree with $B_a$'s time range, and/or
     - `bp.sections` assigns the same section type (e.g., two `Chorus` blocks).
   - Run a **Stanza-Level Viterbi** across $B_1 \dots B_A$ with transitions:
     - Forward progression (`k → k + 1`): lowest transition cost.
     - Backward repeat jump (`k → m`, $m \le k$): allowed when acoustic match clearly beats alternatives; sets `is_auto_repeat: true`.
     - Stanza skip (`k → k + 2+`): modest penalty.
     - `UNMATCHED / AD-LIB` state: absorbs vocal runs (`oh~ / la la la`), intros, and outro ad-libs so they never stretch real lyrics out of place.
3. **Stage 2 — Fine Syllable Alignment + Monotonic DP to Notes**:
   - Inside each matched block (using the expanded stanza sequence), run exact `torchaudio.functional.forced_align` to obtain per-syllable `[start_s, end_s, confidence]` (confidence derived from mean aligned emission posterior over the syllable span).
   - Convert `[start_s, end_s]` into score `slot` and `wn` coordinates using `measures` (piecewise linear map matching `ss2_adapter.time_to_slot`).
   - **Melody-note alignment (Monotonic DP)** onto `bp.vocal_notes`:
     - State `(i, j)`: syllable `i` aligned to vocal note `j`.
     - **Match**: cost based on onset time difference + overlap bonus.
     - **Melisma (skip note `j`)**: low cost when note `j` falls within syllable `i`'s acoustic span → marks `extend_to_slot` so engraving emits MusicXML `<extend/>`.
     - **Overflow (skip syllable `i` / share note)**: high penalty; attaches syllable with `confidence` reduced and flagged for user review rather than cascading misalignment across the whole song.
   - **Cue-phrase derivation** (for 2-staff accompaniment scores): group each line's syllables into measure/beat-aligned cue phrases anchored at the line's starting `(measure_index, beat_slot)`.
4. **Locked-region preservation *(builder-check call)***: On `重新對齊未鎖定段落`, any stanza with `locked: true`—or any stanza containing one or more syllables with `locked: true`—is treated as **frozen** (UI displays a `含鎖定字` badge). Only unlocked stanzas and their vocal blocks participate in Viterbi/forced alignment. Mid-stanza constrained CTC splitting around individual locked syllables is intentionally omitted in v1 to keep alignment deterministic and simple.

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
      "note_index": 0,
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

- All writes use atomic temp-file + `os.replace`.
- `revision` increments monotonically on every save or re-alignment so lazy PDF caches invalidate deterministically.
- `delete_song_results(song_id, ...)` in `pianosheet/ui.py` deletes `results/v2-lyrics/<song_id>/` when present.

---

## 7. Multi-Score Engraving, Caching & Toggle

### 7.1 `pianosheet/engrave.py`
- Extend `NoteFragment` with optional lyric metadata:
  - `lyric_text: str | None = None`
  - `lyric_syllabic: str | None = None` (`"single" | "begin" | "middle" | "end"`)
  - `lyric_extend: bool = False`
- **Tied-note rule**: Attach `<lyric>` **only** when `tie_type in (None, "start")`, never on `"continue"` or `"stop"` fragments.
- Add optional `lyrics_data: dict | None = None` parameter to:
  - `build_leadsheet_score(...)`: attaches `<lyric>` strictly to `bp.vocal_notes` (never to `ins_notes` cue melodies).
  - `build_piano_vocal_score(...)`: attaches `<lyric>` to `p_voc` (Vocal staff).
  - `build_piano_solo_score(...)`:
    - When `is_melody_score=True` (`solo_novice` / `solo_beginner`): attaches `<lyric>` to RH melody notes (`rh_notes`). Because `solo_*` simplifies rhythms onto an 8th-note grid and may transpose to C/Am, syllables from `lyrics.json` are remapped to the simplified `rh_notes` by `slot_on` Monotonic DP (transposition changes pitch only, never `slot_on`).
    - When `is_melody_score=False` (`a_piano`, `accomp_novice`, `accomp_beginner`): inserts beat-aligned `music21.expressions.TextExpression` (`placement="above"`) onto RH measures (`mr`) from `cue_phrases`.
- **Hard invariant**: `verify_roundtrip` and `violations == 0` must continue to PASS both with `lyrics_data=None` and with populated `lyrics_data`.

### 7.2 Fast Edits, XML Patching & Lazy PDF Caching *(builder-check call)*
- Saving `lyrics.json` bumps `revision` (~5 ms) and never triggers MuseScore or WAV regeneration.
- **Serving `?lyrics=0|1` MusicXML (`< 100 ms`)**: Rather than re-running `music21` on every toggle or word edit, `/files/.../*.musicxml?lyrics=0|1` applies a lightweight `xml.etree.ElementTree` patcher directly onto the existing cached `.musicxml` file (no sidecar metadata required for pre-existing `results/`):
  - `?lyrics=0`: strips existing `<lyric>` and lyric-tagged `<direction>` elements.
  - `?lyrics=1` on `b_leadsheet` / `b_piano`: matches syllables to melody `<note>` elements by `(measure_index, slot_on)` (skipping `tie="stop"` / `"continue"` continuations; `ins_notes` cue melodies in intro/interlude bars never overlap `vocal_notes` so they stay clean).
  - `?lyrics=1` on `solo_novice` / `solo_beginner`: remaps `lyrics.json` syllables onto the target XML's RH `<note>` elements by `slot_on` Monotonic DP (transposition to C/Am changes pitch only, never `slot_on`).
  - `?lyrics=1` on `a_piano` / `accomp_novice` / `accomp_beginner`: remaps `cue_phrases` via `start_s` onto the score's own `sync_map.json` and inserts `<direction><words>` above staff 1 (RH).
  - `engrave.py` also accepts optional `lyrics_data` for fresh programmatic engravings and round-trip self-tests.
- **Lazy PDF caching**: PDF endpoints accept `?lyrics=0|1`, feed the patched MusicXML directly to MuseScore 4 on demand, and cache under `results/v2-lyrics/<song_id>/pdf_cache/<track_or_variant>_r<rev>_l<0|1>.pdf` (pruning older revisions for the same target).

---

## 8. Web UI, REST API & Piano Roll KTV Subtitle Bar

### 8.1 REST API (`pianosheet/ui.py`)
- `GET /api/lyrics/<song_id>`: returns `lyrics.json` (or `{"exists": false}` with HTTP 200).
- `PUT /api/lyrics/<song_id>`: validates payload, recomputes `cue_phrases`, bumps `revision`, writes atomically.
- `DELETE /api/lyrics/<song_id>`: removes `results/v2-lyrics/<song_id>/`.
- `POST /api/lyrics/align`: queues an async `JobManager` task accepting `{song_id, raw_text, source_format, language_hint, device}` (auto-extracts `vocals.mp3` first if missing, reports progress in queue drawer).
- `GET /files/.../*.musicxml?lyrics=0|1` and `GET /files/.../*.pdf?lyrics=0|1`: honor global lyric toggle using cached/on-demand injection.

### 8.2 Toolbar & Persistence
- Add `☑ 顯示歌詞` checkbox (persisted in `localStorage` as `pianosheet_show_lyrics`, default `true` when song has lyrics) and `✏️ 歌詞` drawer/panel button to the sheet controls bar.
- Toggling `顯示歌詞` updates:
  1. OSMD score view (reloads MusicXML with `?lyrics=1|0`).
  2. Piano Roll KTV subtitle bar visibility.
  3. All MusicXML / PDF download links in the dropdown menu.

### 8.3 Lyrics Editor Panel (Input & Structure Tabs)
- **Input tab**: Textarea for pasting lyrics, `.txt` / `.lrc` file picker + drag-drop, language selector (`自動 / 中文 / 英文 / 日文 / 韓文`), device badge (`auto (GPU/CPU)`), and `開始對齊` button.
- **Structure tab**: Lists aligned stanzas in song order with measure range, confidence %, badges (`🔁 自動補回重複`, `⚠️ 未配對人聲`), and actions: `▶ 聽乾聲`, `🔒 鎖定`, edit text, duplicate, delete, and `重新對齊未鎖定段落`.

### 8.4 Inline OSMD Click-to-Edit Popover
- Low-confidence syllables (`confidence < 0.70 && !edited`) are tinted softly in amber in the rendered OSMD SVG.
- Clicking any lyric syllable opens a lightweight anchored popover containing:
  - Text input for editing the syllable.
  - `🔊 聽此小節` button (plays `[measure.start_s, measure.end_s]` from the already-cached `vocals` Web Audio buffer via `sync_map.json`).
  - `←` / `→` buttons to shift the syllable onto the previous/next melody note.
  - `_` toggle for melisma `<extend/>`.
  - `🔒 鎖定` checkbox.
  - Keyboard flow: `Enter` saves & advances to next syllable; `Tab` jumps to next syllable; `Esc` closes.
  - **Cross-view edit scope *(builder-check call)***: Text edits, `🔒 鎖定`, and `🔊 聽此小節` work on all melody-bearing views (`b_leadsheet`, `b_piano`, `solo_novice`, `solo_beginner`). Structural note-binding edits (`← / →` shift and `_` extend toggle) mutate the canonical Track B coordinates and are enabled only on `b_leadsheet` / `b_piano`; on `solo_*` they are disabled with a brief tooltip (`「音符微調請在 Lead Sheet / Piano-Vocal 視圖操作」`) so simplified 8th-note remapping never corrupts Track B alignment. On 2-staff accompaniment views (`a_piano`, `accomp_*`), cue text is read-only inline (edited via the Structure panel).

### 8.5 Piano Roll KTV Subtitle Bar (`#piano-pane`)
- Add translucent HTML overlay `#piano-karaoke-bar` anchored at the top edge of `#piano-pane` (does not shrink canvas geometry or cover falling bars near the red felt line).
- Driven on every animation frame in `app.js` using `currentWn` (inheriting exact 0.6x–1.0x speed sync):
  - Displays the active line with each syllable as a `<span>`, highlighting syllables where `wn_start <= currentWn < wn_end` (and subtly styling already-sung syllables).
  - Displays a dimmed preview of the upcoming line underneath.
  - Auto-hides when `showLyrics === false` or the song has no `lyrics.json`.

---

## 9. Quality Gates & Verification Strategy

### Automated Self-Tests (`pianosheet/selftest_lyrics.py`)
1. **Input parser**: plain text, `.txt`, `.lrc` timestamp extraction, explicit `×2` / `[Chorus]` repeat expansion, no-blank-line chunk fallback.
2. **Multilingual tokenizer**: Chinese Traditional/Simplified chars, Japanese multi-mora Kanji (`pykakasi` → morae), Korean Hangul Jamo decomposition, English `pyphen` syllabification, and mixed CJK+EN lines; every emitted token validated against the 29-symbol `MMS_FA` dictionary.
3. **Synthetic Stanza-Jump Viterbi**: mock acoustic score matrix where Chorus is sung 3 times while input lyrics list it once → verify both omitted choruses are recovered with `is_auto_repeat=True` and an ad-lib block lands in `UNMATCHED`.
4. **Monotonic DP & melisma**: verify onset alignment, `<extend/>` skip on long held syllables, and overflow flagging without cascading shift.
5. **Engraving & round-trip**: inject synthetic lyrics into Lead Sheet, 3-staff Piano-Vocal, `solo_novice` (transposed to C/Am), and 2-staff `a_piano` → verify `verify_roundtrip == PASS`, `violations == 0`, onset-only tied-note lyrics, no lyrics on `ins_notes`, and `<words>` cues above RH staff on accompaniment scores.
6. **UI API & cleanup**: `GET/PUT/DELETE /api/lyrics/<song_id>`, `?lyrics=0|1` MusicXML endpoints, `delete_song_results` removing `results/v2-lyrics/<song_id>/`.

### Real-Song End-to-End Validation
- Test at least one English song (e.g., `adele-someone-like-you`) and CJK pop songs with both **complete lyrics** and **intentionally omitted-chorus lyrics**.
- Verify both GPU (`--device cuda`) and forced-CPU (`--device cpu`) execution complete cleanly and match structurally.
- Verify OSMD inline edit + `顯示歌詞` toggle + Piano Roll KTV bar in browser.

---

## 10. Explicitly Left to the Builder

- Exact Viterbi / DP penalty weights and confidence calibration constants (to be tuned against benchmark songs).
- Exact CSS styling tokens, amber highlight shades, and popover viewport-edge clamping logic.
- Exact OSMD SVG DOM selector / mapping helper for resolving clicked `<text>` lyric elements back to `(measure_index, syllable_id)`.
- Choice of how older cached PDF revisions under `pdf_cache/` are pruned (LRU vs. keep-latest-per-target).
