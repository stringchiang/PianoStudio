# Beginner Simplification, White-Key Transposition & Fingering Design

- **Date**: 2026-12-25
- **Status**: Proposed (builder-checked, awaiting user approval)
- **Scope**: Track A / Track B derivative variants, DP piano fingering, CLI, and PianoSheet Studio Web UI

---

## 1. Intent & Why

PianoSheet's Track A pipeline now produces faithful original piano transcriptions with CC64 sustain pedal bridging, 2-voice-per-hand engraving, clean MusicXML/MIDI round-trips, and audible `piano.wav` / `compare.wav` verification. However, real pop ballads and classical pieces (e.g., `g-dragon-untitled` in E major with 4 sharps, 16th-note inner runs, 2-voice polyphony, and wide bass leaps) are too difficult for piano beginners to sight-read or play.

This design adds **beginner-friendly simplified piano variants** derived directly from each song's already-cached Track A / Track B outputs—so users get both the **faithful original score** and **playable simplified versions** with **zero extra GPU separation or transcription cost**.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- Support **5 piano profiles** in total (Original Track A + 4 simplified variants):
  1. `original` (原汁原味版 — existing Track A)
  2. `accomp_novice` (簡化伴奏・入門)
  3. `accomp_beginner` (簡化伴奏・初學)
  4. `solo_novice` (簡化獨奏・入門)
  5. `solo_beginner` (簡化獨奏・初學)
- Support **optional white-key transposition** (`key_mode`):
  - `"original"` (default): keeps the song's original key so users can play along with the original recording and audit with `compare.wav`.
  - `"c_am"`: transposes major keys to **C major** and minor keys to **A minor** using the shortest semitone shift in `[-5, +6]`.
- Support **optional piano fingering numbers (1–5)** (`fingering: bool`):
  - **Default ON (`True`)** for all 4 simplified profiles (`accomp_novice`, `accomp_beginner`, `solo_novice`, `solo_beginner`).
  - **Default OFF (`False`)** for `original`.
  - Independently toggleable by the user on any profile.
- **Full artifact parity** for every generated variant:
  - `.piano.musicxml`, `.piano.mid`, `.piano.pdf`, `.piano.wav`
  - `.compare.wav` (generated when `key_mode == "original"` and original audio exists; skipped with an explicit reason when transposed to C/Am)
  - `sync_map.json`, `report.json`, `proofread.md`
- **Hard quality gates** on every generated variant:
  - Level-specific playability violations `== 0`
  - Chronological per-part MusicXML + MIDI round-trip `ok == True`
  - MuseScore 4 PDF & WAV rendering `exit == 0`
  - OSMD interactive follow-along & note highlighting works identically.
- **On-demand generation with disk caching** via both CLI (`python -m pianosheet.simplify`) and PianoSheet Studio Web UI (`pianosheet/ui.py` + `ui_static/`).

### Non-Goals
- No new ML transcription models, model retraining, or GPU re-inference during simplification.
- No pitch-shifting of the original MP3 to synthesize a transposed `compare.wav` in v1 (avoids audio artifacts; `piano.wav` serves as the audible verification for transposed variants).
- No eager pre-generation of all variants during initial song upload.
- No modification to frozen legacy `stage0_*.py`–`stage3_*.py` scripts or `.venv` dependencies (`numpy<2` remains pinned).

### Anti-Goals
- Simplified scores that still contain rapid 16th-note runs, 2-voice collisions, or uncomfortable hand stretches.
- Solo versions that lose the recognizable vocal melody contour or chorus hook.
- Anatomically impossible fingering numbers or broken MusicXML/MIDI round-trips.
- Regressions in existing Track A, Track B, or Web UI functionality.

---

## 3. Approaches Considered

| Approach | Description | Trade-offs | Decision |
|---|---|---|---|
| **A. Deterministic rule engine + on-demand caching** | Build `pianosheet/simplify.py` and `pianosheet/fingering.py` consuming cached Track A/B artifacts; generate each requested `(profile, key_mode, fingering)` variant on demand (~5–10s, zero GPU) and cache to disk. | First click on an uncached variant waits ~5–10s for MuseScore rendering; subsequent loads are instant. | **Selected** — fast, deterministic, testable, zero wasted GPU/disk. |
| **B. Eagerly pre-generate all variants on upload** | Same rule engine, but render all profiles automatically after each upload. | Adds ~60–90s per upload and 5–10× disk usage; combinatorial explosion with key & fingering toggles. | Rejected. |
| **C. LLM / Basalt rearrangement** | Serialize score to text and ask local LLM to simplify. | Non-deterministic, prone to beat/measure drift and playability violations; hard to test and debug. | Rejected. |

