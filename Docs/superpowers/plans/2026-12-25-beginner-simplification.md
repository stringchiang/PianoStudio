# Beginner Simplification, White-Key Transposition & Fingering Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add 4 beginner-friendly simplified piano profiles (`accomp_novice`, `accomp_beginner`, `solo_novice`, `solo_beginner`), optional white-key transposition (`c_am`), and optional DP piano fingering (1–5) on top of existing cached Track A/B outputs, exposed via CLI and PianoSheet Studio Web UI.

**Architecture:** Pure deterministic rule-based simplification (`pianosheet/simplify.py`) plus DP fingering (`pianosheet/fingering.py`) consuming cached `raw_transkun.mid` and/or `ss2/` outputs (zero GPU re-inference), cached on demand under `results/v2-variants/<song_id>/<variant_key>/`, with `original__original__f0` aliased directly to `results/v2-track-a/<song_id>/`.

**Tech Stack:** Python 3.11 (`.venv`), `music21==10.5.2`, `pretty_midi`, MuseScore 4, `werkzeug`, OpenSheetMusicDisplay (OSMD).

**Spec:** [2026-12-25-beginner-simplification-design.md](../../specs/2026-12-25-beginner-simplification-design.md)

## Global Constraints
- Do not modify frozen `stage0_*.py`–`stage3_*.py`, `tools/`, `Datasets/`, `audio/`, or `.venv` packages (`numpy==1.26.4` pinned `<2`).
- Preserve `music21 10.5.2` safety rules: never pass `accidental=0`, never pass `alter=`, strip `Harmony` before MIDI, honor `el.tie.type` before `sub.tie.type`, keep `max_voice <= 4`.
- Keep `results/v2-track-a/` and `results/v2-track-b/` untouched; store non-default variants under `results/v2-variants/<song_id>/<variant_key>/` (`{profile}__{key_mode}__{f1|f0}`); alias `original__original__f0` directly to `results/v2-track-a/<song_id>/`.
- Every generated variant must pass level-specific `check_playability == []`, `verify_roundtrip["ok"] == True`, and MuseScore 4 PDF/WAV `exit == 0`.
- All existing self-tests (`track_a` 7/7, `track_b` 7/7, `ui` 5/5) must remain green.

## Review Focus
1. Simultaneous 2-voice finger collision in `original` with `fingering=True` (no finger assigned twice at the same instant across voices) → pinned in Task 2.
2. Transposing `F# major` (+6) or `Db major` (-1) pushing `solo_*` out of `[C4..G5]` / `[C2..E3]` → pinned in Task 3.
3. Slash-chord transposition (`E/G#` → `C/E`) preserving bass inversion without double accidentals → pinned in Task 3.
4. Pure-piano song (no `ss2/` or empty `vocal_notes`) requesting `solo_*` falling back to Track A topline → pinned in Task 4.
5. Track-B-only song requesting `accomp_*` (HTTP 400) vs `solo_*` (HTTP 200), `original__original__f0` aliasing, and `..` path traversal guard on `/files/variants/` and `/api/sync-map/variants/` → pinned in Task 5.

---

### Task 1: Core Data Structures, Parameterized Playability Gate & Fingering Engraving

**Files:**
- Modify: `pianosheet/common.py` (`ScoreNote`)
- Modify: `pianosheet/arrange.py` (`check_playability`)
- Modify: `pianosheet/engrave.py` (`NoteFragment`, `_split_notes_across_measures`, `_make_m21_element`)
- Modify: `pianosheet/track_a.py` (`report.json` persists `audio_path`)
- Modify: `pianosheet/track_b.py` (`report.json` persists `audio_path`)
- Create: `pianosheet/selftest_simplify.py` (initial harness)

**Interfaces:**
- Produces:
  - `ScoreNote.fingering: int | None = None`
  - `check_playability(notes: list[ScoreNote], max_lh_notes: int = LH_MAX_NOTES, max_rh_notes: int = RH_MAX_NOTES, max_rh_span: int = RH_MAX_SPAN, max_lh_span: int = LH_MAX_SPAN) -> list[dict]`
  - `NoteFragment.fingering: int | None = None` and `NoteFragment.staff: str = "RH"`

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_simplify.py`**
  - `_test_1_playability_and_fingering_xml()`: assert `check_playability` rejects 3 RH notes when `max_rh_notes=2` and span 8 when `max_rh_span=7`; assert `build_piano_solo_score` with `ScoreNote(..., fingering=3)` emits `<fingering ...>3</fingering>` with `placement="above"` (RH) and `placement="below"` (LH) and passes `verify_roundtrip`.
- [ ] **Step 2: Run test to verify it fails**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_simplify`
  - Expected: FAIL (`ScoreNote` missing `fingering` / `check_playability` missing keyword args).