---

## 4. Musical & Algorithmic Specification

### 4.1 Source Inputs & Resolution
- **`accomp_novice` / `accomp_beginner` / `original`**:
  - Requires cached Track A `raw_transkun.mid` in `results/v2-track-a/<song_id>/`.
  - Uses Track B `ss2/` when available for measure grid, key, sections, and chord symbols; otherwise falls back to `stage0_json` / beat grid and K-S key estimation (matching `track_a.py`).
- **`solo_novice` / `solo_beginner`**:
  - Prefers Track B `ss2/` (`vocal_notes`, `chords`, `sections`, `measures`, `key`). Works directly for Track-B-only songs (e.g., `RWC_P041`, `RWC_P062`, `RWC_P079`) without Track A.
  - If `ss2/` or `vocal_notes` is absent/empty (e.g., solo piano pieces like `beethoven-sonata-28-op101-mvt1` or `kevin_macleod-heartbreaking`), automatically falls back to extracting a monophonic topline melody from Track A RH notes and bass roots from Track A LH notes.
  - Logs `solo_source: "track_b_vocal" | "track_a_topline"` in `report.json`.
- **Deterministic source path resolution** (for `--song-id` and UI generation):
  - Persist optional `audio_path` in newly written Track A/B `report.json`.
  - `audio_path`: `--audio` → `report.json["audio_path"]` → `audio/<song_id>.{mp3,wav,flac,ogg,m4a,aac,opus,wma}` → `results/uploads/<song_id>.*` (if missing, skip `compare.wav` cleanly).
  - `ss2_dir`: `--ss2-dir` → `results/v2-track-b/<song_id>/ss2` → `results/stage3-v1-ab/<song_id>/ss2`.
  - `stage0_json`: `--stage0-json` → `results/<song_id>.json`.
  - `raw_transkun.mid`: `results/v2-track-a/<song_id>/raw_transkun.mid`.
- **Track-B-only behavior**: `solo_*` runs directly without Track A; `accomp_*` and `original` require `has_track_a == True` (disabled with tooltip in UI; HTTP 400 / `PianoSheetError` in API/CLI when absent).

### 4.2 Exact 4-Profile Rules
All simplified profiles share a 16th-note internal grid (`SLOTS_PER_BEAT = 4`), enforce **strictly 1 voice per hand** (`voice == 1`), preserve chord symbols (`ChordEvent`) on the top staff and rehearsal section marks (`SectionMarker`) when available, and disallow cross-hand overlaps (`max(LH) < min(RH)`).

| Profile | Grid | RH Rules | LH Rules | Playability Limits |
|---|---|---|---|---|
| **`accomp_novice`** (簡化伴奏・入門) | Quarter-note (`4 slots`) | 1 voice; keep 1–2 notes per onset (highest note + closest inner chord tone); drop off-beat 8th/16th fills; sustain cleanly to next onset or barline. | 1 voice; 1 single note per onset (lowest bass/root); drop rapid leaps and fills. | `RH <= 2`, `RH span <= 7`, `LH <= 1`, `LH span == 0` |
| **`accomp_beginner`** (簡化伴奏・初學) | Eighth-note (`2 slots`) | 1 voice (collapse 2-voice textures preserving upper line); keep 1–3 close-position notes per onset; filter 16th passing fills. | 1 voice; 1–2 notes per onset (root or root+5th); drop octave stretches `> 7` semitones. | `RH <= 3`, `RH span <= 12` (prefer `<= 9`), `LH <= 2`, `LH span <= 7` |
| **`solo_novice`** (簡化獨奏・入門) | Eighth-note melody snapped cleanly (absorb `< 2 slot` micro-notes & 16th syncopations) | Pure monophonic melody (1 note); phrase-level octave guard keeps melody comfortably in `[C4..G5]` (60..79) when possible. | 1 sustained single bass root per chord change (or measure downbeat) in `[C2..E3]` (36..52). | `RH <= 1`, `RH span == 0`, `LH <= 1`, `LH span == 0` |
| **`solo_beginner`** (簡化獨奏・初學) | Eighth-note (`2 slots`) | Pure monophonic melody (1 note), preserving main 8th-note vocal rhythm while removing 16th clutter. | Section-aware simple accompaniment strictly below RH: **Intro/Verse/Outro** = sustained single root or half-note root+5th; **Pre-Chorus** = quarter-note root/5th pulse; **Chorus** = simple broken root–5th–root–5th or root+5th dyad. | `RH <= 1`, `RH span == 0`, `LH <= 2`, `LH span <= 7` |

### 4.3 White-Key Transposition (`key_mode = "c_am"`)
- Target key: **C major** if original mode is `major`, **A minor** if original mode is `minor`.
- Shortest semitone shift formula (range `[-5, +6]`):
  ```python
  d = (target_pc - tonic_pc) % 12
  shift = d - 12 if d > 6 else d
  ```
- Apply `shift` uniformly to:
  - Every `ScoreNote.midi`, re-spelled in the target key via `spell_midi_in_key`.
  - Every `ChordEvent` root and slash-bass pitch class, re-spelled in the target key while preserving chord quality and inversion.
- **Transposition ordering**:
  - For `solo_*`: apply semitone shift to vocal melody, chords, and key **before** `[C4..G5]` / `[C2..E3]` register guards so transposed solo scores always remain in the beginner comfort range.
  - For `accomp_*` and `original`: apply shift **before** re-spelling and DP fingering so black-key fingering costs always reflect the final printed key.
- If `shift != 0`:
  - Record `original_key`, `key`, and `transpose_semitones` in `report.json`.
  - Skip `compare.wav` with `{"skipped": "transposed key (c_am)"}`.

### 4.4 DP Piano Fingering (`pianosheet/fingering.py`)
- Add backwards-compatible optional field to `ScoreNote`:
  ```python
  fingering: int | None = None  # 1..5 when fingering annotations are enabled
  ```
- Runs independently per hand (`RH`: 1 lowest → 5 highest; `LH`: 5 lowest → 1 highest).
- **Single-note DP**:
  - State: finger `f in {1, 2, 3, 4, 5}` per onset.
  - Unary cost: gentle neutral-finger preference (2/3/4), penalty for thumb (1) or pinky (5) on black keys during stepwise/arpeggiated motion.
  - Transition cost: anatomical finger-pair natural span & max stretch, smooth thumb-under / finger-over transitions on stepwise runs, heavy penalty for illegal finger crossings, reduced transition cost across rests `>= 8 slots`.
- **2-voice fingering in `original`**:
  - Track active overlapping fingers across voices in the same hand (`other.slot_on < slot_on < other.slot_off`); mask out currently held fingers from candidate states and preserve anatomical pitch ordering relative to held notes so no finger is ever assigned to two simultaneously sounding notes.
- **Chord fingering**:
  - Deterministic anatomical patterns by interval shape (2-note intervals, 3-note triads/inversions, up to 5-note chords for `original`), anchored smoothly to the DP state of adjacent notes.
- **Engraving**:
  - When `fingering=True`, attach `music21.articulations.Fingering(str(f))` to each `Note` (or chord notes in order) with explicit `placement = "above"` for RH and `placement = "below"` for LH.
  - When `fingering=False`, omit fingering tags completely so scores remain visually clean.
- `verify_roundtrip` ignores fingering articulation metadata and continues to verify exact pitches, durations, ties, and MIDI output.

### 4.5 Playability Gates
- Extend `check_playability` in `pianosheet/arrange.py` with optional profile limits (`max_rh_notes`, `max_rh_span`, `max_lh_notes`, `max_lh_span`), keeping existing defaults backwards-compatible for Track A and Track B.
- Every generated variant must achieve `violations == 0`, `verify_roundtrip["ok"] == True`, and MuseScore 4 PDF/WAV `exit == 0`.

---

## 5. Storage, Caching, CLI & Web UI Integration

### 5.1 Storage Layout
- **`original__original__f0` aliasing**: Serves existing `results/v2-track-a/<song_id>/` directly (zero file duplication, instant default view).
- All non-default variants (`original__original__f1`, `original__c_am__*`, and all 4 simplified profiles) live under:
  ```text
  results/v2-variants/<song_id>/<variant_key>/
  ```
  where:
  ```text
  variant_key = f"{profile}__{key_mode}__{'f1' if fingering else 'f0'}"
  ```
  Example: `solo_novice__c_am__f1`.
- Existing `results/v2-track-a/` and `results/v2-track-b/` directories are never overwritten or mutated by variant generation.