- [ ] **Step 3: Implement minimal edits**
  - Add `fingering: int | None = None` at the end of `ScoreNote` in `pianosheet/common.py`.
  - Parameterize `max_rh_notes`, `max_rh_span`, `max_lh_span` in `check_playability` (`pianosheet/arrange.py`), keeping defaults unchanged.
  - Add `fingering: int | None = None` and `staff: str = "RH"` to `NoteFragment`, pass from `nt`, and attach `articulations.Fingering(str(f))` with `placement="above"` (RH) / `"below"` (LH) in `_make_m21_element` (`pianosheet/engrave.py`).
  - Persist `"audio_path": str(bp.audio_path) if bp.audio_path else None` in `report.json` in `pianosheet/track_a.py` and `pianosheet/track_b.py`.
- [ ] **Step 4: Run tests to verify they pass**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_simplify; .\.venv\Scripts\python.exe -m pianosheet.track_a --self-test; .\.venv\Scripts\python.exe -m pianosheet.track_b --self-test`
  - Expected: all PASS.
- [ ] **Step 5: Commit**
  - `git add pianosheet/common.py pianosheet/arrange.py pianosheet/engrave.py pianosheet/track_a.py pianosheet/track_b.py pianosheet/selftest_simplify.py`
  - `git commit -m "feat(engrave): add optional fingering metadata and parameterized playability limits"`

---

### Task 2: DP Piano Fingering Engine (`pianosheet/fingering.py`)

**Files:**
- Create: `pianosheet/fingering.py`
- Modify: `pianosheet/selftest_simplify.py`

**Interfaces:**
- Consumes: `ScoreNote` (`fingering`, `voice`, `staff`, `slot_on`, `slot_off`, `midi`)
- Produces: `assign_fingerings(notes: list[ScoreNote]) -> list[ScoreNote]` (returns copies with `.fingering` in `1..5` for RH/LH; skips `"Vocal"` staff)

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_simplify.py`**
  - `_test_2_dp_fingering_scale_and_chords()`: C-major ascending scale (8 notes) gets legal fingers `1..5` with no illegal crossings; RH C-major triad gets `(1, 3, 5)` and LH gets `(5, 3, 1)`.
  - `_test_3_fingering_2voice_no_collision()` (Review Focus #1): exact m36 texture (`B4+F#4` held `12..16` in RH v1 overlapping `D#4→E4→D#4→C#4` in RH v2) asserts every simultaneously sounding note pair in the same hand has distinct `.fingering` values in `1..5`.
- [ ] **Step 2: Run test to verify it fails**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_simplify`
  - Expected: FAIL (`ModuleNotFoundError: No module named 'pianosheet.fingering'`).
- [ ] **Step 3: Implement `pianosheet/fingering.py`**
  - Single-note DP per hand (`RH`: 1 lowest → 5 highest; `LH`: 5 lowest → 1 highest) with neutral finger preference, black-key thumb/pinky penalty, anatomical finger-pair natural span & max stretch, thumb-under / finger-over transition rules, reduced cost across rests `>= 8 slots`, deterministic chord fingering (2–5 notes), and active-held-finger masking across overlapping voices in `original`.
- [ ] **Step 4: Run test to verify it passes**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_simplify`
  - Expected: PASS (3/3).
- [ ] **Step 5: Commit**
  - `git add pianosheet/fingering.py pianosheet/selftest_simplify.py`
  - `git commit -m "feat(fingering): add DP piano fingering engine with 2-voice held-finger masking"`

---

### Task 3: White-Key Transposition & 4-Profile Simplification Primitives

**Files:**
- Create: `pianosheet/simplify.py`
- Modify: `pianosheet/selftest_simplify.py`

**Interfaces:**
- Consumes: `ScoreNote`, `ChordEvent`, `MeasureInfo`, `SongBlueprint`, `check_playability`, `spell_midi_in_key`, `spell_pc_name_in_key`
- Produces:
  - `PROFILE_LIMITS: dict[str, dict[str, int]]`
  - `compute_white_key_shift(key_tonic: str, key_mode: str) -> tuple[str, str, int]` (`d = (target_pc - tonic_pc) % 12; shift = d - 12 if d > 6 else d`)
  - `transpose_notes_and_chords(notes: list[ScoreNote], chords: list[ChordEvent], key_tonic: str, key_mode: str, target_tonic: str, target_mode: str, shift: int) -> tuple[list[ScoreNote], list[ChordEvent]]`
  - `simplify_accomp(hand_notes: list[ScoreNote], measures: list[MeasureInfo], key_tonic: str, key_mode: str, level: str) -> list[ScoreNote]` (`level in {"novice", "beginner"}`)
  - `simplify_solo(bp: SongBlueprint, track_a_notes: list[ScoreNote] | None, level: str, key_mode: str = "original") -> tuple[list[ScoreNote], list[ChordEvent], str, str, int, str]` (transposes *before* `[C4..G5]` / `[C2..E3]` register guards)

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_simplify.py`**
  - `_test_4_white_key_transpose_and_slash_chords()` (Review Focus #2 & #3): `E major → C major` (`-4`), `F# minor → A minor` (`+3`), `F# major → C major` (`+6`), slash chord `E/G# → C/E` with no double accidentals; `solo_novice` transposed from `F# major` keeps RH strictly in `[60..79]` and LH strictly in `[36..52]`.
  - `_test_5_four_profiles_limits_and_mutations()`: verify exact limits & grid for `accomp_novice` (quarter grid, `RH<=2 span<=7, LH<=1 span==0`), `accomp_beginner` (8th grid, `RH<=3 span<=12, LH<=2 span<=7`), `solo_novice` (`RH<=1, LH<=1`), `solo_beginner` (`RH<=1, LH<=2 span<=7`, chorus LH event count >= verse LH event count); all strictly 1 voice per hand (`voice == 1`) and `violations == 0`.
- [ ] **Step 2: Run test to verify it fails**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_simplify`
  - Expected: FAIL (`ModuleNotFoundError: No module named 'pianosheet.simplify'`).
- [ ] **Step 3: Implement transposition & 4-profile simplification functions in `pianosheet/simplify.py`**
  - Enforce `voice == 1`, non-overlapping spans per hand, cross-hand separation (`max(LH) < min(RH)`), and key-aware re-spelling in every profile.
- [ ] **Step 4: Run test to verify it passes**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.selftest_simplify`
  - Expected: PASS (5/5).
- [ ] **Step 5: Commit**
  - `git add pianosheet/simplify.py pianosheet/selftest_simplify.py`
  - `git commit -m "feat(simplify): add white-key transposition and 4-profile simplification rules"`

---

### Task 4: Variant Generator, Source Resolution, Caching & CLI

**Files:**
- Modify: `pianosheet/simplify.py`
- Modify: `pianosheet/selftest_simplify.py`

**Interfaces:**
- Consumes: Task 1–3 APIs, `track_a`, `ss2_adapter`, `engrave`, `audio_render`
- Produces:
  - `PROFILES = ("original", "accomp_novice", "accomp_beginner", "solo_novice", "solo_beginner")`
  - `make_variant_key(profile: str, key_mode: str, fingering: bool) -> str`
  - `default_fingering_for_profile(profile: str) -> bool`
  - `resolve_song_sources(song_id: str, results_root: Path, audio_path: Path | None = None, ss2_dir: Path | None = None, stage0_json: Path | None = None) -> dict`
  - `generate_variant(song_id: str, profile: str, key_mode: str = "original", fingering: bool | None = None, results_root: Path = ..., audio_path: Path | None = None, ss2_dir: Path | None = None, stage0_json: Path | None = None, no_pdf: bool = False, no_wav: bool = False, force: bool = False) -> dict`
  - CLI `python -m pianosheet.simplify --song-id <id> --profile <p> [--key-mode original|c_am] [--fingering|--no-fingering] [--audio ...] [--ss2-dir ...] [--stage0-json ...] [--out-dir ...] [--no-pdf] [--no-wav] [--force] [--self-test]`

- [ ] **Step 1: Write failing tests in `pianosheet/selftest_simplify.py`**
  - `_test_6_solo_pure_piano_fallback()` (Review Focus #4): temp `results_root` with Track A `raw_transkun.mid` + no `ss2/` produces `solo_novice` with `solo_source == "track_a_topline"`, `violations == 0`, `roundtrip["piano"]["ok"] is True`.
  - `_test_7_variant_key_aliasing_and_cache()`: `make_variant_key("solo_novice", "c_am", True) == "solo_novice__c_am__f1"`, `default_fingering_for_profile("original") is False`, simplified defaults `True`, `original__original__f0` aliases `results/v2-track-a/<song_id>/` without creating `results/v2-variants/`, and transposed variant records `compare_wav.skipped`.
- [ ] **Step 2: Run test to verify it fails**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.simplify --self-test`
  - Expected: FAIL (`--self-test` / `generate_variant` missing).
- [ ] **Step 3: Implement `make_variant_key`, `default_fingering_for_profile`, `resolve_song_sources`, `generate_variant`, and `main(argv)` in `pianosheet/simplify.py`**
  - Resolve `audio_path` (`--audio` → `report.json["audio_path"]` → `audio/<song_id>.*` → `results/uploads/<song_id>.*`), `ss2_dir` (`--ss2-dir` → `v2-track-b/<song_id>/ss2` → `stage3-v1-ab/<song_id>/ss2`), `stage0_json` (`--stage0-json` → `results/<song_id>.json`).
  - Write `.piano.musicxml`, `.piano.mid`, `.piano.pdf`, `.piano.wav`, `.compare.wav` (skipped when transposed), `sync_map.json`, `report.json`, `proofread.md` into `results/v2-variants/<song_id>/<variant_key>/`.
- [ ] **Step 4: Run self-tests + real-song smoke validation**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.simplify --self-test` (expect 7/7 PASS).
  - Generate and verify real songs: `g-dragon-untitled` (`accomp_novice`, `accomp_beginner`, `solo_novice`, `solo_beginner`, `solo_novice` + `c_am`), `adele-someone-like-you` (`solo_beginner`), `kevin_macleod-heartbreaking` (`solo_novice`, confirming `track_a_topline` fallback).
  - Visually inspect a simplified `g-dragon-untitled` PDF page with `read_file` to confirm clean spacing and legible 1–5 fingering numbers.
- [ ] **Step 5: Commit**
  - `git add pianosheet/simplify.py pianosheet/selftest_simplify.py`
  - `git commit -m "feat(simplify): add variant generator, caching, source resolution, and CLI"`

---

### Task 5: PianoSheet Studio Web UI Variant API, Toolbar & Self-Tests

**Files:**
- Modify: `pianosheet/ui.py`
- Modify: `pianosheet/ui_static/index.html`
- Modify: `pianosheet/ui_static/style.css`
- Modify: `pianosheet/ui_static/app.js`
- Modify: `pianosheet/selftest_ui.py`

**Interfaces:**
- Consumes: `pianosheet.simplify` (`PROFILES`, `make_variant_key`, `default_fingering_for_profile`, `generate_variant`)
- Produces:
  - `scan_songs` adds `has_track_a`, `has_track_b`, `variants: dict[str, dict]`
  - `POST /api/variants/generate` (body: `{"song_id", "profile", "key_mode", "fingering", "force"?}`, serialized via dedicated `threading.Lock()`)
  - `GET /files/variants/<song_id>/<variant_key>/<filename>` (HTTP 206 Range + strict path traversal guard)
  - `GET /api/sync-map/variants/<song_id>/<variant_key>`

- [ ] **Step 1: Write failing test in `pianosheet/selftest_ui.py`**
  - `_test_6_variants_api_and_guards()` (Review Focus #5): mock variant generator passed to `create_app(..., variant_runner=...)`; verify Track-B-only song returns HTTP 200 for `solo_novice` and HTTP 400 for `accomp_novice`; `original__original__f0` aliases `track-a` URLs; HTTP 206 Range works on `/files/variants/<sid>/<vkey>/...`; `..` traversal blocked (400/404) on `/files/variants/` and `/api/sync-map/variants/`.
- [ ] **Step 2: Run test to verify it fails**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
  - Expected: FAIL (new routes / test missing).
- [ ] **Step 3: Implement backend routes (`ui.py`) and viewer toolbar (`index.html`, `style.css`, `app.js`)**
  - Add compact variant toolbar: Profile pills (`原汁原味`, `伴奏・入門`, `伴奏・初學`, `獨奏・入門`, `獨奏・初學`), Key toggle (`原調` / `白鍵調 (C/Am)`), Fingering checkbox (`顯示指法 (1–5)`, auto-defaults ON for simplified and OFF for original on profile switch, manually overridable).
  - Disable `原汁原味` and `伴奏・*` when `!song.has_track_a`.
  - Show inline loading state when generating uncached variants; seamlessly swap OSMD, PDF iframe, audio players, pills, and download buttons on response.
- [ ] **Step 4: Run all 4 self-test suites**
  - Run: `.\.venv\Scripts\python.exe -m pianosheet.track_a --self-test; .\.venv\Scripts\python.exe -m pianosheet.track_b --self-test; .\.venv\Scripts\python.exe -m pianosheet.simplify --self-test; .\.venv\Scripts\python.exe -m pianosheet.ui --self-test`
  - Expected: `track_a` 7/7, `track_b` 7/7, `simplify` 7/7, `ui` 6/6 PASS.
- [ ] **Step 5: Commit**
  - `git add pianosheet/ui.py pianosheet/ui_static/index.html pianosheet/ui_static/style.css pianosheet/ui_static/app.js pianosheet/selftest_ui.py`
  - `git commit -m "feat(ui): add beginner variant selector, white-key transpose, and fingering toggle"`