### 5.2 CLI
```text
python -m pianosheet.simplify --song-id <id> --profile <original|accomp_novice|accomp_beginner|solo_novice|solo_beginner> [--key-mode original|c_am] [--fingering|--no-fingering] [--out-dir results/v2-variants] [--force]
```
Also supports `--self-test` for unit + mutation checks.

### 5.3 Web UI (`pianosheet/ui.py` + `pianosheet/ui_static/*`)
- **New API routes**:
  - `POST /api/variants/generate`: JSON body `{"song_id", "profile", "key_mode", "fingering", "force"?}`. Returns cached variant metadata/URLs immediately if present (and not `force`), or generates it under a dedicated lock (so concurrent MuseScore renders cannot collide) without occupying the GPU queue.
  - `GET /files/variants/<song_id>/<variant_key>/<filename>`: serves variant files with HTTP `206` Range support and strict path-traversal guards.
  - `GET /api/sync-map/variants/<song_id>/<variant_key>`: returns `sync_map.json` for OSMD follow-along.
- **`GET /api/songs` enhancement**:
  - Include `has_track_a`, `has_track_b`, and `variants` (map of cached `variant_key` → file URLs & metadata) per song.
- **Viewer toolbar UX**:
  - Profile selector buttons/pills: `原汁原味` / `伴奏・入門` / `伴奏・初學` / `獨奏・入門` / `獨奏・初學`.
  - Key toggle: `原調` / `白鍵調 (C/Am)`.
  - Fingering checkbox: `顯示指法 (1–5)` — automatically resets to **checked** when switching to any simplified profile and **unchecked** when switching to `原汁原味`, while allowing the user to manually override for the current profile.
  - Selecting an uncached combination shows a concise inline generating indicator, posts to `/api/variants/generate`, then automatically switches OSMD follow-along, PDF preview, downloads, and audio players (`piano.wav`, `compare.wav` if original key) to the new variant.

---

## 6. Verification & Testing Strategy
- New self-test suite `pianosheet/selftest_simplify.py` (invoked via `python -m pianosheet.simplify --self-test`) covering:
  - All 4 simplified profiles enforce their exact rhythm grid, note-count, span, and single-voice limits (with mutation checks).
  - `solo_*` uses Track B `vocal_notes` when present and cleanly falls back to Track A topline when absent.
  - White-key transposition (`E major → C major`, `F# minor → A minor`) shifts notes & slash chords accurately in `[-5, +6]` and skips `compare.wav`.
  - DP fingering produces valid `1..5` assignments, avoids illegal crossings, handles chords, and emits valid MusicXML `<fingering>` tags (placement above/below).
  - Full MusicXML/MIDI round-trip + deterministic JSON/MD output.
- Real-song validation across representative songs:
  - Pop ballad with vocal & 4 sharps: `g-dragon-untitled` (all 4 simplified profiles + `c_am` transpose + fingering ON).
  - Pop ballad with piano: `adele-someone-like-you`.
  - Solo piano (no vocal fallback): `kevin_macleod-heartbreaking`.
  - Visual PDF inspection of simplified pages + fingering legibility.
- Regression check: existing `track_a --self-test` (7/7), `track_b --self-test` (7/7), and `ui --self-test` (5/5+) continue passing.

---

## 7. Builder-Check Settled Calls
1. **2-voice fingering in `original`**: Mask out simultaneously held fingers across voices in the same hand and preserve pitch order relative to held notes so no finger is assigned twice at the same instant.
2. **Source path resolution for `--song-id`**: Persist optional `audio_path` in newly written Track A/B `report.json` and use deterministic fallback lookup (`audio/` → `results/uploads/` for audio; `v2-track-b/` → `stage3-v1-ab/` for `ss2/`; `results/<song_id>.json` for `stage0_json`).
3. **`original__original__f0` aliasing**: Alias directly to `results/v2-track-a/<song_id>/` without duplicating files into `results/v2-variants/`.
4. **Transposition ordering**: Transpose before `[C4..G5]` / `[C2..E3]` register guards for `solo_*`, and before re-spelling & DP fingering for all profiles.
5. **Track-B-only songs**: Allow `solo_novice` / `solo_beginner` directly without Track A; require Track A for `accomp_*` and `original`.

---

## 8. Left to the Builder
- Internal module/function decomposition inside `pianosheet/simplify.py` and `pianosheet/fingering.py`.
- Exact DP cost weights inside the documented anatomical fingering rules, tuned against self-tests and real-song PDF visual checks.
- Exact CSS layout and visual styling of the new viewer toolbar controls in `pianosheet/ui_static/style.css`.
